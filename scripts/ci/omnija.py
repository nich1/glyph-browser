#!/usr/bin/env python3
"""Read files from omni.ja, in either of the layouts Firefox's packager writes.

    scripts/ci/omnija.py read JAR NAME      the file NAME, to stdout
    scripts/ci/omnija.py find JAR NAME      the paths whose last parts are NAME
                                            (UpdateService.sys.mjs, or modules/...),
                                            one a line
    scripts/ci/omnija.py selftest

A build with a jar log (profile-guided optimisation: --with-pgo-jarlog,
build/moz.configure/lto-pgo.configure:217-223) packages omni.ja "optimized
for Gecko": a 4-byte preload size, then the central directory, then the
files (python/mozbuild/mozpack/mozjar.py, JarWriter.finish). Python's
zipfile expects the central directory just before its end record and fails
on it with "Bad magic number for central directory". This reader follows
the end record's offsets, which are absolute in both layouts, so it reads a
plain zip and an optimized jar alike. Stored and deflated entries only, as
the packager writes. Other scripts import read(), names() and sizes().
"""

import struct
import sys
import zlib

EOCD_SIG = b"PK\x05\x06"
CDIR_SIG = b"PK\x01\x02"
LOCAL_SIG = b"PK\x03\x04"
EOCD = struct.Struct("<4s4H2LH")
CDIR = struct.Struct("<4s6H3L5H2L")
LOCAL = struct.Struct("<4s5H3L2H")


class JarError(Exception):
    pass


def _entries(data):
    end = data.rfind(EOCD_SIG, max(0, len(data) - EOCD.size - 0xFFFF))
    if end < 0 or end + EOCD.size > len(data):
        raise JarError("no end of central directory record")
    _, _, _, _, count, _, offset, _ = EOCD.unpack_from(data, end)
    entries = {}
    for _ in range(count):
        if data[offset:offset + 4] != CDIR_SIG:
            raise JarError(f"no central directory entry at {offset}")
        f = CDIR.unpack_from(data, offset)
        method, csize, size = f[4], f[8], f[9]
        nlen, xlen, clen, local = f[10], f[11], f[12], f[16]
        name = data[offset + CDIR.size:offset + CDIR.size + nlen].decode("utf-8")
        entries[name] = (method, csize, size, local)
        offset += CDIR.size + nlen + xlen + clen
    return entries


def names(data):
    """The names in the jar, in central directory order."""
    try:
        return list(_entries(data))
    except (struct.error, UnicodeDecodeError) as e:
        raise JarError(f"not a readable jar: {e}") from e


def sizes(data):
    """{name: (stored bytes, unpacked bytes)} for every entry in the jar."""
    try:
        return {name: (e[1], e[2]) for name, e in _entries(data).items()}
    except (struct.error, UnicodeDecodeError) as e:
        raise JarError(f"not a readable jar: {e}") from e


def read(data, name):
    """The bytes of NAME in the jar DATA, or None when it has no such file."""
    try:
        return _read(data, name)
    except (struct.error, zlib.error, UnicodeDecodeError) as e:
        raise JarError(f"{name}: not readable: {e}") from e


def _read(data, name):
    entry = _entries(data).get(name)
    if entry is None:
        return None
    method, csize, size, local = entry
    if data[local:local + 4] != LOCAL_SIG:
        raise JarError(f"no local header for {name} at {local}")
    h = LOCAL.unpack_from(data, local)
    start = local + LOCAL.size + h[9] + h[10]
    raw = data[start:start + csize]
    if method == 0:
        out = raw
    elif method == 8:
        out = zlib.decompress(raw, -15)
    else:
        raise JarError(f"{name}: compression method {method} is not stored or deflated")
    if len(out) != size:
        raise JarError(f"{name}: {len(out)} bytes, the central directory says {size}")
    return out


def _optimized(plain):
    """PLAIN, a zip zipfile wrote, laid out as JarWriter.finish lays out an
    optimized jar: preload size, central directory, end record, files, end
    record again."""
    entries = _entries(plain)
    end = plain.rfind(EOCD_SIG)
    eocd = list(EOCD.unpack_from(plain, end))
    cdir_start, cdir_size = eocd[6], eocd[5]
    files = plain[:cdir_start]
    shift = 4 + cdir_size + EOCD.size
    cdir = bytearray(plain[cdir_start:cdir_start + cdir_size])
    pos = 0
    for _ in entries:
        f = list(CDIR.unpack_from(cdir, pos))
        f[16] += shift
        CDIR.pack_into(cdir, pos, *f)
        pos += CDIR.size + f[10] + f[11] + f[12]
    eocd[6] = 4
    record = EOCD.pack(*eocd)
    return struct.pack("<I", shift + len(files)) + bytes(cdir) + record + files + record


def selftest():
    import contextlib
    import io
    import os
    import tempfile
    import zipfile

    ok = True

    def check(what, cond):
        nonlocal ok
        print(("PASS  " if cond else "FAIL  ") + what)
        ok = ok and bool(cond)

    buf = io.BytesIO()
    pref = b'pref("general.config.filename", "glyph.cfg");\n' * 40
    with zipfile.ZipFile(buf, "w") as z:
        # An extra field (ID 0xcafe, 4 bytes) in the local header, so a
        # reader that skips only the name lands on the wrong bytes.
        info = zipfile.ZipInfo("defaults/pref/glyph-autoconfig.js")
        info.compress_type = zipfile.ZIP_DEFLATED
        info.extra = struct.pack("<HH", 0xCAFE, 4) + b"glyp"
        z.writestr(info, pref)
        z.writestr("modules/UpdateService.sys.mjs", b'const GLYPH_UPDATE_VERSION = "162.0.0.1";', zipfile.ZIP_STORED)
    plain = buf.getvalue()
    opt = _optimized(plain)

    def safe_read(data, name):
        try:
            return read(data, name)
        except JarError as e:
            return e

    for label, data in (("plain zip", plain), ("optimized jar", opt)):
        check(f"{label}: reads a deflated file", safe_read(data, "defaults/pref/glyph-autoconfig.js") == pref)
        check(f"{label}: reads a stored file",
              safe_read(data, "modules/UpdateService.sys.mjs") == b'const GLYPH_UPDATE_VERSION = "162.0.0.1";')
        check(f"{label}: a missing file is None", read(data, "nope.js") is None)
        check(f"{label}: sizes, stored and unpacked",
              sizes(data) == {"defaults/pref/glyph-autoconfig.js": (zipfile.ZipFile(io.BytesIO(plain)).getinfo(
                  "defaults/pref/glyph-autoconfig.js").compress_size, len(pref)),
                  "modules/UpdateService.sys.mjs": (41, 41)})
        check(f"{label}: names in order",
              names(data) == ["defaults/pref/glyph-autoconfig.js", "modules/UpdateService.sys.mjs"])
    try:
        zipfile.ZipFile(io.BytesIO(opt)).read("modules/UpdateService.sys.mjs")
        zip_fails = False
    except zipfile.BadZipFile:
        zip_fails = True
    check("the optimized sample is one Python's zipfile cannot read, as with a PGO build", zip_fails)
    path = os.path.join(tempfile.mkdtemp(prefix="omnija-selftest-"), "omni.ja")
    with open(path, "wb") as f:
        f.write(opt)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = main(["omnija.py", "find", path, "UpdateService.sys.mjs"])
    check("find: a bare file name matches its path", rc == 0 and out.getvalue().split() == ["modules/UpdateService.sys.mjs"])
    with contextlib.redirect_stdout(io.StringIO()):
        rc = main(["omnija.py", "find", path, "Service.sys.mjs"])
    check("find: part of a file name matches nothing", rc == 1)
    check("the optimized sample starts with its central directory at offset 4",
          opt[4:8] == CDIR_SIG and EOCD.unpack_from(opt, opt.rfind(EOCD_SIG))[6] == 4)
    local = plain.find(b"PK\x03\x04")
    check("the sample's first local header has an extra field", struct.unpack_from("<H", plain, local + 28)[0] == 8)
    for label, bad in (("not a jar", b"hello"), ("truncated", opt[: len(opt) // 2])):
        try:
            read(bad, "modules/UpdateService.sys.mjs")
            raised = False
        except JarError:
            raised = True
        check(f"{label}: raises JarError", raised)
    # Cut anywhere, the jar gives the file whole or raises JarError: never
    # struct.error, zlib.error or wrong bytes.
    wrong = []
    for jar in (plain, opt):
        for cut in range(len(jar)):
            for want in ("defaults/pref/glyph-autoconfig.js", "modules/UpdateService.sys.mjs"):
                try:
                    got = read(jar[:cut], want)
                except JarError:
                    continue
                except Exception as e:  # noqa: BLE001, reported below
                    wrong.append(f"cut {cut}, {want}: {type(e).__name__}")
                    continue
                if got is not None and got != safe_read(jar, want):
                    wrong.append(f"cut {cut}, {want}: wrong bytes")
    check("a cut jar raises JarError or gives the right bytes" + (f" ({wrong[:3]})" if wrong else ""), not wrong)
    print("omnija.py selftest: " + ("all passed" if ok else "FAILED"))
    return 0 if ok else 1


def main(argv):
    if argv[1:2] == ["selftest"]:
        return selftest()
    if len(argv) == 4 and argv[1] in ("read", "find"):
        with open(argv[2], "rb") as f:
            data = f.read()
        if argv[1] == "read":
            out = read(data, argv[3])
            if out is None:
                print(f"omnija.py: {argv[3]} is not in {argv[2]}", file=sys.stderr)
                return 1
            sys.stdout.buffer.write(out)
            return 0
        # A bare name, not "/name": Git Bash turns a leading slash into a
        # Windows path before Python sees it.
        found = [n for n in names(data) if n == argv[3] or n.endswith("/" + argv[3])]
        print("\n".join(found))
        return 0 if found else 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))

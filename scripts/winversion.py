#!/usr/bin/env python3
"""Read and rename the version strings of a Windows executable.

    scripts/winversion.py show FILE      print each version string
    scripts/winversion.py selftest       each check rejects the input it should,
                                         and removing any one raise fails the selftest

Windows shows these strings in a file's Properties > Details tab and in Task
Manager. Firefox's Windows
installer starts with a prebuilt 7-Zip self-extractor,
other-licenses/7zstub/firefox/7zSD.Win32.sfx (and 7zSD.ARM64.sfx), whose
strings come from other-licenses/7zstub/firefox/resource.rc:

    CompanyName "Mozilla"     FileDescription "Firefox"
    LegalCopyright "Mozilla"  ProductName "Firefox"

The installer's 7-Zip archive and its app.tag title are renamed elsewhere
(patches/branding/040-installer-names-glyph.patch). The self-extractor is a
binary checked into Firefox's tree, so no patch can reach it. Instead
scripts/apply-fixups.py calls rename() on it: each of the four values is
replaced in place by "Glyph", and the bytes it no longer needs become
zeros, so no offset or length in the file changes. scripts/ci/check-installer.py
reads the finished installer back with strings().

The strings sit in the VS_VERSIONINFO resource, a tree of nodes. Each node is
wLength, wValueLength, wType (16-bit each), a NUL-terminated UTF-16 key, zero
padding to a 4-byte boundary, the value (for text, wValueLength UTF-16 units
counting the NUL), padding, then its children, all within wLength bytes.
The version strings are the children of each StringTable under the
StringFileInfo node.

Exits 1 on any error.
"""

import struct
import sys

ROOT_KEY = "VS_VERSION_INFO"
# The values Firefox's self-extractor has, and what Glyph wants instead.
RENAMES = {
    "CompanyName": ("Mozilla", "Glyph"),
    "FileDescription": ("Firefox", "Glyph"),
    "LegalCopyright": ("Mozilla", "Glyph"),
    "ProductName": ("Firefox", "Glyph"),
}
# Names that must not appear anywhere in the version strings once renamed.
FORBIDDEN = ("Firefox", "Mozilla")


class VersionError(Exception):
    pass


def _align(offset, base):
    return base + ((offset - base + 3) & ~3)


def _key(data, at, end):
    """(key, offset just past its NUL) for the UTF-16 key starting at at."""
    p = at
    while p + 1 < end:
        if data[p:p + 2] == b"\0\0":
            return data[at:p].decode("utf-16-le", errors="replace"), p + 2
        p += 2
    raise VersionError(f"version key at offset {at} has no end")


def _node(data, at, end, base):
    """(key, value offset, value size in bytes, bytes per wValueLength unit, children offset, node end).

    For text (wType 1) wValueLength should count UTF-16 units, but some
    resource compilers write bytes: Firefox's 7zSD.Win32.sfx does. A count
    that only fits the node as bytes is read as bytes.
    """
    if at + 6 > end:
        raise VersionError(f"version node at offset {at} runs past its parent")
    length, value_len, kind = struct.unpack_from("<HHH", data, at)
    node_end = at + length
    if length < 6 or node_end > end:
        raise VersionError(f"version node at offset {at} has a bad length {length}")
    key, p = _key(data, at + 6, node_end)
    value_at = _align(p, base)
    unit = 2 if kind == 1 else 1
    if unit == 2 and value_at + value_len * 2 > node_end:
        unit = 1
    value_bytes = value_len * unit
    if value_at + value_bytes > node_end:
        raise VersionError(f"version value of {key!r} runs past its node")
    children_at = _align(value_at + value_bytes, base)
    return key, value_at, value_bytes, unit, children_at, node_end


def _children(data, at, end, base):
    while at < end:
        node = _node(data, at, end, base)
        yield node
        # A node is at least 6 bytes long (_node checks), so this advances.
        at = _align(node[5], base)


def _root(data):
    marker = ROOT_KEY.encode("utf-16-le") + b"\0\0"
    first = data.find(marker)
    if first < 0:
        raise VersionError("no VS_VERSION_INFO resource")
    if data.find(marker, first + 1) >= 0:
        raise VersionError("more than one VS_VERSION_INFO resource")
    base = first - 6
    if base < 0:
        raise VersionError("VS_VERSION_INFO at the very start of the file")
    length = struct.unpack_from("<H", data, base)[0]
    if length < 6 or base + length > len(data):
        raise VersionError(f"VS_VERSION_INFO has a bad length {length}")
    return base, base + length


def entries(data):
    """[(key, value, value offset, value size in bytes, unit, node offset)] for every version string."""
    base, end = _root(data)
    key, _, _, _, children_at, node_end = _node(data, base, end, base)
    found = []
    for name, _, _, _, tables_at, info_end in _children(data, children_at, node_end, base):
        if name != "StringFileInfo":
            continue
        for _, _, _, _, strings_at, table_end in _children(data, tables_at, info_end, base):
            node_at = strings_at
            for k, value_at, size, unit, _, node_end in _children(data, strings_at, table_end, base):
                raw = data[value_at:value_at + size - size % 2]
                value = raw.decode("utf-16-le", errors="replace").split("\0", 1)[0]
                found.append((k, value, value_at, size, unit, node_at))
                node_at = _align(node_end, base)
    if not found:
        raise VersionError("VS_VERSION_INFO has no version strings")
    return found


def strings(data):
    """{key: value} for every version string; a key twice is an error."""
    out = {}
    for k, v, *_ in entries(data):
        if k in out:
            raise VersionError(f"version string {k} appears twice")
        out[k] = v
    return out


def rename(data, renames=RENAMES):
    """data with renames (default RENAMES) applied in place. Already renamed: returned unchanged.

    Any other value for a renamed key, a renamed key missing, or Firefox or
    Mozilla left in another version string is an error: the self-extractor
    changed and this needs a look.
    """
    out = bytearray(data)
    seen = set()
    for k, value, value_at, size, unit, node_at in entries(data):
        if k not in renames:
            continue
        if k in seen:
            raise VersionError(f"version string {k} appears twice")
        seen.add(k)
        old, new = renames[k]
        if value == new:
            continue
        if value != old:
            raise VersionError(f"version string {k} is {value!r}, expected {old!r} (or {new!r} once renamed)")
        encoded = (new + "\0").encode("utf-16-le")
        if len(encoded) > size:
            raise VersionError(f"{new!r} does not fit in place of {old!r}")
        out[value_at:value_at + size] = encoded.ljust(size, b"\0")
        # wValueLength in the unit the file already uses.
        struct.pack_into("<H", out, node_at + 2, len(encoded) // unit)
    missing = sorted(set(renames) - seen)
    if missing:
        raise VersionError("no version string " + ", ".join(missing))
    left = forbidden_left(bytes(out))
    if left:
        raise VersionError("version strings still name " + "; ".join(left))
    return bytes(out)


def forbidden_left(data):
    """'key = value' for each version string that names Firefox or Mozilla."""
    return [f"{k} = {v!r}" for k, v, *_ in entries(data)
            if any(name.lower() in v.lower() for name in FORBIDDEN)]


# --- Selftest -----------------------------------------------------------------

def _pad(b):
    return b + b"\0" * (-len(b) % 4)


def _string_node(key, value, unit=2):
    k = _pad(b"\0" * 6 + (key + "\0").encode("utf-16-le"))[6:]
    v = (value + "\0").encode("utf-16-le") if value is not None else b""
    body = k + v
    head = struct.pack("<HHH", 6 + len(body), len(v) // unit, 1)
    return _pad(head + body)


def _parent(key, children, kind=1, value=b""):
    k = _pad(b"\0" * 6 + (key + "\0").encode("utf-16-le"))[6:]
    body = k + _pad(value) + b"".join(children)
    return _pad(struct.pack("<HHH", 6 + len(body), len(value), kind) + body)


STOCK = [("CompanyName", "Mozilla"), ("FileDescription", "Firefox"), ("FileVersion", "18.05"),
         ("InternalName", "7zSD.sfx"), ("LegalCopyright", "Mozilla"), ("OriginalFilename", "7zSD.sfx"),
         ("ProductName", "Firefox"), ("ProductVersion", "18.05")]


def build(pairs, lead=b"MZ\0\0", fixed=b"\xbd\x04\xef\xfe" + b"\0" * 48, unit=2, table_extra=b"", blocks=()):
    """A file holding one VS_VERSIONINFO with these strings.

    unit=1 counts wValueLength in bytes, as 7zSD.Win32.sfx does; table_extra is
    raw bytes appended inside the StringTable; blocks are more nodes beside
    StringFileInfo.
    """
    table = _parent("040904b0", [_string_node(k, v, unit) for k, v in pairs] + [table_extra])
    info = _parent("StringFileInfo", [table])
    var = _parent("VarFileInfo", [_parent("Translation", [], kind=0, value=b"\x09\x04\xb0\x04")])
    root = _parent(ROOT_KEY, [info, *blocks, var], kind=0, value=fixed)
    return lead + root + b"\0" * 8


def _expect_error(name, fn, text, failures):
    try:
        fn()
    except VersionError as e:
        if text not in str(e):
            failures.append(f"selftest: {name}: error {e!r} does not mention {text!r}")
        return
    except Exception as e:  # a crash is a failed case, not a pass
        failures.append(f"selftest: {name}: crashed: {e!r}")
        return
    failures.append(f"selftest: {name}: expected an error mentioning {text!r}, got none")


def _round_trip(tag, stock, unit, failures):
    """The stock strings read back, rename to Glyph in place, and nothing else changes."""
    tag = f"stock file, {tag}"
    try:
        got = strings(stock)
        if got != dict(STOCK):
            failures.append(f"selftest: {tag}: strings read back as {got}")
        renamed = rename(stock)
        want = dict(STOCK)
        want.update({k: new for k, (_, new) in RENAMES.items()})
        if strings(renamed) != want:
            failures.append(f"selftest: {tag}: renamed strings read back as {strings(renamed)}")
        if len(renamed) != len(stock):
            failures.append(f"selftest: {tag}: rename changed the file's length")
        if rename(renamed) != renamed:
            failures.append(f"selftest: {tag}: renaming twice changed the file")
        if forbidden_left(renamed):
            failures.append(f"selftest: {tag}: renamed file still names {forbidden_left(renamed)}")
        if not forbidden_left(stock):
            failures.append(f"selftest: {tag}: forbidden_left missed Firefox in the stock strings")
        # Only the four values and their wValueLength fields change, and each
        # wValueLength is "Glyph" plus its NUL (12 bytes) in the file's own unit.
        allowed = set()
        for k, _, at, size, _, node_at in entries(stock):
            if k in RENAMES:
                allowed.update(range(at, at + size))
                allowed.update((node_at + 2, node_at + 3))
        stray = [i for i, (a, b) in enumerate(zip(stock, renamed)) if a != b and i not in allowed]
        if stray:
            failures.append(f"selftest: {tag}: rename changed bytes outside the four values at {stray[:5]}")
        for k, _, _, _, _, node_at in entries(renamed):
            if k in RENAMES:
                got_len = struct.unpack_from("<H", renamed, node_at + 2)[0]
                if got_len != 12 // unit:
                    failures.append(f"selftest: {tag}: {k} wValueLength is {got_len}, want {12 // unit}")
    except Exception as e:
        failures.append(f"selftest: {tag}: crashed: {e!r}")


def _raw_node(length, value_len, kind, key_bytes):
    return struct.pack("<HHH", length, value_len, kind) + key_bytes


def selftest():
    failures = []
    _round_trip("UTF-16 units", build(STOCK), 2, failures)
    _round_trip("byte counts", build(STOCK, unit=1), 1, failures)
    # Padding is measured from the resource's start, not the file's.
    _round_trip("resource at an odd offset", build(STOCK, lead=b"MZ\0"), 2, failures)
    # A block beside StringFileInfo is not version strings, whatever it holds.
    other = _parent("OtherFileInfo", [_parent("040904b0", [_string_node("Comments", "Firefox")])])
    _round_trip("another block holds Firefox", build(STOCK, blocks=[other]), 2, failures)

    long_value = bytearray(_string_node("Comments", "x"))
    struct.pack_into("<H", long_value, 2, 200)
    cases = {
        "value changed upstream": (build([(k, "Firefox Installer" if k == "FileDescription" else v) for k, v in STOCK]),
                                   rename, "FileDescription is 'Firefox Installer'"),
        "renamed key gone": (build([p for p in STOCK if p[0] != "LegalCopyright"]), rename, "no version string LegalCopyright"),
        "Firefox in another string": (build(STOCK + [("Comments", "Built by Firefox")]), rename, "Comments = 'Built by Firefox'"),
        "FIREFOX in capitals": (build(STOCK + [("Comments", "FIREFOX")]), rename, "Comments = 'FIREFOX'"),
        "renamed key twice": (build(STOCK + [("ProductName", "Firefox")]), rename, "ProductName appears twice"),
        "other key twice": (build(STOCK + [("FileVersion", "1")]), strings, "FileVersion appears twice"),
        "no version resource": (b"MZ" + b"\0" * 64, rename, "no VS_VERSION_INFO"),
        "two version resources": (build(STOCK) + build(STOCK), rename, "more than one VS_VERSION_INFO"),
        "name with no header before it": ((ROOT_KEY + "\0").encode("utf-16-le") + b"\0" * 64, rename, "at the very start"),
        "no strings": (build([]), strings, "has no version strings"),
        "node cut short": (build(STOCK, table_extra=b"\x04\0\0\0"), strings, "runs past its parent"),
        "node of length 0": (build(STOCK, table_extra=b"\0" * 8), strings, "has a bad length 0"),
        "node longer than its parent": (build(STOCK, table_extra=b"\x40\0\0\0\0\0\0\0"), strings, "has a bad length 64"),
        "key with no end": (build(STOCK, table_extra=_raw_node(10, 0, 1, "AB".encode("utf-16-le"))), strings, "has no end"),
        "value past its node": (build(STOCK, table_extra=bytes(long_value)), strings, "runs past its node"),
        "Glyph's name too long": (build(STOCK), lambda d: rename(d, {"ProductName": ("Firefox", "Glyph Browser")}), "does not fit"),
    }
    past_end = bytearray(build(STOCK))
    base, _ = _root(bytes(past_end))
    struct.pack_into("<H", past_end, base, 0xFFF0)
    cases["root length past the end"] = (bytes(past_end), rename, "VS_VERSION_INFO has a bad length 65520")
    for name, (data, fn, text) in cases.items():
        _expect_error(name, lambda: fn(data), text, failures)
    return failures, 4 + len(cases)


def guard_mutations(path=__file__, error="VersionError"):
    """Each `raise <error>` in path replaced by `pass` in turn must fail its selftest.

    scripts/winicon.py uses this too, with its IconError.
    """
    with open(path, encoding="utf-8") as f:
        lines = f.read().split("\n")
    survivors = []
    count = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.startswith(f"raise {error}("):
            continue
        count += 1
        mutated = lines[:i] + [line[:len(line) - len(line.lstrip())] + "pass"] + lines[i + 1:]
        ns = {"__name__": "mutant", "__file__": path}
        # A mutant that does not even load proves nothing (a raise written
        # over two lines, say): that is a failure, not a catch.
        try:
            exec(compile("\n".join(mutated), f"{path} (line {i + 1} removed)", "exec"), ns)
        except Exception as e:
            survivors.append(f"selftest: removing the raise at line {i + 1} leaves a file that does not load: {e!r}")
            continue
        try:
            caught, _ = ns["selftest"]()
        except Exception:
            caught = True
        if not caught:
            survivors.append(f"selftest: removing the raise at line {i + 1} still passes: {stripped[:70]}")
    if count == 0:
        survivors.append(f"selftest: found no `raise {error}` lines to remove")
    return survivors, count


def main():
    if len(sys.argv) == 2 and sys.argv[1] == "selftest":
        failures, n = selftest()
        if not failures:
            failures, removed = guard_mutations()
        for f in failures:
            print(f)
        if not failures:
            print(f"selftest: all {n} cases behave, and removing any of the {removed} raises fails one")
        sys.exit(1 if failures else 0)
    if len(sys.argv) == 3 and sys.argv[1] == "show":
        with open(sys.argv[2], "rb") as f:
            data = f.read()
        try:
            for k, v in strings(data).items():
                print(f"{k} = {v}")
        except VersionError as e:
            sys.stderr.write(f"winversion.py: {sys.argv[2]}: {e}\n")
            sys.exit(1)
        return
    sys.stderr.write(__doc__.split("\n\n")[1] + "\n")
    sys.exit(2)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Check the Windows installer `./mach package` writes beside the zip.

    scripts/ci/check-installer.py INSTALLER ZIP [--7z PATH] [--updater on|off]

INSTALLER is glyph-*.win64.installer.exe and ZIP the glyph-*.win64.zip it was
made from. --updater is the build's updater gate, the updater= line of
firefox-src/.glyph-updater (scripts/updater.sh); off by default.

On a non-Windows build host `mach package` makes the installer after the zip
(toolkit/mozapps/installer/packager.mk, make-package; then
toolkit/mozapps/installer/windows/nsis/makensis.mk, `installer`): a 7-Zip
self-extractor (other-licenses/7zstub/firefox/7zSD.Win32.sfx), then the
configuration in browser/installer/windows/app.tag, then a 7z archive holding
setup.exe (the NSIS installer) and the package's files under core/
(python/mozbuild/mozbuild/action/exe_7z_archive.py,
python/mozbuild/mozbuild/repackaging/installer.py).

Checks that:
  - it is a Windows executable (MZ and PE headers) of a sane size;
  - the self-extractor's title is Glyph, not Mozilla Firefox
    (patches/branding/040-installer-names-glyph.patch);
  - the installer's version strings (Properties > Details, Task Manager)
    are Glyph's, and none names Firefox or Mozilla (scripts/apply-fixups.py,
    step 3);
  - the installer's icon (Explorer, the download list) is made of the images
    of Glyph's branding/glyph/firefox.ico, byte for byte (the same step);
  - the archive holds setup.exe, and under core/ exactly the files of the zip
    (whose top folder is the executable name, glyph);
  - none of the programs Glyph's build turns off is in it: the maintenance
    service (build/mozconfig.win64), the default browser agent
    (--disable-default-browser-agent, build/mozconfig) and, with the updater
    gate off, the updater;
  - with the updater gate on, the updater and its update-settings.ini are in
    it (build/moz.build:116-120 installs the .ini with the updater).

Lists the archive with 7-Zip (`7zz`, which `mach bootstrap` puts in
~/.mozbuild/7zz/, or --7z). Exits 1 on any failure.
"""

import argparse
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import winicon  # noqa: E402
import winversion  # noqa: E402

GLYPH_ICON = Path(__file__).resolve().parent.parent.parent / "branding" / "glyph" / "firefox.ico"

MIN_SIZE = 40 * 1024 * 1024
# Files the build must not contain (browser/installer/package-manifest.in
# lists each under the option that builds it).
FORBIDDEN = {
    "maintenanceservice.exe",
    "maintenanceservice_installer.exe",
    "default-browser-agent.exe",
}
# The updater's files: forbidden with the gate off, required with it on.
UPDATER = {"updater.exe", "update-settings.ini"}
TAG_START = b";!@Install@!UTF-8!"
TAG_END = b";!@InstallEnd@!"
SEVEN_Z_SIGNATURE = b"7z\xbc\xaf\x27\x1c"

failures = []


def ok(msg):
    print(f"PASS  {msg}")


def fail(msg):
    print(f"FAIL  {msg}")
    failures.append(msg)


def parse_listing(text):
    """{path: is_directory} from `7z l -slt`: one "Key = value" block per entry.

    Entries follow the "----------" line (the block before it describes the
    archive). A directory has "Folder = +" or, in 7z archives, which have no
    Folder line, an "Attributes" value starting with D.
    """
    _, sep, body = text.replace("\r", "").partition("\n----------")
    if not sep:
        return {}
    entries = {}
    for block in body.split("\n\n"):
        fields = {}
        for line in block.splitlines():
            key, eq, value = line.partition(" = ")
            if eq:
                fields[key.strip()] = value.strip()
        if "Path" not in fields:
            continue
        is_dir = fields.get("Folder") == "+" or fields.get("Attributes", "").startswith("D")
        entries[fields["Path"].replace("\\", "/")] = is_dir
    return entries


def find_7z(given):
    for candidate in [given, shutil.which("7zz"), str(Path.home() / ".mozbuild/7zz/7zz"),
                      shutil.which("7z")]:
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("installer")
    parser.add_argument("zip")
    parser.add_argument("--7z", dest="sevenzip", help="7-Zip executable (default: 7zz)")
    parser.add_argument("--updater", choices=["on", "off"], default="off",
                        help="the build's updater gate (firefox-src/.glyph-updater)")
    args = parser.parse_args()

    data = Path(args.installer).read_bytes()
    size = len(data)
    print(f"Installer: {args.installer} ({size / 1024 / 1024:.1f} MiB)")

    # PE: "MZ", then the offset of "PE\0\0" at 0x3c, then the machine type.
    if data[:2] != b"MZ" or len(data) < 0x40:
        fail("not a Windows executable (no MZ header)")
        return 1
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        fail("not a Windows executable (no PE header)")
        return 1
    machine = struct.unpack_from("<H", data, pe + 4)[0]
    ok(f"Windows executable (PE, machine 0x{machine:04x}; the self-extractor is 32-bit x86)")
    if size < MIN_SIZE:
        fail(f"{size} bytes is too small for a browser installer (want at least {MIN_SIZE})")
    else:
        ok(f"size {size / 1024 / 1024:.1f} MiB")

    # The configuration block: the last start marker with an end marker and
    # a RunProgram line after it (the self-extractor's code can hold the
    # marker too, as the string it searches for).
    tag = None
    start = data.find(TAG_START)
    while start >= 0:
        end = data.find(TAG_END, start, start + 4096)
        if end >= 0 and b"RunProgram=" in data[start:end]:
            tag = data[start:end + len(TAG_END)].decode("utf-8", errors="replace")
            tag_end = end + len(TAG_END)
        start = data.find(TAG_START, start + 1)
    if tag is None:
        fail("no self-extractor configuration (app.tag) in the installer")
        return 1
    titles = [line for line in tag.splitlines() if line.startswith("Title=")]
    if titles != ['Title="Glyph"']:
        fail(f"self-extractor title is {titles}, want Title=\"Glyph\"")
    else:
        ok('self-extractor title is "Glyph"')

    # The version strings are the self-extractor's, before the configuration.
    try:
        found = winversion.strings(data[:tag_end])
        want = {k: new for k, (_, new) in winversion.RENAMES.items()}
        wrong = {k: found.get(k) for k in want if found.get(k) != want[k]}
        left = winversion.forbidden_left(data[:tag_end])
        if wrong or left:
            problems = [f"{k} is {v!r}, want {want[k]!r}" for k, v in sorted(wrong.items())] + left
            fail("installer version strings are not Glyph's: " + "; ".join(problems))
        else:
            ok("installer version strings name Glyph (" + ", ".join(f"{k} = {v}" for k, v in sorted(want.items())) + ")")
    except winversion.VersionError as e:
        fail(f"cannot read the installer's version strings: {e}")

    # The icon is the self-extractor's too.
    try:
        glyph = winicon.read_ico(GLYPH_ICON.read_bytes())
        found = winicon.images(data[:tag_end])
        wrong = [f"{w}x{h}" for w, h, bpp, blob in found if glyph.get((w, h, bpp)) != blob]
        if wrong or not found:
            fail("installer icon is not Glyph's: " + (", ".join(wrong) + " differ" if wrong else "it has no images"))
        else:
            ok("installer icon is Glyph's (" + ", ".join(f"{w}x{h}" for w, h, _, _ in found) + ")")
    except winicon.IconError as e:
        fail(f"cannot read the installer's icon: {e}")

    archive_at = data.find(SEVEN_Z_SIGNATURE, tag_end)
    if archive_at < 0:
        fail("no 7z archive after the self-extractor configuration")
        return 1

    sevenzip = find_7z(args.sevenzip)
    if not sevenzip:
        fail("no 7-Zip (7zz or 7z) to list the archive; pass --7z")
        return 1
    work = Path(tempfile.mkdtemp(prefix="glyph-installer-"))
    try:
        archive = work / "app.7z"
        archive.write_bytes(data[archive_at:])
        out = subprocess.run([sevenzip, "l", "-slt", str(archive)],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
        text = out.stdout.decode(errors="replace")
        if out.returncode != 0:
            fail(f"7-Zip could not list the archive (exit {out.returncode}):\n{text[-2000:]}")
            return 1
        entries = parse_listing(text)
        if not entries:
            fail("7-Zip listed no entries; its output began:\n" + text[:3000])
            return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)

    files = {p for p, is_dir in entries.items() if not is_dir}
    if "setup.exe" in files:
        ok("the archive holds setup.exe (the NSIS installer)")
    else:
        fail("no setup.exe at the top of the archive")

    core = {p[len("core/"):] for p in files if p.startswith("core/")}
    with zipfile.ZipFile(args.zip) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
    tops = {n.split("/", 1)[0] for n in names}
    if len(tops) != 1:
        fail(f"the zip should have one top folder, has {sorted(tops)}")
        return 1
    (top,) = tops
    in_zip = {n[len(top) + 1:] for n in names}
    if core != in_zip:
        only_installer = sorted(core - in_zip)[:10]
        only_zip = sorted(in_zip - core)[:10]
        fail(f"core/ differs from the zip's {top}/: only in the installer {only_installer}, "
             f"only in the zip {only_zip}")
    else:
        ok(f"core/ holds exactly the zip's {len(in_zip)} files (top folder {top}/)")

    forbidden = FORBIDDEN | (UPDATER if args.updater == "off" else set())
    bad = sorted(p for p in core if p.rsplit("/", 1)[-1].lower() in forbidden)
    if bad:
        fail(f"programs Glyph turns off are in the installer: {', '.join(bad)}")
    elif args.updater == "off":
        ok("no updater, maintenance service or default browser agent in the installer")
    else:
        ok("no maintenance service or default browser agent in the installer")
    if args.updater == "on":
        missing = sorted(UPDATER - {p.rsplit("/", 1)[-1].lower() for p in core})
        if missing:
            fail(f"the updater gate is on, but the installer lacks {', '.join(missing)}")
        else:
            ok("the updater gate is on, and the installer has updater.exe and update-settings.ini")

    if failures:
        print(f"check-installer FAILED: {len(failures)} check(s) failed")
        return 1
    print("check-installer passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Fix-ups scripts/apply.sh runs on the Firefox source after Glyph's patches.

    scripts/apply-fixups.py FIREFOX_SRC PATCH...

1. Cargo checksums. Firefox vendors its Rust crates in third_party/rust/, and
   cargo refuses a vendored crate whose files don't match the SHA-256 sums in
   its .cargo-checksum.json. For every file under third_party/rust/<crate>/
   that one of the given patches changes, adds or deletes, this rewrites that
   file's entry in the crate's .cargo-checksum.json from the file as it now
   is. Only entries for patched files change, so an unexpected edit anywhere
   else in a crate still fails the build. (LibreWolf does this with sed and
   hard-coded sums in its scripts/patch.sh; computing them keeps working when
   a patch is refreshed.)

2. Glean pings follow the data-collection switch. In every *.yaml file,
   "follows_collection_enabled: false" becomes "follows_collection_enabled:
   true", as LibreWolf's scripts/patch.sh does, so no Glean ping is exempt
   from data collection being off.

3. The installer's self-extractor names Glyph and shows its logo. The
   Windows installer starts with Firefox's prebuilt 7-Zip self-extractor
   (other-licenses/7zstub/firefox/7zSD.Win32.sfx and 7zSD.ARM64.sfx), whose
   version strings say Firefox and Mozilla; Windows shows them in the
   installer's Properties and in Task Manager. scripts/winversion.py renames
   the four values in place. A value that is neither Firefox's nor already
   Glyph's stops the script: the self-extractor changed and needs a look.
   Its icon, the one Explorer and the download list show for the installer,
   is Firefox's; scripts/winicon.py writes the images of Glyph's
   branding/glyph/firefox.ico over it in place. An image size Glyph's icon
   lacks, or an image too long for its place, stops the script.

Deterministic: the result depends only on the source tree and the patches.
Prints what it changed. Exits 1 on an error.
"""

import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import winicon  # noqa: E402
import winversion  # noqa: E402

# "+++ b/path" and "--- a/path" lines of a -p1 diff; /dev/null is skipped.
DIFF_PATH = re.compile(r"^(?:\+\+\+|---) [ab]/(\S+)", re.M)
CRATE_FILE = re.compile(r"^third_party/rust/([^/]+)/(.+)$")

FOLLOWS_OFF = "follows_collection_enabled: false"
FOLLOWS_ON = "follows_collection_enabled: true"


def die(msg):
    sys.stderr.write(f"apply-fixups.py: {msg}\n")
    sys.exit(1)


def fix_cargo_checksums(src, patches):
    crates = {}
    for patch in patches:
        with open(patch, encoding="utf-8") as f:
            text = f.read()
        for path in DIFF_PATH.findall(text):
            m = CRATE_FILE.fullmatch(path)
            if m and m.group(2) != ".cargo-checksum.json":
                crates.setdefault(m.group(1), set()).add(m.group(2))

    for crate in sorted(crates):
        sums_path = os.path.join(src, "third_party", "rust", crate, ".cargo-checksum.json")
        if not os.path.isfile(sums_path):
            die(f"a patch changes third_party/rust/{crate}/, which has no .cargo-checksum.json")
        with open(sums_path, encoding="utf-8", newline="") as f:
            sums = json.load(f)
        files = sums.get("files")
        if not isinstance(files, dict):
            die(f"third_party/rust/{crate}/.cargo-checksum.json has no \"files\" object")
        for rel in sorted(crates[crate]):
            full = os.path.join(src, "third_party", "rust", crate, *rel.split("/"))
            if os.path.isfile(full):
                with open(full, "rb") as f:
                    digest = hashlib.sha256(f.read()).hexdigest()
                if files.get(rel) != digest:
                    files[rel] = digest
                    print(f"  cargo checksum: third_party/rust/{crate}/{rel} -> {digest}")
            elif rel in files:
                del files[rel]
                print(f"  cargo checksum: third_party/rust/{crate}/{rel} removed")
        # Same compact form as Firefox's vendored files: no spaces, no newline.
        with open(sums_path, "w", encoding="utf-8", newline="") as f:
            f.write(json.dumps(sums, separators=(",", ":")))


def follow_collection_switch(src):
    changed = 0
    occurrences = 0
    for dirpath, dirnames, filenames in os.walk(src):
        # Skip VCS data and any object directory from an earlier build.
        dirnames[:] = sorted(d for d in dirnames if d != ".git" and not d.startswith("obj-"))
        for name in sorted(filenames):
            if not name.endswith(".yaml"):
                continue
            path = os.path.join(dirpath, name)
            with open(path, "rb") as f:
                data = f.read()
            n = data.count(FOLLOWS_OFF.encode())
            if n:
                with open(path, "wb") as f:
                    f.write(data.replace(FOLLOWS_OFF.encode(), FOLLOWS_ON.encode()))
                changed += 1
                occurrences += n
    print(f"  Glean: {occurrences} ping(s) in {changed} file(s) now follow the data-collection switch")


# Firefox's prebuilt installer self-extractors (browser/moz.configure, nsis_sfx_module).
SFX_STUBS = ("other-licenses/7zstub/firefox/7zSD.Win32.sfx", "other-licenses/7zstub/firefox/7zSD.ARM64.sfx")
# Glyph's application icon, from this repository (branding/glyph/ is copied
# into the tree after the fix-ups).
GLYPH_ICON = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "branding", "glyph", "firefox.ico")


def rename_installer_stub(src):
    if not os.path.isfile(GLYPH_ICON):
        die("branding/glyph/firefox.ico is missing; the installer's icon is made from it")
    with open(GLYPH_ICON, "rb") as f:
        icon = f.read()
    for rel in SFX_STUBS:
        path = os.path.join(src, *rel.split("/"))
        if not os.path.isfile(path):
            die(f"{rel} is missing; Firefox moved its installer self-extractor: update SFX_STUBS")
        with open(path, "rb") as f:
            data = f.read()
        try:
            renamed = winversion.rename(data)
        except winversion.VersionError as e:
            die(f"{rel}: {e}. Firefox's installer self-extractor changed: update scripts/winversion.py")
        try:
            branded = winicon.replace(renamed, icon)
        except winicon.IconError as e:
            die(f"{rel}: {e}. Firefox's installer self-extractor or Glyph's firefox.ico changed: see scripts/winicon.py")
        if branded != data:
            with open(path, "wb") as f:
                f.write(branded)
        names = "now name" if renamed != data else "already name"
        logo = "now shows" if branded != renamed else "already shows"
        print(f"  installer: {rel} version strings {names} Glyph; its icon {logo} Glyph's")


def main():
    if len(sys.argv) < 2:
        die("usage: apply-fixups.py FIREFOX_SRC PATCH...")
    src, patches = sys.argv[1], sys.argv[2:]
    if not os.path.isfile(os.path.join(src, "mach")):
        die(f"{src} is not a Firefox source tree")
    fix_cargo_checksums(src, patches)
    follow_collection_switch(src)
    rename_installer_stub(src)


if __name__ == "__main__":
    main()

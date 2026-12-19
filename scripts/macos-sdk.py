#!/usr/bin/env python3
"""The macOS SDK for Glyph's macOS builds, from a package Apple still serves.

    scripts/macos-sdk.py install FIREFOX_SRC DEST   unpack the SDK into DEST/, print its path
    scripts/macos-sdk.py check FIREFOX_SRC          only the guard below
    scripts/macos-sdk.py url                        print the package's address
    scripts/macos-sdk.py selftest                   no network; each guard refuses

Why (#159). Firefox 162.0's `mach bootstrap` downloads the macOS SDK from the
Apple package pinned in taskcluster/kinds/toolchain/macos-sdk.yml
(`macosx64-sdk-27.2`). Apple stopped serving it (403) between 2026-12-17 and
2026-12-19, so every macOS build failed in bootstrap.

Why not edit that pin. Its arguments go into the SDK task's index digest
(taskcluster/gecko_taskgraph/transforms/job/toolchain.py, get_digest_data:
"script arguments should influence the index"), and each task that fetches
the SDK adds that digest to its own (transforms/cached_tasks.py,
dependency_digests). The macOS clang bootstrap downloads is one of them
(macosx64-aarch64-clang-22-raw fetches macosx64-sdk-toolchain, clang.yml), so
a changed pin sends bootstrap to index paths Mozilla never published.

What this does instead. `install` runs Firefox's own
taskcluster/scripts/misc/unpack-sdk.py (download, sha512 check, extraction)
on the package below, into DEST/MacOSX27.3.sdk, and checks the SDK's
SDKSettings.plist says 27.3. The macOS jobs give that path to configure as
MACOS_SDK_DIR (--with-macos-sdk, build/moz.configure/toolchain.configure),
and run `mach bootstrap --exclude MacOSX27.2.sdk` so bootstrap does not try
the dead address. Firefox's minimum is 27.2 (mac_sdk_min_version) and the
SDK is checked with `version < Version(mac_sdk_min_version())`, so 27.3 is
accepted.

The guard. `install` and `check` refuse unless Firefox's file still pins
exactly the dead package below (address, sha512, extract path) and
toolchain.configure's minimum is still 27.2. A Firefox release that changes
either stops the build here: see whether Firefox's new pin downloads, and
drop this step (or update PACKAGE) as docs/BUILDING.md, Troubleshooting, says.

The package. Apple's software catalog (build/macosx/catalog.py's default
catalog, read 2026-12-19) no longer lists Firefox's product 142-50405; the
newest product with a CLTools_macOSNMOS_SDK.pkg is 142-28105 (posted
2026-12-14); the next newest was posted 2026-06-26. Its package holds
Library/Developer/CommandLineTools/SDKs/MacOSX27.3.sdk and a MacOSX27.sdk
link to it; no 27.2. The sha512 below is of the file downloaded over HTTPS
from swcdn.apple.com on 2026-12-19, cross-checked against the catalog: its
size is the catalog's Size (72008211 bytes), and the catalog's Digest
(7f934377464eaa182bf2e2329217db157c6cefef) is the SHA-1 of the package's xar
table of contents as stored (compressed), which matches the checksum stored
in the package and lists a SHA-1 for each member (Payload, Bom, PackageInfo)
that matches that member's archived bytes.

Portable to the Python on macOS runners; standard library only.
"""

import importlib.util
import os
import plistlib
import shutil
import sys
import tempfile

# What Firefox pins (taskcluster/kinds/toolchain/macos-sdk.yml at 162.0 and
# 162.0.1), and Apple no longer serves.
FIREFOX_ENTRY = "macosx64-sdk-27.2"
FIREFOX_URL = (
    "https://swcdn.apple.com/content/downloads/53/49/142-50405-A_WOBLDDXP4W/"
    "wk3d2yw94ir1jieuddcu9b9tffxrb09bq8/CLTools_macOSNMOS_SDK.pkg"
)
FIREFOX_SHA512 = (
    "b070a3381fc960addbd3043e3871acf42be5373f34ead26f4f2b0e440707248a"
    "7da963a7b734e226d491f6feb8dea68ad090de514e090b05c888e427eb0d1e5f"
)
FIREFOX_PREFIX = "Library/Developer/CommandLineTools/SDKs/MacOSX27.2.sdk"
FIREFOX_MIN = "27.2"

# The package Glyph uses instead (see the header for how it was checked).
PACKAGE_URL = (
    "https://swcdn.apple.com/content/downloads/08/36/142-28105-A_F0FG4R1Z8A/"
    "izhlhjech0hbdntjjczgxtbxekul3hbw4l/CLTools_macOSNMOS_SDK.pkg"
)
PACKAGE_SHA512 = (
    "7f35eb3f73b74a8ec729568a4df39e68d7d917da2be21c96c518308c7da9cf3c"
    "c10dc20160b00558462423a5040fcac66988b0457c05aaa101df700d45390998"
)
PACKAGE_PREFIX = "Library/Developer/CommandLineTools/SDKs/MacOSX27.3.sdk"
PACKAGE_SDK = "MacOSX27.3.sdk"
PACKAGE_VERSION = "27.3"

PIN_FILE = "taskcluster/kinds/toolchain/macos-sdk.yml"
MIN_FILE = "build/moz.configure/toolchain.configure"
UNPACK_SCRIPT = "taskcluster/scripts/misc/unpack-sdk.py"
FIX = "docs/BUILDING.md, Troubleshooting, \"mach bootstrap: HTTP Error 403\" (#159)"


class Refused(Exception):
    pass


def firefox_block():
    return (
        f"{FIREFOX_ENTRY}:\n"
        '    description: "macOS 27.2 SDK"\n'
        "    treeherder:\n"
        "        symbol: TM(sdk27.2)\n"
        "    run:\n"
        "        arguments:\n"
        f"            - {FIREFOX_URL}\n"
        f"            - {FIREFOX_SHA512}\n"
        f"            - {FIREFOX_PREFIX}\n"
    )


def firefox_min():
    return f'    def mac_sdk_min_version():\n        return "{FIREFOX_MIN}"\n'


def read(src, rel):
    path = os.path.join(src, *rel.split("/"))
    if not os.path.isfile(path):
        raise Refused(f"{rel} is missing from {src}; is FIREFOX_SRC a Firefox source tree?")
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def check(src):
    pins = read(src, PIN_FILE)
    if pins.count(firefox_block()) != 1 or pins.count(FIREFOX_URL) != 1:
        raise Refused(
            f"{PIN_FILE} no longer pins {FIREFOX_ENTRY} to the package this step replaces "
            f"({FIREFOX_URL}, sha512 {FIREFOX_SHA512[:16]}..., {FIREFOX_PREFIX}).\n"
            "This Firefox changed its macOS SDK pin. If mach bootstrap can download the new "
            "one, remove this step; otherwise update scripts/macos-sdk.py. See " + FIX + "."
        )
    if read(src, MIN_FILE).count(firefox_min()) != 1:
        raise Refused(
            f"{MIN_FILE} no longer requires macOS SDK {FIREFOX_MIN} (mac_sdk_min_version), "
            f"so the {PACKAGE_VERSION} SDK this step installs may not be accepted. See " + FIX + "."
        )


def sdk_version(sdk):
    path = os.path.join(sdk, "SDKSettings.plist")
    if not os.path.isfile(path):
        raise Refused(f"the unpacked SDK has no SDKSettings.plist: {sdk}")
    with open(path, "rb") as f:
        return plistlib.load(f).get("Version")


def install(src, dest):
    check(src)
    unpack_path = os.path.join(src, *UNPACK_SCRIPT.split("/"))
    if not os.path.isfile(unpack_path):
        raise Refused(f"{UNPACK_SCRIPT} is missing from {src}")
    sdk = os.path.join(os.path.abspath(dest), PACKAGE_SDK)
    shutil.rmtree(sdk, ignore_errors=True)
    if os.path.exists(sdk):
        raise Refused(f"could not remove the earlier {sdk}")

    # unpack-sdk.py imports mozpack.macpkg from Firefox's python/mozbuild, and
    # swaps the address for Mozilla's internal mirror when MOZ_AUTOMATION is set.
    sys.path.insert(0, os.path.join(src, "python", "mozbuild"))
    os.environ.pop("MOZ_AUTOMATION", None)
    spec = importlib.util.spec_from_file_location("glyph_unpack_sdk", unpack_path)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
        module.unpack_sdk(PACKAGE_URL, PACKAGE_SHA512, PACKAGE_PREFIX, sdk)
    except Exception as e:  # urllib's HTTPError, unpack-sdk.py's sha512 mismatch
        raise Refused(f"downloading or unpacking {PACKAGE_URL} failed: {e}\nSee " + FIX + ".")
    finally:
        sys.path.remove(os.path.join(src, "python", "mozbuild"))

    version = sdk_version(sdk)
    if version != PACKAGE_VERSION:
        raise Refused(f"the unpacked SDK says version {version!r}, expected {PACKAGE_VERSION}: {sdk}")
    return sdk


# --- Selftest ------------------------------------------------------------------

STOCK_UNPACK = '''
import os, plistlib, json
def unpack_sdk(url, sha512, extract_prefix, out_dir="."):
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "SDKSettings.plist"), "wb") as f:
        plistlib.dump({"Version": VERSION}, f)
    with open(os.path.join(os.path.dirname(out_dir), "args.json"), "w") as f:
        json.dump([url, sha512, extract_prefix, out_dir, os.environ.get("MOZ_AUTOMATION")], f)
'''


def make_tree(root, pins=None, minimum=None, unpack=None, version="27.3"):
    src = os.path.join(root, "firefox-src")
    files = {
        PIN_FILE: pins if pins is not None else "---\ntask-defaults: {}\n\n" + firefox_block() + "        toolchain-artifact: x\n",
        MIN_FILE: minimum if minimum is not None else "with only_when(x):\n" + firefox_min() + "\n",
        UNPACK_SCRIPT: unpack if unpack is not None else STOCK_UNPACK.replace("VERSION", repr(version)),
    }
    for rel, text in files.items():
        path = os.path.join(src, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(text.encode())
    return src


def selftest():
    failures = []
    n = 0

    def expect(name, fn, want=None):
        nonlocal n
        n += 1
        try:
            fn()
        except Refused as e:
            if want is None:
                failures.append(f"{name}: refused but should pass: {e}")
            elif want not in str(e):
                failures.append(f"{name}: refused for the wrong reason: {e} (want {want!r})")
            return
        if want is not None:
            failures.append(f"{name}: passed but should be refused ({want!r})")

    block = firefox_block()
    with tempfile.TemporaryDirectory() as tmp:
        def case(name, want, **tree):
            root = os.path.join(tmp, f"{n:02d}")
            os.makedirs(root)
            src = make_tree(root, **tree)
            expect(name, lambda: install(src, os.path.join(root, "out")), want)
            return root

        # The stock tree installs, with exactly Glyph's package, outside automation.
        os.environ["MOZ_AUTOMATION"] = "1"
        root = case("stock tree", None)
        args_path = os.path.join(root, "out", "args.json")
        if os.path.isfile(args_path):
            import json

            with open(args_path) as f:
                got = json.load(f)
            want = [PACKAGE_URL, PACKAGE_SHA512, PACKAGE_PREFIX, os.path.join(root, "out", PACKAGE_SDK), None]
            if got != want:
                failures.append(f"stock tree: unpack_sdk got {got}, want {want}")
        else:
            failures.append("stock tree: unpack_sdk was not called")
        os.environ.pop("MOZ_AUTOMATION", None)

        # An earlier SDK in the way is replaced, not merged into.
        n += 1
        root = os.path.join(tmp, "stale")
        src = make_tree(root)
        stale = os.path.join(root, "out", PACKAGE_SDK, "stale.h")
        os.makedirs(os.path.dirname(stale))
        open(stale, "w").close()
        try:
            install(src, os.path.join(root, "out"))
        except Refused as e:
            failures.append(f"stale SDK: refused: {e}")
        if os.path.exists(stale):
            failures.append("stale SDK: a file from the earlier SDK survived")

        # Each change to Firefox's pin, or to its minimum, stops the build.
        pin_msg = "no longer pins macosx64-sdk-27.2"
        n += 1
        root = os.path.join(tmp, "nopin")
        src = make_tree(root)
        os.remove(os.path.join(src, *PIN_FILE.split("/")))
        expect("pin file missing", lambda: check(src), "macos-sdk.yml is missing")
        case("new address", pin_msg, pins=block.replace(FIREFOX_URL, PACKAGE_URL))
        case("new sha512", pin_msg, pins=block.replace(FIREFOX_SHA512, PACKAGE_SHA512))
        case("new extract path", pin_msg, pins=block.replace(FIREFOX_PREFIX, PACKAGE_PREFIX))
        case("entry renamed", pin_msg, pins=block.replace("macosx64-sdk-27.2:", "macosx64-sdk-27.3:"))
        case("entry twice", pin_msg, pins=block + "\n" + block)
        case("dead address reused elsewhere", pin_msg, pins=block + f"\nother:\n    run:\n        arguments:\n            - {FIREFOX_URL}\n")
        case("CRLF pin file", pin_msg, pins=block.replace("\n", "\r\n"))
        case("minimum raised", "no longer requires macOS SDK 27.2", minimum=firefox_min().replace("27.2", "27.4"))
        case("minimum missing", "no longer requires macOS SDK 27.2", minimum="")

        # A failed download, a wrong SDK or no SDK settings stops the build too.
        case("download fails", "downloading or unpacking",
             unpack="def unpack_sdk(*a):\n    raise OSError('HTTP Error 403: Forbidden')\n")
        n += 1
        root = os.path.join(tmp, "nounpack")
        src = make_tree(root)
        os.remove(os.path.join(src, *UNPACK_SCRIPT.split("/")))
        expect("unpack script missing", lambda: install(src, os.path.join(root, "out")), "unpack-sdk.py is missing")
        case("wrong SDK version", "expected 27.3", version="27.2")
        case("no SDK settings", "no SDKSettings.plist", unpack="import os\ndef unpack_sdk(u, s, p, out):\n    os.makedirs(out)\n")
    return failures, n


def main():
    args = sys.argv[1:]
    try:
        if args == ["selftest"]:
            failures, n = selftest()
            for f in failures:
                print(f"FAIL {f}", file=sys.stderr)
            if failures:
                return 1
            print(f"selftest: all {n} cases behave")
            return 0
        if args == ["url"]:
            print(PACKAGE_URL)
            return 0
        if len(args) == 2 and args[0] == "check":
            check(args[1])
            print(f"{PIN_FILE} pins the package scripts/macos-sdk.py replaces.")
            return 0
        if len(args) == 3 and args[0] == "install":
            print(install(args[1], args[2]))
            return 0
    except Refused as e:
        print(f"macos-sdk.py: {e}", file=sys.stderr)
        return 1
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())

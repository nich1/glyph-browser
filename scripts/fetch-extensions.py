#!/usr/bin/env python3
"""Download the extensions Glyph bundles and verify them against their pins.

    scripts/fetch-extensions.py [--dest DIR] [--check | --ids]
    scripts/fetch-extensions.py selftest

Reads extensions/extensions.json. For each entry, makes sure DIR/<id>.xpi
(default downloads/extensions/) exists with exactly the pinned size and
SHA-256, downloading it from the entry's urls in order when it is missing or
wrong. Any mismatch is an error: the file is never installed unless it is
byte-for-byte the pinned release. Prints the verified paths.

With --check, only validates extensions/extensions.json and downloads nothing.
With --ids, validates it and prints each add-on ID on its own line.

scripts/apply.sh runs this before it installs the files into the Firefox
source, so the build needs no separate step. Exits 1 on any failure.
"""

import argparse
import hashlib
import http.client
import io
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "extensions" / "extensions.json"

# The add-on IDs Firefox accepts as a distribution file name: gIDTest, used by
# getExpectedID (toolkit/mozapps/extensions/internal/XPIProvider.sys.mjs:203, :308).
ID_RE = re.compile(
    r"^(\{[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\}|[a-z0-9-._]*@[a-z0-9-._]+)$",
    re.I,
)
SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def die(msg):
    print(f"fetch-extensions: {msg}", file=sys.stderr)
    sys.exit(1)


def load_manifest(manifest=MANIFEST):
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        shown = manifest.relative_to(ROOT) if manifest.is_relative_to(ROOT) else manifest
        die(f"cannot read {shown}: {e}")
    entries = data.get("extensions")
    if not isinstance(entries, list) or not entries:
        die("extensions/extensions.json needs a non-empty \"extensions\" list")
    for e in entries:
        where = f"extensions/extensions.json entry {e.get('id', '?')!r}"
        if not isinstance(e.get("id"), str) or not ID_RE.fullmatch(e["id"]):
            die(f"{where}: \"id\" is not a valid add-on ID")
        if not isinstance(e.get("version"), str) or not e["version"]:
            die(f"{where}: \"version\" is missing")
        if not isinstance(e.get("sha256"), str) or not SHA_RE.fullmatch(e["sha256"]):
            die(f"{where}: \"sha256\" must be 64 lowercase hex digits")
        if not isinstance(e.get("size"), int) or e["size"] <= 0:
            die(f"{where}: \"size\" must be a positive integer")
        urls = e.get("urls")
        if not isinstance(urls, list) or not urls or not all(
            isinstance(u, str) and u.startswith("https://") for u in urls
        ):
            die(f"{where}: \"urls\" must be a non-empty list of https:// URLs")
    # Each ID names a file, distribution/extensions/<id>.xpi: a repeated ID
    # would stop scripts/apply.sh half-way, so refuse it before anything is
    # fetched or installed (#86). Compared without case, because two IDs
    # differing only in case are one file on Windows and macOS.
    seen = set()
    for e in entries:
        if e["id"].lower() in seen:
            die(f"extensions/extensions.json lists the add-on ID {e['id']!r} more than once")
        seen.add(e["id"].lower())
    return entries


def selftest():
    """load_manifest accepts distinct IDs and refuses a repeated one."""
    import tempfile
    entry = {"version": "1", "sha256": "0" * 64, "size": 1, "urls": ["https://example.invalid/a.xpi"]}
    cases = [
        ("distinct IDs", ["a@glyph", "b@glyph"], None),
        ("a repeated ID", ["a@glyph", "b@glyph", "a@glyph"], "'a@glyph' more than once"),
        ("IDs differing only in case", ["a@glyph", "A@Glyph"], "'A@Glyph' more than once"),
    ]
    problems = []
    with tempfile.TemporaryDirectory() as tmp:
        manifest = Path(tmp) / "extensions.json"
        for label, ids, want in cases:
            manifest.write_text(json.dumps({"extensions": [dict(entry, id=i) for i in ids]}))
            err = io.StringIO()
            real, sys.stderr = sys.stderr, err
            try:
                load_manifest(manifest)
                code = 0
            except SystemExit as e:
                code = e.code
            finally:
                sys.stderr = real
            if want is None and code != 0:
                problems.append(f"selftest: {label}: refused: {err.getvalue().strip()}")
            elif want is not None and (code != 1 or want not in err.getvalue()):
                problems.append(f"selftest: {label}: want exit 1 and {want!r}, got exit {code}: "
                                f"{err.getvalue().strip()}")
    for p in problems:
        print(p)
    if not problems:
        print(f"selftest: all {len(cases)} cases behave")
    return 1 if problems else 0


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def matches(path, entry):
    return (
        path.is_file()
        and path.stat().st_size == entry["size"]
        and digest(path) == entry["sha256"]
    )


def download(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": "glyph-build"})
    with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as out:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)


def fetch(entry, dest_dir):
    final = dest_dir / f"{entry['id']}.xpi"
    if matches(final, entry):
        print(f"{entry['name']} {entry['version']}: {final} (already verified)")
        return final
    part = final.with_name(final.name + ".part")
    errors = []
    for url in entry["urls"]:
        for attempt in range(3):
            try:
                download(url, part)
            # HTTPException covers a transfer cut short (IncompleteRead).
            except (OSError, http.client.HTTPException) as e:
                errors.append(f"{url}: {e}")
                time.sleep(2 * (attempt + 1))
                continue
            size, sha = part.stat().st_size, digest(part)
            if size == entry["size"] and sha == entry["sha256"]:
                os.replace(part, final)
                print(f"{entry['name']} {entry['version']}: {final} (downloaded from {url}, sha256 verified)")
                return final
            # The server answered with other bytes: retrying won't help.
            errors.append(f"{url}: got {size} bytes with sha256 {sha}")
            break
    if part.exists():
        part.unlink()
    die(
        f"no URL gave {entry['name']} {entry['version']} with the pinned size "
        f"{entry['size']} and sha256 {entry['sha256']}:\n  " + "\n  ".join(errors)
    )


def main():
    if sys.argv[1:] == ["selftest"]:
        return selftest()
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--dest", default=str(ROOT / "downloads" / "extensions"),
                        help="directory for the verified .xpi files (default: downloads/extensions)")
    parser.add_argument("--check", action="store_true",
                        help="only validate extensions/extensions.json; download nothing")
    parser.add_argument("--ids", action="store_true",
                        help="only validate extensions/extensions.json and print the add-on IDs")
    args = parser.parse_args()

    entries = load_manifest()
    if args.ids:
        for e in entries:
            print(e["id"])
        return 0
    if args.check:
        print(f"extensions/extensions.json is valid ({len(entries)} extension(s))")
        return 0
    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)
    for entry in entries:
        fetch(entry, dest)
    return 0


if __name__ == "__main__":
    sys.exit(main())

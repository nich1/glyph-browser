#!/usr/bin/env python3
"""Size report for the benchmark's browsers: what each one downloads and
puts on disk, and what is inside its omni.ja files.

    size.py report --browser NAME=EXE [--download NAME=FILE] ...
                   [--out size.json] [--merge-into results.json] [--summary summary.md]
    size.py selftest

For each browser:

  download      the file the benchmark downloaded: a path to the file
                itself (Glyph's package zip), or to the download.json that
                scripts/bench/fetch-firefox.sh and fetch-librewolf.sh write
                (they delete the file once it is unpacked). Chrome has none:
                the runner's copy is preinstalled;
  folder        every file under the executable's folder, summed. For
                Chrome, chrome.exe's folder without the version folders
                other than the newest (the one that runs), as
                bench.py's chrome_version picks it;
  xul.dll       Firefox's engine library (Firefox-family browsers only);
  omni.ja       omni.ja (the platform's files) and browser/omni.ja (the
                browser's), each with its size and, per top-level directory
                inside it, the file count and the bytes as stored in the
                archive and unpacked.

The summary also lists, for each Firefox-family browser, where it differs
most from the browser called Firefox: top-level entries of the install
folder, and the directories two levels deep inside each omni.ja. That is
where a file that a browser removes, or a part it adds, shows up as bytes.

Sizes are bytes in results.json; the summary shows MB of 2^20 bytes.
`selftest` checks the parts that need no browser.
"""

import argparse
import json
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path, PureWindowsPath

OMNI = ("omni.ja", "browser/omni.ja")
DIFF_ROWS = 12


def kind(exe):
    return "chromium" if PureWindowsPath(exe).name.lower() in ("chrome.exe", "msedge.exe") else "gecko"


def tree_bytes(path):
    """(bytes, files) of every file under PATH."""
    total = count = 0
    for dirpath, _, files in os.walk(path):
        for f in files:
            total += os.path.getsize(os.path.join(dirpath, f))
            count += 1
    return total, count


def entry_bytes(path):
    """Bytes of a file, or of everything under a folder."""
    return tree_bytes(path)[0] if path.is_dir() else path.stat().st_size


def chrome_entries(folder):
    """Chrome's folder: its top-level entries, without the version folders
    other than the newest one."""
    versions = [p for p in folder.iterdir() if p.is_dir() and re.fullmatch(r"\d+\.\d+\.\d+\.\d+", p.name)]
    newest = max(versions, key=lambda p: tuple(int(x) for x in p.name.split(".")), default=None)
    return [p for p in folder.iterdir() if p not in versions or p == newest]


def omni(path):
    """{"bytes", "dirs": {top dir: {files, stored, unpacked}}, "groups":
    {first two path parts: stored}} for one omni.ja, or None if absent."""
    if not path.is_file():
        return None
    # A build with profile-guided optimisation packages omni.ja in a layout
    # Python's zipfile cannot read; scripts/ci/omnija.py reads both.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ci"))
    import omnija

    dirs, groups = {}, {}
    for name, (stored, unpacked) in omnija.sizes(path.read_bytes()).items():
        if name.endswith("/"):
            continue
        parts = name.split("/")
        top = parts[0] if len(parts) > 1 else "(files at the top)"
        d = dirs.setdefault(top, {"files": 0, "stored": 0, "unpacked": 0})
        d["files"] += 1
        d["stored"] += stored
        d["unpacked"] += unpacked
        group = "/".join(parts[:2]) if len(parts) > 2 else (parts[0] + "/" if len(parts) > 1 else name)
        groups[group] = groups.get(group, 0) + stored
    return {"bytes": path.stat().st_size, "dirs": dirs, "groups": groups}


def load_download(path):
    """{"file", "bytes", ...} from a download.json, or from the file itself."""
    path = Path(path)
    if path.suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data.get("bytes"), int) or not data.get("file"):
            raise ValueError(f"{path}: want a file name and a whole number of bytes, got {data}")
        return data
    return {"file": path.name, "bytes": path.stat().st_size}


def measure(exe, download=None):
    exe = Path(exe)
    folder = exe.parent
    out = {"exe": str(exe), "kind": kind(exe), "folder": str(folder)}
    if out["kind"] == "chromium":
        entries = chrome_entries(folder)
        out["download"] = None
        out["download_note"] = "preinstalled on the runner image; its installer is not available"
        out["folder_note"] = "chrome.exe's folder with only the newest version folder"
    else:
        entries = list(folder.iterdir())
        out["download"] = load_download(download) if download else None
    out["entries"] = {p.name: entry_bytes(p) for p in entries}
    out["folder_bytes"] = sum(out["entries"].values())
    out["folder_files"] = sum(tree_bytes(p)[1] if p.is_dir() else 1 for p in entries)
    if out["kind"] == "gecko":
        sub = folder / "browser"
        out["browser_entries"] = {p.name: entry_bytes(p) for p in sub.iterdir()} if sub.is_dir() else {}
        xul = folder / "xul.dll"
        out["xul_dll"] = xul.stat().st_size if xul.is_file() else None
        out["omni"] = {name: omni(folder / name) for name in OMNI}
    return out


# ---------------------------------------------------------------- summary

def mb(n):
    return "-" if n is None else f"{n / 2**20:.1f}"


def signed(n):
    if abs(n) >= 2**20:
        return f"{n / 2**20:+.2f} MB"
    return f"{n / 1024:+.0f} KB"


MAIN_EXE = "(main executable)"


def folder_rows(b):
    """{path: bytes} for the install folder, without the containers broken
    down elsewhere: omni.ja (its groups) and browser/ (its entries, but
    browser/omni.ja, by groups). The main executable is one row whatever
    its name, so glyph.exe against firefox.exe is a size difference, not a
    removal and an addition."""
    exe = PureWindowsPath(b["exe"]).name
    rows = {(MAIN_EXE if k == exe else k): v for k, v in b["entries"].items() if k not in ("omni.ja", "browser")}
    rows.update({f"browser/{k}": v for k, v in b.get("browser_entries", {}).items() if k != "omni.ja"})
    return rows


def differences(base, other):
    """[(where, path, base bytes, other bytes)] with the largest absolute
    differences first: install folder entries, then omni.ja groups."""
    rows = []
    bf, of = folder_rows(base), folder_rows(other)
    rows += [("folder", k, bf.get(k, 0), of.get(k, 0)) for k in set(bf) | set(of)]
    for name in OMNI:
        b = (base.get("omni") or {}).get(name) or {"groups": {}}
        o = (other.get("omni") or {}).get(name) or {"groups": {}}
        keys = set(b["groups"]) | set(o["groups"])
        rows += [(name, k, b["groups"].get(k, 0), o["groups"].get(k, 0)) for k in keys]
    rows = [r for r in rows if r[2] != r[3]]
    rows.sort(key=lambda r: (-abs(r[3] - r[2]), r[0], r[1]))
    return rows


def markdown(report):
    out = ["### Size", "",
           "| Browser | Download | Download (MB) | Folder (MB) | Files | xul.dll (MB) | omni.ja (MB) | browser/omni.ja (MB) |",
           "|---|---|---:|---:|---:|---:|---:|---:|"]
    for name, b in report.items():
        dl = b.get("download")
        om = b.get("omni") or {}
        out.append(
            f"| {name} | {dl['file'] if dl else b.get('download_note', '-')} | {mb(dl['bytes'] if dl else None)} "
            f"| {mb(b['folder_bytes'])} | {b['folder_files']} | {mb(b.get('xul_dll'))} "
            f"| {mb((om.get('omni.ja') or {}).get('bytes'))} | {mb((om.get('browser/omni.ja') or {}).get('bytes'))} |")
    out += ["", "MB are 2^20 bytes. Folder: every file under the executable's folder"
            + (" (Chrome: " + next(b["folder_note"] for b in report.values() if b.get("folder_note")) + ")"
               if any(b.get("folder_note") for b in report.values()) else "")
            + ". See docs/BENCHMARKS.md, Size.", ""]
    gecko = [n for n, b in report.items() if b["kind"] == "gecko"]
    for name in OMNI:
        have = [n for n in gecko if (report[n].get("omni") or {}).get(name)]
        if not have:
            continue
        dirs = sorted({d for n in have for d in report[n]["omni"][name]["dirs"]},
                      key=lambda d: -max(report[n]["omni"][name]["dirs"].get(d, {}).get("stored", 0) for n in have))
        out += [f"#### Inside {name}: MB as stored in the archive / unpacked (files)", "",
                "| Directory | " + " | ".join(have) + " |", "|---|" + "---:|" * len(have)]
        for d in dirs:
            cells = []
            for n in have:
                e = report[n]["omni"][name]["dirs"].get(d)
                cells.append("-" if not e else f"{mb(e['stored'])} / {mb(e['unpacked'])} ({e['files']})")
            out.append(f"| {d} | " + " | ".join(cells) + " |")
        out.append("")
    if "Firefox" in report and report["Firefox"]["kind"] == "gecko":
        for name in gecko:
            if name == "Firefox":
                continue
            rows = differences(report["Firefox"], report[name])
            out += [f"#### {name} against Firefox: the {min(DIFF_ROWS, len(rows))} largest differences", "",
                    "Install folder entries, and directories two levels deep inside each omni.ja "
                    "(bytes as stored). Negative: smaller in " + name + ".", "",
                    "| Where | Path | Firefox (MB) | " + name + " (MB) | Difference |", "|---|---|---:|---:|---:|"]
            for where, path, f, o in rows[:DIFF_ROWS]:
                out.append(f"| {where} | `{path}` | {mb(f)} | {mb(o)} | {signed(o - f)} |")
            out.append("")
    return "\n".join(out) + "\n"


def report_cmd(args):
    downloads = {}
    for item in args.download or []:
        name, sep, path = item.partition("=")
        if not sep or not name or not path:
            sys.exit(f"--download {item}: want NAME=FILE")
        downloads[name] = path
    report = {}
    for item in args.browser:
        name, sep, exe = item.partition("=")
        if not sep or not name or not Path(exe).is_file():
            sys.exit(f"--browser {item}: want NAME=PATH to an existing executable")
        report[name] = measure(exe, downloads.pop(name, None))
    if downloads:
        sys.exit(f"--download for a browser not given with --browser: {', '.join(downloads)}")
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.merge_into:
        path = Path(args.merge_into)
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"schema": 1}
        data["size"] = report
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    md = markdown(report)
    print(md)
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as f:
            f.write("\n" + md)
    return 0


# ---------------------------------------------------------------- selftest

def selftest():
    failures = []

    def expect(cond, what):
        if not cond:
            failures.append(what)

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)

        def omni_file(path, files, stored=False):
            path.parent.mkdir(parents=True, exist_ok=True)
            method = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
            with zipfile.ZipFile(path, "w", method) as z:
                for name, data in files.items():
                    z.writestr(name, data)

        ff = tmp / "ff" / "core"
        (ff / "browser").mkdir(parents=True)
        (ff / "firefox.exe").write_bytes(b"e" * 10)
        (ff / "xul.dll").write_bytes(b"x" * 100)
        (ff / "crashreporter.exe").write_bytes(b"c" * 7)
        omni_file(ff / "omni.ja", {"chrome/global/a.js": "a" * 50, "modules/ml/b.mjs": "b" * 3000,
                                   "modules/c.mjs": "c" * 20, "top.manifest": "m"}, stored=True)
        omni_file(ff / "browser" / "omni.ja", {"chrome/browser/x.js": "x" * 40})
        gl = tmp / "gl" / "glyph"
        (gl / "browser").mkdir(parents=True)
        (gl / "glyph.exe").write_bytes(b"e" * 12)
        (gl / "browser" / "features").write_bytes(b"f" * 4)
        (gl / "xul.dll").write_bytes(b"x" * 90)
        (gl / "glyph.cfg").write_bytes(b"g" * 5)
        omni_file(gl / "omni.ja", {"chrome/global/a.js": "a" * 50, "modules/c.mjs": "c" * 20,
                                   "top.manifest": "m"}, stored=True)
        # Glyph's in the layout of a build with profile-guided optimisation.
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ci"))
        import omnija
        (gl / "omni.ja").write_bytes(omnija._optimized((gl / "omni.ja").read_bytes()))
        dl = tmp / "download.json"
        dl.write_text(json.dumps({"file": "Firefox Setup 1.0.exe", "bytes": 1234, "url": "u"}))
        pkg = tmp / "glyph-1.0.en-US.win64.zip"
        pkg.write_bytes(b"z" * 77)

        f = measure(ff / "firefox.exe", dl)
        g = measure(gl / "glyph.exe", pkg)
        expect(f["download"] == {"file": "Firefox Setup 1.0.exe", "bytes": 1234, "url": "u"}, f"download.json: {f['download']}")
        expect(g["download"] == {"file": pkg.name, "bytes": 77}, f"download file: {g['download']}")
        expect(f["xul_dll"] == 100 and g["xul_dll"] == 90, "xul.dll sizes")
        fo = f["omni"]["omni.ja"]
        expect(fo["dirs"]["modules"] == {"files": 2, "stored": 3020, "unpacked": 3020}, f"omni dirs: {fo['dirs']}")
        expect(fo["dirs"]["(files at the top)"]["files"] == 1, "a file at the top of omni.ja")
        expect(fo["groups"]["modules/ml"] == 3000 and fo["groups"]["modules/"] == 20, f"groups: {fo['groups']}")
        bo = f["omni"]["browser/omni.ja"]["dirs"]["chrome"]
        expect(bo["unpacked"] == 40 and bo["stored"] < 40, f"stored is the compressed size: {bo}")
        expect(g["omni"]["browser/omni.ja"] is None, "an absent omni.ja")
        expect(g["omni"]["omni.ja"]["dirs"].get("modules") == {"files": 1, "stored": 20, "unpacked": 20},
               f"an optimized omni.ja: {g['omni']['omni.ja']}")
        expect(f["folder_bytes"] == 10 + 100 + 7 + (ff / "omni.ja").stat().st_size + (ff / "browser" / "omni.ja").stat().st_size,
               f"folder bytes: {f['folder_bytes']}")
        expect(f["folder_files"] == 5, f"folder files: {f['folder_files']}")
        rows = differences(f, g)
        expect(("omni.ja", "modules/ml", 3000, 0) in rows, f"a directory only in Firefox's omni.ja: {rows}")
        sizes = [abs(r[3] - r[2]) for r in rows]
        expect(sizes == sorted(sizes, reverse=True), f"largest difference first: {rows}")
        expect(("folder", "crashreporter.exe", 7, 0) in rows and ("folder", "glyph.cfg", 0, 5) in rows,
               f"files only in one browser: {rows}")
        expect(not any(r[0] == "folder" and r[1] in ("omni.ja", "browser", "browser/omni.ja") for r in rows),
               f"containers broken down elsewhere are left out: {rows}")
        expect(("folder", "browser/features", 0, 4) in rows, f"browser/'s other entries are rows: {rows}")
        expect(("folder", MAIN_EXE, 10, 12) in rows and not any(r[1] in ("firefox.exe", "glyph.exe") for r in rows),
               f"the main executable is one row: {rows}")
        expect(all(r[2] != r[3] for r in rows) and not any(r[1] == "modules/" for r in rows),
               "equal entries are left out")

        ch = tmp / "chrome" / "Application"
        (ch / "120.0.1.2").mkdir(parents=True)
        (ch / "119.0.1.2").mkdir()
        (ch / "120.0.1.2" / "chrome.dll").write_bytes(b"d" * 30)
        (ch / "119.0.1.2" / "chrome.dll").write_bytes(b"d" * 1000)
        (ch / "chrome.exe").write_bytes(b"e" * 3)
        c = measure(ch / "chrome.exe")
        expect(c["folder_bytes"] == 33 and c["download"] is None and "omni" not in c, f"chrome: {c}")

        report = {"Glyph": g, "Firefox": f, "Chrome": c}
        md = markdown(report)
        expect(f"| Firefox | Firefox Setup 1.0.exe | 0.0 |" in md, "download row")
        expect("| Chrome | preinstalled on the runner image" in md, "Chrome's reason")
        expect("#### Glyph against Firefox" in md and "| omni.ja | `modules/ml` |" in md, f"difference table: {md}")
        expect("#### Inside omni.ja" in md and "| modules |" in md, "omni.ja directory table")
        expect("Chrome against Firefox" not in md and "Firefox against Firefox" not in md,
               "no difference table for Chrome or for Firefox itself")

        for bad in ({"file": "x"}, {"bytes": 3}, {"file": "x", "bytes": "3"}):
            p = tmp / "bad.json"
            p.write_text(json.dumps(bad))
            try:
                load_download(p)
                failures.append(f"load_download accepted {bad}")
            except ValueError:
                pass

        res = tmp / "results.json"
        res.write_text(json.dumps({"schema": 1, "browsers": {"Glyph": {}}}))
        ns = argparse.Namespace(browser=[f"Glyph={gl / 'glyph.exe'}"], download=[f"Glyph={pkg}"], out=None,
                                merge_into=str(res), summary=None)
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            report_cmd(ns)
        data = json.loads(res.read_text())
        expect(data.get("browsers") == {"Glyph": {}} and data["size"]["Glyph"]["xul_dll"] == 90,
               "merged into results.json, keeping what was there")

    if failures:
        for f in failures:
            print(f"FAIL  {f}")
        return 1
    print("size.py selftest passed")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("report", help="measure the browsers' sizes")
    r.add_argument("--browser", action="append", required=True, metavar="NAME=EXE")
    r.add_argument("--download", action="append", metavar="NAME=FILE",
                   help="the downloaded file, or the download.json a fetch script wrote")
    r.add_argument("--out", help="write the report as JSON")
    r.add_argument("--merge-into", help="add the report to this results.json as \"size\"")
    r.add_argument("--summary", help="append the Markdown summary to this file ($GITHUB_STEP_SUMMARY)")
    sub.add_parser("selftest", help="check the parts that need no browser")
    args = parser.parse_args()
    if args.cmd == "selftest":
        return selftest()
    return report_cmd(args)


if __name__ == "__main__":
    sys.exit(main())

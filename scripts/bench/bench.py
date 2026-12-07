#!/usr/bin/env python3
"""Benchmark Glyph against official Firefox and Google Chrome on Windows.

    bench.py run --browser NAME=PATH [--browser ...] --speedometer DIR
                 [--rounds N] [--out results.json] [--summary summary.md]
    bench.py selftest

Each browser is started as a user would start it: its executable, a fresh
profile folder and a URL on the command line. No WebDriver, Marionette or
DevTools connection is opened: those change the browser under test
(Marionette applies its own set of preferences) and add a driver whose cost
differs between browsers. The pages report back to a small HTTP server this
script runs on 127.0.0.1; nothing is fetched from the internet.

Three measurements, each from a fresh profile and a new browser process:

  startup     milliseconds from starting the executable to the HTTP request
              that a local page sends from its load event;
  memory      private working set, summed over the browser's whole process
              tree, after a local page that embeds six of Speedometer's
              bundled web apps has loaded and the browser has idled;
  speedometer the Speedometer 3.1 score, run from a local copy.

Browsers take turns (round 1: A B C, round 2: B C A, ...), so a slow minute
on the shared runner does not fall on one browser only. docs/BENCHMARKS.md
explains the method and how to read the results.

`selftest` checks the parts that do not need Windows or a browser: the
statistics, the summary table, the version readers and the local server.
"""

import argparse
import http.server
import json
import mimetypes
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PureWindowsPath

WINDOW = (1024, 768)
STARTUP_TIMEOUT = 90
MEMORY_TIMEOUT = 120
MEMORY_SETTLE = 15
SPEEDOMETER_SETTLE = 10
SPEEDOMETER_TIMEOUT = 40 * 60

# Speedometer's own web apps, as listed in its resources/tests.mjs, used as a
# fixed set of realistic pages for the memory measurement.
MEMORY_PAGES = [
    "resources/newssite/news-next/dist/index.html#/home",
    "resources/editors/dist/codemirror.html",
    "resources/charts/dist/chartjs.html",
    "resources/todomvc/architecture-examples/react-complex/dist/index.html#/home",
    "resources/todomvc/architecture-examples/angular-complex/dist/index.html",
    "resources/react-stockcharts/build/index.html?type=svg",
]

METRICS = {
    # name: (label, unit, higher is better)
    "startup": ("Cold startup to page load", "ms", False),
    "memory": ("Private working set, whole process tree", "MB", False),
    "speedometer": ("Speedometer 3.1 score", "score", True),
}

# Windows' MIME registry can map .js to text/plain, which browsers refuse
# for module scripts, so the types that matter are fixed here.
MIME = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".wasm": "application/wasm",
    ".txt": "text/plain; charset=utf-8",
    ".map": "application/json",
}

# The path the pages post their results to. Neutral on purpose: uBlock
# Origin's lists, which Glyph ships, block common tracking paths.
RESULT_PATH = "/b/"


# ---------------------------------------------------------------- pages

STARTUP_PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>startup</title></head>
<body><p>startup</p>
<script>
addEventListener("load", () => {
  const token = new URLSearchParams(location.search).get("t");
  fetch("%RESULT%" + token, {method: "POST", body: JSON.stringify({
    kind: "startup", ua: navigator.userAgent,
    inner: [innerWidth, innerHeight], outer: [outerWidth, outerHeight],
    screen: [screen.width, screen.height], dpr: devicePixelRatio,
    visibility: document.visibilityState})});
});
</script></body></html>
"""

MEMORY_PAGE_HEAD = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>memory</title>
<style>iframe { width: 800px; height: 600px; display: block; border: 0; }</style>
</head><body>
"""

MEMORY_PAGE_TAIL = """<script>
addEventListener("load", () => {
  const token = new URLSearchParams(location.search).get("t");
  fetch("%RESULT%" + token, {method: "POST", body: JSON.stringify({
    kind: "memory", frames: document.querySelectorAll("iframe").length})});
});
</script></body></html>
"""

# Lets the new profile's start-up work settle, then opens Speedometer with
# its documented parameters (resources/params.mjs: startAutomatically,
# iterationCount). The token goes in sessionStorage, not the URL, because
# Speedometer reads its own query string and hash.
SPEEDOMETER_PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>speedometer</title></head>
<body><p>Starting Speedometer in %SETTLE% seconds.</p>
<script>
const params = new URLSearchParams(location.search);
sessionStorage.setItem("benchToken", params.get("t"));
setTimeout(() => {
  location.replace("/sp/index.html?startAutomatically&iterationCount=" + params.get("n"));
}, %SETTLE% * 1000);
</script></body></html>
"""

# Loaded by Speedometer's index.html after resources/main.mjs, which creates
# globalThis.benchmarkClient. The runner calls the client's
# didFinishLastIteration(metrics) when it is done, or handleError(error)
# (resources/benchmark-runner.mjs); metrics.Score.mean is the score shown on
# the results page (resources/main.mjs, resources/metric.mjs).
HOOK = """const token = sessionStorage.getItem("benchToken");
const client = globalThis.benchmarkClient;
const send = (body) => fetch("%RESULT%" + token, {method: "POST", body: JSON.stringify(body)});
const finish = client.didFinishLastIteration.bind(client);
client.didFinishLastIteration = (metrics) => {
  const result = finish(metrics);
  const score = metrics.Score;
  send({kind: "speedometer", score: score.mean, values: score.values, delta: score.delta,
        inner: [innerWidth, innerHeight], visibility: document.visibilityState,
        ua: navigator.userAgent});
  return result;
};
const fail = client.handleError.bind(client);
client.handleError = (error) => {
  const result = fail(error);
  send({kind: "speedometer", error: String(error)});
  return result;
};
"""

HOOK_TAG = '<script src="/bench/hook.mjs" type="module"></script>'


def inject_hook(html):
    """Speedometer's index.html with the hook loaded after its own module."""
    marker = "</head>"
    if html.count(marker) != 1:
        raise ValueError("Speedometer's index.html does not have exactly one </head>")
    return html.replace(marker, f"    {HOOK_TAG}\n    {marker}")


def memory_page():
    frames = "".join(f'<iframe src="/sp/{urllib.parse.quote(p, safe="/#?=&")}"></iframe>\n' for p in MEMORY_PAGES)
    return MEMORY_PAGE_HEAD + frames + MEMORY_PAGE_TAIL


def generated_pages():
    sub = lambda s: s.replace("%RESULT%", RESULT_PATH).replace("%SETTLE%", str(SPEEDOMETER_SETTLE))
    return {
        "startup.html": sub(STARTUP_PAGE),
        "memory.html": sub(memory_page()),
        "speedometer.html": sub(SPEEDOMETER_PAGE),
        "hook.mjs": sub(HOOK),
    }


# ---------------------------------------------------------------- server

def static_file(root, url_path):
    """The file under ROOT that URL_PATH names, or None if it is outside ROOT
    or not a file. A folder means its index.html, as for Speedometer's
    perf.webkit.org suite, whose URL ends in public/v3/."""
    rel = urllib.parse.unquote(url_path).lstrip("/")
    if not rel or "\\" in rel or "\0" in rel:
        return None
    root = Path(root).resolve()
    try:
        path = (root / rel).resolve()
    except (OSError, ValueError):
        return None
    if path != root and root not in path.parents:
        return None
    if path.is_dir() and rel.endswith("/"):
        path = path / "index.html"
    return path if path.is_file() else None


def content_type(path):
    ext = Path(path).suffix.lower()
    return MIME.get(ext) or mimetypes.guess_type(str(path))[0] or "application/octet-stream"


class Results:
    """Reports posted by the pages, keyed by the token each launch gets."""

    def __init__(self):
        self._cond = threading.Condition()
        self._reports = {}

    def add(self, token, body):
        with self._cond:
            self._reports[token] = (time.perf_counter(), body)
            self._cond.notify_all()

    def wait(self, token, timeout, alive=lambda: True):
        """(arrival time, body) for TOKEN, or None after TIMEOUT seconds or
        once ALIVE() is false."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while token not in self._reports:
                left = deadline - time.monotonic()
                if left <= 0 or not alive():
                    return None
                self._cond.wait(min(left, 1.0))
            return self._reports.pop(token)


def make_server(speedometer_dir, results):
    pages = generated_pages()
    index = Path(speedometer_dir) / "index.html"
    hooked_index = inject_hook(index.read_text(encoding="utf-8")) if index.is_file() else None

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _send(self, status, body=b"", ctype="text/plain; charset=utf-8"):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self):
            path = urllib.parse.urlsplit(self.path).path
            if path.startswith("/bench/"):
                name = path[len("/bench/"):]
                if name in pages:
                    return self._send(200, pages[name].encode("utf-8"), content_type(name))
            elif path in ("/sp/", "/sp/index.html") and hooked_index is not None:
                return self._send(200, hooked_index.encode("utf-8"), MIME[".html"])
            elif path.startswith("/sp/"):
                file = static_file(speedometer_dir, path[len("/sp/"):])
                if file is not None:
                    return self._send(200, file.read_bytes(), content_type(file))
            elif path == "/favicon.ico":
                return self._send(204)
            self._send(404, b"not found")

        do_HEAD = do_GET

        def do_POST(self):
            path = urllib.parse.urlsplit(self.path).path
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            if not path.startswith(RESULT_PATH):
                return self._send(404, b"not found")
            token = path[len(RESULT_PATH):]
            try:
                body = json.loads(raw.decode("utf-8") or "{}")
            except ValueError:
                body = {"error": "unreadable report"}
            results.add(token, body)
            self._send(204)

    class Server(http.server.ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request, client_address):
            # A browser ended mid-request when its run is over: expected.
            if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
                return
            super().handle_error(request, client_address)

    return Server(("127.0.0.1", 0), Handler)


# ---------------------------------------------------------------- statistics

def summarize(values):
    values = sorted(v for v in values if v is not None)
    if not values:
        return {"n": 0}
    med = statistics.median(values)
    return {
        "n": len(values),
        "median": med,
        "min": values[0],
        "max": values[-1],
        # Range as a share of the median: how far apart the runs were.
        "spread_pct": (values[-1] - values[0]) / med * 100 if med else None,
    }


def fmt(value, unit):
    if value is None:
        return "-"
    if unit == "score":
        return f"{value:.2f}"
    if unit == "MB":
        return f"{value:.0f}"
    return f"{value:.0f}"


def markdown_summary(data):
    """The job summary: a table per metric, versions and runner."""
    out = ["## Glyph benchmark", ""]
    names = list(data["browsers"])
    out.append("| Metric | Browser | Median | Min | Max | Spread | Runs |")
    out.append("|---|---|---:|---:|---:|---:|---:|")
    for metric, (label, unit, _) in METRICS.items():
        for name in names:
            s = data["summary"].get(metric, {}).get(name, {"n": 0})
            spread = "-" if s.get("spread_pct") is None else f"{s['spread_pct']:.1f}%"
            out.append(
                f"| {label} ({unit}) | {name} | {fmt(s.get('median'), unit)} | {fmt(s.get('min'), unit)} "
                f"| {fmt(s.get('max'), unit)} | {spread} | {s['n']} |"
            )
    out.append("")
    out.append("Lower is better for startup and memory, higher for Speedometer. "
               "Spread is (max - min) / median. See docs/BENCHMARKS.md.")
    if "Glyph" in names and "Firefox" in names:
        out.append("")
        for metric, (label, unit, _) in METRICS.items():
            g = data["summary"].get(metric, {}).get("Glyph", {}).get("median")
            f = data["summary"].get(metric, {}).get("Firefox", {}).get("median")
            if g and f:
                out.append(f"- {label}: Glyph's median is {g / f * 100:.1f}% of Firefox's.")
    out.append("")
    out.append("| Browser | Version | Executable |")
    out.append("|---|---|---|")
    for name, info in data["browsers"].items():
        out.append(f"| {name} | {info.get('version', '?')} | `{info.get('exe', '?')}` |")
    out.append("")
    runner = data.get("runner", {})
    out.append("Runner: " + ", ".join(f"{k} {v}" for k, v in runner.items()))
    out.append("")
    s = data.get("settings", {})
    out.append("Settings: " + ", ".join(f"{k} {v}" for k, v in s.items()))
    if data.get("errors"):
        out.append("")
        out.append(f"### {len(data['errors'])} failed run(s)")
        out.append("")
        for e in data["errors"]:
            out.append(f"- {e}")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- versions

def ini_version(exe):
    """Version and BuildID from application.ini next to a Firefox-family
    executable."""
    ini = Path(exe).parent / "application.ini"
    section, found = None, {}
    if not ini.is_file():
        return None
    for line in ini.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
        elif section == "App" and "=" in line:
            key, value = line.split("=", 1)
            found[key.strip()] = value.strip()
    if "Version" not in found:
        return None
    return f"{found.get('Name', '?')} {found['Version']} (build {found.get('BuildID', '?')})"


def chrome_version(exe):
    """Chrome installs each version in a folder named after it, beside
    chrome.exe; the newest one is the version that runs."""
    versions = [p.name for p in Path(exe).parent.iterdir()
                if p.is_dir() and re.fullmatch(r"\d+\.\d+\.\d+\.\d+", p.name)]
    if not versions:
        return None
    return "Chrome " + max(versions, key=lambda v: tuple(int(x) for x in v.split(".")))


def browser_kind(exe):
    return "chromium" if PureWindowsPath(exe).name.lower() in ("chrome.exe", "msedge.exe") else "gecko"


# ---------------------------------------------------------------- Windows processes

def descendants(procs, root):
    """ROOT, if it still runs, and every process descended from it, given
    PROCS as {pid: (parent pid, name)}. A process whose parent has exited
    keeps that parent's pid, so the walk starts from ROOT's pid even after
    ROOT is gone: a browser that starts again under a new process and exits
    (Edge does) is still found."""
    children = {}
    for pid, (ppid, _) in procs.items():
        if pid != ppid:
            children.setdefault(ppid, []).append(pid)
    seen, todo = set(), [root]
    while todo:
        pid = todo.pop()
        if pid in seen:
            continue
        seen.add(pid)
        todo.extend(children.get(pid, []))
    return {pid for pid in seen if pid in procs}


class Win32:
    """Process list, tree memory and kill, through the Win32 API."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        self.ctypes = ctypes
        self.k32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            ]

        # PROCESS_MEMORY_COUNTERS_EX2 (psapi.h): PrivateWorkingSetSize is the
        # "Memory (private working set)" column of Task Manager.
        class PMC_EX2(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
                ("PrivateUsage", ctypes.c_size_t),
                ("PrivateWorkingSetSize", ctypes.c_size_t),
                ("SharedCommitUsage", ctypes.c_ulonglong),
            ]

        self.PROCESSENTRY32W = PROCESSENTRY32W
        self.PMC_EX2 = PMC_EX2
        self.k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        self.k32.OpenProcess.restype = wintypes.HANDLE
        self.k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self.k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        self.k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        self.k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        self.k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        self.k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        self.k32.CloseHandle.argtypes = [wintypes.HANDLE]

    def processes(self):
        """{pid: (parent pid, exe name)} for every process."""
        ctypes = self.ctypes
        snap = self.k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
        if snap in (None, ctypes.c_void_p(-1).value):
            raise OSError(ctypes.get_last_error(), "CreateToolhelp32Snapshot failed")
        try:
            entry = self.PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(entry)
            found = {}
            ok = self.k32.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                found[entry.th32ProcessID] = (entry.th32ParentProcessID, entry.szExeFile)
                ok = self.k32.Process32NextW(snap, ctypes.byref(entry))
            return found
        finally:
            self.k32.CloseHandle(snap)

    def tree(self, root):
        return descendants(self.processes(), root)

    def private_working_set(self, pid):
        """Bytes, or None if the process cannot be read."""
        ctypes = self.ctypes
        handle = self.k32.OpenProcess(0x1000 | 0x0010, False, pid)  # QUERY_LIMITED_INFORMATION | VM_READ
        if not handle:
            handle = self.k32.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        try:
            pmc = self.PMC_EX2()
            pmc.cb = ctypes.sizeof(pmc)
            if not self.k32.K32GetProcessMemoryInfo(handle, ctypes.byref(pmc), pmc.cb):
                return None
            return pmc.PrivateWorkingSetSize
        finally:
            self.k32.CloseHandle(handle)

    def tree_memory(self, root):
        """(total bytes, process count, processes that could not be read)."""
        total, unread = 0, 0
        pids = self.tree(root)
        for pid in pids:
            value = self.private_working_set(pid)
            if value is None:
                unread += 1
            else:
                total += value
        return total, len(pids), unread

    def terminate(self, pid):
        handle = self.k32.OpenProcess(0x0001, False, pid)  # PROCESS_TERMINATE
        if handle:
            try:
                self.k32.TerminateProcess(handle, 1)
            finally:
                self.k32.CloseHandle(handle)

    def kill_tree(self, root, timeout=30):
        """Ends ROOT's whole tree; True once none of it is left. The tree is
        read again each pass, so a process started meanwhile goes too."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            alive = self.tree(root)
            if not alive:
                return True
            for pid in alive:
                self.terminate(pid)
            time.sleep(0.5)
        return False


# ---------------------------------------------------------------- launching

# Written into each new Firefox-family profile, Glyph's and Firefox's alike.
# Both only stop official Firefox from opening its data-reporting notice tab
# or terms-of-use dialog on a new profile (TelemetryReportingPolicy.sys.mjs,
# _shouldNotifyDataReportingPolicy and _shouldShowTOU), which would load a
# page from the internet in the middle of a measurement. Glyph shows neither:
# its glyph.cfg locks datareporting.policy.dataSubmissionEnabled off, which the
# notice checks (TelemetryReportingPolicy.sys.mjs:866), and it is not built as
# MOZILLA_OFFICIAL, so termsofuse.bypassNotification defaults to true
# (firefox.js:1989-1993).
USER_JS = (
    'user_pref("datareporting.policy.dataSubmissionPolicyBypassNotification", true);\n'
    'user_pref("termsofuse.bypassNotification", true);\n'
)


def command(exe, profile, url):
    w, h = WINDOW
    if browser_kind(exe) == "chromium":
        return [str(exe), f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
                f"--window-size={w},{h}", "--window-position=0,0", url]
    # -wait-for-browser keeps the launcher process alive until the browser
    # exits (browser/app/winlauncher/LauncherProcessWin.cpp, ProcessCmdLine),
    # so the whole browser stays one process tree under the process started
    # here. -width/-height/-left/-top size the first window
    # (BrowserContentHandler.sys.mjs, getFeatures).
    return [str(exe), "-wait-for-browser", "-profile", str(profile),
            "-width", str(w), "-height", str(h), "-left", "0", "-top", "0", url]


class Bench:
    def __init__(self, browsers, speedometer_dir, work, iterations):
        self.browsers = browsers  # {name: exe}
        self.work = Path(work)
        self.iterations = iterations
        self.results = Results()
        self.server = make_server(speedometer_dir, self.results)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.win = Win32()
        self.count = 0
        self.observed = {}  # name: last report with window sizes

    def url(self, page, token, **extra):
        q = urllib.parse.urlencode({"t": token, **extra})
        return f"http://127.0.0.1:{self.port}/bench/{page}?{q}"

    def launch(self, name, page, timeout, **extra):
        """Start NAME on PAGE with a fresh profile; returns (process, token,
        start time, report or None). The caller must call finish()."""
        self.count += 1
        token = f"{self.count}-{os.urandom(4).hex()}"
        profile = self.work / f"profile-{token}"
        profile.mkdir(parents=True)
        exe = self.browsers[name]
        if browser_kind(exe) == "gecko":
            (profile / "user.js").write_text(USER_JS, encoding="utf-8")
        cmd = command(exe, profile, self.url(page, token, **extra))
        start = time.perf_counter()
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # Stop waiting once nothing of the browser is left running.
        report = self.results.wait(
            token, timeout, alive=lambda: proc.poll() is None or bool(self.win.tree(proc.pid)))
        return proc, profile, start, report

    def finish(self, proc, profile):
        self.win.kill_tree(proc.pid)
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            pass
        for _ in range(10):
            try:
                shutil.rmtree(profile)
                break
            except OSError:
                time.sleep(1)

    def startup(self, name):
        proc, profile, start, report = self.launch(name, "startup.html", STARTUP_TIMEOUT)
        try:
            if report is None:
                raise RuntimeError(f"no report within {STARTUP_TIMEOUT} s (exit code {proc.poll()})")
            arrived, body = report
            self.observed[name] = body
            return (arrived - start) * 1000
        finally:
            self.finish(proc, profile)

    def memory(self, name):
        proc, profile, _, report = self.launch(name, "memory.html", MEMORY_TIMEOUT)
        try:
            if report is None:
                raise RuntimeError(f"pages did not load within {MEMORY_TIMEOUT} s (exit code {proc.poll()})")
            time.sleep(MEMORY_SETTLE)
            samples = []
            for _ in range(3):
                total, count, unread = self.win.tree_memory(proc.pid)
                if unread:
                    raise RuntimeError(f"could not read {unread} of {count} processes")
                samples.append(total)
                time.sleep(2)
            return statistics.median(samples) / (1024 * 1024)
        finally:
            self.finish(proc, profile)

    def speedometer(self, name):
        proc, profile, _, report = self.launch(name, "speedometer.html", SPEEDOMETER_TIMEOUT,
                                               n=self.iterations)
        try:
            if report is None:
                raise RuntimeError(f"no result within {SPEEDOMETER_TIMEOUT} s (exit code {proc.poll()})")
            body = report[1]
            if body.get("error") or not isinstance(body.get("score"), (int, float)):
                raise RuntimeError(f"Speedometer failed: {body.get('error', body)}")
            if body.get("visibility") != "visible":
                raise RuntimeError(f"the page was {body.get('visibility')} while Speedometer ran")
            return float(body["score"])
        finally:
            self.finish(proc, profile)


def runner_info():
    info = {"os": platform.platform(), "logical CPUs": os.cpu_count()}
    for key in ("ImageOS", "ImageVersion", "RUNNER_NAME"):
        if os.environ.get(key):
            info[key] = os.environ[key]
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            info["CPU"] = winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
    except (ImportError, OSError):
        pass
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + [
                (n, ctypes.c_ulonglong) for n in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile",
                                                  "ullAvailPageFile", "ullTotalVirtual", "ullAvailVirtual",
                                                  "ullAvailExtendedVirtual")]

        m = MEMORYSTATUSEX()
        m.dwLength = ctypes.sizeof(m)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            info["RAM"] = f"{m.ullTotalPhys / 2**30:.1f} GB"
    except (AttributeError, OSError):
        pass
    return info


def run(args):
    if os.name != "nt":
        sys.exit("bench.py run: Windows only")
    browsers = {}
    for item in args.browser:
        name, sep, exe = item.partition("=")
        if not sep or not name or not Path(exe).is_file():
            sys.exit(f"--browser {item}: want NAME=PATH to an existing executable")
        browsers[name] = str(Path(exe).resolve())
    speedometer = Path(args.speedometer)
    if not (speedometer / "index.html").is_file():
        sys.exit(f"{speedometer}: no Speedometer index.html")

    data = {
        "schema": 1,
        "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": args.source,
        "runner": runner_info(),
        "settings": {"rounds": args.rounds, "startup runs per round": args.startup_runs,
                     "Speedometer iterations": args.iterations, "window": f"{WINDOW[0]}x{WINDOW[1]}"},
        "browsers": {},
        "samples": {m: {n: [] for n in browsers} for m in METRICS},
        "errors": [],
    }
    for name, exe in browsers.items():
        version = chrome_version(exe) if browser_kind(exe) == "chromium" else ini_version(exe)
        data["browsers"][name] = {"exe": exe, "version": version or "unknown"}

    work = Path(tempfile.mkdtemp(prefix="glyph-bench-"))
    bench = Bench(browsers, speedometer, work, args.iterations)
    names = list(browsers)

    def attempt(metric, name, fn, record=True):
        label = f"{metric} {name}"
        try:
            value = fn(name)
        except Exception as e:  # noqa: BLE001 - every failure is reported, then the run goes on
            data["errors"].append(f"{label}: {e}")
            print(f"  {label}: FAILED {e}", flush=True)
            return
        print(f"  {label}: {value:.2f}", flush=True)
        if record:
            data["samples"][metric][name].append(value)

    print("Warm-up: one start of each browser, not counted", flush=True)
    for name in names:
        attempt("warm-up", name, bench.startup, record=False)
    if data["errors"]:
        data["errors"] = [f"(warm-up) {e}" for e in data["errors"]]

    for r in range(args.rounds):
        order = names[r % len(names):] + names[:r % len(names)]
        print(f"Round {r + 1} of {args.rounds}: {', '.join(order)}", flush=True)
        for name in order:
            for _ in range(args.startup_runs):
                attempt("startup", name, bench.startup)
        for name in order:
            attempt("memory", name, bench.memory)
        for name in order:
            attempt("speedometer", name, bench.speedometer)

    data["window"] = {n: {k: b.get(k) for k in ("inner", "outer", "screen", "dpr", "visibility")}
                      for n, b in bench.observed.items()}
    data["summary"] = {m: {n: summarize(v) for n, v in per.items()} for m, per in data["samples"].items()}
    data["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    bench.server.shutdown()
    shutil.rmtree(work, ignore_errors=True)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    summary = markdown_summary(data)
    if data["window"]:
        summary += "\nWindow as each page saw it (inner, outer, screen):\n\n"
        for n, w in data["window"].items():
            summary += f"- {n}: {w.get('inner')}, {w.get('outer')}, {w.get('screen')}\n"
    print(summary)
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as f:
            f.write(summary)
    missing = [f"{m} {n}" for m, per in data["samples"].items() for n, v in per.items() if not v]
    if missing:
        print("No result at all for: " + ", ".join(missing), file=sys.stderr)
        return 1
    return 0


# ---------------------------------------------------------------- selftest

def selftest():
    failures = []

    def expect(cond, what):
        if not cond:
            failures.append(what)

    s = summarize([3, 1, 2, None])
    expect(s == {"n": 3, "median": 2, "min": 1, "max": 3, "spread_pct": 100.0}, f"summarize odd: {s}")
    s = summarize([10, 20])
    expect(s["median"] == 15 and s["n"] == 2, f"summarize even: {s}")
    expect(summarize([]) == {"n": 0}, "summarize of nothing has n 0")

    data = {
        "browsers": {"Glyph": {"version": "Glyph 161.0.1", "exe": "g"},
                     "Firefox": {"version": "Firefox 161.0.1", "exe": "f"},
                     "Chrome": {"version": "Chrome 1.2.3.4", "exe": "c"}},
        "summary": {"startup": {"Glyph": summarize([500, 600, 700]), "Firefox": summarize([400, 500, 600]),
                                "Chrome": {"n": 0}},
                    "speedometer": {"Glyph": summarize([10.0]), "Firefox": summarize([20.0])}},
        "runner": {"os": "Windows"}, "settings": {"rounds": 3}, "errors": ["memory Chrome: boom"],
    }
    md = markdown_summary(data)
    expect("| Cold startup to page load (ms) | Glyph | 600 | 500 | 700 | 33.3% | 3 |" in md, "startup row")
    expect("| Cold startup to page load (ms) | Chrome | - | - | - | - | 0 |" in md, "row with no runs")
    expect("| Speedometer 3.1 score (score) | Glyph | 10.00 |" in md, "Speedometer row")
    expect("Glyph's median is 120.0% of Firefox's" in md, "startup ratio")
    expect("Glyph's median is 50.0% of Firefox's" in md, "Speedometer ratio")
    expect("- memory Chrome: boom" in md, "errors listed")

    html = "<html><head><script src=\"resources/main.mjs\" type=\"module\"></script>\n</head><body></body></html>"
    hooked = inject_hook(html)
    expect(hooked.index("main.mjs") < hooked.index("/bench/hook.mjs") < hooked.index("</head>"),
           "hook loads after main.mjs, inside head")
    for bad in ("<html></html>", "<head></head><head></head>"):
        try:
            inject_hook(bad)
            failures.append(f"inject_hook accepted {bad!r}")
        except ValueError:
            pass

    pages = generated_pages()
    for name, text in pages.items():
        expect("%RESULT%" not in text and "%SETTLE%" not in text, f"{name}: placeholder left")
    expect(pages["memory.html"].count("<iframe") == len(MEMORY_PAGES), "one iframe per memory page")
    expect("startAutomatically&iterationCount=" in pages["speedometer.html"], "Speedometer parameters")

    expect(content_type("a.mjs").startswith("text/javascript"), "mjs is JavaScript")
    expect(browser_kind(r"C:\Program Files\Google\Chrome\Application\chrome.exe") == "chromium", "chrome kind")
    expect(browser_kind(r"C:\x\glyph.exe") == "gecko", "glyph kind")
    cmd = command(r"C:\x\glyph.exe", r"C:\p", "http://127.0.0.1:1/")
    expect(cmd[1] == "-wait-for-browser" and cmd[-1] == "http://127.0.0.1:1/", f"gecko command: {cmd}")
    cmd = command(r"C:\x\chrome.exe", r"C:\p", "http://127.0.0.1:1/")
    expect("--user-data-dir=C:\\p" in cmd and "--no-first-run" in cmd, f"chrome command: {cmd}")

    procs = {1: (0, "a"), 10: (1, "root"), 11: (10, "child"), 12: (11, "grandchild"), 20: (1, "other"),
             30: (99, "orphan of 99"), 31: (30, "its child"), 40: (40, "own parent")}
    expect(descendants(procs, 10) == {10, 11, 12}, f"tree: {descendants(procs, 10)}")
    expect(descendants(procs, 99) == {30, 31}, f"tree of an exited root: {descendants(procs, 99)}")
    expect(descendants(procs, 40) == {40}, "a process that is its own parent")
    expect(descendants(procs, 5) == set(), "no such process")

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        app = tmp / "app"
        (app / "Application" / "120.0.6099.71").mkdir(parents=True)
        (app / "Application" / "99.0.1.2").mkdir()
        (app / "Application" / "Locales").mkdir()
        expect(chrome_version(app / "Application" / "chrome.exe") == "Chrome 120.0.6099.71", "newest Chrome folder")
        (tmp / "ff").mkdir()
        (tmp / "ff" / "application.ini").write_text(
            "[App]\nVendor=Mozilla\nName=Firefox\nVersion=161.0.1\nBuildID=20261201000000\n[Gecko]\nVersion=1\n")
        expect(ini_version(tmp / "ff" / "firefox.exe") == "Firefox 161.0.1 (build 20261201000000)",
               f"application.ini: {ini_version(tmp / 'ff' / 'firefox.exe')}")
        expect(ini_version(tmp / "nothing" / "x.exe") is None, "no application.ini")

        sp = tmp / "sp"
        (sp / "resources").mkdir(parents=True)
        (sp / "index.html").write_text('<html><head><script src="resources/main.mjs" type="module"></script>\n</head></html>')
        (sp / "resources" / "main.mjs").write_text("export {};")
        (tmp / "secret.txt").write_text("outside")
        expect(static_file(sp, "resources/main.mjs") is not None, "static file found")
        (sp / "resources" / "v3").mkdir()
        (sp / "resources" / "v3" / "index.html").write_text("<html></html>")
        expect(static_file(sp, "resources/v3/") == (sp / "resources" / "v3" / "index.html").resolve(),
               "a folder URL serves its index.html")
        expect(static_file(sp, "resources/v3") is None, "a folder URL without a slash is not served")
        for bad in ("../secret.txt", "resources/../../secret.txt", "%2e%2e/secret.txt", "", "resources",
                    "..\\secret.txt", "/etc/passwd"):
            expect(static_file(sp, bad) is None, f"static_file served {bad!r}")

        results = Results()
        server = make_server(sp, results)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            def get(path):
                try:
                    with urllib.request.urlopen(base + path, timeout=10) as r:
                        return r.status, r.headers.get("Content-Type"), r.read().decode("utf-8")
                except urllib.error.HTTPError as e:
                    return e.code, None, ""

            status, ctype, body = get("/sp/index.html?startAutomatically")
            expect(status == 200 and "/bench/hook.mjs" in body, "index.html served with the hook")
            status, ctype, body = get("/sp/resources/main.mjs")
            expect(status == 200 and ctype.startswith("text/javascript"), f"module MIME type: {ctype}")
            status, _, _ = get("/sp/../secret.txt")
            expect(status == 404, "no path out of the Speedometer folder")
            status, _, _ = get("/sp/%2e%2e/secret.txt")
            expect(status == 404, "no encoded path out of the Speedometer folder")
            status, _, body = get("/bench/startup.html?t=x")
            expect(status == 200 and RESULT_PATH in body, "startup page served")
            req = urllib.request.Request(base + RESULT_PATH + "tok", data=b'{"score": 3}', method="POST")
            urllib.request.urlopen(req, timeout=10).close()
            got = results.wait("tok", 5)
            expect(got is not None and got[1] == {"score": 3}, f"report received: {got}")
            expect(results.wait("other", 0.2) is None, "unknown token times out")
            started = time.monotonic()
            expect(results.wait("other", 30, alive=lambda: False) is None
                   and time.monotonic() - started < 5, "dead browser stops the wait")
        finally:
            server.shutdown()
            server.server_close()

    if failures:
        for f in failures:
            print(f"FAIL  {f}")
        return 1
    print("bench.py selftest passed")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run the benchmark (Windows)")
    r.add_argument("--browser", action="append", required=True, metavar="NAME=PATH",
                   help="a browser to measure; repeat, in the order of the first round")
    r.add_argument("--speedometer", required=True, help="Speedometer checkout (scripts/bench/fetch-speedometer.sh)")
    r.add_argument("--rounds", type=int, default=3, choices=range(1, 10), metavar="1-9")
    r.add_argument("--startup-runs", type=int, default=3, choices=range(1, 10), metavar="1-9",
                   help="startup launches per browser per round")
    r.add_argument("--iterations", type=int, default=5, choices=range(1, 21), metavar="1-20",
                   help="Speedometer iterationCount")
    r.add_argument("--out", default="bench-results/results.json")
    r.add_argument("--summary", help="append the Markdown summary to this file ($GITHUB_STEP_SUMMARY)")
    r.add_argument("--source", default="", help="where the Glyph build came from, for the record")
    sub.add_parser("selftest", help="check the parts that need no browser")
    args = parser.parse_args()
    if args.cmd == "selftest":
        return selftest()
    return run(args)


if __name__ == "__main__":
    sys.exit(main())

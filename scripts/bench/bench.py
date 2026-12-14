#!/usr/bin/env python3
"""Benchmark Glyph against official Firefox, LibreWolf and Google Chrome on
Windows.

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

On demand only (--metrics; not in the default set): jetstream, motionmark,
warm-startup, tabs (memory at 1, 10 and 30 tabs), idle (background work of
an idle browser) and video (CPU time of 1080p VP9 playback).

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
SUITE_TIMEOUT = 15 * 60  # JetStream 2, MotionMark: about 2.5 and 5.5 minutes on a runner
WARM_STARTUP_IDLE = 15  # warm-startup's first launch, when --warm is 0
IDLE_SECONDS = 300  # tabs: idle before the idle reading; idle: the window
TAB_COUNTS = (1, 10, 30)
TABS_IDLE = f"tabs-{TAB_COUNTS[-1]}-idle"
VIDEO_SECONDS = 60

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

# Rows of the on-demand measurements, which only an explicit --metrics runs.
ON_DEMAND_ROWS = {
    "jetstream": ("JetStream 2.2 score", "score", True),
    "motionmark": ("MotionMark 1.3.3 score", "score", True),
    "warm-startup": ("Warm startup to page load", "ms", False),
    **{f"tabs-{n}": (f"Private working set, {n} tab{'s' if n > 1 else ''}", "MB", False) for n in TAB_COUNTS},
    TABS_IDLE: (f"Private working set, {TAB_COUNTS[-1]} tabs after the idle time", "MB", False),
    "tabs-closed": ("Private working set, back to 1 tab", "MB", False),
    "idle-cpu": ("Idle: CPU time, whole process tree", "ms", False),
    "idle-switches": ("Idle: context switches, whole process tree", "count", False),
    "idle-tcp": ("Idle: outbound TCP connections", "count", False),
    "idle-udp": ("Idle: UDP endpoints", "count", False),
    "video-cpu": ("1080p VP9 video: CPU time over 60 s", "ms", False),
    "video-dropped": ("1080p VP9 video: dropped frames over 60 s", "count", False),
}
ROWS = {**METRICS, **ON_DEMAND_ROWS}

# A metric chosen with --metrics records the rows listed here, or else the
# one row of its own name.
GROUPS = {
    "tabs": [*(f"tabs-{n}" for n in TAB_COUNTS), TABS_IDLE, "tabs-closed"],
    "idle": ["idle-cpu", "idle-switches", "idle-tcp", "idle-udp"],
    "video": ["video-cpu", "video-dropped"],
}
SELECTABLE = [m for m in ROWS if not any(m in rows for rows in GROUPS.values())] + list(GROUPS)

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


def inject_hook(html, tag=HOOK_TAG):
    """A suite's index.html with TAG, the hook, loaded after its own scripts."""
    marker = "</head>"
    if html.count(marker) != 1:
        raise ValueError("the suite's index.html does not have exactly one </head>")
    return html.replace(marker, f"    {tag}\n    {marker}")


# ---------------------------------------------------------------- on-demand pages

# JetStream 2 and MotionMark: the same start as Speedometer's page, then the
# suite's own page. The token goes in sessionStorage for the hook.
SUITE_PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>suite</title></head>
<body><p>Starting in %SETTLE% seconds.</p>
<script>
sessionStorage.setItem("benchToken", new URLSearchParams(location.search).get("t"));
setTimeout(() => location.replace("%TARGET%"), %SETTLE% * 1000);
</script></body></html>
"""

# Loaded by JetStream's index.html after JetStreamDriver.js, which creates
# globalThis.JetStream. With ?report=true, Driver.initialize starts the run
# by itself (JetStreamDriver.js, initialize). Driver.start shows as the score
# geomean() of every benchmark's score, then calls
# reportScoreToRunBenchmarkRunner (JetStreamDriver.js, start): the hook
# replaces that call and sends the same number. A benchmark that fails makes
# start throw, and a resource that cannot be loaded makes initialize throw.
JETSTREAM_HOOK = """(() => {
const token = sessionStorage.getItem("benchToken");
const send = (body) => fetch("%RESULT%" + token, {method: "POST", body: JSON.stringify({kind: "jetstream", ...body})});
const driver = globalThis.JetStream;
const start = driver.start.bind(driver);
driver.start = async () => { try { await start(); } catch (e) { send({error: "start: " + e}); } };
const init = driver.initialize.bind(driver);
driver.initialize = async () => { try { await init(); } catch (e) { send({error: "initialize: " + e}); throw e; } };
driver.reportScoreToRunBenchmarkRunner = async function () {
  const scores = this.benchmarks.map((b) => b.score);
  send({score: geomean(scores), benchmarks: scores.length, inner: [innerWidth, innerHeight],
        visibility: document.visibilityState, ua: navigator.userAgent});
};
})();
"""

# Loaded by MotionMark's index.html after its own deferred scripts, before
# its load event creates benchmarkController (resources/runner/motionmark.js).
# MotionMark measures the display's frame rate over 300 animation frames and
# passes the nearest of 15, 30, 45, 60, 90, 120 and 144 to
# frameRateDeterminationComplete, or undefined if detection failed
# (motionmark.js, detectFrameRate and determineFrameRate). The hook passes on
# 60 instead, so every browser runs at the same target, and reports the
# common rate MotionMark would have targeted as would_target (null: detection
# failed). Then it starts the run as the "Run Benchmark" button does
# (index.html, onclick: benchmarkController.startBenchmark()).
# At the end the runner calls the client's didFinishLastIteration
# (resources/runner/benchmark-runner.js, runMultipleIterations), whose
# showResults shows scoreCalculator.score (motionmark.js, showResults): the
# hook sends the same number.
MOTIONMARK_HOOK = """(() => {
const token = sessionStorage.getItem("benchToken");
const send = (body) => fetch("%RESULT%" + token, {method: "POST", body: JSON.stringify({kind: "motionmark", ...body})});
let wouldTarget = null;
const ready = BenchmarkController.prototype.frameRateDeterminationComplete;
BenchmarkController.prototype.frameRateDeterminationComplete = function (frameRate) {
  wouldTarget = frameRate || null;
  ready.call(this, 60);
  setTimeout(() => this.startBenchmark(), 0);
};
const finish = BenchmarkRunnerClient.prototype.didFinishLastIteration;
BenchmarkRunnerClient.prototype.didFinishLastIteration = function () {
  const result = finish.call(this);
  const c = this.scoreCalculator;
  send({score: c.score, low: c.scoreLowerBound, high: c.scoreUpperBound, fps: c.targetFrameRate, would_target: wouldTarget,
        stage: document.body.className, inner: [innerWidth, innerHeight],
        visibility: document.visibilityState, ua: navigator.userAgent});
  return result;
};
})();
"""

# One tab of the tabs measurement: a Speedometer app (p) in an iframe.
# Reports its load to t. Tabs other than the first close themselves when the
# close page says so on the BroadcastChannel k: each reports to t-closing
# before it calls window.close(), and to t-open if it is still there 3 s
# later. (A report from pagehide is not reliable: Chrome can end a closing
# tab's process before it is sent.)
TAB_PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>tab</title>
<style>iframe { width: 800px; height: 600px; display: block; border: 0; }</style>
</head><body>
<script>
const q = new URLSearchParams(location.search);
const i = Number(q.get("i"));
const post = (to, body) => fetch("%RESULT%" + to, {method: "POST", body: JSON.stringify(body)});
const frame = document.createElement("iframe");
frame.src = "/sp/" + q.get("p");
document.body.append(frame);
addEventListener("load", () => post(q.get("t"), {kind: "tab", i, history: history.length,
                                                 visibility: document.visibilityState}));
const close = async () => {
  await post(q.get("t") + "-closing", {kind: "closing", i});
  window.close();
  setTimeout(() => post(q.get("t") + "-open", {kind: "still open", i, history: history.length}), 3000);
};
if (i > 0) {
  new BroadcastChannel(q.get("k")).onmessage = close;
}
</script></body></html>
"""

# Opened as one more tab: tells every tab but the first to close, then
# closes itself the same way.
CLOSE_PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>close</title></head><body>
<script>
const q = new URLSearchParams(location.search);
const post = (to, body) => fetch("%RESULT%" + to, {method: "POST", body: JSON.stringify(body)});
addEventListener("load", () => {
  new BroadcastChannel(q.get("k")).postMessage("close");
  setTimeout(async () => {
    await post(q.get("t") + "-closing", {kind: "closing", i: "close"});
    window.close();
    setTimeout(() => post(q.get("t") + "-open", {kind: "still open", i: "close", history: history.length}), 3000);
  }, 1000);
});
</script></body></html>
"""

# Plays the clip muted (no browser autoplays sound without a user gesture),
# looped, at a fixed size. Reports to t when playback starts, and to k
# VIDEO_SECONDS later with the frame counts of getVideoPlaybackQuality.
# play() is called after the listeners are attached, not the autoplay
# attribute, so "playing" cannot fire before the script runs, and a refused
# play() is reported with its reason. Until playback starts, the page posts
# its state to k-state every 5 s, for the error if it never does. Once
# playing, it asks for k-go every 100 ms; the script answers it once its CPU
# window has begun (Results.signal), and the page counts frames from then:
# the difference of two getVideoPlaybackQuality readings VIDEO_SECONDS apart,
# since its counts run from the element's load.
VIDEO_PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>video</title>
<style>video { width: 960px; height: 540px; display: block; }</style>
</head><body>
<video src="/media/clip.webm" muted loop playsinline></video>
<script>
const q = new URLSearchParams(location.search);
const v = document.querySelector("video");
const post = (to, body) => fetch("%RESULT%" + to, {method: "POST", body: JSON.stringify(body)});
v.addEventListener("error", () => post(q.get("t"), {error: "video error " + (v.error && v.error.code)}));
const state = setInterval(() => post(q.get("k") + "-state", {visibility: document.visibilityState,
  readyState: v.readyState, networkState: v.networkState, error: v.error && v.error.code}), 5000);
v.addEventListener("playing", () => {
  clearInterval(state);
  post(q.get("t"), {kind: "video", size: [v.videoWidth, v.videoHeight], visibility: document.visibilityState});
  (async () => {
    while ((await fetch("%RESULT%" + q.get("k") + "-go", {cache: "no-store"})).status !== 200) {
      await new Promise((r) => setTimeout(r, 100));
    }
    const p0 = v.getVideoPlaybackQuality(), t0 = performance.now();
    setTimeout(() => {
      const p = v.getVideoPlaybackQuality();
      post(q.get("k"), {total: p.totalVideoFrames - p0.totalVideoFrames,
                        dropped: p.droppedVideoFrames - p0.droppedVideoFrames,
                        seconds: (performance.now() - t0) / 1000, paused: v.paused,
                        visibility: document.visibilityState});
    }, %VIDEO% * 1000);
  })();
}, {once: true});
v.play().catch(e => post(q.get("t"), {error: "play() refused: " + e.name + ": " + e.message}));
</script></body></html>
"""

JETSTREAM_TAG = '<script src="/bench/jetstream-hook.js"></script>'
MOTIONMARK_TAG = '<script src="/bench/motionmark-hook.js" defer></script>'


def memory_page():
    frames = "".join(f'<iframe src="/sp/{urllib.parse.quote(p, safe="/#?=&")}"></iframe>\n' for p in MEMORY_PAGES)
    return MEMORY_PAGE_HEAD + frames + MEMORY_PAGE_TAIL


def generated_pages():
    sub = lambda s: (s.replace("%RESULT%", RESULT_PATH).replace("%SETTLE%", str(SPEEDOMETER_SETTLE))
                     .replace("%VIDEO%", str(VIDEO_SECONDS)))
    return {
        "startup.html": sub(STARTUP_PAGE),
        "memory.html": sub(memory_page()),
        "speedometer.html": sub(SPEEDOMETER_PAGE),
        "hook.mjs": sub(HOOK),
        "jetstream.html": sub(SUITE_PAGE.replace("%TARGET%", "/js/index.html?report=true")),
        "motionmark.html": sub(SUITE_PAGE.replace("%TARGET%", "/mm/MotionMark/index.html")),
        "jetstream-hook.js": sub(JETSTREAM_HOOK),
        "motionmark-hook.js": sub(MOTIONMARK_HOOK),
        "tab.html": sub(TAB_PAGE),
        "close.html": sub(CLOSE_PAGE),
        "video.html": sub(VIDEO_PAGE),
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


def byte_range(header, size):
    """(first, last) byte of a Range header's one range in a file of SIZE
    bytes; None to send the whole file (no header, or a form not handled
    here, such as several ranges); False if it cannot be satisfied."""
    m = re.fullmatch(r"\s*bytes=(\d*)-(\d*)\s*", header or "")
    if not m or not (m[1] or m[2]):
        return None
    if not m[1]:
        first, last = max(size - int(m[2]), 0), size - 1
    else:
        first = int(m[1])
        last = min(int(m[2]), size - 1) if m[2] else size - 1
    if first >= size or first > last:
        return False
    return first, last


def content_type(path):
    ext = Path(path).suffix.lower()
    return MIME.get(ext) or mimetypes.guess_type(str(path))[0] or "application/octet-stream"


class Results:
    """Reports posted by the pages, keyed by the token each launch gets."""

    def __init__(self):
        self._cond = threading.Condition()
        self._reports = {}
        self._signals = set()

    def signal(self, token):
        """Answer a page's GET for TOKEN with 200 from now on (204 before)."""
        with self._cond:
            self._signals.add(token)

    def signalled(self, token):
        with self._cond:
            return token in self._signals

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


def make_server(speedometer_dir, results, mounts=None):
    """MOUNTS: {URL prefix: (folder, {path under the prefix: HTML to serve
    in place of the file})}, for the on-demand suites and the video."""
    pages = generated_pages()
    mounts = mounts or {}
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
            elif any(path.startswith(m) for m in mounts):
                prefix = next(m for m in mounts if path.startswith(m))
                root, hooked = mounts[prefix]
                rel = path[len(prefix):]
                if rel in hooked:
                    return self._send(200, hooked[rel].encode("utf-8"), MIME[".html"])
                file = static_file(root, rel)
                if file is not None:
                    return self._send_file(file)
            elif path.startswith(RESULT_PATH):
                if results.signalled(path[len(RESULT_PATH):]):
                    return self._send(200, b"go")
                return self._send(204)
            elif path == "/favicon.ico":
                return self._send(204)
            self._send(404, b"not found")

        def _send_file(self, file):
            """FILE, or the byte range asked for: a <video> asks for ranges."""
            size = file.stat().st_size
            span = byte_range(self.headers.get("Range"), size)
            if span is False:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            first, last = span or (0, size - 1)
            with open(file, "rb") as f:
                f.seek(first)
                body = f.read(last - first + 1)
            self.send_response(206 if span else 200)
            self.send_header("Content-Type", content_type(file))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Accept-Ranges", "bytes")
            if span:
                self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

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
    for metric, (label, unit, _) in ROWS.items():
        if metric not in data["summary"]:
            continue
        for name in names:
            s = data["summary"].get(metric, {}).get(name, {"n": 0})
            spread = "-" if s.get("spread_pct") is None else f"{s['spread_pct']:.1f}%"
            out.append(
                f"| {label} ({unit}) | {name} | {fmt(s.get('median'), unit)} | {fmt(s.get('min'), unit)} "
                f"| {fmt(s.get('max'), unit)} | {spread} | {s['n']} |"
            )
    out.append("")
    out.append("Higher is better for the scores (Speedometer, JetStream, MotionMark), lower for everything "
               "else. Spread is (max - min) / median. See docs/BENCHMARKS.md.")
    if "Glyph" in names and "Firefox" in names:
        out.append("")
        for metric, (label, unit, _) in ROWS.items():
            g = data["summary"].get(metric, {}).get("Glyph", {}).get("median")
            f = data["summary"].get(metric, {}).get("Firefox", {}).get("median")
            if g and f:
                out.append(f"- {label}: Glyph's median is {g / f * 100:.1f}% of Firefox's.")
    out.extend(tabs_kept(data["summary"], names))
    out.append("")
    out.extend(durations_table(data.get("durations") or {}))
    out.extend(memory_breakdown(data.get("memory_detail") or []))
    out.append("| Browser | Version | Made from | Executable |")
    out.append("|---|---|---|---|")
    for name, info in data["browsers"].items():
        out.append(f"| {name} | {info.get('version', '?')} | {info.get('changes', name)} | `{info.get('exe', '?')}` |")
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


def tabs_kept(summary, names):
    """Markdown lines: per browser, the median back at 1 tab minus the
    median with 1 tab at the start, in MB and as a share of the median at
    the last tab count. A reading to compare, not a leak test: below zero,
    the browser holds less than after its start."""
    one, many = f"tabs-{TAB_COUNTS[0]}", f"tabs-{TAB_COUNTS[-1]}"
    med = lambda row, n: summary.get(row, {}).get(n, {}).get("median")
    out = []
    for n in names:
        a, b, c = med(one, n), med(many, n), med("tabs-closed", n)
        if None in (a, b, c):
            continue
        out.append(f"- Back at 1 tab, {n}: {c - a:+.0f} MB against its start with 1 tab, "
                   f"{(c - a) / b * 100:+.0f}% of its {TAB_COUNTS[-1]}-tab reading.")
    return ["", *out] if out else []


def durations_table(durations):
    """Markdown lines: the median seconds one run of each measurement took
    per browser (a startup run is one launch), from DURATIONS
    {metric: {browser: [seconds]}}."""
    if not durations:
        return []
    names = list(dict.fromkeys(n for per in durations.values() for n in per))
    out = ["### Seconds per run", "", "Median wall-clock seconds of one run, per browser and round, "
           "set-up and clean-up included.", "",
           "| Measurement | " + " | ".join(names) + " |", "|---|" + "---:|" * len(names)]
    for metric, per in durations.items():
        cells = [f"{statistics.median(per[n]):.0f}" if per.get(n) else "-" for n in names]
        out.append(f"| {metric} | " + " | ".join(cells) + " |")
    out.append("")
    return out


def memory_breakdown(details):
    """Markdown lines: each browser's memory by process type, the median
    over its samples of each type's summed private working set, with the
    number of processes. The type is Firefox's own (--procinfo) or else the
    executable's name."""
    if not details:
        return []
    per = {}  # browser: [ {type: (MB, count, explicit MB)} per sample ]
    for d in details:
        sums = {}
        for p in d["processes"].values():
            if p.get("pws_mb") is None:
                continue
            kind = p.get("type") or p.get("exe") or "?"
            mb, n, ex = sums.get(kind, (0.0, 0, 0.0))
            sums[kind] = (mb + p["pws_mb"], n + 1, ex + (p.get("explicit_mb") or 0))
        per.setdefault(d["browser"], []).append(sums)
    out = ["### Memory by process type", "",
           "Median over the samples of each type's private working set (MB), with the process "
           "count and, with --procinfo, about:memory's explicit total (MB).", "",
           "| Browser | Process type | Private working set | Processes | Explicit |",
           "|---|---|---:|---:|---:|"]
    for browser, samples in per.items():
        kinds = sorted({k for s in samples for k in s},
                       key=lambda k: -statistics.median(s.get(k, (0, 0, 0))[0] for s in samples))
        for k in kinds:
            mb = statistics.median(s.get(k, (0, 0, 0))[0] for s in samples)
            n = statistics.median(s.get(k, (0, 0, 0))[1] for s in samples)
            ex = statistics.median(s.get(k, (0, 0, 0))[2] for s in samples)
            out.append(f"| {browser} | {k} | {mb:.0f} | {n:g} | {ex:.0f} |")
    out.append("")
    return out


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

def descendants(procs, root, created=None, since=None, known=None, unreadable=None):
    """ROOT, if it still runs, and every process descended from it, given
    PROCS as {pid: (parent pid, name)}. A process whose parent has exited
    keeps that parent's pid, so the walk starts from ROOT's pid even after
    ROOT is gone: a browser that starts again under a new process and exits
    (Edge does) is still found.

    Windows reuses process ids, and a process keeps its parent's id after the
    parent exits. So a process that is no part of the browser (the Actions
    runner's own, say, whose parent exited long ago) can name ROOT's id as its
    parent. With CREATED(pid), the creation time, and SINCE, the time just
    before ROOT was started, only processes created at or after SINCE are
    taken: none of the browser's can be older than its launch.

    KNOWN, {pid: creation time}, are processes found in the tree before, now
    perhaps exited: the walk starts from them too, so a browser that restarts
    itself (the old main process starts a new one and exits) is still
    followed. If a known pid now belongs to a process with another creation
    time, Windows has given the id to a new process: that process is not
    taken, and of the processes naming the id as parent, only those created
    before it are (they are the old process's children).

    A would-be member whose creation time cannot be read is left out, and its
    pid added to UNREADABLE (a set) if one is given."""
    times = {}

    def born(pid):
        if pid not in times:
            times[pid] = created(pid) if created else None
        return times[pid]

    children = {}
    for pid, (ppid, _) in procs.items():
        if pid != ppid:
            children.setdefault(ppid, []).append(pid)
    known = known or {}
    if since is not None and root in procs and root not in known:
        t = born(root)
        if t is None or t < since:
            if t is None and unreadable is not None:
                unreadable.add(root)
            return set()
    members, seen, todo = set(), set(), [root, *known]
    while todo:
        pid = todo.pop()
        if pid in seen:
            continue
        seen.add(pid)
        # The children's cut-off: a reused id's children are the old
        # process's only if older than the process now holding the id.
        before = None
        if pid in procs:
            if since is not None and pid in known and born(pid) != known[pid]:
                before = born(pid)
                if before is None:
                    if unreadable is not None:
                        unreadable.add(pid)
                    continue
            else:
                members.add(pid)
        for child in children.get(pid, []):
            if since is not None:
                t = born(child)
                if t is None:
                    if unreadable is not None:
                        unreadable.add(child)
                    continue
                if t < since or (before is not None and t >= before):
                    continue
            todo.append(child)
    return members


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
        self.k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        self.k32.GetSystemTimeAsFileTime.argtypes = [ctypes.POINTER(wintypes.FILETIME)]
        self.u32 = ctypes.WinDLL("user32", use_last_error=True)
        self.u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self.u32.IsWindowVisible.argtypes = [wintypes.HWND]
        self.u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        self.WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        self.u32.EnumWindows.argtypes = [self.WNDENUMPROC, wintypes.LPARAM]
        self.wintypes = wintypes
        self._known = {}  # (root, launch time): {pid: creation time} seen in that tree
        self._reported = set()  # unreadable processes already logged

    @staticmethod
    def _filetime(ft):
        return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

    def now(self):
        """The system time as a FILETIME count, the clock process creation
        times use."""
        ft = self.wintypes.FILETIME()
        self.k32.GetSystemTimeAsFileTime(self.ctypes.byref(ft))
        return self._filetime(ft)

    def created(self, pid):
        """PID's creation time as a FILETIME count, or None if unreadable."""
        handle = self.k32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        try:
            times = [self.wintypes.FILETIME() for _ in range(4)]
            if not self.k32.GetProcessTimes(handle, *(self.ctypes.byref(t) for t in times)):
                return None
            return self._filetime(times[0])
        finally:
            self.k32.CloseHandle(handle)

    def close_windows(self, pids):
        """Posts WM_CLOSE to every visible top-level window of PIDS: the
        same as clicking each window's close button, so the browser shuts
        down normally and saves its profile."""
        found = []

        def each(hwnd, _):
            owner = self.wintypes.DWORD()
            self.u32.GetWindowThreadProcessId(hwnd, self.ctypes.byref(owner))
            if owner.value in pids and self.u32.IsWindowVisible(hwnd):
                found.append(hwnd)
            return True

        self.u32.EnumWindows(self.WNDENUMPROC(each), 0)
        for hwnd in found:
            self.u32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        return len(found)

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

    def tree(self, root, since):
        """ROOT's process tree; SINCE is the time just before ROOT started
        (see descendants). This script and the processes above it are never
        part of it, whatever the process list says."""
        return self._walk(self.processes(), root, since)

    def _walk(self, procs, root, since):
        """The tree, remembering every process found in it for this launch
        (see descendants, KNOWN)."""
        known = self._known.setdefault((root, since), {})
        unreadable = set()
        pids = descendants(procs, root, self.created, since, known, unreadable) - self.protected
        # Keep the creation time each member had when first found, so a
        # reused id is recognised later.
        for pid in pids:
            if pid not in known:
                t = self.created(pid)
                if t is not None:
                    known[pid] = t
        for pid in unreadable - self._reported:
            self._reported.add(pid)
            print(f"  note: left out process {pid} ({procs.get(pid, (0, '?'))[1]}): "
                  "its creation time could not be read", flush=True)
        return pids

    @property
    def protected(self):
        """This process and its ancestors."""
        if not hasattr(self, "_protected"):
            procs, pid, seen = self.processes(), os.getpid(), set()
            while pid in procs and pid not in seen:
                seen.add(pid)
                pid = procs[pid][0]
            self._protected = seen
        return self._protected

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

    def tree_memory(self, root, since):
        """(total bytes, {pid: bytes or None}, {pid: exe name})."""
        procs = self.processes()
        pids = self._walk(procs, root, since)
        each = {pid: self.private_working_set(pid) for pid in pids}
        return sum(v for v in each.values() if v), each, {pid: procs[pid][1] for pid in pids}

    def terminate(self, pid):
        handle = self.k32.OpenProcess(0x0001, False, pid)  # PROCESS_TERMINATE
        if handle:
            try:
                self.k32.TerminateProcess(handle, 1)
            finally:
                self.k32.CloseHandle(handle)

    def kill_tree(self, root, since, timeout=30):
        """Ends ROOT's whole tree; True once none of it is left. The tree is
        read again each pass, so a process started meanwhile goes too."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            alive = self.tree(root, since)
            if not alive:
                return True
            for pid in alive:
                self.terminate(pid)
            time.sleep(0.5)
        return False


# ---------------------------------------------------------------- background work

def used_since(first, last, start):
    """What counters went up by in a window that began at START. FIRST is
    {key: (creation time, value when first seen)}, LAST {key: last value
    seen}, for processes or threads. One created before START counts from
    its first sighting (taken at START); one created during the window
    counts from zero, since it started at zero."""
    return sum(last[k] - (v if created < start else 0) for k, (created, v) in first.items() if k in last)


# SYSTEM_PROCESS_INFORMATION and SYSTEM_THREAD_INFORMATION on x64 (winternl.h,
# and the full layout in the Windows driver kit's ntexapi.h): the offsets of
# the fields read here, and each structure's size.
SPI = {"next": 0, "threads": 4, "pid": 80, "size": 256}
STI = {"created": 16, "tid": 48, "switches": 64, "size": 80}


def parse_process_threads(buf):
    """{pid: [(thread id, creation time, context switches)]} from the buffer
    NtQuerySystemInformation(SystemProcessInformation) fills."""
    import struct
    out, offset = {}, 0
    while offset + SPI["size"] <= len(buf):
        nxt, count = struct.unpack_from("<II", buf, offset)
        pid = struct.unpack_from("<Q", buf, offset + SPI["pid"])[0]
        threads = []
        for n in range(count):
            t = offset + SPI["size"] + n * STI["size"]
            if t + STI["size"] > len(buf):
                raise ValueError("thread entry past the end of the buffer")
            threads.append((struct.unpack_from("<Q", buf, t + STI["tid"])[0],
                            struct.unpack_from("<q", buf, t + STI["created"])[0],
                            struct.unpack_from("<I", buf, t + STI["switches"])[0]))
        out[pid] = threads
        if not nxt:
            break
        offset += nxt
    return out


def parse_socket_table(buf, udp, v6):
    """[(pid, state, local address, local port, remote address, remote
    port)] from GetExtendedTcpTable (TCP_TABLE_OWNER_PID_ALL) or
    GetExtendedUdpTable (UDP_TABLE_OWNER_PID): MIB_TCPROW_OWNER_PID,
    MIB_TCP6ROW_OWNER_PID, MIB_UDPROW_OWNER_PID, MIB_UDP6ROW_OWNER_PID in
    iphlpapi's tcpmib.h and udpmib.h. UDP rows have no state or remote end
    (None). Ports are in network byte order in a DWORD's first two bytes."""
    import ipaddress
    import struct
    alen = 16 if v6 else 4
    addr = ipaddress.IPv6Address if v6 else ipaddress.IPv4Address
    port = lambda o: int.from_bytes(buf[o:o + 2], "big")
    # Field offsets: local address, local port, remote address, remote
    # port, state, pid; and the row size.
    if udp:
        lay = (0, 20, None, None, None, 24, 28) if v6 else (0, 4, None, None, None, 8, 12)
    else:
        lay = (0, 20, 24, 44, 48, 52, 56) if v6 else (4, 8, 12, 16, 0, 20, 24)
    la, lp, ra, rp, st, pd, size = lay
    count = struct.unpack_from("<I", buf, 0)[0]
    if 4 + count * size > len(buf):
        raise ValueError(f"{count} rows do not fit in {len(buf)} bytes")
    rows = []
    for n in range(count):
        o = 4 + n * size
        rows.append((struct.unpack_from("<I", buf, o + pd)[0],
                     None if st is None else struct.unpack_from("<I", buf, o + st)[0],
                     addr(bytes(buf[o + la:o + la + alen])), port(o + lp),
                     None if ra is None else addr(bytes(buf[o + ra:o + ra + alen])),
                     None if rp is None else port(o + rp)))
    return rows


TCP_LISTEN = 2  # MIB_TCP_STATE_LISTEN


def process_kind(exe, cmdline):
    """A process's part in its browser, from its command line: Chrome's
    --type (and --utility-sub-type's last part), or for Firefox and Glyph a
    child's last argument after -contentproc (tab, gpu, rdd, socket, utility,
    ...). The process started without them is "main"."""
    args = cmdline.split()
    m = re.search(r"--type=(\S+)", cmdline)
    if m:
        sub = re.search(r"--utility-sub-type=(\S+)", cmdline)
        return f"{exe} {m[1]}" + (f" {sub[1].rsplit('.', 1)[-1]}" if sub else "")
    if "-contentproc" in args:
        return f"{exe} {args[-1].strip(chr(34))}"
    return f"{exe} main"


def plain(address):
    """ADDRESS, or the IPv4 address an IPv4-mapped IPv6 one carries: before
    Python 3.13, ipaddress does not see ::ffff:127.0.0.1 as loopback."""
    return getattr(address, "ipv4_mapped", None) or address


def off_machine(address):
    """True unless ADDRESS is a loopback or unspecified one (IPv4-mapped
    IPv6 included)."""
    return not (plain(address).is_loopback or plain(address).is_unspecified)


def outbound(rows, pids):
    """The distinct TCP connections (local address and port, remote address
    and port) among ROWS that a process in PIDS has to another machine:
    neither listening nor to a loopback address such as the benchmark's
    own 127.0.0.1 server."""
    return {(la, lp, ra, rp) for pid, state, la, lp, ra, rp in rows
            if pid in pids and state != TCP_LISTEN and off_machine(ra)}


def udp_endpoints(rows, pids):
    """The distinct UDP sockets (local address and port) of PIDS that can
    reach another machine: bound to a non-loopback address. UDP keeps no
    remote end, so these are sockets, not destinations."""
    return {(la, lp) for pid, _, la, lp, _, _ in rows if pid in pids and not plain(la).is_loopback}


class Activity:
    """CPU time, context switches and network sockets of a browser's process
    tree over a window, from samples taken by sample() once a second.

    CPU time is exact for every process seen: a handle to each is kept, so a
    process that exits before the end still answers GetProcessTimes. A
    process that starts and exits between two samples is missed. Context
    switches are per thread (SystemProcessInformation); a thread's last
    second before it exits is missed. Sockets are seen only if open at a
    sample. None of this needs administrator rights."""

    def __init__(self, win, root, since):
        import ctypes
        from ctypes import wintypes
        self.ctypes, self.wintypes = ctypes, wintypes
        self.win, self.root, self.since = win, root, since
        self.ntdll = ctypes.WinDLL("ntdll")
        self.ntdll.NtQuerySystemInformation.argtypes = [wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG,
                                                         ctypes.POINTER(wintypes.ULONG)]
        self.ntdll.NtQuerySystemInformation.restype = ctypes.c_long
        self.ntdll.NtQueryInformationProcess.argtypes = [wintypes.HANDLE, wintypes.ULONG, ctypes.c_void_p,
                                                          wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)]
        self.ntdll.NtQueryInformationProcess.restype = ctypes.c_long
        self.ip = ctypes.WinDLL("iphlpapi")
        for f in (self.ip.GetExtendedTcpTable, self.ip.GetExtendedUdpTable):
            f.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), wintypes.BOOL, wintypes.ULONG,
                          ctypes.c_int, wintypes.ULONG]
            f.restype = wintypes.DWORD
        self.start = win.now()
        self.procs, self.cpu, self.names = {}, {}, {}  # pid: (handle, created, first cpu); pid: last cpu; pid: exe
        self.threads, self.switches = {}, {}
        self.tcp, self.udp, self.unreadable, self.failed = set(), set(), set(), set()

    def _times(self, handle):
        t = [self.wintypes.FILETIME() for _ in range(4)]
        if not self.win.k32.GetProcessTimes(handle, *(self.ctypes.byref(x) for x in t)):
            return None
        f = self.win._filetime
        return f(t[0]), f(t[2]) + f(t[3])  # creation, kernel + user (100 ns)

    def _command_line(self, handle):
        """The process's command line (ProcessCommandLineInformation, which
        needs only PROCESS_QUERY_LIMITED_INFORMATION), or "" if unreadable."""
        ctypes = self.ctypes

        class UNICODE_STRING(ctypes.Structure):
            _fields_ = [("Length", ctypes.c_ushort), ("MaximumLength", ctypes.c_ushort),
                        ("Buffer", ctypes.c_void_p)]

        buf = ctypes.create_string_buffer(1 << 16)
        got = self.wintypes.ULONG()
        if self.ntdll.NtQueryInformationProcess(handle, 60, buf, len(buf), ctypes.byref(got)) != 0:
            return ""
        us = UNICODE_STRING.from_buffer(buf)
        return ctypes.wstring_at(us.Buffer, us.Length // 2) if us.Buffer else ""

    def _system_processes(self):
        """NtQuerySystemInformation(SystemProcessInformation)'s buffer."""
        size = 1 << 20
        while True:
            buf = self.ctypes.create_string_buffer(size)
            got = self.wintypes.ULONG()
            rc = self.ntdll.NtQuerySystemInformation(5, buf, size, self.ctypes.byref(got))
            if rc == 0:
                return buf.raw[:got.value or size]
            if rc & 0xFFFFFFFF != 0xC0000004:  # STATUS_INFO_LENGTH_MISMATCH
                raise OSError(f"NtQuerySystemInformation failed: {rc & 0xFFFFFFFF:#x}")
            size = max(size * 2, got.value + (1 << 16))

    def _socket_table(self, udp, family):
        """GetExtendedUdpTable(UDP_TABLE_OWNER_PID) or
        GetExtendedTcpTable(TCP_TABLE_OWNER_PID_ALL)'s buffer for FAMILY."""
        fn, kind = (self.ip.GetExtendedUdpTable, 1) if udp else (self.ip.GetExtendedTcpTable, 5)
        size = self.wintypes.DWORD(4)
        while True:
            buf = self.ctypes.create_string_buffer(size.value)
            rc = fn(buf, self.ctypes.byref(size), False, family, kind, 0)
            if rc == 0:
                return buf.raw
            if rc != 122:  # ERROR_INSUFFICIENT_BUFFER: SIZE now holds what is needed
                raise OSError(f"{'GetExtendedUdpTable' if udp else 'GetExtendedTcpTable'} failed: {rc}")

    def sample(self):
        procs = self.win.processes()
        pids = self.win._walk(procs, self.root, self.since)
        for pid in pids:
            if pid not in self.procs:
                handle = self.win.k32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
                times = self._times(handle) if handle else None
                if times is None:
                    if handle:
                        self.win.k32.CloseHandle(handle)
                    # Once may be a process that has just exited; still in
                    # the tree at the next sample, it is one we cannot read.
                    if pid in self.failed:
                        self.unreadable.add(pid)
                    self.failed.add(pid)
                    continue
                self.procs[pid] = (handle, times[0], times[1])
                self.names[pid] = process_kind(procs.get(pid, (0, "?"))[1],
                                               self._command_line(handle))
        for pid, (handle, _, _) in self.procs.items():
            times = self._times(handle)
            if times:
                self.cpu[pid] = times[1]
        for pid, threads in parse_process_threads(self._system_processes()).items():
            if pid in pids:
                for tid, created, n in threads:
                    self.threads.setdefault((pid, tid, created), (created, n))
                    self.switches[(pid, tid, created)] = n
        for v6, family in ((False, 2), (True, 23)):  # AF_INET, AF_INET6
            self.tcp |= outbound(parse_socket_table(self._socket_table(False, family), False, v6), pids)
            self.udp |= udp_endpoints(parse_socket_table(self._socket_table(True, family), True, v6), pids)

    def watch(self, seconds):
        """Samples once a second for SECONDS, from the window's start."""
        end = time.monotonic() + seconds
        self.sample()
        while time.monotonic() < end:
            time.sleep(min(1.0, max(end - time.monotonic(), 0)))
            self.sample()

    def result(self):
        """{cpu ms, context switches, TCP connections, UDP endpoints, and
        cpu ms by executable name}."""
        first = {pid: (created, cpu) for pid, (_, created, cpu) in self.procs.items()}
        by_exe = {}
        for pid in first:
            ms = used_since({pid: first[pid]}, self.cpu, self.start) / 10_000
            by_exe[self.names[pid]] = round(by_exe.get(self.names[pid], 0) + ms)
        return {"cpu_ms": used_since(first, self.cpu, self.start) / 10_000, "by_exe": by_exe,
                "switches": used_since(self.threads, self.switches, self.start),
                "tcp": len(self.tcp), "udp": len(self.udp)}

    def close(self):
        for handle, _, _ in self.procs.values():
            self.win.k32.CloseHandle(handle)
        self.procs = {}


# ---------------------------------------------------------------- on-demand measurements

def on_demand_mounts(args, metrics):
    """make_server's mounts for the metrics that need files fetched by
    scripts/bench/fetch-benchmark.sh; ValueError if one is missing."""
    need = {"jetstream": ("--jetstream", args.jetstream, "index.html"),
            "motionmark": ("--motionmark", args.motionmark, "MotionMark/index.html"),
            "video": ("--video", args.video, "clip.webm")}
    mounts = {}
    for metric, (flag, folder, marker) in need.items():
        if metric not in metrics:
            continue
        if not folder or not (Path(folder) / marker).is_file():
            raise ValueError(f"{metric} needs {flag} DIR with {marker} (scripts/bench/fetch-benchmark.sh)")
        hooked = {}
        if metric == "jetstream":
            hooked["index.html"] = inject_hook((Path(folder) / marker).read_text(encoding="utf-8"), JETSTREAM_TAG)
        elif metric == "motionmark":
            html = inject_hook((Path(folder) / marker).read_text(encoding="utf-8"), MOTIONMARK_TAG)
            hooked = {"MotionMark/index.html": html, "MotionMark/": html}
        mounts[{"jetstream": "/js/", "motionmark": "/mm/", "video": "/media/"}[metric]] = (folder, hooked)
    return mounts


class OnDemand:
    """The measurements that run only when --metrics names them; part of
    Bench. Each returns a value, or {row: value} for a group (GROUPS)."""

    idle_seconds = IDLE_SECONDS

    def on_demand(self):
        """{metric: measurement}, in the order they run in a round."""
        return {"warm-startup": self.warm_startup, "tabs": self.tabs, "idle": self.idle_work,
                "video": self.video, "jetstream": self.jetstream, "motionmark": self.motionmark}

    def note(self, entry):
        """Keeps ENTRY for results.json ("on_demand_detail")."""
        self.__dict__.setdefault("detail", []).append(entry)

    def _alive(self, proc, since):
        return lambda: proc.poll() is None or bool(self.win.tree(proc.pid, since))

    def _suite(self, name, page, kind):
        proc, profile, _, since, report = self.launch(name, page, SUITE_TIMEOUT)
        try:
            if report is None:
                raise RuntimeError(f"no result within {SUITE_TIMEOUT} s (exit code {proc.poll()})")
            body = report[1]
            if body.get("error") or not isinstance(body.get("score"), (int, float)):
                raise RuntimeError(f"{kind} failed: {body.get('error', body)}")
            if body.get("visibility") != "visible":
                raise RuntimeError(f"the page was {body.get('visibility')} while {kind} ran")
            self.note({"browser": name, **{k: v for k, v in body.items() if k != "ua"}})
            return float(body["score"])
        finally:
            self.finish(proc, profile, since)

    def jetstream(self, name):
        return self._suite(name, "jetstream.html", "JetStream")

    def motionmark(self, name):
        return self._suite(name, "motionmark.html", "MotionMark")

    def warm_startup(self, name):
        """Cold startup's measure, on a profile that has run once (warm_profile)."""
        profile = self.warm_profile(name, self.warm or WARM_STARTUP_IDLE)
        proc, profile, start, since, report = self.launch(name, "startup.html", STARTUP_TIMEOUT, profile=profile)
        try:
            if report is None:
                raise RuntimeError(f"no report within {STARTUP_TIMEOUT} s (exit code {proc.poll()})")
            return (report[0] - start) * 1000
        finally:
            self.finish(proc, profile, since)

    def open_tab(self, name, profile, url):
        """Opens URL in the browser already running on PROFILE, as another
        program opening a link does: the executable again, with the same
        profile and the URL. It hands the URL to the running browser and
        exits. One URL a time: Firefox opens several in a new window."""
        exe = self.browsers[name]
        if browser_kind(exe) == "chromium":
            cmd = [exe, f"--user-data-dir={profile}", url]
        else:
            cmd = [exe, "-profile", str(profile), url]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60, check=False)

    def tree_mb(self, proc, since):
        """Memory's reading: the median of three tree totals two seconds apart, in MB."""
        readings = []
        for _ in range(3):
            total, each, _ = self.win.tree_memory(proc.pid, since)
            unread = [pid for pid, v in each.items() if v is None]
            if unread:
                raise RuntimeError(f"could not read {len(unread)} of {len(each)} processes")
            readings.append(total)
            time.sleep(2)
        return statistics.median(readings) / (1024 * 1024)

    def tabs(self, name):
        key = f"tabs-{self.count}-{os.urandom(4).hex()}"  # the tabs' BroadcastChannel
        app = lambda i: MEMORY_PAGES[i % len(MEMORY_PAGES)]
        proc, profile, _, since, report = self.launch(name, "tab.html", MEMORY_TIMEOUT, k=key, i=0, p=app(0))
        alive = self._alive(proc, since)

        def loaded(got, i):
            if got is None:
                raise RuntimeError(f"tab {i + 1} did not load within {MEMORY_TIMEOUT} s")
            if got[1].get("history") != 1:
                # Only a tab with one history entry may close itself.
                raise RuntimeError(f"tab {i + 1} has {got[1].get('history')} history entries")

        try:
            loaded(report, 0)
            rows, opened = {}, 1
            for count in TAB_COUNTS:
                while opened < count:
                    token = f"{key}-{opened}"
                    self.open_tab(name, profile, self.url("tab.html", token, k=key, i=opened, p=app(opened)))
                    loaded(self.results.wait(token, MEMORY_TIMEOUT, alive), opened)
                    opened += 1
                time.sleep(self.settle)
                rows[f"tabs-{count}"] = self.tree_mb(proc, since)
            time.sleep(self.idle_seconds)
            rows[TABS_IDLE] = self.tree_mb(proc, since)
            self.open_tab(name, profile, self.url("close.html", f"{key}-close", k=key))
            deadline = time.monotonic() + 60
            closing = [f"{key}-{i}" for i in range(1, opened)] + [f"{key}-close"]
            for t in closing:
                if self.results.wait(t + "-closing", max(deadline - time.monotonic(), 0.1), alive) is None:
                    raise RuntimeError(f"tab {t.rsplit('-', 1)[1]} was not told to close within 60 s")
            time.sleep(5)
            still = [t.rsplit("-", 1)[1] for t in closing if self.results.wait(t + "-open", 0)]
            if still:
                raise RuntimeError(f"{len(still)} tabs did not close: {', '.join(still)}")
            time.sleep(self.settle)
            rows["tabs-closed"] = self.tree_mb(proc, since)
            return rows
        finally:
            self.finish(proc, profile, since)

    def idle_work(self, name):
        """Background work of a browser left on a blank local page: from
        settle seconds after its load event, for idle_seconds."""
        profile = self.warm_profile(name) if self.warm else None
        proc, profile, _, since, report = self.launch(name, "startup.html", STARTUP_TIMEOUT, profile=profile)
        meter = None
        try:
            if report is None:
                raise RuntimeError(f"no report within {STARTUP_TIMEOUT} s (exit code {proc.poll()})")
            time.sleep(self.settle)
            meter = Activity(self.win, proc.pid, since)
            meter.watch(self.idle_seconds)
            if meter.unreadable:
                raise RuntimeError(f"could not read {len(meter.unreadable)} processes")
            r = meter.result()
            self.note({"browser": name, "kind": "idle", "cpu_ms_by_exe": r["by_exe"], "processes": len(meter.procs)})
            return {"idle-cpu": r["cpu_ms"], "idle-switches": r["switches"], "idle-tcp": r["tcp"],
                    "idle-udp": r["udp"]}
        finally:
            if meter:
                meter.close()
            self.finish(proc, profile, since)

    def video(self, name):
        key = f"video-{self.count}-{os.urandom(4).hex()}"
        proc, profile, _, since, report = self.launch(name, "video.html", STARTUP_TIMEOUT, k=key)
        meter = None
        try:
            if report is None:
                last = self.results.wait(key + "-state", 0)
                raise RuntimeError(f"playback did not start within {STARTUP_TIMEOUT} s (exit code {proc.poll()}); "
                                   f"the page's last state: {last and last[1]}")
            body = report[1]
            if body.get("error") or body.get("size") != [1920, 1080] or body.get("visibility") != "visible":
                raise RuntimeError(f"playback: {body}")
            meter = Activity(self.win, proc.pid, since)
            meter.sample()
            self.results.signal(key + "-go")  # the page counts frames from here
            meter.watch(VIDEO_SECONDS)
            if meter.unreadable:
                raise RuntimeError(f"could not read {len(meter.unreadable)} processes")
            r = meter.result()
            cpu = r["cpu_ms"]
            end = self.results.wait(key, 30, self._alive(proc, since))
            if end is None:
                raise RuntimeError("no frame counts within 30 s of the end")
            q = end[1]
            if q.get("paused") or not q.get("total") or q.get("visibility") != "visible":
                raise RuntimeError(f"playback stopped or was hidden: {q}")
            self.note({"browser": name, "kind": "video", "cpu_ms_by_exe": r["by_exe"], **q})
            return {"video-cpu": cpu, "video-dropped": q["dropped"]}
        finally:
            if meter:
                meter.close()
            self.finish(proc, profile, since)


# ---------------------------------------------------------------- Marionette

# Run in the browser's chrome context by --procinfo, after the memory
# readings: Firefox's own view of its processes (ChromeUtils.requestProcInfo,
# dom/chrome-webidl/ChromeUtils.webidl), the about:memory reports of every
# process (nsIMemoryReporterManager.getReports, xpcom/base/nsIMemoryReporter.idl)
# summed by path, a few preferences and the active add-ons. The reports'
# URLs stay in (anonymize false): they are the benchmark's own local pages.
PROCINFO_PREFS = [
    "dom.ipc.processCount",
    "dom.ipc.processCount.webIsolated",
    "dom.ipc.processPrelaunch.enabled",
    "fission.autostart",
    "fission.webContentIsolationStrategy",
    "browser.newtab.preload",
    "privacy.fingerprintingProtection",
    "privacy.resistFingerprinting",
    "browser.contentblocking.category",
    "privacy.trackingprotection.enabled",
    "datareporting.healthreport.uploadEnabled",
    "network.trr.mode",
    "extensions.installDistroAddons",
]

PROCINFO_SCRIPT = """
const done = arguments[arguments.length - 1];
const prefNames = arguments[0];
(async () => {
  const info = await ChromeUtils.requestProcInfo();
  const procs = [{pid: info.pid, type: info.type, memory: info.memory, origin: "", windows: []}];
  for (const c of info.children) {
    procs.push({pid: c.pid, type: c.type, memory: c.memory, origin: c.origin,
                windows: c.windows.map(w => w.documentURI ? w.documentURI.spec : "")});
  }
  // About:memory's numbers, per process: the explicit total, and explicit
  // split by its second path segment (by its third under window-objects,
  // which names the top document).
  const reports = {};
  const mgr = Cc["@mozilla.org/memory-reporter-manager;1"].getService(Ci.nsIMemoryReporterManager);
  await new Promise(resolve => {
    mgr.getReports((process, path, kind, units, amount) => {
      if (units != Ci.nsIMemoryReporter.UNITS_BYTES) return;
      const m = /\\(pid (\\d+)\\)/.exec(process);
      const pid = m ? Number(m[1]) : info.pid;
      const r = reports[pid] || (reports[pid] = {explicit: 0, buckets: {}, other: {}});
      if (path.startsWith("explicit/")) {
        r.explicit += amount;
        const parts = path.split("/");
        const key = parts.slice(0, parts[1] == "window-objects" ? 3 : 2).join("/").replace(/, id=.*$/, ")");
        r.buckets[key] = (r.buckets[key] || 0) + amount;
      } else if (["resident", "resident-unique", "private", "heap-allocated"].includes(path)) {
        r.other[path] = amount;
      }
    }, null, resolve, null, false);
  });
  const prefs = {};
  for (const name of prefNames) {
    const t = Services.prefs.getPrefType(name);
    prefs[name] = t == Services.prefs.PREF_STRING ? Services.prefs.getStringPref(name)
      : t == Services.prefs.PREF_INT ? Services.prefs.getIntPref(name)
      : t == Services.prefs.PREF_BOOL ? Services.prefs.getBoolPref(name) : null;
  }
  const {AddonManager} = ChromeUtils.importESModule("resource://gre/modules/AddonManager.sys.mjs");
  const addons = (await AddonManager.getAllAddons()).filter(a => a.isActive)
    .map(a => `${a.id} ${a.version} (${a.type})`);
  return {procs, reports, prefs, addons};
})().then(done, e => done({error: String(e)}));
"""


class Marionette:
    """The smallest Marionette client: one connection, one command at a
    time. Messages are `length:json` (remote/marionette/server.sys.mjs and
    packets.sys.mjs); a command is [0, id, name, params] and its answer
    [1, id, error, result]."""

    def __init__(self, port, timeout=120):
        import socket
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.id = 0
        self.buffer = b""
        self._read()  # the server's hello: applicationType, marionetteProtocol

    def _read(self):
        while b":" not in self.buffer:
            self._fill()
        size, _, rest = self.buffer.partition(b":")
        size = int(size)
        self.buffer = rest
        while len(self.buffer) < size:
            self._fill()
        body, self.buffer = self.buffer[:size], self.buffer[size:]
        return json.loads(body.decode("utf-8"))

    def _fill(self):
        chunk = self.sock.recv(1 << 16)
        if not chunk:
            raise ConnectionError("Marionette closed the connection")
        self.buffer += chunk

    def send(self, name, params=None):
        self.id += 1
        body = json.dumps([0, self.id, name, params or {}]).encode("utf-8")
        self.sock.sendall(str(len(body)).encode() + b":" + body)
        while True:
            msg = self._read()
            if msg[0] == 1 and msg[1] == self.id:
                if msg[2]:
                    raise RuntimeError(f"{name}: {msg[2]}")
                return msg[3]

    def close(self):
        self.sock.close()


def procinfo(profile, timeout=60):
    """PROCINFO_SCRIPT's result from the browser using PROFILE, which was
    started with -marionette and marionette.port 0: Marionette then writes
    the port it chose to MarionetteActivePort in the profile
    (remote/components/Marionette.sys.mjs)."""
    port_file = Path(profile) / "MarionetteActivePort"
    deadline = time.monotonic() + timeout
    while not port_file.is_file() or not port_file.read_text().strip():
        if time.monotonic() > deadline:
            raise RuntimeError("Marionette did not start")
        time.sleep(0.5)
    client = Marionette(int(port_file.read_text().strip()))
    try:
        client.send("WebDriver:NewSession", {"capabilities": {"alwaysMatch": {"timeouts": {"script": 120000}}}})
        client.send("Marionette:SetContext", {"value": "chrome"})
        result = client.send("WebDriver:ExecuteAsyncScript",
                             {"script": PROCINFO_SCRIPT, "args": [PROCINFO_PREFS]})["value"]
    finally:
        client.close()
    if not isinstance(result, dict) or result.get("error"):
        raise RuntimeError(f"procinfo script failed: {result}")
    return result


# ---------------------------------------------------------------- variants

UBO_ID = "uBlock0@raymondhill.net"
MODS = ("no-ubo", "ubo", "ubo-default-lists", "no-policies", "no-cfg", "matched")

# The `matched` change: one set of settings for every Firefox-family browser
# (docs/BENCHMARKS.md, "Matched settings", gives the reason for each). It
# implies `ubo`. Policies are merged into the browser's own policies.json.
# The Preferences policy sets its two on the default branch and locks them
# (Policies.sys.mjs:2959-2964, :3021-3022): a locked pref reads its default
# (Preferences.cpp:1291), so this wins over LibreWolf's
# pref("browser.contentblocking.category", "strict"), a user value its .cfg
# writes after user.js is read (Preferences.cpp:5069, :5080;
# nsReadConfig.cpp:80-81), and over ContentBlockingPrefs clearing the user
# value of privacy.fingerprintingProtection when it applies the "standard"
# category (ContentBlockingPrefs.sys.mjs:297, :448-450).
MATCHED_POLICIES = {
    "DisableTelemetry": True,
    "FirefoxHome": {"SponsoredTopSites": False, "SponsoredStories": False, "Stories": False},
    "Preferences": {
        "browser.contentblocking.category": {"Value": "standard", "Status": "locked"},
        "privacy.fingerprintingProtection": {"Value": False, "Status": "locked"},
    },
}
# Not allowed in the Preferences policy (Policies.sys.mjs, Preferences,
# allowedPrefixes), and set with defaultPref() or not at all by each browser,
# so a user.js line decides them.
# media.autoplay.default: Firefox's default, 1, lets a muted video play
# (StaticPrefList.yaml:12595-12600); LibreWolf's defaultPref sets 5, which
# blocks every page-started playback (librewolf.cfg:489 in 161.0.1-1).
MATCHED_PREFS = ("pref:privacy.resistFingerprinting=false", "pref:browser.topsites.contile.enabled=false",
                 "pref:media.autoplay.default=1")
SETTINGS = ("own", "matched", "both")
# Runs that may give no result without failing the job: (metric, base
# browser) -> (text every error of the run must contain, reason). Only a
# browser measured as its base with no changes is covered. On its own
# defaults LibreWolf has Resist Fingerprinting on, whose clock is 16.667 ms
# (nsRFPService.cpp:538, :553-561): Speedometer can then measure a suite as
# 0 ms and stop with "Got invalid 0-time total". Its media.autoplay.default
# of 5 refuses the video page's play(). A hang or any other error still
# fails the job. A group (GROUPS) is named by the metric, not its rows.
MAY_FAIL = {("speedometer", "LibreWolf"): (
    "0-time total", "LibreWolf's own defaults turn on Resist Fingerprinting, whose 16.667 ms clock "
    "makes Speedometer measure a suite as 0 ms and stop (docs/BENCHMARKS.md, Noise and limits)"),
    ("video", "LibreWolf"): (
    "play() refused: NotAllowedError", "LibreWolf's own defaults block every page-started playback "
    "(media.autoplay.default 5); the matched copy allows it (docs/BENCHMARKS.md, Video)")}


def sample_rows(metrics, names):
    """run()'s empty samples: {row: {browser: []}} for every row the chosen
    METRICS record (a group's rows, or the metric's own)."""
    return {row: {n: [] for n in names} for m in metrics for row in GROUPS.get(m, [m])}


def record(samples, metric, name, value):
    """Add one run's VALUE for NAME to SAMPLES: a number for METRIC's own
    row, or {row: number} for a group's rows. Returns the rows recorded."""
    values = value if isinstance(value, dict) else {metric: value}
    for row, v in values.items():
        samples[row][name].append(v)
    return values


def missing_results(samples, errors, specs):
    """(failing, allowed): "metric browser" with no result at all, split by
    MAY_FAIL. ERRORS are run()'s "metric browser: message" lines; SPECS maps
    each browser to (base, changes)."""
    failing, allowed = [], []
    for m, per in samples.items():
        group = next((g for g, rows in GROUPS.items() if m in rows), m)
        for n, v in per.items():
            if v:
                continue
            base, mods = specs.get(n, (n, []))
            rule = MAY_FAIL.get((group, base))
            own = [e for e in errors if e.startswith(f"{group} {n}: ")]
            if rule and not mods and own and all(rule[0] in e for e in own):
                allowed.append(f"{m} {n}: {rule[1]}")
            else:
                failing.append(f"{m} {n}")
    return failing, allowed


def parse_spec(spec, bases):
    """A browser to measure: a base name given with --browser, or
    NAME=BASE+MOD+MOD..., a copy of BASE changed by each MOD:

      no-ubo             without the bundled uBlock Origin: its file in
                         distribution/extensions/ and its policies removed
      ubo                with Glyph's uBlock Origin file and Glyph's policies
                         for it (its filter lists, its toolbar place)
      ubo-default-lists  without Glyph's filter-list policy, so uBlock Origin
                         uses its own default lists
      no-policies        without distribution/policies.json
      no-cfg             without glyph.cfg and the file that loads it
      matched            the matched settings (MATCHED_POLICIES, MATCHED_PREFS)
                         and `ubo`
      pref:NAME=VALUE    a user preference in the profile's user.js

    Returns (name, base, mods)."""
    spec = spec.strip()
    name, sep, rest = spec.partition("=")
    name = name.strip()
    if not sep:
        if name not in bases:
            raise ValueError(f"{spec!r}: no browser called {name!r} (have {', '.join(bases)})")
        return name, name, []
    base, *mods = [m.strip() for m in rest.split("+")]
    if not name or not re.fullmatch(r"[A-Za-z0-9 ._()-]+", name):
        raise ValueError(f"{spec!r}: a name is letters, digits, spaces and ._()-")
    if base not in bases:
        raise ValueError(f"{spec!r}: no browser called {base!r} (have {', '.join(bases)})")
    for m in mods:
        if m.startswith("pref:"):
            if not re.fullmatch(r"pref:[A-Za-z0-9._-]+=[^\"\\\n]*", m):
                raise ValueError(f"{spec!r}: {m!r} is not pref:NAME=VALUE")
        elif m not in MODS:
            raise ValueError(f"{spec!r}: unknown change {m!r} (have {', '.join(MODS)}, pref:NAME=VALUE)")
    return name, base, mods


def pref_line(mod):
    """user.js line for pref:NAME=VALUE; true, false and whole numbers are
    taken as such, anything else as a string."""
    name, _, value = mod[len("pref:"):].partition("=")
    if value in ("true", "false") or re.fullmatch(r"-?\d+", value):
        literal = value
    else:
        literal = json.dumps(value)
    return f'user_pref("{name}", {literal});\n'


def expand_settings(specs, settings, kinds):
    """The browsers for a settings pass: SPECS as given ("own"), a "NAME
    matched" copy of each Firefox-family one with the `matched` change
    ("matched"; Chrome is left out), or both. KINDS maps a base browser to
    "gecko" or "chromium"."""
    if settings not in SETTINGS:
        raise ValueError(f"settings {settings!r}: want one of {', '.join(SETTINGS)}")
    matched = [(f"{n} matched", b, [*m, "matched"]) for n, b, m in specs
               if kinds[b] == "gecko" and "matched" not in m]
    return {"own": specs, "matched": matched, "both": specs + matched}[settings]


def prepare_variant(name, exe, mods, glyph_exe, work):
    """A copy of EXE's folder changed by MODS; returns (exe, user.js lines).
    GLYPH_EXE is where the `ubo` change takes uBlock Origin from."""
    if "matched" in mods:
        mods = [*mods, *MATCHED_PREFS]
        if "ubo" not in mods:
            mods.insert(mods.index("matched"), "ubo")
    folder_mods = [m for m in mods if not m.startswith("pref:")]
    prefs = "".join(pref_line(m) for m in mods if m.startswith("pref:"))
    if not folder_mods:
        return exe, prefs
    if browser_kind(exe) != "gecko":
        raise ValueError(f"{name}: {', '.join(folder_mods)} apply to Firefox-family browsers only")
    src = Path(exe).parent
    dest = Path(work) / ("install-" + re.sub(r"[^A-Za-z0-9]+", "-", name))
    shutil.copytree(src, dest)
    dist = dest / "distribution"
    policies_file = dist / "policies.json"
    policies = json.loads(policies_file.read_text(encoding="utf-8")) if policies_file.is_file() else {"policies": {}}
    p = policies.setdefault("policies", {})
    for m in folder_mods:
        if m == "no-ubo":
            (dist / "extensions" / f"{UBO_ID}.xpi").unlink(missing_ok=True)
            p.get("3rdparty", {}).get("Extensions", {}).pop(UBO_ID, None)
            # Without the file, the policy's normal_installed would fetch
            # it from addons.mozilla.org (Policies.sys.mjs, ExtensionSettings).
            p.get("ExtensionSettings", {}).pop(UBO_ID, None)
        elif m == "ubo":
            if not glyph_exe:
                raise ValueError(f"{name}: `ubo` needs a browser called Glyph to take uBlock Origin from")
            gdist = Path(glyph_exe).parent / "distribution"
            (dist / "extensions").mkdir(parents=True, exist_ok=True)
            shutil.copy2(gdist / "extensions" / f"{UBO_ID}.xpi", dist / "extensions" / f"{UBO_ID}.xpi")
            gp = json.loads((gdist / "policies.json").read_text(encoding="utf-8"))["policies"]
            if UBO_ID in gp.get("3rdparty", {}).get("Extensions", {}):
                p.setdefault("3rdparty", {}).setdefault("Extensions", {})[UBO_ID] = gp["3rdparty"]["Extensions"][UBO_ID]
            if UBO_ID in gp.get("ExtensionSettings", {}):
                p.setdefault("ExtensionSettings", {})[UBO_ID] = gp["ExtensionSettings"][UBO_ID]
        elif m == "ubo-default-lists":
            p.get("3rdparty", {}).get("Extensions", {}).pop(UBO_ID, None)
        elif m == "no-policies":
            p.clear()
        elif m == "no-cfg":
            (dest / "defaults" / "pref" / "glyph-autoconfig.js").unlink(missing_ok=True)
            (dest / "glyph.cfg").unlink(missing_ok=True)
        elif m == "matched":
            for key, value in MATCHED_POLICIES.items():
                p[key] = {**p.get(key, {}), **value} if isinstance(value, dict) else value
    if p:
        dist.mkdir(exist_ok=True)
        policies_file.write_text(json.dumps(policies, indent=2), encoding="utf-8")
    else:
        policies_file.unlink(missing_ok=True)
    return str(dest / Path(exe).name), prefs


# ---------------------------------------------------------------- launching

# Written into each new Firefox-family profile, Glyph's, Firefox's and
# LibreWolf's alike. Both only stop official Firefox from opening its data-reporting notice tab
# or terms-of-use dialog on a new profile (TelemetryReportingPolicy.sys.mjs,
# _shouldNotifyDataReportingPolicy and _shouldShowTOU), which would load a
# page from the internet in the middle of a measurement. Glyph shows neither:
# its glyph.cfg locks datareporting.policy.dataSubmissionEnabled off, which the
# notice checks (TelemetryReportingPolicy.sys.mjs:866), and it is not built as
# MOZILLA_OFFICIAL, so termsofuse.bypassNotification defaults to true
# (firefox.js:1989-1993). LibreWolf's librewolf.cfg locks both to true (lines
# 658 and 666 of the 161.0.1-1 Windows build's copy), so they change nothing
# there.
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


class Bench(OnDemand):
    def __init__(self, browsers, speedometer_dir, work, iterations, prefs=None, settle=MEMORY_SETTLE,
                 warm=0, with_procinfo=False, mounts=None):
        self.browsers = browsers  # {name: exe}
        self.prefs = prefs or {}  # {name: extra user.js lines}
        self.work = Path(work)
        self.iterations = iterations
        self.settle = settle
        self.warm = warm
        self.with_procinfo = with_procinfo
        self.results = Results()
        self.server = make_server(speedometer_dir, self.results, mounts)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.win = Win32()
        self.count = 0
        self.observed = {}  # name: last report with window sizes
        self.details = []  # one per memory sample: its processes

    def url(self, page, token, **extra):
        q = urllib.parse.urlencode({"t": token, **extra})
        return f"http://127.0.0.1:{self.port}/bench/{page}?{q}"

    def new_profile(self, name):
        self.count += 1
        profile = self.work / f"profile-{self.count}-{os.urandom(4).hex()}"
        profile.mkdir(parents=True)
        if browser_kind(self.browsers[name]) == "gecko":
            (profile / "user.js").write_text(USER_JS + self.prefs.get(name, ""), encoding="utf-8")
        return profile

    def launch(self, name, page, timeout, profile=None, marionette=False, **extra):
        """Start NAME on PAGE, with PROFILE or a fresh one; returns (process,
        profile, start time, launch time for Win32.tree, report or None). The
        caller must call finish()."""
        token = f"{self.count}-{os.urandom(4).hex()}"
        profile = profile or self.new_profile(name)
        exe = self.browsers[name]
        cmd = command(exe, profile, self.url(page, token, **extra))
        env = None
        if marionette:
            # Marionette on a port of its choosing, without its automation
            # preferences (remote.prefs.recommended, all.js; applyPreferences
            # in remote/shared/RecommendedPreferences.sys.mjs), and allowed
            # into the chrome context (MOZ_REMOTE_ALLOW_SYSTEM_ACCESS,
            # remote/components/RemoteAgent.sys.mjs).
            with open(profile / "user.js", "a", encoding="utf-8") as f:
                f.write('user_pref("marionette.port", 0);\nuser_pref("remote.prefs.recommended", false);\n')
            cmd.insert(1, "-marionette")
            env = dict(os.environ, MOZ_REMOTE_ALLOW_SYSTEM_ACCESS="1")
        since = self.win.now()
        start = time.perf_counter()
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
        # Stop waiting once nothing of the browser is left running.
        report = self.results.wait(
            token, timeout, alive=lambda: proc.poll() is None or bool(self.win.tree(proc.pid, since)))
        return proc, profile, start, since, report

    def finish(self, proc, profile, since, keep=False):
        self.win.kill_tree(proc.pid, since)
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            pass
        for _ in range(0 if keep else 10):
            try:
                shutil.rmtree(profile)
                break
            except OSError:
                time.sleep(1)

    def startup(self, name):
        proc, profile, start, since, report = self.launch(name, "startup.html", STARTUP_TIMEOUT)
        try:
            if report is None:
                raise RuntimeError(f"no report within {STARTUP_TIMEOUT} s (exit code {proc.poll()})")
            arrived, body = report
            self.observed[name] = body
            return (arrived - start) * 1000
        finally:
            self.finish(proc, profile, since)

    def warm_profile(self, name, seconds=None):
        """A profile that has been used once: the browser is started on it,
        left alone for self.warm seconds (first-run work, uBlock Origin's
        first filter-list compile and the cache it saves) and closed as a
        user closes it, by its window's close button."""
        proc, profile, _, since, report = self.launch(name, "startup.html", STARTUP_TIMEOUT)
        try:
            if report is None:
                raise RuntimeError(f"warm-up: no report within {STARTUP_TIMEOUT} s")
            time.sleep(self.warm if seconds is None else seconds)
            if not self.win.close_windows(self.win.tree(proc.pid, since)):
                raise RuntimeError("warm-up: no window to close")
            try:
                proc.wait(timeout=60)
            except subprocess.TimeoutExpired:
                raise RuntimeError("warm-up: the browser did not exit within 60 s of closing its window")
            return profile
        except BaseException:
            self.finish(proc, profile, since)
            raise
        finally:
            self.finish(proc, profile, since, keep=True)

    def memory(self, name):
        profile = self.warm_profile(name) if self.warm else None
        gecko = browser_kind(self.browsers[name]) == "gecko"
        marionette = self.with_procinfo and gecko
        proc, profile, _, since, report = self.launch(name, "memory.html", MEMORY_TIMEOUT, profile=profile,
                                                      marionette=marionette)
        try:
            if report is None:
                raise RuntimeError(f"pages did not load within {MEMORY_TIMEOUT} s (exit code {proc.poll()})")
            time.sleep(self.settle)
            samples, per_pid, names = [], {}, {}
            for _ in range(3):
                total, each, names = self.win.tree_memory(proc.pid, since)
                unread = [pid for pid, v in each.items() if v is None]
                if unread:
                    raise RuntimeError(f"could not read {len(unread)} of {len(each)} processes")
                samples.append(total)
                for pid, v in each.items():
                    per_pid.setdefault(pid, []).append(v)
                time.sleep(2)
            value = statistics.median(samples) / (1024 * 1024)
            detail = {"browser": name, "total_mb": value, "processes": {
                str(pid): {"exe": names.get(pid), "pws_mb": statistics.median(v) / (1024 * 1024)}
                for pid, v in per_pid.items()}}
            if marionette:
                try:
                    info = procinfo(profile)
                    detail.update(prefs=info["prefs"], addons=info["addons"])
                    for p in info["procs"]:
                        entry = detail["processes"].setdefault(str(p["pid"]), {"exe": None, "pws_mb": None})
                        entry.update(type=p["type"], origin=p["origin"], windows=p["windows"],
                                     commit_mb=p["memory"] / (1024 * 1024))
                    for pid, r in info["reports"].items():
                        entry = detail["processes"].setdefault(str(pid), {"exe": None, "pws_mb": None})
                        entry["explicit_mb"] = r["explicit"] / (1024 * 1024)
                        entry["other_mb"] = {k: v / (1024 * 1024) for k, v in r["other"].items()}
                        entry["buckets_mb"] = {k: round(v / (1024 * 1024), 2) for k, v in
                                               sorted(r["buckets"].items(), key=lambda kv: -kv[1])
                                               if v >= 512 * 1024}
                except Exception as e:  # noqa: BLE001 - the total stands without the breakdown
                    detail["procinfo_error"] = str(e)
            self.details.append(detail)
            return value
        finally:
            self.finish(proc, profile, since)

    def speedometer(self, name):
        proc, profile, _, since, report = self.launch(name, "speedometer.html", SPEEDOMETER_TIMEOUT,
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
            self.finish(proc, profile, since)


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


def save_partial(path, data, bench, done):
    """Write the samples so far to PATH, marked "partial": DONE."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = {**data, "partial": done, "on_demand_detail": bench.__dict__.get("detail", [])}
    out.write_text(json.dumps(partial, indent=2) + "\n", encoding="utf-8")


def run(args):
    if os.name != "nt":
        sys.exit("bench.py run: Windows only")
    bases = {}
    for item in args.browser:
        name, sep, exe = item.partition("=")
        if not sep or not name or not Path(exe).is_file():
            sys.exit(f"--browser {item}: want NAME=PATH to an existing executable")
        bases[name] = str(Path(exe).resolve())
    speedometer = Path(args.speedometer)
    if not (speedometer / "index.html").is_file():
        sys.exit(f"{speedometer}: no Speedometer index.html")
    metrics = [m.strip() for m in args.metrics.split(",") if m.strip()]
    if not metrics or any(m not in SELECTABLE for m in metrics):
        sys.exit(f"--metrics {args.metrics}: want a comma-separated list of {', '.join(SELECTABLE)}")
    try:
        mounts = on_demand_mounts(args, metrics)
    except ValueError as e:
        sys.exit(str(e))
    try:
        specs = [parse_spec(s, bases) for s in (args.measure or ";".join(bases)).split(";") if s.strip()]
    except ValueError as e:
        sys.exit(f"--measure: {e}")
    try:
        specs = expand_settings(specs, args.settings, {b: browser_kind(e) for b, e in bases.items()})
    except ValueError as e:
        sys.exit(f"--settings: {e}")
    if len({n for n, _, _ in specs}) != len(specs):
        sys.exit("--measure: each browser needs its own name")

    work = Path(tempfile.mkdtemp(prefix="glyph-bench-"))
    browsers, prefs, changes = {}, {}, {}
    for name, base, mods in specs:
        try:
            browsers[name], prefs[name] = prepare_variant(name, bases[base], mods, bases.get("Glyph"), work)
        except (ValueError, OSError) as e:
            sys.exit(f"--measure {name}: {e}")
        changes[name] = f"{base}" + "".join(f" + {m}" for m in mods)

    data = {
        "schema": 1,
        "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": args.source,
        "runner": runner_info(),
        "settings": {"rounds": args.rounds, "metrics": ",".join(metrics),
                     "startup runs per round": args.startup_runs,
                     "Speedometer iterations": args.iterations, "window": f"{WINDOW[0]}x{WINDOW[1]}",
                     "memory settle (s)": args.settle, "warm profile (s)": args.warm,
                     "procinfo": args.procinfo, "settings pass": args.settings},
        "browsers": {},
        "samples": sample_rows(metrics, browsers),
        "durations": {},
        "errors": [],
    }
    for name, exe in browsers.items():
        version = chrome_version(exe) if browser_kind(exe) == "chromium" else ini_version(exe)
        data["browsers"][name] = {"exe": exe, "version": version or "unknown", "changes": changes[name]}

    bench = Bench(browsers, speedometer, work, args.iterations, prefs=prefs, settle=args.settle,
                  warm=args.warm, with_procinfo=args.procinfo, mounts=mounts)
    bench.idle_seconds = data["settings"]["idle (s)"] = args.idle
    names = list(browsers)

    def attempt(metric, name, fn, keep=True):
        label = f"{metric} {name}"
        began = time.monotonic()
        try:
            value = fn(name)
        except Exception as e:  # noqa: BLE001 - every failure is reported, then the run goes on
            data["errors"].append(f"{label}: {e}")
            print(f"  {label}: FAILED {e}", flush=True)
            return
        finally:
            if keep:
                data["durations"].setdefault(metric, {}).setdefault(name, []).append(time.monotonic() - began)
        values = value if isinstance(value, dict) else {metric: value}
        print(f"  {label}: " + ", ".join(f"{k} {v:.2f}" for k, v in values.items()), flush=True)
        if keep:
            record(data["samples"], metric, name, value)

    print("Warm-up: one start of each browser, not counted", flush=True)
    for name in names:
        attempt("warm-up", name, bench.startup, keep=False)
    if data["errors"]:
        data["errors"] = [f"(warm-up) {e}" for e in data["errors"]]

    for r in range(args.rounds):
        order = names[r % len(names):] + names[:r % len(names)]
        print(f"Round {r + 1} of {args.rounds}: {', '.join(order)}", flush=True)
        if "startup" in metrics:
            for name in order:
                for _ in range(args.startup_runs):
                    attempt("startup", name, bench.startup)
        if "memory" in metrics:
            for name in order:
                attempt("memory", name, bench.memory)
        if "speedometer" in metrics:
            for name in order:
                attempt("speedometer", name, bench.speedometer)
        for metric, fn in bench.on_demand().items():
            if metric in metrics:
                for name in order:
                    for _ in range(args.startup_runs if metric == "warm-startup" else 1):
                        attempt(metric, name, fn)
        # After every round, so a run stopped by the job's time limit keeps the
        # rounds it finished (the workflow uploads bench-results/ either way).
        save_partial(args.out, data, bench, f"{r + 1} of {args.rounds} rounds")

    data["window"] = {n: {k: b.get(k) for k in ("inner", "outer", "screen", "dpr", "visibility")}
                      for n, b in bench.observed.items()}
    data["summary"] = {m: {n: summarize(v) for n, v in per.items()} for m, per in data["samples"].items()}
    data["memory_detail"] = bench.details
    data["on_demand_detail"] = bench.__dict__.get("detail", [])
    data["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    bench.server.shutdown()
    shutil.rmtree(work, ignore_errors=True)

    missing, allowed = missing_results(data["samples"], data["errors"], {n: (b, m) for n, b, m in specs})
    data["allowed_no_result"] = allowed
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    summary = markdown_summary(data)
    if data["window"]:
        summary += "\nWindow as each page saw it (inner, outer, screen):\n\n"
        for n, w in data["window"].items():
            summary += f"- {n}: {w.get('inner')}, {w.get('outer')}, {w.get('screen')}\n"
    if allowed:
        summary += "\nAllowed to give no result:\n\n" + "".join(f"- {a}\n" for a in allowed)
    print(summary)
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as f:
            f.write(summary)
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
    # The runner's process 50 was started at time 1 by a process 10 that
    # has long exited; the browser got pid 10 again at time 5.
    procs = {10: (1, "browser"), 11: (10, "content"), 50: (10, "Runner.Listener"), 51: (50, "Runner.Worker")}
    born = {10: 5, 11: 6, 50: 1, 51: 2}.get
    expect(descendants(procs, 10, born, 5) == {10, 11}, f"stale parent id: {descendants(procs, 10, born, 5)}")
    expect(descendants(procs, 10) == {10, 11, 50, 51}, "without times the stale child is (wrongly) taken")
    expect(descendants({10: (1, "old")}, 10, {10: 1}.get, 5) == set(), "a root older than the launch")
    expect(descendants(procs, 10, {10: 5}.get, 5) == {10}, "an unreadable child is left out")
    # The browser restarted itself: main process 11 started 12 and exited.
    procs = {12: (11, "new main"), 13: (12, "content")}
    expect(descendants(procs, 10, {12: 7, 13: 8}.get, 5, known={10: 5, 11: 6}) == {12, 13},
           "followed across a restart")
    # Known process 11 exited and its id went to an unrelated process at
    # time 9, which started 14. 12 is the old 11's child (time 7).
    procs = {11: (1, "unrelated"), 12: (11, "new main"), 14: (11, "unrelated's child")}
    born = {11: 9, 12: 7, 14: 10}.get
    got = descendants(procs, 10, born, 5, known={10: 5, 11: 6})
    expect(got == {12}, f"a reused known id and its new children are left out: {got}")
    expect(descendants(procs, 10, {11: 6, 12: 7, 14: 10}.get, 5, known={10: 5, 11: 6}) == {11, 12, 14},
           "a known process still running is kept")
    unread = set()
    expect(descendants({10: (1, "b"), 11: (10, "c")}, 10, {10: 5}.get, 5, unreadable=unread) == {10}
           and unread == {11}, f"an unreadable child is reported: {unread}")
    expect(descendants(procs, 10, {12: 7, 13: 8}.get, 5) == set(), "lost without the known processes")

    bases = {"Glyph": "g", "Firefox": "f"}
    expect(parse_spec("Glyph", bases) == ("Glyph", "Glyph", []), "plain spec")
    expect(parse_spec("L=Firefox+matched", bases) == ("L", "Firefox", ["matched"]), "matched is a change")
    expect(parse_spec("Firefox uBO=Firefox+ubo+pref:a.b=1", bases) == ("Firefox uBO", "Firefox", ["ubo", "pref:a.b=1"]),
           "variant spec")
    for bad in ("Chrome", "X=Chrome", "X=Glyph+nope", "X=Glyph+pref:a", 'X=Glyph+pref:a="b', "$x=Glyph"):
        try:
            parse_spec(bad, bases)
            failures.append(f"parse_spec accepted {bad!r}")
        except ValueError:
            pass
    expect(pref_line("pref:a.b=true") == 'user_pref("a.b", true);\n', "bool pref")
    expect(pref_line("pref:a.b=-4") == 'user_pref("a.b", -4);\n', "int pref")
    expect(pref_line("pref:a.b=x y") == 'user_pref("a.b", "x y");\n', "string pref")

    details = [{"browser": "G", "processes": {
        "1": {"pws_mb": 100, "type": "browser", "explicit_mb": 50},
        "2": {"pws_mb": 40, "type": "web"}, "3": {"pws_mb": 20, "type": "web"},
        "4": {"pws_mb": None, "type": "gpu"}}}]
    md = "\n".join(memory_breakdown(details))
    expect("| G | browser | 100 | 1 | 50 |" in md and "| G | web | 60 | 2 | 0 |" in md, f"breakdown: {md}")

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

        # Variants: a Glyph-like and a Firefox-like folder.
        g = tmp / "g" / "glyph"
        (g / "distribution" / "extensions").mkdir(parents=True)
        (g / "defaults" / "pref").mkdir(parents=True)
        (g / "glyph.exe").write_text("")
        (g / "glyph.cfg").write_text("")
        (g / "defaults" / "pref" / "glyph-autoconfig.js").write_text("")
        (g / "distribution" / "extensions" / f"{UBO_ID}.xpi").write_text("xpi")
        (g / "distribution" / "policies.json").write_text(json.dumps({"policies": {
            "3rdparty": {"Extensions": {UBO_ID: {"toOverwrite": {"filterLists": ["a"]}}}},
            "DisableTelemetry": True,
            "ExtensionSettings": {"*": {"installation_mode": "allowed"}, UBO_ID: {"installation_mode": "normal_installed"}}}}))
        f = tmp / "f" / "core"
        f.mkdir(parents=True)
        (f / "firefox.exe").write_text("")
        work = tmp / "work"
        work.mkdir()
        exe, prefs = prepare_variant("Glyph", str(g / "glyph.exe"), [], str(g / "glyph.exe"), work)
        expect(exe == str(g / "glyph.exe") and prefs == "", "no change, no copy")
        exe, prefs = prepare_variant("G no", str(g / "glyph.exe"), ["no-ubo", "no-cfg", "pref:x=1"],
                                     str(g / "glyph.exe"), work)
        d = Path(exe).parent
        pol = json.loads((d / "distribution" / "policies.json").read_text())["policies"]
        expect(d != g and not (d / "distribution" / "extensions" / f"{UBO_ID}.xpi").exists()
               and UBO_ID not in pol["ExtensionSettings"] and UBO_ID not in pol["3rdparty"]["Extensions"]
               and pol["DisableTelemetry"] is True, f"no-ubo: {pol}")
        expect(not (d / "glyph.cfg").exists() and not (d / "defaults" / "pref" / "glyph-autoconfig.js").exists(),
               "no-cfg")
        expect(prefs == 'user_pref("x", 1);\n' and (g / "glyph.cfg").exists(), "pref, and the original untouched")
        exe, _ = prepare_variant("F u", str(f / "firefox.exe"), ["ubo"], str(g / "glyph.exe"), work)
        d = Path(exe).parent
        pol = json.loads((d / "distribution" / "policies.json").read_text())["policies"]
        expect((d / "distribution" / "extensions" / f"{UBO_ID}.xpi").read_text() == "xpi"
               and pol == {"3rdparty": {"Extensions": {UBO_ID: {"toOverwrite": {"filterLists": ["a"]}}}},
                           "ExtensionSettings": {UBO_ID: {"installation_mode": "normal_installed"}}},
               f"ubo: {pol}")
        exe, _ = prepare_variant("G d", str(g / "glyph.exe"), ["ubo-default-lists"], str(g / "glyph.exe"), work)
        pol = json.loads((Path(exe).parent / "distribution" / "policies.json").read_text())["policies"]
        expect(UBO_ID not in pol["3rdparty"]["Extensions"] and UBO_ID in pol["ExtensionSettings"], "default lists")
        exe, _ = prepare_variant("G p", str(g / "glyph.exe"), ["no-policies"], str(g / "glyph.exe"), work)
        expect(not (Path(exe).parent / "distribution" / "policies.json").exists(), "no-policies")
        try:
            prepare_variant("C", str(tmp / "chrome.exe"), ["no-ubo"], None, work)
            failures.append("a folder change accepted for Chrome")
        except ValueError:
            pass
        try:
            prepare_variant("C m", str(tmp / "chrome.exe"), ["matched"], None, work)
            failures.append("matched accepted for Chrome")
        except ValueError:
            pass

        # matched: a LibreWolf-like folder with its own policies.
        lw = tmp / "lw" / "LibreWolf"
        (lw / "distribution").mkdir(parents=True)
        (lw / "librewolf.exe").write_text("")
        (lw / "distribution" / "policies.json").write_text(json.dumps({"policies": {
            "DisableTelemetry": True, "HttpsOnlyMode": "enabled",
            "FirefoxHome": {"TopSites": False, "Stories": True},
            "Preferences": {"browser.x": {"Value": 1, "Status": "default"}},
            "ExtensionSettings": {UBO_ID: {"install_url": "https://addons.mozilla.org/u.xpi",
                                           "installation_mode": "normal_installed"}}}}))
        exe, prefs = prepare_variant("L m", str(lw / "librewolf.exe"), ["matched"], str(g / "glyph.exe"), work)
        d = Path(exe).parent
        pol = json.loads((d / "distribution" / "policies.json").read_text())["policies"]
        expect((d / "distribution" / "extensions" / f"{UBO_ID}.xpi").read_text() == "xpi",
               "matched brings Glyph's uBlock Origin")
        expect(pol["ExtensionSettings"][UBO_ID] == {"installation_mode": "normal_installed"}
               and pol["3rdparty"]["Extensions"][UBO_ID] == {"toOverwrite": {"filterLists": ["a"]}},
               f"matched: Glyph's uBlock Origin policies, no download from AMO: {pol}")
        expect(pol["FirefoxHome"] == {"TopSites": False, "Stories": False, "SponsoredTopSites": False,
                                      "SponsoredStories": False}, f"matched FirefoxHome, merged: {pol['FirefoxHome']}")
        expect(pol["Preferences"] == {"browser.x": {"Value": 1, "Status": "default"},
                                      **MATCHED_POLICIES["Preferences"]}, f"matched Preferences: {pol['Preferences']}")
        expect(pol["Preferences"]["browser.contentblocking.category"] == {"Value": "standard", "Status": "locked"}
               and pol["Preferences"]["privacy.fingerprintingProtection"] == {"Value": False, "Status": "locked"},
               "matched locks the category and Fingerprinting Protection")
        expect(pol["DisableTelemetry"] is True and pol["HttpsOnlyMode"] == "enabled", "matched keeps the others")
        expect(prefs == 'user_pref("privacy.resistFingerprinting", false);\n'
                        'user_pref("browser.topsites.contile.enabled", false);\n'
                        'user_pref("media.autoplay.default", 1);\n', f"matched prefs: {prefs!r}")
        exe, _ = prepare_variant("F m", str(f / "firefox.exe"), ["matched"], str(g / "glyph.exe"), work)
        pol = json.loads((Path(exe).parent / "distribution" / "policies.json").read_text())["policies"]
        expect(pol["DisableTelemetry"] is True and pol["FirefoxHome"] == MATCHED_POLICIES["FirefoxHome"]
               and UBO_ID in pol["ExtensionSettings"], f"matched on a folder without policies: {pol}")

        kinds = {"Glyph": "gecko", "Firefox": "gecko", "Chrome": "chromium"}
        specs = [("Glyph", "Glyph", []), ("Chrome", "Chrome", []), ("F p", "Firefox", ["pref:a=1"])]
        expect(expand_settings(specs, "own", kinds) == specs, "own settings: as given")
        got = expand_settings(specs, "matched", kinds)
        expect(got == [("Glyph matched", "Glyph", ["matched"]), ("F p matched", "Firefox", ["pref:a=1", "matched"])],
               f"matched settings, without Chrome: {got}")
        got = expand_settings(specs, "both", kinds)
        expect(got[:3] == specs and [n for n, _, _ in got[3:]] == ["Glyph matched", "F p matched"], f"both: {got}")
        zero = "speedometer LibreWolf: Speedometer failed: Error: Got invalid 0-time total for suite X: 0"
        specs_lw = {"LibreWolf": ("LibreWolf", []), "LibreWolf matched": ("LibreWolf", ["matched"]),
                    "LW rfp": ("LibreWolf", ["pref:a=b"]), "Glyph": ("Glyph", [])}
        reason = MAY_FAIL[("speedometer", "LibreWolf")][1]
        refused = "video LibreWolf: playback: {'error': 'play() refused: NotAllowedError: not allowed'}"
        vreason = MAY_FAIL[("video", "LibreWolf")][1]
        got = missing_results({"video-cpu": {"LibreWolf": [], "LibreWolf matched": []},
                               "video-dropped": {"LibreWolf": [], "LibreWolf matched": []}},
                              [refused, refused.replace("LibreWolf:", "LibreWolf matched:")], specs_lw)
        expect(got == (["video-cpu LibreWolf matched", "video-dropped LibreWolf matched"],
                       [f"video-cpu LibreWolf: {vreason}", f"video-dropped LibreWolf: {vreason}"]),
               f"a refused play() is allowed for LibreWolf's own defaults only, by its group's errors: {got}")
        expect(missing_results({"speedometer": {"LibreWolf": [], "Glyph": [1.0]}}, [zero, zero], specs_lw)
               == ([], ["speedometer LibreWolf: " + reason]),
               "LibreWolf's own-defaults Speedometer may fail with the 0-time error")
        hang = "speedometer LibreWolf: no result within 2400 s (exit code None)"
        expect(missing_results({"speedometer": {"LibreWolf": []}}, [zero, hang], specs_lw)
               == (["speedometer LibreWolf"], []), "a hang among the errors still fails the job")
        expect(missing_results({"speedometer": {"LibreWolf": [], "LibreWolf matched": [1.0]}},
                               [zero, hang.replace("LibreWolf:", "LibreWolf matched:")], specs_lw)
               == ([], ["speedometer LibreWolf: " + reason]), "another browser's errors don't count")
        expect(missing_results({"speedometer": {"LibreWolf": []}}, [], specs_lw)
               == (["speedometer LibreWolf"], []), "no error recorded still fails the job")
        expect(missing_results({"speedometer": {"LW rfp": [], "LibreWolf matched": []}},
                               [zero.replace("LibreWolf:", "LW rfp:"),
                                zero.replace("LibreWolf:", "LibreWolf matched:")], specs_lw)
               == (["speedometer LW rfp", "speedometer LibreWolf matched"], []),
               "a changed copy of LibreWolf is not covered")
        expect(missing_results({"memory": {"LibreWolf": []}}, [zero.replace("speedometer", "memory")], specs_lw)
               == (["memory LibreWolf"], []), "only Speedometer is covered")
        expect(expand_settings([("M", "Glyph", ["matched"])], "both", kinds) == [("M", "Glyph", ["matched"])],
               "a browser already matched is not matched twice")
        try:
            expand_settings(specs, "mine", kinds)
            failures.append("expand_settings accepted 'mine'")
        except ValueError:
            pass

        # Marionette framing, against a fake server.
        import socket
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)

        def fake():
            conn, _ = listener.accept()
            hello = b'{"applicationType":"gecko","marionetteProtocol":3}'
            conn.sendall(str(len(hello)).encode() + b":" + hello)
            buf = b""
            while buf.count(b":") < 1 or len(buf) < int(buf.split(b":")[0]) + len(buf.split(b":")[0]) + 1:
                buf += conn.recv(4096)
            msg = json.loads(buf.split(b":", 1)[1])
            reply = json.dumps([1, msg[1], None, {"value": msg[3]}]).encode()
            # In two pieces, to exercise the reassembly.
            framed = str(len(reply)).encode() + b":" + reply
            conn.sendall(framed[:5])
            time.sleep(0.1)
            conn.sendall(framed[5:])
            conn.close()

        threading.Thread(target=fake, daemon=True).start()
        client = Marionette(listener.getsockname()[1], timeout=10)
        try:
            got = client.send("Echo", {"a": [1, 2]})
            expect(got == {"value": {"a": [1, 2]}}, f"Marionette reply: {got}")
        finally:
            client.close()
            listener.close()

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
            expect(get(RESULT_PATH + "k-go")[0] == 204, "no go before the signal")
            results.signal("k-go")
            expect(get(RESULT_PATH + "k-go")[0] == 200, "go after the signal")
            started = time.monotonic()
            expect(results.wait("other", 30, alive=lambda: False) is None
                   and time.monotonic() - started < 5, "dead browser stops the wait")
        finally:
            server.shutdown()
            server.server_close()

    # ------------------------------------------------ on-demand measurements
    expect(",".join(METRICS) == "startup,memory,speedometer", "the default metric set (--metrics) is unchanged")
    expect(GROUPS["tabs"] == ["tabs-1", "tabs-10", "tabs-30", "tabs-30-idle", "tabs-closed"]
           and all(r in ON_DEMAND_ROWS for r in GROUPS["tabs"]), f"tab rows: {GROUPS['tabs']}")
    rows = sample_rows(["startup", "tabs"], ["Glyph", "Firefox"])
    expect(set(rows) == {"startup", *GROUPS["tabs"]}, f"sample rows: {list(rows)}")
    record(rows, "startup", "Glyph", 900.0)
    record(rows, "tabs", "Glyph", {r: 1.0 for r in GROUPS["tabs"]})
    expect(rows["startup"]["Glyph"] == [900.0] and all(rows[r]["Glyph"] == [1.0] for r in GROUPS["tabs"]),
           f"a dict fills every row of its group: {rows}")
    record(rows, "startup", "Firefox", 800.0)
    record(rows, "tabs", "Firefox", {r: 1.0 for r in GROUPS["tabs"] if r != "tabs-closed"})
    got = missing_results(rows, [], {})
    expect(got == (["tabs-closed Firefox"], []), f"a group with one empty row fails: {got}")
    summary = {"tabs-1": {"G": summarize([200])}, "tabs-30": {"G": summarize([800])},
               "tabs-closed": {"G": summarize([260])}, "tabs-10": {"F": summarize([5])}}
    got = tabs_kept(summary, ["G", "F"])
    expect(got == ["", "- Back at 1 tab, G: +60 MB against its start with 1 tab, +8% of its 30-tab reading."],
           f"tabs kept: {got}")
    expect("tabs" in SELECTABLE and "tabs-1" not in SELECTABLE and "jetstream" in SELECTABLE
           and all(r in ON_DEMAND_ROWS for rows in GROUPS.values() for r in rows), f"selectable: {SELECTABLE}")
    for exe, cmd, want in (
            ("chrome.exe", r'"C:\c\chrome.exe" --user-data-dir=C:\p --no-first-run http://x/', "chrome.exe main"),
            ("chrome.exe", r'"C:\c\chrome.exe" --type=renderer --lang=en', "chrome.exe renderer"),
            ("chrome.exe", r'chrome.exe --type=utility --utility-sub-type=media.mojom.MediaFoundationService --x',
             "chrome.exe utility MediaFoundationService"),
            ("firefox.exe", r'"C:\f\firefox.exe" -contentproc -isForBrowser -prefsHandle 1 {abc} 7 tab',
             "firefox.exe tab"),
            ("glyph.exe", r'"C:\g\glyph.exe" -contentproc {abc} 3 "rdd"', "glyph.exe rdd"),
            ("glyph.exe", r'"C:\g\glyph.exe" -wait-for-browser -profile C:\p http://x/', "glyph.exe main")):
        expect(process_kind(exe, cmd) == want, f"process_kind({cmd!r}) = {process_kind(exe, cmd)!r}")
    with tempfile.TemporaryDirectory() as t:
        bench = type("B", (), {})()
        bench.detail = [{"kind": "video"}]
        save_partial(Path(t) / "r" / "results.json", {"samples": {"jetstream": {"Glyph": [1.5]}}}, bench, "1 of 3 rounds")
        got = json.loads((Path(t) / "r" / "results.json").read_text(encoding="utf-8"))
        expect(got == {"samples": {"jetstream": {"Glyph": [1.5]}}, "partial": "1 of 3 rounds",
                       "on_demand_detail": [{"kind": "video"}]}, f"partial results: {got}")
    expect(used_since({"a": (1, 10), "b": (5, 3), "c": (2, 4)}, {"a": 15, "b": 7}, 3) == 12,
           "used_since: an old process counts from its first sighting, a new one from zero")
    data = {"browsers": {"Glyph": {}, "Firefox": {}}, "runner": {}, "settings": {}, "errors": [],
            "summary": {"tabs-30": {"Glyph": summarize([300]), "Firefox": summarize([200])},
                        "idle-tcp": {"Glyph": summarize([0]), "Firefox": summarize([3])}},
            "durations": {"tabs": {"Glyph": [100, 120, 110], "Firefox": [90]}}}
    md = markdown_summary(data)
    expect("| Private working set, 30 tabs (MB) | Glyph | 300 | 300 | 300 | 0.0% | 1 |" in md, "tabs row")
    expect("| Idle: outbound TCP connections (count) | Firefox | 3 |" in md, "count row")
    expect("Private working set, 30 tabs: Glyph's median is 150.0% of Firefox's" in md, "tabs ratio")
    expect("| tabs | 110 | 90 |" in md, f"durations table: {md}")
    for name in ("jetstream.html", "motionmark.html", "tab.html", "close.html", "video.html"):
        expect("%" not in pages[name].replace("100%", ""), f"{name}: placeholder left")
    expect("/js/index.html?report=true" in pages["jetstream.html"], "JetStream starts itself (report=true)")
    expect(inject_hook("<head></head>", JETSTREAM_TAG) == f"<head>    {JETSTREAM_TAG}\n    </head>", "hook tag")

    for header, size, want in (("bytes=0-9", 100, (0, 9)), ("bytes=90-", 100, (90, 99)),
                               ("bytes=-10", 100, (90, 99)), ("bytes=-500", 100, (0, 99)),
                               ("bytes=50-500", 100, (50, 99)), ("bytes=100-", 100, False),
                               ("bytes=9-1", 100, False), (None, 100, None), ("bytes=-", 100, None),
                               ("bytes=0-1,5-6", 100, None), ("items=0-1", 100, None)):
        expect(byte_range(header, size) == want, f"byte_range({header!r}, {size}) = {byte_range(header, size)}")

    import struct

    def process_entry(pid, threads, last=False):
        """A SYSTEM_PROCESS_INFORMATION entry with its threads."""
        size = SPI["size"] + STI["size"] * len(threads)
        e = bytearray(size)
        struct.pack_into("<II", e, 0, 0 if last else size, len(threads))
        struct.pack_into("<Q", e, SPI["pid"], pid)
        for n, (tid, created, switches) in enumerate(threads):
            t = SPI["size"] + n * STI["size"]
            struct.pack_into("<q", e, t + STI["created"], created)
            struct.pack_into("<Q", e, t + STI["tid"], tid)
            struct.pack_into("<I", e, t + STI["switches"], switches)
        return bytes(e)

    buf = process_entry(0, []) + process_entry(40, [(41, 7, 100), (42, 8, 5)]) + process_entry(50, [(51, 9, 1)], True)
    got = parse_process_threads(buf + b"\0" * 300)
    expect(got == {0: [], 40: [(41, 7, 100), (42, 8, 5)], 50: [(51, 9, 1)]}, f"process threads: {got}")
    try:
        parse_process_threads(process_entry(40, [(41, 7, 100), (42, 8, 5)], True)[:-10])
        failures.append("parse_process_threads read a thread past the end")
    except ValueError:
        pass

    import ipaddress
    v4, v6 = ipaddress.IPv4Address, ipaddress.IPv6Address
    net_port = lambda p: p.to_bytes(2, "big") + b"\0\0"
    rows4 = [(2, "0.0.0.0", 443, "0.0.0.0", 0, 9), (5, "10.0.0.2", 50000, "93.184.216.34", 443, 9),
             (5, "10.0.0.2", 50000, "93.184.216.34", 443, 9), (5, "127.0.0.1", 50001, "127.0.0.1", 8080, 9),
             (5, "10.0.0.2", 50002, "1.1.1.1", 853, 8), (2, "10.0.0.2", 81, "8.8.8.8", 0, 9),
             (12, "10.0.0.2", 50003, "0.0.0.0", 0, 9)]
    tcp4 = struct.pack("<I", len(rows4)) + b"".join(
        struct.pack("<I", st) + v4(la).packed + net_port(lp) + v4(ra).packed + net_port(rp) + struct.pack("<I", pid)
        for st, la, lp, ra, rp, pid in rows4)
    got = parse_socket_table(tcp4, False, False)
    expect(got[1] == (9, 5, v4("10.0.0.2"), 50000, v4("93.184.216.34"), 443), f"tcp4 row: {got[1]}")
    expect(outbound(got, {9}) == {(v4("10.0.0.2"), 50000, v4("93.184.216.34"), 443)},
           f"outbound tcp4: {outbound(got, {9})}")
    rows6 = [("::1", 1, "::1", 2, 5), ("2001:db8::1", 3, "2001:db8::2", 443, 5),
             ("::ffff:127.0.0.1", 4, "::ffff:127.0.0.1", 5, 5), ("::", 80, "::", 0, 2)]
    tcp6 = struct.pack("<I", len(rows6)) + b"".join(
        v6(la).packed + b"\0" * 4 + net_port(lp) + v6(ra).packed + b"\0" * 4 + net_port(rp) + struct.pack("<II", st, 9)
        for la, lp, ra, rp, st in rows6)
    got = parse_socket_table(tcp6, False, True)
    expect(outbound(got, {9}) == {(v6("2001:db8::1"), 3, v6("2001:db8::2"), 443)}, f"outbound tcp6: {got}")
    expect(outbound(got, {8}) == set(), "another process's connections are not counted")
    udp4 = struct.pack("<I", 3) + b"".join(v4(a).packed + net_port(p) + struct.pack("<I", pid) for a, p, pid in
                                           (("0.0.0.0", 5353, 9), ("127.0.0.1", 6000, 9), ("0.0.0.0", 7, 8)))
    got = parse_socket_table(udp4, True, False)
    expect(udp_endpoints(got, {9}) == {(v4("0.0.0.0"), 5353)}, f"udp4: {got}")
    udp6 = struct.pack("<I", 2) + b"".join(v6(a).packed + b"\0" * 4 + net_port(p) + struct.pack("<I", 9)
                                           for a, p in (("::", 5353), ("::1", 1)))
    expect(udp_endpoints(parse_socket_table(udp6, True, True), {9}) == {(v6("::"), 5353)}, "udp6")
    # Python before 3.13 does not see ::ffff:127.0.0.1 as loopback: a stub
    # that does not either checks the IPv4-mapped handling on any Python.
    stub = type("Mapped", (), {"is_loopback": False, "is_unspecified": False,
                               "ipv4_mapped": v4("127.0.0.1")})()
    expect(not off_machine(stub), "an IPv4-mapped loopback address is not off the machine")
    expect(udp_endpoints([(9, None, stub, 1, None, None)], {9}) == set(), "an IPv4-mapped loopback UDP socket")
    try:
        parse_socket_table(tcp4[:-4], False, False)
        failures.append("parse_socket_table read a row past the end")
    except ValueError:
        pass

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        args = argparse.Namespace(jetstream=str(tmp / "js"), motionmark=None, video=str(tmp / "media"))
        try:
            on_demand_mounts(args, ["jetstream"])
            failures.append("on_demand_mounts accepted a JetStream folder without index.html")
        except ValueError:
            pass
        expect(on_demand_mounts(args, ["startup"]) == {}, "no mounts for the default metrics")
        (tmp / "js").mkdir()
        (tmp / "js" / "index.html").write_text("<html><head></head><body>js</body></html>")
        (tmp / "media").mkdir()
        (tmp / "media" / "clip.webm").write_bytes(bytes(range(256)) * 4)
        mounts = on_demand_mounts(args, ["jetstream", "video"])
        expect(sorted(mounts) == ["/js/", "/media/"], f"mounts: {mounts}")
        server = make_server(tmp, Results(), mounts)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            def fetch(path, headers=None):
                try:
                    with urllib.request.urlopen(urllib.request.Request(base + path, headers=headers or {}),
                                                timeout=10) as r:
                        return r.status, r.headers, r.read()
                except urllib.error.HTTPError as e:
                    return e.code, e.headers, b""

            status, _, body = fetch("/js/index.html?report=true")
            expect(status == 200 and JETSTREAM_TAG.encode() in body, "JetStream's index.html is served hooked")
            status, _, body = fetch("/bench/jetstream-hook.js")
            expect(status == 200 and b"reportScoreToRunBenchmarkRunner" in body, "JetStream hook served")
            status, h, body = fetch("/media/clip.webm", {"Range": "bytes=256-259"})
            expect(status == 206 and body == bytes([0, 1, 2, 3]) and h["Content-Range"] == "bytes 256-259/1024",
                   f"range request: {status} {h.get('Content-Range')} {body[:8]}")
            status, h, body = fetch("/media/clip.webm")
            expect(status == 200 and len(body) == 1024 and h["Accept-Ranges"] == "bytes", "whole file")
            status, h, _ = fetch("/media/clip.webm", {"Range": "bytes=5000-"})
            expect(status == 416 and h["Content-Range"] == "bytes */1024", f"unsatisfiable range: {status}")
            status, _, _ = fetch("/media/../js/index.html")
            expect(status == 404, "no path out of a mount")
            status, _, _ = fetch("/media/%2e%2e/js/index.html")
            expect(status == 404, "no encoded path out of a mount")
        finally:
            server.shutdown()
            server.server_close()

    if os.name == "nt":
        # The Win32 side of Activity, on a real process tree: a child that
        # starts a grandchild after the window opens; the grandchild burns
        # 1.5 s of CPU while it holds a connection to a local listener.
        import socket
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        grandchild = ("import socket, time\n"
                      f"s = socket.create_connection(('127.0.0.1', {listener.getsockname()[1]}))\n"
                      "t = time.process_time()\nwhile time.process_time() - t < 1.5: pass\ntime.sleep(1)\n")
        child = f"import subprocess, sys, time\ntime.sleep(1)\nsubprocess.run([sys.executable, '-I', '-c', {grandchild!r}])\n"
        win = Win32()
        since = win.now()
        proc = subprocess.Popen([sys.executable, "-I", "-c", child])
        meter = Activity(win, proc.pid, since)
        seen_row = False
        try:
            while proc.poll() is None:
                meter.sample()
                pids = win.tree(proc.pid, since)
                rows = parse_socket_table(meter._socket_table(False, 2), False, False)
                seen_row |= any(pid in pids and rp == listener.getsockname()[1] for pid, _, _, _, _, rp in rows)
                time.sleep(0.25)
            meter.sample()
            r = meter.result()
        finally:
            meter.close()
            listener.close()
        expect(1300 <= r["cpu_ms"] <= 4000, f"Activity: CPU time of a tree that burnt 1.5 s: {r}")
        print(f"  (Activity on this machine: {r})")
        expect(r["switches"] > 0 and r["tcp"] == 0 and not meter.unreadable, f"Activity: {r}")
        expect(seen_row, "Activity: the grandchild's loopback connection is in the TCP table")
        own = win.k32.OpenProcess(0x1000, False, os.getpid())
        try:
            expect("selftest" in meter._command_line(own), f"command line: {meter._command_line(own)!r}")
        finally:
            win.k32.CloseHandle(own)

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
    r.add_argument("--measure", default="",
                   help="the browsers to measure, separated by ';': names given with --browser, or "
                        "NAME=BASE+CHANGE+... (see parse_spec). Default: every --browser")
    r.add_argument("--settings", default="own", choices=SETTINGS,
                   help="own: each browser as --measure gives it; matched: a copy of each Firefox-family "
                        "browser with the `matched` change instead; both: the two")
    r.add_argument("--metrics", default=",".join(METRICS),
                   help="comma-separated: " + ", ".join(m for m in SELECTABLE if m in METRICS)
                        + "; on demand: " + ", ".join(m for m in SELECTABLE if m not in METRICS))
    r.add_argument("--settle", type=int, default=MEMORY_SETTLE, choices=range(0, 601), metavar="0-600",
                   help="seconds the browser idles after the memory page loads, before the readings")
    r.add_argument("--warm", type=int, default=0, choices=range(0, 601), metavar="0-600",
                   help="memory on a profile used once before: started, left SECONDS, closed. 0: a new profile")
    r.add_argument("--procinfo", action="store_true",
                   help="Firefox-family browsers: start with Marionette and record each process's type and "
                        "about:memory totals (adds Marionette to the measured browser)")
    # On demand, --metrics also takes the measurements below (ON_DEMAND_ROWS, GROUPS).
    r.add_argument("--idle", type=int, default=IDLE_SECONDS, choices=range(10, 1801), metavar="10-1800",
                   help="tabs: seconds idle before the idle reading; idle: seconds measured")
    r.add_argument("--jetstream", help="JetStream checkout (scripts/bench/fetch-benchmark.sh jetstream)")
    r.add_argument("--motionmark", help="MotionMark checkout (scripts/bench/fetch-benchmark.sh motionmark)")
    r.add_argument("--video", help="folder with clip.webm (scripts/bench/fetch-benchmark.sh video)")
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

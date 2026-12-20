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
import collections
import gzip
import hashlib
import http.client
import http.server
import json
import mimetypes
import os
import platform
import re
import shutil
import ssl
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

# The real sites (on demand: --metrics sites; docs/BENCHMARKS.md, "Real
# sites"). Ten, YouTube among them (owner's choice). Measured runs serve each
# from a recording made beforehand by `bench.py record` (SiteProxy, Archive),
# never from the internet. An id is letters only: it is part of the row names.
Site = collections.namedtuple("Site", "id label url")
# reddit.com, nytimes.com and stackoverflow.com, first chosen, answered the
# recording from a GitHub runner with 403 for every browser (run 49267809122):
# espn, guardian and mdn stand in (docs/BENCHMARKS.md, Real sites). YouTube's
# video does not play from a runner: the watch page's player response says
# LOGIN_REQUIRED, "Sign in to confirm you're not a bot", in every browser
# (run 49276587622), so no media is ever requested and none can be replayed.
# The watch page's load is measured, and no site's video is played; the video
# metric (video.html, local) measures playback CPU.
SITES = [
    Site("youtube", "youtube.com watch page", "https://www.youtube.com/watch?v=aqz-KE-bpKQ"),
    Site("wikipedia", "en.wikipedia.org article", "https://en.wikipedia.org/wiki/Web_browser"),
    Site("espn", "espn.com front page", "https://www.espn.com/"),
    Site("amazon", "amazon.com product page", "https://www.amazon.com/dp/0131103628"),
    Site("cnn", "cnn.com front page", "https://www.cnn.com/"),
    Site("guardian", "theguardian.com front page", "https://www.theguardian.com/international"),
    Site("github", "github.com repository page", "https://github.com/python/cpython"),
    Site("mdn", "developer.mozilla.org article", "https://developer.mozilla.org/en-US/docs/Web/JavaScript"),
    Site("bbc", "bbc.com/news", "https://www.bbc.com/news"),
    Site("imdb", "imdb.com title page", "https://www.imdb.com/title/tt0111161/"),
]
SITE_BY_ID = {s.id: s for s in SITES}
SITE_TIMEOUT = 120  # launch to the page's load event, the start page's wait included
RECORD_LINGER = 10  # a recording waits this long after the page settles, for late requests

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
# One row per site and reading; the summary shows them as a table of their own.
SITE_ROWS = {}
for _s in SITES:
    SITE_ROWS.update({
        f"site-{_s.id}-dcl": (f"{_s.label}: DOMContentLoaded", "ms", False),
        f"site-{_s.id}-load": (f"{_s.label}: load event", "ms", False),
        f"site-{_s.id}-lcp": (f"{_s.label}: largest contentful paint", "ms", False),
        f"site-{_s.id}-memory": (f"{_s.label}: private working set after settling", "MB", False),
        f"site-{_s.id}-requests": (f"{_s.label}: requests served", "count", False),
    })
ON_DEMAND_ROWS.update(SITE_ROWS)
ROWS = {**METRICS, **ON_DEMAND_ROWS}

# A metric chosen with --metrics records the rows listed here, or else the
# one row of its own name.
GROUPS = {
    "tabs": [*(f"tabs-{n}" for n in TAB_COUNTS), TABS_IDLE, "tabs-closed"],
    "idle": ["idle-cpu", "idle-switches", "idle-tcp", "idle-udp"],
    "video": ["video-cpu", "video-dropped"],
    "sites": list(SITE_ROWS),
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

# The real sites' start page: like Speedometer's, it lets the new profile's
# start-up work settle, then opens the site (u) in the same tab.
SITE_PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>site</title></head>
<body><p>Opening the site in %SETTLE% seconds.</p>
<script>
const u = new URLSearchParams(location.search).get("u");
setTimeout(() => location.replace(u), %SETTLE% * 1000);
</script></body></html>
"""

# Where a site's page reports, on its own origin, so no browser treats the
# report as a request to another site or to the local machine: the proxy
# answers this path itself, on every host (SiteProxy.beacon). A neutral name,
# as for RESULT_PATH, so uBlock Origin's lists do not block it.
BEACON_PATH = "/__glyph__/r/"

# Put by the proxy into each top-level document of a site it serves, the same
# for every browser (inject_site_script). %B% is BEACON_PATH and the launch's
# token. It reports DOMContentLoaded (-dcl), then once the load event is over
# the navigation timing (PerformanceNavigationTiming: domContentLoadedEventEnd
# and loadEventEnd, milliseconds from the navigation's start) and the latest
# largest-contentful-paint entry (-load); %S% seconds later the
# largest-contentful-paint entry again (-settled), the one the summary uses.
SITE_SCRIPT = """(()=>{const B="%B%",q=(k,b)=>fetch(B+k,{method:"POST",body:JSON.stringify(b),keepalive:true}).catch(()=>0);
let lcp=null;try{new PerformanceObserver(l=>{for(const e of l.getEntries())lcp=e.startTime}).observe({type:"largest-contentful-paint",buffered:true})}catch(e){}
const nav=()=>{const n=performance.getEntriesByType("navigation")[0];return n?{dcl:n.domContentLoadedEventEnd,load:n.loadEventEnd,ttfb:n.responseStart,redirects:n.redirectCount}:null};
addEventListener("DOMContentLoaded",()=>q("-dcl",{}));
addEventListener("load",()=>setTimeout(()=>{
q("-load",{nav:nav(),lcp,title:document.title,url:location.href,visibility:document.visibilityState,ua:navigator.userAgent});
setTimeout(()=>q("-settled",{lcp,resources:performance.getEntriesByType("resource").length}),%S%*1000)},0))})();"""


def site_script(token, settle):
    return SITE_SCRIPT.replace("%B%", BEACON_PATH + token).replace("%S%", str(settle))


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
        "site.html": sub(SITE_PAGE),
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


# ---------------------------------------------------------------- real sites: recording and replay

# Hop-by-hop headers, never passed on (RFC 9110, 7.6.1), and Content-Length,
# which is recomputed for what is sent.
HOP_HEADERS = {"connection", "keep-alive", "proxy-connection", "proxy-authenticate", "proxy-authorization",
               "te", "trailer", "transfer-encoding", "upgrade", "content-length"}
# Response headers the proxy drops from everything it serves, recording or
# replaying, for every browser: they only point the browser at endpoints a
# replay cannot answer (Alt-Svc, NEL, Report-To, Reporting-Endpoints) or send
# reports there without changing what the page does
# (Content-Security-Policy-Report-Only).
DROPPED_HEADERS = {"content-security-policy-report-only", "alt-svc", "nel", "report-to", "reporting-endpoints"}
# Dropped too, only from a document given the script (SiteProxy.serve): its
# policy would refuse the inline script. Every other response keeps its own.
CSP_HEADER = "content-security-policy"
# Never written into a recording: the sites' cookies, which may identify the
# runner's session (the browser still gets them while recording). The
# recording keeps no request headers at all.
UNRECORDED_HEADERS = {"set-cookie", "set-cookie2"}
# The browsers' own services, not the sites: updates, Safe Browsing,
# telemetry, settings sync, captive-portal checks, add-on and component
# downloads, Glyph's DNS over HTTPS and uBlock Origin's filter lists. While
# recording, their requests are passed to them but never written into the
# recording; while replaying, they are refused (403). So a recording holds only
# what the sites' pages load (the hosts seen in run 49276587622's recording on
# every site, from the browsers alone; docs/BENCHMARKS.md, Real sites).
# Refusing them while recording changed how the browsers started: in run
# 49348532601, 5 of LibreWolf's 10 recording loads never got the site's page.
# Exact names, and names ending in SERVICE_SUFFIXES.
SERVICE_HOSTS = {
    # Firefox, Glyph and LibreWolf
    "aus5.mozilla.org", "ads.mozilla.org", "ads-img.mozilla.org", "incoming.telemetry.mozilla.org",
    "archive.mozilla.org", "addons.mozilla.org", "services.addons.mozilla.org",
    "versioncheck-bg.addons.mozilla.org", "content-signature-2.cdn.mozilla.net",
    "firefox-settings-attachments.cdn.mozilla.net", "prod.ohttp-gateway.prod.webservices.mozgcp.net",
    "mozilla-ohttp.fastly-edge.com", "firefox-portal-detection.com", "detectportal.firefox.com",
    "ciscobinary.openh264.org",
    # Chrome
    "update.googleapis.com", "safebrowsing.googleapis.com", "clientservices.googleapis.com",
    "optimizationguide-pa.googleapis.com", "content-autofill.googleapis.com", "www.googleapis.com",
    "clients1.google.com", "clients2.google.com", "clients2.googleusercontent.com", "dl.google.com",
    # Glyph: DNS over HTTPS (settings/glyph.cfg) and uBlock Origin's lists (settings/policies.json)
    "dns.quad9.net", "malware-filter.gitlab.io", "pgl.yoyo.org", "ublockorigin.pages.dev",
    "ublockorigin.github.io", "curbengh.github.io", "publicsuffix.org", "nich1.github.io",
}
SERVICE_SUFFIXES = (".services.mozilla.com", ".gvt1.com")


def is_service_host(netloc):
    """Whether NETLOC (host or host:port) is one of the browsers' own services."""
    host = netloc.rpartition(":")[0] if netloc.count(":") == 1 else netloc
    host = host.lower()
    return host in SERVICE_HOSTS or host.endswith(SERVICE_SUFFIXES)
# A host name the proxy makes a certificate for: letters, digits, dots and
# hyphens, or an IPv4 address.
HOST_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
# Words of a page that stands in for the site: a bot check, a block.
BLOCKED_TITLE = re.compile(r"captcha|robot|are you a human|verify you are|access denied|unusual traffic|"
                           r"just a moment|attention required|security check|request blocked|you have been blocked",
                           re.I)


def inject_site_script(body, encoding, script):
    """(BODY with SCRIPT in a <script> element, None), BODY being an HTML
    document sent with Content-Encoding ENCODING; (BODY, why) when it is left
    alone: an encoding this cannot read (only identity and gzip), or a
    Content-Security-Policy in a <meta> element, which would refuse the
    script and which the proxy does not rewrite. The element goes after a
    <meta charset> found in the first 2048 bytes, so the charset stays where a
    browser's prescan finds it (it reads the first 1024 bytes); else after
    <head>, else after <html>, else after a leading doctype, else first."""
    enc = (encoding or "").strip().lower()
    if enc not in ("", "identity", "gzip", "x-gzip"):
        return body, f"content-encoding {enc}"
    zipped = enc in ("gzip", "x-gzip")
    try:
        raw = gzip.decompress(body) if zipped else body
    except (OSError, EOFError):
        return body, "unreadable gzip"
    if META_CSP.search(raw):
        return body, "a Content-Security-Policy <meta> element"
    m = re.search(rb"<meta[^>]*charset[^>]*>", raw[:2048], re.I)
    if not m:
        m = (re.search(rb"<head(?:\s[^>]*)?>", raw, re.I) or re.search(rb"<html(?:\s[^>]*)?>", raw, re.I)
             or re.match(rb"(?:\xef\xbb\xbf)?\s*<!doctype[^>]*>", raw, re.I) or re.match(rb"\xef\xbb\xbf", raw))
    at = m.end() if m else 0
    out = raw[:at] + b"<script>" + script.encode("utf-8") + b"</script>" + raw[at:]
    return (gzip.compress(out, mtime=0) if zipped else out), None


META_CSP = re.compile(rb"<meta[^>]*http-equiv\s*=\s*[\"']?content-security-policy", re.I)


def served_headers(headers):
    """HEADERS, [(name, value)], without hop-by-hop and dropped ones."""
    return [(k, v) for k, v in headers if k.lower() not in HOP_HEADERS | DROPPED_HEADERS]


def header(headers, name):
    return next((v for k, v in headers if k.lower() == name), None)


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def looks_blocked(info):
    """Why a recording of a site for one browser looks like something other
    than the site (an error, a bot check), or None. A first document with a
    2xx status other than 200 (a bot challenge answers 202) is named even
    when the site's page followed it."""
    if info.get("error"):
        return info["error"]
    status = info.get("document_status")
    if status is None:
        return "no document was served"
    if status >= 400:
        return f"the document's status was {status}"
    if status != 200 and 200 <= status < 300:
        if info.get("title") and info.get("injected"):
            return f"the first document's status was {status} (a challenge page); the site's page followed"
        return f"the first document's status was {status} (a challenge page) and no page followed"
    if BLOCKED_TITLE.search(info.get("title") or ""):
        return f"the page's title is {info.get('title')!r}"
    return None


# The recording's format and procedure: a recording of another version is
# refused (Archive.load). 2: no Set-Cookie, the browsers' services refused,
# no video played.
ARCHIVE_VERSION = 2
ENTRY_KEYS = {"method", "url", "request", "range", "family", "browser", "site", "status", "reason", "headers",
              "body", "size"}


def check_entry(e):
    """Why entry E of archive.json is not one Recorder writes, or None."""
    if not isinstance(e, dict) or set(e) != ENTRY_KEYS:
        return f"keys {sorted(e) if isinstance(e, dict) else type(e).__name__}"
    if not (isinstance(e["body"], str) and re.fullmatch(r"[0-9a-f]{64}", e["body"])):
        return f"body {e['body']!r} is not a SHA-256 (64 lowercase hex digits)"
    if not (isinstance(e["url"], str) and re.match(r"https?://", e["url"])) or not isinstance(e["method"], str):
        return f"method and URL {e['method']!r} {e['url']!r}"
    if e["family"] not in ("gecko", "chromium") or not isinstance(e["status"], int):
        return f"family {e['family']!r}, status {e['status']!r}"
    if not (isinstance(e["headers"], list) and all(isinstance(h, list) and len(h) == 2
                                                   and all(isinstance(x, str) for x in h) for h in e["headers"])):
        return "headers"
    return None


class Recorder:
    """Writes a recording: every response a browser got through the proxy,
    each body once under bodies/<its SHA-256>, and archive.json listing them.
    The SHA-256 of archive.json pins the whole recording (Archive.load)."""

    def __init__(self, folder):
        self.folder = Path(folder)
        (self.folder / "bodies").mkdir(parents=True, exist_ok=False)
        self.entries = []
        self.lock = threading.Lock()

    def add(self, session, method, url, request_body, response):
        body = response["body"]
        digest = sha256_hex(body)
        path = self.folder / "bodies" / digest
        with self.lock:
            if not path.exists():
                path.write_bytes(body)
            self.entries.append({
                "method": method, "url": url,
                "request": sha256_hex(request_body) if request_body else None,
                "range": response.get("range"),
                "family": session["family"], "browser": session["browser"], "site": session["site"],
                "status": response["status"], "reason": response["reason"],
                "headers": [list(h) for h in response["headers"] if h[0].lower() not in UNRECORDED_HEADERS],
                "body": digest, "size": len(body)})

    def save(self, meta):
        """Writes archive.json; returns its SHA-256."""
        with self.lock:
            data = {"version": ARCHIVE_VERSION, **meta, "entries": self.entries}
        raw = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
        (self.folder / "archive.json").write_bytes(raw)
        return sha256_hex(raw)


class Archive:
    """A recording, read back. Load it with load(), which checks it."""

    def __init__(self, folder, data):
        self.folder = Path(folder)
        self.data = data
        self.entries = data["entries"]
        self.by_url, self.by_path, self.hosts = {}, {}, set()
        for i, e in enumerate(self.entries):
            parts = urllib.parse.urlsplit(e["url"])
            self.by_url.setdefault((e["method"], e["url"]), []).append(i)
            self.by_path.setdefault((e["method"], parts.scheme, parts.netloc, parts.path), []).append(i)
            if parts.scheme == "https":
                self.hosts.add(parts.netloc)

    @classmethod
    def load(cls, folder, sha256):
        """The recording in FOLDER, if archive.json has the SHA-256 given and
        every body it lists has its own; ValueError otherwise."""
        folder = Path(folder)
        try:
            raw = (folder / "archive.json").read_bytes()
        except OSError as e:
            raise ValueError(f"{folder}: no archive.json ({e})")
        if not re.fullmatch(r"[0-9a-f]{64}", (sha256 or "").lower()):
            raise ValueError(f"{sha256!r} is not a SHA-256 (64 hex digits)")
        if sha256_hex(raw) != sha256.lower():
            raise ValueError(f"{folder}/archive.json has SHA-256 {sha256_hex(raw)}, not the {sha256.lower()} pinned")
        data = json.loads(raw.decode("utf-8"))
        if data.get("version") != ARCHIVE_VERSION or not isinstance(data.get("entries"), list):
            raise ValueError(f"{folder}/archive.json is not a version {ARCHIVE_VERSION} recording "
                             f"(version {data.get('version')!r}): record the sites again")
        for i, e in enumerate(data["entries"]):
            why = check_entry(e)
            if why:
                raise ValueError(f"{folder}/archive.json entry {i}: {why}")
        for digest in sorted({e["body"] for e in data["entries"]}):
            try:
                got = sha256_hex((folder / "bodies" / digest).read_bytes())
            except OSError:
                raise ValueError(f"body {digest} is missing")
            if got != digest:
                raise ValueError(f"body {digest} has SHA-256 {got}: changed since it was recorded")
        return cls(folder, data)

    def missing_sites(self, sites):
        """The SITES (Site tuples) this recording was not made for, at their URL."""
        have = {(s["id"], s["url"]) for s in self.data.get("sites", [])}
        return [s for s in sites if (s.id, s.url) not in have]

    def body(self, entry):
        return (self.folder / "bodies" / entry["body"]).read_bytes()

    def match(self, method, url, request, family, used, range_=None):
        """The recorded response for a request, or None. The request is
        METHOD and URL, REQUEST the SHA-256 of its body (None for none), RANGE_
        its Range header; FAMILY the browser's ("gecko", "chromium"); USED the
        set of entries served in this launch so far, which this adds to.

        Entries with the same method and URL come first, those with the same
        body and Range among them before others. Without one, the entries with
        the same method, host and path, best first by the query parameters
        they share with the request (a player's session parameters differ
        between runs). Among equals, one recorded for the browser's family,
        then the first not yet served in this launch, in recorded order, so
        repeated requests (polling, a stream's segments) get the recorded
        sequence; once all are served, the last again."""
        pool = self.by_url.get((method, url), [])
        if pool:
            same = [i for i in pool if self.entries[i]["request"] == request
                    and self.entries[i].get("range") == range_]
            pool = same or [i for i in pool if self.entries[i]["request"] == request] or pool
        else:
            parts = urllib.parse.urlsplit(url)
            candidates = self.by_path.get((method, parts.scheme, parts.netloc, parts.path), [])
            if not candidates:
                return None
            want = set(urllib.parse.parse_qsl(parts.query, keep_blank_values=True))

            def score(i):
                have = set(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.entries[i]["url"]).query,
                                                  keep_blank_values=True))
                return (len(want & have) - len(want ^ have) / 1000, self.entries[i]["request"] == request)

            best = max(score(i) for i in candidates)
            pool = [i for i in candidates if score(i) == best]
        pool = [i for i in pool if self.entries[i]["family"] == family] or pool
        for i in pool:
            if i not in used:
                used.add(i)
                return self.entries[i]
        return self.entries[pool[-1]]


class CertAuthority:
    """A certificate authority made for one run with `openssl` (its key never
    leaves FOLDER, a temporary folder), and a TLS server context per host,
    each with its own certificate for that host, signed by it."""

    CONFIG = """[req]
distinguished_name = dn
[dn]
[ca]
basicConstraints = critical,CA:TRUE
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash
[leaf]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature
extendedKeyUsage = serverAuth
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid
subjectAltName = %SAN%
"""

    def __init__(self, folder, openssl="openssl"):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.openssl = openssl
        self.lock = threading.Lock()
        self.contexts = {}
        self.pem = self.folder / "ca.pem"
        (self.folder / "ca.cnf").write_text(self.CONFIG.replace("%SAN%", "DNS:ca.invalid"), encoding="utf-8")
        name = f"/CN={CA_NAME} {os.urandom(4).hex()}"
        self._openssl("req", "-x509", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                      "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-days", "3", "-config", "ca.cnf",
                      "-extensions", "ca", "-subj", name)
        self._openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", "leaf.key")
        out = self._openssl("x509", "-in", "ca.pem", "-noout", "-serial")
        self.serial = out.strip().partition("=")[2]

    def _openssl(self, *args):
        r = subprocess.run([self.openssl, *args], cwd=self.folder, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"openssl {args[0]} failed: {r.stderr.strip()[-500:]}")
        return r.stdout

    def context(self, host):
        """The server context for HOST (a name or IPv4 address, no port)."""
        if not HOST_NAME.fullmatch(host):
            raise ValueError(f"no certificate for {host!r}")
        with self.lock:
            if host in self.contexts:
                return self.contexts[host]
            ip = re.fullmatch(r"\d+\.\d+\.\d+\.\d+", host)
            stem = f"host-{len(self.contexts)}"
            (self.folder / f"{stem}.cnf").write_text(
                self.CONFIG.replace("%SAN%", f"IP:{host}" if ip else f"DNS:{host}"), encoding="utf-8")
            self._openssl("req", "-x509", "-new", "-key", "leaf.key", "-config", f"{stem}.cnf", "-extensions",
                          "leaf", "-CA", "ca.pem", "-CAkey", "ca.key", "-days", "3", "-set_serial",
                          "0x" + os.urandom(8).hex(), "-subj", f"/CN={host}", "-out", f"{stem}.pem")
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(self.folder / f"{stem}.pem", self.folder / "leaf.key")
            ctx.set_alpn_protocols(["http/1.1"])
            self.contexts[host] = ctx
            return ctx


# The subject of every replay authority starts with this, so the workflow's
# always-run clean-up step can find and remove any left behind.
CA_NAME = "Glyph benchmark replay"
# The workflow sets this to a file; trust_ca appends each serial it adds.
CA_LOG = "GLYPH_BENCH_CA_LOG"


def may_trust_ca(env):
    """Whether this machine's Root store may be changed: on a GitHub Actions
    runner only (GITHUB_ACTIONS=true). A person's own PC is never changed;
    doing it there would need a separate, explicit opt-in, which does not
    exist."""
    return env.get("GITHUB_ACTIONS") == "true"


def trust_ca(pem, serial, env=None, run=subprocess.run):
    """Adds the certificate PEM to Windows' machine-wide Root store, where
    Chrome and, with security.enterprise_roots.enabled, the Firefox-family
    browsers find it; returns a function that removes it again. Needs
    administrator rights, which a GitHub runner has. Refuses anywhere but a
    CI runner (may_trust_ca)."""
    env = os.environ if env is None else env
    if not may_trust_ca(env):
        raise RuntimeError("the real sites add a certificate authority to the machine's Root store, "
                           "which bench.py does only on a GitHub Actions runner (docs/BENCHMARKS.md, Real sites)")
    if env.get(CA_LOG):
        with open(env[CA_LOG], "a", encoding="utf-8") as f:
            f.write(serial + "\n")
    r = run(["certutil", "-addstore", "-f", "Root", str(pem)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"certutil -addstore failed: {(r.stdout + r.stderr).strip()[-500:]}")

    def undo():
        r = run(["certutil", "-delstore", "Root", serial], capture_output=True, text=True)
        if r.returncode != 0:
            print(f"certutil -delstore Root {serial} failed; the workflow's clean-up step removes it", file=sys.stderr)

    return undo


def read_request_body(handler):
    """The request's body: by Content-Length, or chunked."""
    if "chunked" in (handler.headers.get("Transfer-Encoding") or "").lower():
        chunks = []
        while True:
            size = int(handler.rfile.readline().split(b";")[0].strip() or b"0", 16)
            if size == 0:
                while handler.rfile.readline() not in (b"\r\n", b"\n", b""):
                    pass
                return b"".join(chunks)
            chunks.append(handler.rfile.read(size))
            handler.rfile.readline()
    length = int(handler.headers.get("Content-Length") or 0)
    return handler.rfile.read(length) if length else b""


class SiteProxy:
    """The HTTP proxy every browser uses for the real sites, on 127.0.0.1.

    It answers CONNECT itself and speaks TLS to the browser with a
    certificate from CA for the host asked for, so it sees each request. With
    RECORDER it fetches each from the site (UPSTREAM, the TLS context for
    that, defaults to the system's) and records the response; with ARCHIVE it
    serves the recorded response and nothing else: a request the recording
    does not have gets 404, and a CONNECT to a host it has nothing for gets
    403, so a replay never reaches the internet. Either way it adds
    SITE_SCRIPT to each top-level document and drops DROPPED_HEADERS.

    One launch at a time: begin() before it, end() after."""

    def __init__(self, results, ca, archive=None, recorder=None, upstream=None, services=None):
        if (archive is None) == (recorder is None):
            raise ValueError("SiteProxy needs an archive (replay) or a recorder (record), not both")
        self.results, self.ca, self.archive, self.recorder = results, ca, archive, recorder
        self.services = services or is_service_host
        self.upstream = upstream or ssl.create_default_context()
        self.lock = threading.Lock()
        self.session = None
        self.server = self._server()
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def begin(self, token, site, family, browser, settle):
        with self.lock:
            self.session = {"token": token, "site": site, "family": family, "browser": browser,
                            "settle": settle, "used": set(), "requests": 0, "bytes": 0, "misses": 0,
                            "missed": [], "refused": [], "unrecorded": [], "document": None,
                            "document_status": None, "injected": 0, "not_injected": []}

    def end(self):
        """The launch's counts: requests served, bytes, misses and the first
        URLs missed, hosts refused, documents given the script, the first
        document's status and the time it was served."""
        with self.lock:
            s, self.session = self.session, None
        if s is None:
            return None
        s.pop("used")
        return s

    def snapshot(self):
        """The counts so far, as end() gives them, without ending the launch."""
        with self.lock:
            s = dict(self.session or {})
        s.pop("used", None)
        return {k: (list(v) if isinstance(v, list) else v) for k, v in s.items()}

    def launch_problem(self):
        """What the proxy saw of a launch whose page gave no load event."""
        s = self.snapshot()
        if s.get("document_status") is None:
            return "no top-level document was served"
        if not s.get("injected"):
            return (f"the first document had status {s['document_status']} and none got the script "
                    f"(a challenge page, or not HTML: {s.get('not_injected')})")
        return "a document got the script, but its load event did not come"

    def progress(self):
        with self.lock:
            s = self.session or {}
            return (f"proxy: {s.get('requests')} requests served, {s.get('misses')} not in the recording, "
                    f"{len(s.get('refused', []))} hosts refused, {s.get('injected')} documents given the script")

    def shutdown(self):
        self.server.shutdown()
        self.server.server_close()

    def allows(self, netloc):
        if self.recorder is not None:
            return True
        return netloc in self.archive.hosts

    # The handlers call these.

    def refuse(self, netloc):
        with self.lock:
            if self.session is not None and netloc not in self.session["refused"]:
                self.session["refused"].append(netloc)

    def handle(self, h, scheme, netloc, target):
        body = read_request_body(h)
        path = urllib.parse.urlsplit(target).path
        if path.startswith(BEACON_PATH):
            return self.beacon(h, path[len(BEACON_PATH):], body)
        url = f"{scheme}://{netloc}{target}"
        document = h.command == "GET" and (h.headers.get("Sec-Fetch-Dest") or "").lower() == "document"
        with self.lock:
            session = self.session
        if session is None:
            return self.reply(h, 503, b"no launch in progress")
        service = self.services(netloc)
        if service and self.recorder is None:
            self.refuse(netloc)
            return self.reply(h, 403, b"a browser service, not the site")
        if self.recorder is not None:
            response = self.fetch(h, scheme, netloc, target, body, document)
            if response is None:
                return self.reply(h, 502, b"the site did not answer")
            if service:
                with self.lock:
                    if netloc not in session["unrecorded"]:
                        session["unrecorded"].append(netloc)
            else:
                self.recorder.add(session, h.command, url, body, response)
        else:
            with self.lock:
                entry = self.archive.match(h.command, url, sha256_hex(body) if body else None, session["family"],
                                           session["used"], h.headers.get("Range"))
            if entry is None:
                with self.lock:
                    session["misses"] += 1
                    if len(session["missed"]) < 20:
                        session["missed"].append(f"{h.command} {url[:300]}")
                return self.reply(h, 404, b"not in the recording")
            response = {"status": entry["status"], "reason": entry["reason"],
                        "headers": [tuple(x) for x in entry["headers"]], "body": self.archive.body(entry)}
        self.serve(h, session, response, document)

    def fetch(self, h, scheme, netloc, target, body, document):
        """The site's response to the browser's request, read in full, or
        None. Asks for gzip at most (identity for a document), so the proxy
        can read any document it adds the script to."""
        host, _, port = netloc.partition(":")
        headers = [(k, v) for k, v in h.headers.items() if k.lower() not in HOP_HEADERS | {"accept-encoding"}]
        headers.append(("Accept-Encoding", "identity" if document else "gzip"))
        if body or h.command in ("POST", "PUT", "PATCH"):
            headers.append(("Content-Length", str(len(body))))
        for attempt in (0, 1):
            conn = getattr(h, "upstream", None)
            try:
                if conn is None:
                    conn = (http.client.HTTPSConnection(host, int(port or 443), context=self.upstream, timeout=30)
                            if scheme == "https" else http.client.HTTPConnection(host, int(port or 80), timeout=30))
                    h.upstream = conn
                conn.putrequest(h.command, target, skip_host=True, skip_accept_encoding=True)
                for k, v in headers:
                    conn.putheader(k, v)
                conn.endheaders(body or None)
                r = conn.getresponse()
                data = r.read()
                break
            except (http.client.HTTPException, OSError):
                conn.close()
                h.upstream = None
                if attempt:
                    return None
        if r.will_close:
            conn.close()
            h.upstream = None
        return {"status": r.status, "reason": r.reason, "headers": [(k, v) for k, v in r.getheaders()
                                                                     if k.lower() not in HOP_HEADERS],
                "body": data, "range": h.headers.get("Range")}

    def serve(self, h, session, response, document):
        headers = served_headers(response["headers"])
        body = response["body"]
        status = response["status"]
        # Only a top-level document with status 200 is given the script: a
        # challenge page (202) or a redirect is served as recorded.
        if (document and status == 200
                and (header(headers, "content-type") or "").lower().startswith("text/html")):
            body, why = inject_site_script(body, header(headers, "content-encoding"),
                                           site_script(session["token"], session["settle"]))
            with self.lock:
                if why is None:
                    session["injected"] += 1
                    if session["document"] is None:
                        session["document"] = time.perf_counter()
                elif len(session["not_injected"]) < 5:
                    session["not_injected"].append(why)
            if why is None:
                headers = [(k, v) for k, v in headers if k.lower() != CSP_HEADER]
        if document:
            with self.lock:
                if session["document_status"] is None:
                    session["document_status"] = status
        h.send_response_only(status, response["reason"] or None)
        for k, v in headers:
            h.send_header(k, v)
        bodiless = status in (204, 304) or status < 200
        if not bodiless:
            h.send_header("Content-Length", str(len(body)))
        h.end_headers()
        if h.command != "HEAD" and not bodiless:
            h.wfile.write(body)
        with self.lock:
            session["requests"] += 1
            session["bytes"] += len(body)

    def beacon(self, h, token, body):
        """A site page's report (POST)."""
        if h.command != "POST":
            return self.reply(h, 405, b"POST only")
        try:
            report = json.loads(body.decode("utf-8") or "{}")
        except ValueError:
            report = {"error": "unreadable report"}
        self.results.add(token, report)
        return self.reply(h, 204)

    @staticmethod
    def reply(h, status, body=b""):
        h.send_response_only(status)
        h.send_header("Content-Type", "text/plain; charset=utf-8")
        h.send_header("Cache-Control", "no-store")
        if status != 204:
            h.send_header("Content-Length", str(len(body)))
        h.end_headers()
        if h.command != "HEAD" and status != 204:
            h.wfile.write(body)

    def _server(self):
        proxy = self

        class Tunnel(http.server.BaseHTTPRequestHandler):
            """The requests inside one CONNECT, after TLS."""
            protocol_version = "HTTP/1.1"
            timeout = 120  # an idle tunnel is closed after this

            def __init__(self, request, client_address, server, netloc):
                self.netloc = netloc
                self.upstream = None
                super().__init__(request, client_address, server)

            def log_message(self, *args):
                pass

            def any(self):
                proxy.handle(self, "https", self.netloc, self.path)

            do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = do_OPTIONS = do_PATCH = any

            def finish(self):
                if self.upstream is not None:
                    self.upstream.close()
                try:
                    super().finish()
                except OSError:
                    pass

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            timeout = 120

            def log_message(self, *args):
                pass

            def do_CONNECT(self):
                host, sep, port = self.path.rpartition(":")
                if not sep or not port.isdigit() or not HOST_NAME.fullmatch(host):
                    return proxy.reply(self, 400, b"bad CONNECT")
                netloc = host if port == "443" else f"{host}:{port}"
                if not proxy.allows(netloc):
                    proxy.refuse(netloc)
                    proxy.reply(self, 403, b"not in the recording")
                    self.close_connection = True
                    return
                try:
                    ctx = proxy.ca.context(host)
                except (ValueError, RuntimeError, ssl.SSLError):
                    return proxy.reply(self, 502, b"no certificate")
                self.send_response_only(200, "Connection established")
                self.end_headers()
                self.wfile.flush()
                self.close_connection = True
                try:
                    tls = ctx.wrap_socket(self.connection, server_side=True)
                except (ssl.SSLError, OSError):
                    return
                try:
                    Tunnel(tls, self.client_address, self.server, netloc)
                except (ssl.SSLError, OSError):
                    pass
                finally:
                    try:
                        tls.close()
                    except OSError:
                        pass

            def any(self):
                """A plain-HTTP request, in absolute form."""
                parts = urllib.parse.urlsplit(self.path)
                if parts.scheme != "http" or not parts.netloc:
                    return proxy.reply(self, 400, b"not a proxy request")
                proxy.handle(self, "http", parts.netloc, urllib.parse.urlunsplit(("", "", parts.path or "/",
                                                                                   parts.query, "")))

            do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = do_OPTIONS = do_PATCH = any

        class Server(http.server.ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, request, client_address):
                if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError, ssl.SSLError)):
                    return
                super().handle_error(request, client_address)

        return Server(("127.0.0.1", 0), Handler)


# Written into the user.js of a Firefox-family profile for the real sites
# only, with the proxy's port: the proxy for http and https
# (network.proxy.type 1, PROXYCONFIG_MANUAL in nsIProtocolProxyService.idl:334, read at
# nsProtocolProxyService.cpp:1014-1060; all.js:1409-1412),
# which leaves 127.0.0.1 alone (network.proxy.allow_hijacking_localhost false,
# StaticPrefList.yaml:15636, nsProtocolProxyService.cpp:1178-1187). The other two
# are Firefox's defaults, which LibreWolf's librewolf.cfg changes with
# defaultPref (so user.js wins): trust the roots an administrator added to
# Windows (security.enterprise_roots.enabled, StaticPrefList.yaml:19620,
# read from the machine's ROOT store, EnterpriseRoots.cpp:147-216), where the
# proxy's authority is; and pinning that a root an administrator added may
# override (security.cert_pinning.enforcement_level 1, StaticPrefList.yaml:19543;
# PublicKeyPinningService.cpp:31-35, "AllowUserCAMITM").
def site_prefs(port):
    return (f'user_pref("network.proxy.type", 1);\n'
            f'user_pref("network.proxy.http", "127.0.0.1");\nuser_pref("network.proxy.http_port", {port});\n'
            f'user_pref("network.proxy.ssl", "127.0.0.1");\nuser_pref("network.proxy.ssl_port", {port});\n'
            'user_pref("security.enterprise_roots.enabled", true);\n'
            'user_pref("security.cert_pinning.enforcement_level", 1);\n')


def chosen_sites(text):
    """The Site tuples a comma-separated list of ids names, in SITES' order;
    every site for an empty TEXT."""
    ids = [t.strip() for t in (text or "").split(",") if t.strip()]
    unknown = [t for t in ids if t not in SITE_BY_ID]
    if unknown:
        raise ValueError(f"unknown site {', '.join(unknown)} (have {', '.join(SITE_BY_ID)})")
    return [s for s in SITES if not ids or s.id in ids]


def record_order(names):
    """The order browsers record in: Firefox and Chrome first, so their
    copies come first among a family's (Archive.match), then the others."""
    return sorted(names, key=lambda n: (n not in ("Firefox", "Chrome"), names.index(n)))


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
        if metric not in data["summary"] or metric in SITE_ROWS:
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
            if metric in SITE_ROWS:
                continue
            g = data["summary"].get(metric, {}).get("Glyph", {}).get("median")
            f = data["summary"].get(metric, {}).get("Firefox", {}).get("median")
            if g and f:
                out.append(f"- {label}: Glyph's median is {g / f * 100:.1f}% of Firefox's.")
    out.extend(tabs_kept(data["summary"], names))
    out.append("")
    out.extend(sites_table(data["summary"], names, data.get("on_demand_detail") or []))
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


def sites_table(summary, names, detail):
    """Markdown lines: the real sites, one row per site and browser, of the
    medians of each reading; then per browser what the replay did not have."""
    if not any(r in summary for r in SITE_ROWS):
        return []
    med = lambda row, n: summary.get(row, {}).get(n, {}).get("median")
    out = ["### Real sites", "",
           "Medians over the rounds, each page served from the recording (docs/BENCHMARKS.md, Real sites). "
           "DOMContentLoaded and load: the page's navigation timing, from the start of the navigation. "
           "LCP: its largest contentful paint. Memory: the tree's private working set after the settle "
           "seconds. Requests: what the proxy served it by then; uBlock Origin's blocking shows here.", "",
           "| Site | Browser | DOMContentLoaded (ms) | Load (ms) | LCP (ms) | Memory (MB) | Requests |",
           "|---|---|---:|---:|---:|---:|---:|"]
    for site in SITES:
        rows = [f"site-{site.id}-{k}" for k in ("dcl", "load", "lcp", "memory", "requests")]
        if not any(r in summary for r in rows):
            continue
        for n in names:
            cells = [fmt(med(r, n), ROWS[r][1]) if r in ROWS else "" for r in rows]
            out.append(f"| {site.label} | {n} | " + " | ".join(cells) + " |")
    out.append("")
    totals = {}
    for d in detail:
        if d.get("kind") == "site":
            t = totals.setdefault(d["browser"], [0, 0, 0, set()])
            t[0] += 1
            t[1] += d.get("misses") or 0
            t[2] += d.get("tcp") or 0
            t[3].update(d.get("refused") or [])
    if totals:
        out.append("| Browser | Site loads | Requests not in the recording (404) | Hosts refused | "
                   "Outbound connections seen |")
        out.append("|---|---:|---:|---:|---:|")
        for n, (loads, misses, tcp, refused) in totals.items():
            out.append(f"| {n} | {loads} | {misses} | {len(refused)} | {tcp} |")
        out.append("")
    return out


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

    def _site_start(self, name, site):
        token = f"site-{self.count}-{os.urandom(4).hex()}"
        self.sites.begin(token, site.id, browser_kind(self.browsers[name]), name, self.settle)
        proc, profile, _, since, report = self.launch(name, "site.html", SITE_TIMEOUT, token=token, wait="-load",
                                                      proxy=True, u=site.url)
        return token, proc, profile, since, report

    def site(self, name, sid):
        """A real site from the recording: the navigation timing and largest
        contentful paint its page reports, the tree's memory after the
        settle seconds and the requests served. {row: value}."""
        site = SITE_BY_ID[sid]
        token, proc, profile, since, report = self._site_start(name, site)
        rows, detail = {}, {"browser": name, "kind": "site", "site": sid}
        try:
            if report is None:
                raise RuntimeError(f"{sid}: no load event within {SITE_TIMEOUT} s (exit code {proc.poll()}): "
                                   f"{self.sites.launch_problem()}; {self.sites.progress()}")
            arrived, load = report
            nav = load.get("nav") or {}
            if not all(isinstance(nav.get(k), (int, float)) and nav[k] > 0 for k in ("dcl", "load")):
                raise RuntimeError(f"{sid}: the page reported no navigation timing: {load}")
            if load.get("visibility") != "visible":
                raise RuntimeError(f"{sid}: the page was {load.get('visibility')}")
            dcl = self.results.wait(token + "-dcl", 0)
            served = self.sites.snapshot().get("document")
            detail.update(nav=nav, title=load.get("title"), url=load.get("url"), clock={
                "load_ms": (arrived - served) * 1000 if served else None,
                "dcl_ms": (dcl[0] - served) * 1000 if served and dcl else None})
            settled = self.results.wait(token + "-settled", self.settle + 60, self._alive(proc, since))
            if settled is None:
                raise RuntimeError(f"{sid}: no report {self.settle} s after the load event")
            rows[f"site-{sid}-dcl"] = float(nav["dcl"])
            rows[f"site-{sid}-load"] = float(nav["load"])
            lcp = settled[1].get("lcp")
            if isinstance(lcp, (int, float)) and lcp > 0:
                rows[f"site-{sid}-lcp"] = float(lcp)
            detail.update(lcp=lcp, resources=settled[1].get("resources"))
            rows[f"site-{sid}-memory"] = self.tree_mb(proc, since)
            counts = self.sites.snapshot()
            rows[f"site-{sid}-requests"] = counts["requests"]
            probe = Activity(self.win, proc.pid, since)
            try:
                probe.sample()
                detail["tcp"] = probe.result()["tcp"]
            finally:
                probe.close()
            return rows
        finally:
            self.finish(proc, profile, since)
            counts = self.sites.end() or {}
            detail.update({k: counts.get(k) for k in ("requests", "bytes", "misses", "missed", "refused",
                                                      "injected", "not_injected", "document_status")})
            self.note(detail)

    def record_site(self, name, sid):
        """Loads a real site through the recording proxy as site() would,
        then waits RECORD_LINGER seconds for late requests. Returns what
        happened, for the recording's report."""
        site = SITE_BY_ID[sid]
        token, proc, profile, since, report = self._site_start(name, site)
        info = {"site": sid, "browser": name}
        try:
            if report is None:
                info["error"] = (f"no load event within {SITE_TIMEOUT} s: {self.sites.launch_problem()}; "
                                 f"{self.sites.progress()}")
                return info
            load = report[1]
            info.update(title=load.get("title"), url=load.get("url"), nav=load.get("nav"))
            settled = self.results.wait(token + "-settled", self.settle + 60, self._alive(proc, since))
            info["settled"] = settled is not None
            time.sleep(RECORD_LINGER)
            return info
        finally:
            self.finish(proc, profile, since)
            counts = self.sites.end() or {}
            info.update({k: counts.get(k) for k in ("requests", "bytes", "refused", "unrecorded", "injected",
                                                    "not_injected", "document_status")})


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

# The feature cost map (docs/BENCHMARKS.md, "Feature cost map"): Glyph as
# shipped, then a copy of it with one feature changed, each. `--measure
# @features` measures them all. (name, changes after "Glyph+", feature.)
# Each preference's Firefox default is from Firefox 162.0.1's source, cited in
# the docs' table.
FEATURE_MAP = [
    ("Glyph", "", "Glyph as shipped"),
    ("Glyph no-ubo", "no-ubo", "uBlock Origin, bundled"),
    ("Glyph ubo-default-lists", "ubo-default-lists", "Glyph's uBlock Origin filter lists"),
    ("Glyph strict", "pref:browser.contentblocking.category=strict+pref:privacy.resistFingerprinting=true",
     "Strict mode"),
    ("Glyph no-fpp", "lock:privacy.fingerprintingProtection=false", "Fingerprinting Protection in all windows"),
    ("Glyph no-canvas-noise", "pref:privacy.fingerprintingProtection.overrides=-CanvasRandomization,"
     "-EfficientCanvasRandomization", "canvas noise"),
    ("Glyph speculative", "pref:network.prefetch-next=true+pref:network.dns.disablePrefetch=false"
     "+pref:network.dns.disablePrefetchFromHTTPS=false+pref:network.http.speculative-parallel-limit=20"
     "+pref:network.preconnect=true+pref:network.early-hints.preconnect.enabled=true"
     "+pref:browser.urlbar.speculativeConnect.enabled=true+pref:browser.places.speculativeConnect.enabled=true",
     "no prefetch or speculative connections"),
    ("Glyph no-doh", "pref:network.trr.mode=5", "DNS over HTTPS"),
    ("Glyph no-cfg", "no-cfg", "all of glyph.cfg at once"),
]


def expand_presets(measure):
    """MEASURE with each `@features` replaced by FEATURE_MAP's browsers."""
    out = []
    for item in measure.split(";"):
        if item.strip() == "@features":
            out.extend(n if not changes else f"{n}=Glyph+{changes}" for n, changes, _ in FEATURE_MAP)
        else:
            out.append(item)
    return ";".join(out)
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
# The same for one row of a site (SITE_ROWS): every problem noted for that
# site and browser must contain the text, which names the cause (the launch
# got the 202 challenge page and no page), not only the symptom.
ESPN_CHROME = ("the first document had status 202 and none got the script",
               "espn.com answers every browser from a GitHub runner with CloudFront's 202 bot challenge, "
               "which the Firefox-family browsers pass and Chrome does not (403), so Chrome's ESPN page never "
               "comes and gives no load event (docs/BENCHMARKS.md, Real sites)")
SITE_MAY_FAIL = {(f"site-espn-{k}", "Chrome"): ESPN_CHROME for k in ("dcl", "load", "lcp", "memory", "requests")}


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
            if m in SITE_ROWS:
                sid = m.split("-")[1]
                rule = SITE_MAY_FAIL.get((m, base))
                own = [e for e in errors if e.startswith(f"{group} {n}: {sid}: ")]
            else:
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
      lock:NAME=VALUE    a preference set and locked through the Preferences
                         policy, merged into the copy's policies.json: for one
                         that Firefox resets at startup, which a user.js line
                         cannot hold (privacy.fingerprintingProtection, see
                         MATCHED_POLICIES)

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
        if m.startswith(("pref:", "lock:")):
            if not re.fullmatch(r"(pref|lock):[A-Za-z0-9._-]+=[^\"\\\n]*", m):
                raise ValueError(f"{spec!r}: {m!r} is not {m[:4]}:NAME=VALUE")
        elif m not in MODS:
            raise ValueError(f"{spec!r}: unknown change {m!r} (have {', '.join(MODS)}, pref:NAME=VALUE, "
                             "lock:NAME=VALUE)")
    return name, base, mods


def pref_value(mod):
    """(NAME, value) of pref:NAME=VALUE or lock:NAME=VALUE; true, false and
    whole numbers are taken as such, anything else as a string."""
    name, _, value = mod.partition(":")[2].partition("=")
    if value in ("true", "false"):
        return name, value == "true"
    if re.fullmatch(r"-?\d+", value):
        return name, int(value)
    return name, value


def pref_line(mod):
    """user.js line for pref:NAME=VALUE."""
    name, value = pref_value(mod)
    return f'user_pref("{name}", {json.dumps(value)});\n'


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
        elif m.startswith("lock:"):
            pref, value = pref_value(m)
            p.setdefault("Preferences", {})[pref] = {"Value": value, "Status": "locked"}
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


def command(exe, profile, url, proxy_port=None):
    """The command line that starts EXE on PROFILE and URL. PROXY_PORT, for
    the real sites only: Chrome gets the proxy as --proxy-server, which
    leaves loopback addresses alone; a Firefox-family browser gets it in
    user.js instead (site_prefs)."""
    w, h = WINDOW
    if browser_kind(exe) == "chromium":
        proxy = [f"--proxy-server=http://127.0.0.1:{proxy_port}"] if proxy_port else []
        return [str(exe), f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
                f"--window-size={w},{h}", "--window-position=0,0", *proxy, url]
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
        self.sites = None  # SiteProxy, for the real sites
        self.observed = {}  # name: last report with window sizes
        self.details = []  # one per memory sample: its processes

    def url(self, page, token, **extra):
        q = urllib.parse.urlencode({"t": token, **extra})
        return f"http://127.0.0.1:{self.port}/bench/{page}?{q}"

    def new_profile(self, name, proxy_port=None):
        self.count += 1
        profile = self.work / f"profile-{self.count}-{os.urandom(4).hex()}"
        profile.mkdir(parents=True)
        if browser_kind(self.browsers[name]) == "gecko":
            extra = site_prefs(proxy_port) if proxy_port else ""
            (profile / "user.js").write_text(USER_JS + self.prefs.get(name, "") + extra, encoding="utf-8")
        return profile

    def launch(self, name, page, timeout, profile=None, marionette=False, token=None, wait="", proxy=False,
               **extra):
        """Start NAME on PAGE, with PROFILE or a fresh one; returns (process,
        profile, start time, launch time for Win32.tree, report or None). The
        report waited for is TOKEN's (a new one by default) plus WAIT. PROXY:
        through the real sites' proxy (self.sites), on a new profile. The
        caller must call finish()."""
        token = token or f"{self.count}-{os.urandom(4).hex()}"
        port = self.sites.port if proxy else None
        profile = profile or self.new_profile(name, port)
        exe = self.browsers[name]
        cmd = command(exe, profile, self.url(page, token, **extra), port)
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
            token + wait, timeout, alive=lambda: proc.poll() is None or bool(self.win.tree(proc.pid, since)))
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


def base_browsers(items):
    """{name: executable} from --browser NAME=PATH items; exits on a bad one."""
    bases = {}
    for item in items:
        name, sep, exe = item.partition("=")
        if not sep or not name or not Path(exe).is_file():
            sys.exit(f"--browser {item}: want NAME=PATH to an existing executable")
        bases[name] = str(Path(exe).resolve())
    return bases


def run(args):
    if os.name != "nt":
        sys.exit("bench.py run: Windows only")
    bases = base_browsers(args.browser)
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
    archive, sites = None, []
    if "sites" in metrics:
        if not args.sites_archive or not args.sites_sha256:
            sys.exit("--metrics sites needs --sites-archive DIR and --sites-sha256 HEX: a recording made by "
                     "`bench.py record` and the SHA-256 of its archive.json")
        try:
            sites = chosen_sites(args.sites)
            archive = Archive.load(args.sites_archive, args.sites_sha256)
        except ValueError as e:
            sys.exit(f"--sites-archive: {e}")
        if archive.missing_sites(sites):
            sys.exit("--sites-archive: the recording was not made for "
                     + ", ".join(f"{s.id} ({s.url})" for s in archive.missing_sites(sites)))
    try:
        specs = [parse_spec(s, bases) for s in expand_presets(args.measure or ";".join(bases)).split(";")
                 if s.strip()]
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
                     "procinfo": args.procinfo, "settings pass": args.settings,
                     **({"sites": ",".join(s.id for s in sites), "sites recording": args.sites_sha256}
                        if archive else {})},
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
    untrust = None
    try:
        if archive:
            # The proxy's certificates are made before the first launch, so no
            # page load waits for one.
            ca = CertAuthority(work / "ca")
            for netloc in sorted(archive.hosts):
                if not is_service_host(netloc):
                    ca.context(netloc.partition(":")[0])
            untrust = trust_ca(ca.pem, ca.serial)
            bench.sites = SiteProxy(bench.results, ca, archive=archive)
        return measure_rounds(args, data, bench, names, metrics, sites, specs, work)
    finally:
        if bench.sites:
            bench.sites.shutdown()
        if untrust:
            untrust()
        shutil.rmtree(work / "ca", ignore_errors=True)


def measure_rounds(args, data, bench, names, metrics, sites, specs, work):
    """run()'s rounds, results and summary."""
    def attempt(metric, name, fn, keep=True, duration=None):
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
                data["durations"].setdefault(duration or metric, {}).setdefault(name, []).append(
                    time.monotonic() - began)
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
        if "sites" in metrics:
            for site in sites:
                for name in order:
                    attempt("sites", name, lambda n, sid=site.id: bench.site(n, sid), duration=f"sites {site.id}")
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


def record_summary(report, sha, sites):
    """Markdown lines for a recording: per site and browser, what was
    served and anything that looks like a block rather than the site."""
    out = ["## Real sites: recording", "",
           f"`archive.json` SHA-256: `{sha}`. Pass the run id and this to a manual run's "
           "`sites-recording` input to measure from this recording again (docs/BENCHMARKS.md, Real sites).", "",
           "| Site | Browser | Document status | Title | Requests | MB | Problem |", "|---|---|---:|---|---:|---:|---|"]
    for info in report:
        title = (info.get("title") or "").replace("|", "/")[:60]
        mb = (info.get("bytes") or 0) / 2**20
        problem = looks_blocked(info) or ""
        out.append(f"| {SITE_BY_ID[info['site']].label} | {info['browser']} | {info.get('document_status')} "
                   f"| {title} | {info.get('requests')} | {mb:.1f} | {problem} |")
    unloaded = [s.id for s in sites if not any(i["site"] == s.id and not i.get("error") for i in report)]
    if unloaded:
        out += ["", "No browser loaded: " + ", ".join(unloaded)]
    return out


def record_sites(args):
    """Loads each real site in each browser once, through the proxy in
    recording mode, and writes the recording to --out."""
    if os.name != "nt":
        sys.exit("bench.py record: Windows only")
    bases = base_browsers(args.browser)
    try:
        sites = chosen_sites(args.sites)
    except ValueError as e:
        sys.exit(f"--sites: {e}")
    out = Path(args.out)
    if out.exists() and any(out.iterdir()):
        sys.exit(f"--out {out}: not empty")
    work = Path(tempfile.mkdtemp(prefix="glyph-record-"))
    (work / "empty").mkdir()
    recorder = Recorder(out)
    bench = Bench(bases, work / "empty", work, 1, settle=args.settle)
    untrust = None
    report = []
    try:
        ca = CertAuthority(work / "ca")
        untrust = trust_ca(ca.pem, ca.serial)
        bench.sites = SiteProxy(bench.results, ca, recorder=recorder)
        for site in sites:
            for name in record_order(list(bases)):
                try:
                    info = bench.record_site(name, site.id)
                except Exception as e:  # noqa: BLE001 - recorded as the site's problem, then the next
                    info = {"site": site.id, "browser": name, "error": str(e)}
                report.append(info)
                print(f"  {site.id} {name}: {info.get('requests')} requests, document {info.get('document_status')}, "
                      f"{looks_blocked(info) or 'ok'}", flush=True)
    finally:
        if bench.sites:
            bench.sites.shutdown()
        bench.server.shutdown()
        if untrust:
            untrust()
        shutil.rmtree(work / "ca", ignore_errors=True)
    versions = {n: (chrome_version(e) if browser_kind(e) == "chromium" else ini_version(e)) for n, e in bases.items()}
    sha = recorder.save({"sites": [s._asdict() for s in sites], "browsers": versions, "report": report,
                         "recorded": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    shutil.rmtree(work, ignore_errors=True)
    summary = "\n".join(record_summary(report, sha, sites)) + "\n"
    print(summary)
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as f:
            f.write(summary)
    print(f"sha256 {sha}")
    return 1 if any(not any(i["site"] == s.id and not i.get("error") for i in report) for s in sites) else 0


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

    # ------------------------------------------------ real sites
    expect("sites" in SELECTABLE and GROUPS["sites"] == list(SITE_ROWS) and "sites" not in METRICS,
           "sites is on demand only")
    expect(len(SITES) == 10 and "youtube" in SITE_BY_ID, "ten sites, YouTube among them")
    expect(all(re.fullmatch(r"[a-z]+", s.id) and s.url.startswith("https://") for s in SITES), "site ids and URLs")
    expect(not any(r.endswith("-cpu") for r in SITE_ROWS)
           and all(f"site-{s.id}-{k}" in SITE_ROWS for s in SITES for k in ("dcl", "load", "lcp", "memory", "requests")),
           "site rows")
    script = site_script("tok-1", 15)
    expect(f'"{BEACON_PATH}tok-1"' in script and "%" not in script and "15*1000)},0))})();" in script
           and "play" not in script, "the site script's placeholders")
    expect("location.replace(u)" in pages["site.html"] and "%" not in pages["site.html"], "site start page")

    html = b'<!DOCTYPE html><html lang="en"><head><title>x</title></head><body>b</body></html>'
    got, why = inject_site_script(html, None, "S")
    expect(why is None and got == html.replace(b"<head>", b"<head><script>S</script>"), f"after <head>: {got}")
    meta = b'<html><head><title>t</title><meta charset="utf-8"><link></head></html>'
    got, _ = inject_site_script(meta, "identity", "S")
    expect(got == meta.replace(b'utf-8">', b'utf-8"><script>S</script>'), f"after <meta charset>: {got}")
    late = b"<html><head>" + b"x" * 3000 + b"<meta charset=utf-8></head>"
    got, _ = inject_site_script(late, "", "S")
    expect(got.startswith(b"<html><head><script>S</script>"), "a <meta charset> past 2048 bytes is not used")
    got, why = inject_site_script(gzip.compress(html), "gzip", "S")
    expect(why is None and gzip.decompress(got) == html.replace(b"<head>", b"<head><script>S</script>"),
           "gzip document")
    expect(inject_site_script(b"<p>x", "br", "S") == (b"<p>x", "content-encoding br"),
           "an encoding it cannot read is left alone")
    meta_csp = b'<html><head><meta http-equiv="Content-Security-Policy" content="script-src \'self\'"></head>'
    expect(inject_site_script(meta_csp, None, "S") == (meta_csp, "a Content-Security-Policy <meta> element"),
           "a document with a CSP <meta> element is left alone")
    expect(inject_site_script(b"<!DOCTYPE html>\n<p>x", None, "S")[0] == b"<!DOCTYPE html><script>S</script>\n<p>x"
           and inject_site_script(b"\xef\xbb\xbf<!doctype html><p>", None, "S")[0]
           == b"\xef\xbb\xbf<!doctype html><script>S</script><p>", "after a leading doctype, never before it")
    expect(inject_site_script(b"<HTML class=a><p>", None, "S")[0] == b"<HTML class=a><script>S</script><p>",
           "after <html>")
    expect(inject_site_script(b"<p>x", None, "S")[0] == b"<script>S</script><p>x", "first, with neither")
    got = served_headers([("Content-Security-Policy", "script-src 'none'"), ("Content-Type", "text/html"),
                          ("Transfer-Encoding", "chunked"), ("content-length", "5"), ("Set-Cookie", "a=1"),
                          ("Alt-Svc", 'h3=":443"'), ("content-security-policy-report-only", "x")])
    expect(got == [("Content-Security-Policy", "script-src 'none'"), ("Content-Type", "text/html"),
                   ("Set-Cookie", "a=1")], f"served headers: {got}")
    expect(all(is_service_host(h) for h in ("update.googleapis.com", "firefox.settings.services.mozilla.com",
                                            "incoming.telemetry.mozilla.org", "rr1---sn-x.gvt1.com",
                                            "dns.quad9.net", "detectportal.firefox.com:80"))
           and not any(is_service_host(h) for h in ("developer.mozilla.org", "www.gstatic.com", "www.youtube.com",
                                                    "github.com", "accounts.google.com", "cdn.jsdelivr.net",
                                                    "evil.gvt1.com.example")),
           "browser services and sites")

    blocked = {"site": "cnn", "browser": "Glyph", "document_status": 200, "title": "Just a moment..."}
    expect("followed" in (looks_blocked({"document_status": 202, "title": "IMDb", "injected": 1}) or "")
           and "no page followed" in (looks_blocked({"document_status": 202, "title": None, "injected": 0}) or "")
           and looks_blocked({"document_status": 204, "title": "x", "injected": 1}),
           "a first document with a 2xx status other than 200 is named")
    expect(looks_blocked(blocked) and looks_blocked({**blocked, "title": "CNN", "document_status": 403})
           and looks_blocked({"error": "boom"}) == "boom" and looks_blocked({"title": "x"})
           and looks_blocked({**blocked, "title": "Breaking News, Latest News and Videos | CNN"}) is None,
           "looks_blocked")
    expect([s.id for s in chosen_sites("cnn, youtube")] == ["youtube", "cnn"] and chosen_sites("") == SITES,
           "chosen_sites")
    try:
        chosen_sites("youtube,myspace")
        failures.append("chosen_sites accepted an unknown site")
    except ValueError:
        pass
    expect(record_order(["Glyph", "Firefox", "LibreWolf", "Chrome"]) == ["Firefox", "Chrome", "Glyph", "LibreWolf"],
           "record order")
    prefs = site_prefs(4321)
    expect('user_pref("network.proxy.type", 1);' in prefs and 'user_pref("network.proxy.ssl_port", 4321);' in prefs
           and 'user_pref("security.enterprise_roots.enabled", true);' in prefs, f"site prefs: {prefs}")
    cmd = command(r"C:\x\chrome.exe", r"C:\p", "http://127.0.0.1:1/", 4321)
    expect("--proxy-server=http://127.0.0.1:4321" in cmd and cmd[-1] == "http://127.0.0.1:1/", f"proxied chrome: {cmd}")
    expect(not any("proxy" in c for c in command(r"C:\x\chrome.exe", r"C:\p", "http://x/")), "no proxy otherwise")
    expect(not any("proxy" in c for c in command(r"C:\x\glyph.exe", r"C:\p", "http://x/", 4321)),
           "a Firefox-family browser gets the proxy in user.js, not its command line")

    # Archive.match, on a recording made by hand.
    def entry(url, family="gecko", method="GET", request=None, range_=None, status=200, body="b"):
        return {"method": method, "url": url, "request": request, "range": range_, "family": family,
                "browser": "x", "site": "s", "status": status, "reason": "OK", "headers": [], "body": body,
                "size": 1}

    arc = Archive(".", {"entries": [
        entry("https://a.test/x", "chromium", body="c"), entry("https://a.test/x", body="g1"),
        entry("https://a.test/x", body="g2"),
        entry("https://v.test/play?id=1&cpn=AAA&rn=1", body="v1"), entry("https://v.test/play?id=1&cpn=AAA&rn=2", body="v2"),
        entry("https://v.test/play?id=2&cpn=AAA&rn=1", body="w1"),
        entry("https://p.test/api", method="POST", request="r1", body="p1"),
        entry("https://p.test/api", method="POST", request="r2", body="p2"),
        entry("https://m.test/clip", range_="bytes=0-", body="m0"), entry("https://m.test/clip", range_="bytes=9-", body="m9"),
        entry("http://plain.test/", body="h")]})
    used = set()
    got = [arc.match("GET", "https://a.test/x", None, "gecko", used)["body"] for _ in range(4)]
    expect(got == ["g1", "g2", "g2", "g2"], f"a family's copies in order, then the last again: {got}")
    expect(arc.match("GET", "https://a.test/x", None, "chromium", set())["body"] == "c", "the other family's copy")
    expect(arc.match("GET", "https://a.test/x", None, "webkit", set())["body"] == "c", "no copy for the family: any")
    used = set()
    got = [arc.match("GET", f"https://v.test/play?id=1&cpn=ZZZ&rn={n}", None, "gecko", used)["body"] for n in (5, 6)]
    expect(got == ["v1", "v2"], f"fuzzy: the same path and most shared parameters, in order: {got}")
    expect(arc.match("GET", "https://v.test/play?id=2&cpn=ZZZ", None, "gecko", set())["body"] == "w1",
           "fuzzy: the shared id decides")
    expect(arc.match("POST", "https://p.test/api", "r2", "gecko", set())["body"] == "p2", "POST: the same body")
    expect(arc.match("POST", "https://p.test/api", "r9", "gecko", set())["body"] == "p1", "POST: another body, in order")
    expect(arc.match("GET", "https://m.test/clip", None, "gecko", set(), "bytes=9-")["body"] == "m9", "Range")
    expect(arc.match("GET", "https://a.test/y", None, "gecko", set()) is None
           and arc.match("POST", "https://a.test/x", None, "gecko", set()) is None
           and arc.match("GET", "https://b.test/x", None, "gecko", set()) is None, "a miss is None")
    expect(arc.hosts == {"a.test", "v.test", "p.test", "m.test"}, f"https hosts: {arc.hosts}")

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        rec = Recorder(tmp / "rec")
        session = {"family": "gecko", "browser": "Firefox", "site": "cnn"}
        rec.add(session, "GET", "https://a.test/", b"", {"status": 200, "reason": "OK",
                                                       "headers": [("A", "1"), ("Set-Cookie", "sid=secret")],
                                                       "body": b"hello"})
        rec.add(session, "POST", "https://a.test/p", b"q=1", {"status": 204, "reason": "No Content", "headers": [],
                                                             "body": b""})
        sha = rec.save({"sites": [SITE_BY_ID["cnn"]._asdict()]})
        got = Archive.load(tmp / "rec", sha)
        expect(len(got.entries) == 2 and got.body(got.entries[0]) == b"hello"
               and got.entries[1]["request"] == sha256_hex(b"q=1") and got.entries[0]["request"] is None,
               f"a recording read back: {got.entries}")
        expect(got.entries[0]["headers"] == [["A", "1"]] and got.data["version"] == ARCHIVE_VERSION,
               f"a recording keeps no Set-Cookie: {got.entries[0]['headers']}")
        expect([s.id for s in got.missing_sites([SITE_BY_ID["cnn"], SITE_BY_ID["bbc"]])] == ["bbc"], "missing sites")
        moved = SITE_BY_ID["cnn"]._replace(url="https://edition.cnn.com/")
        expect(got.missing_sites([moved]) == [moved], "a site recorded at another URL is missing")
        for bad, why in ((sha[:-1] + ("0" if sha[-1] != "0" else "1"), "another SHA-256"), ("", "no SHA-256"),
                         (None, "no SHA-256 at all"), ("xyz", "not a SHA-256")):
            try:
                Archive.load(tmp / "rec", bad)
                failures.append(f"Archive.load accepted {why}")
            except ValueError:
                pass
            except Exception as e:  # noqa: BLE001 - any other error is a failure of the check
                failures.append(f"Archive.load with {why}: {e!r}, not ValueError")
        good = json.loads((tmp / "rec" / "archive.json").read_text(encoding="utf-8"))
        for change, why, said in (
                (lambda d: d.update(version=1), "an earlier version", "version 1"),
                (lambda d: d["entries"][0].update(body="../../x"), "a body that is not a SHA-256", "64 lowercase"),
                (lambda d: d["entries"][0].update(body=d["entries"][0]["body"].upper()), "an upper-case body",
                 "64 lowercase"),
                (lambda d: d["entries"][0].update(extra=1), "an entry with another key", "keys"),
                (lambda d: d["entries"][0].pop("family"), "an entry without a key", "keys"),
                (lambda d: d["entries"][0].update(url="file:///etc"), "a URL that is not http(s)", "URL")):
            d = json.loads(json.dumps(good))
            change(d)
            raw = json.dumps(d, sort_keys=True, separators=(",", ":")).encode("utf-8")
            (tmp / "rec" / "archive.json").write_bytes(raw)
            try:
                Archive.load(tmp / "rec", sha256_hex(raw))
                failures.append(f"Archive.load accepted {why}")
            except ValueError as e:
                expect(said in str(e), f"Archive.load refuses {why} for that reason: {e}")
            except Exception as e:  # noqa: BLE001 - any other error is a failure of the check
                failures.append(f"Archive.load with {why}: {e!r}, not ValueError")
        (tmp / "rec" / "archive.json").write_bytes(json.dumps(good, sort_keys=True, separators=(",", ":")).encode())
        (tmp / "rec" / "bodies" / sha256_hex(b"hello")).write_bytes(b"hellO")
        try:
            Archive.load(tmp / "rec", sha)
            failures.append("Archive.load accepted a changed body")
        except ValueError:
            pass
        (tmp / "rec" / "bodies" / sha256_hex(b"hello")).unlink()
        try:
            Archive.load(tmp / "rec", sha)
            failures.append("Archive.load accepted a missing body")
        except ValueError:
            pass
        try:
            SiteProxy(Results(), None)
            failures.append("SiteProxy without an archive or a recorder")
        except ValueError:
            pass

        # The proxy, end to end over TLS: a site served by a local HTTPS
        # server is recorded through the proxy, then replayed from the
        # recording with that server gone.
        ca = CertAuthority(tmp / "ca")
        upstream_ca = CertAuthority(tmp / "upstream-ca")
        for bad in ("a b", "x/../y", "", "-x", "a.test:443"):
            try:
                ca.context(bad)
                failures.append(f"a certificate for {bad!r}")
            except ValueError:
                pass
            except Exception as e:  # noqa: BLE001 - any other error is a failure of the check
                failures.append(f"a certificate for {bad!r}: {e!r}, not ValueError")
        seen = []

        class Site(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_GET(self):
                seen.append((self.path, self.headers.get("Accept-Encoding")))
                if self.path == "/":
                    body = b"<html><head><title>Site</title></head><body>hi</body></html>"
                    headers = [("Content-Type", "text/html; charset=utf-8"),
                               ("Content-Security-Policy", "script-src 'self'"), ("Set-Cookie", "sid=secret")]
                elif self.path == "/challenge":
                    body = b"<html><head><title>Checking</title></head></html>"
                    headers = [("Content-Type", "text/html")]
                elif self.path == "/metacsp":
                    body = b'<html><head><meta http-equiv="content-security-policy" content="x"></head></html>'
                    headers = [("Content-Type", "text/html")]
                else:
                    body, headers = gzip.compress(b"x = 1;"), [("Content-Type", "text/javascript"),
                                                               ("Content-Encoding", "gzip")]
                self.send_response(202 if self.path == "/challenge" else 200)
                for k, v in headers:
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        origin = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        origin.daemon_threads = True
        origin.socket = upstream_ca.context("127.0.0.1").wrap_socket(origin.socket, server_side=True)
        threading.Thread(target=origin.serve_forever, daemon=True).start()
        netloc = f"127.0.0.1:{origin.server_address[1]}"
        trust_ours = ssl.create_default_context(cafile=str(ca.pem))
        trust_upstream = ssl.create_default_context(cafile=str(upstream_ca.pem))

        def via(proxy, method, host, path, headers=None, body=None):
            """A request through PROXY's CONNECT tunnel to HOST."""
            name, _, port = host.partition(":")
            conn = http.client.HTTPSConnection("127.0.0.1", proxy.port, context=trust_ours, timeout=10)
            try:
                conn.set_tunnel(name, int(port or 443))
                conn.request(method, path, body=body, headers=headers or {})
                r = conn.getresponse()
                return r.status, dict(r.getheaders()), r.read()
            except OSError as e:
                return str(e), {}, b""
            finally:
                conn.close()

        doc = {"Sec-Fetch-Dest": "document", "Accept-Encoding": "gzip, deflate, br, zstd"}
        results = Results()
        rec = Recorder(tmp / "site-rec")
        proxy = SiteProxy(results, ca, recorder=rec, upstream=trust_upstream)
        try:
            proxy.begin("tokR", "cnn", "gecko", "Firefox", 15)
            status, h, body = via(proxy, "GET", netloc, "/", doc)
            expect(status == 200 and b'<head><script>(()=>{const B="/__glyph__/r/tokR"' in body
                   and "Content-Security-Policy" not in h and h.get("Set-Cookie") == "sid=secret",
                   f"record: the document, given the script, its cookie still set: {status} {h}")
            status, h, body = via(proxy, "GET", netloc, "/app.js", {"Accept-Encoding": "br"})
            expect(status == 200 and h.get("Content-Encoding") == "gzip" and gzip.decompress(body) == b"x = 1;",
                   f"record: a script as the site sent it: {status} {h}")
            status, h, body = via(proxy, "GET", netloc, "/challenge", doc)
            expect(status == 202 and b"<script>" not in body, f"record: a 202 document gets no script: {status}")
            status, h, body = via(proxy, "GET", netloc, "/metacsp", doc)
            expect(status == 200 and b"<script>" not in body, "record: a document with a CSP <meta> gets no script")
            expect(seen == [("/", "identity"), ("/app.js", "gzip"), ("/challenge", "identity"), ("/metacsp", "identity")],
                   f"what the site was asked for: {seen}")
            counts = proxy.end()
            expect(counts["requests"] == 4 and counts["document_status"] == 200 and counts["injected"] == 1
                   and counts["not_injected"] == ["a Content-Security-Policy <meta> element"]
                   and counts["refused"] == [] and counts["unrecorded"] == [], f"record counts: {counts}")
        finally:
            proxy.shutdown()
        # A browser service, while recording: passed to it, never recorded.
        kept = len(rec.entries)
        proxy = SiteProxy(results, ca, recorder=rec, upstream=trust_upstream, services=lambda n: n == netloc)
        try:
            proxy.begin("tokS", "cnn", "gecko", "Firefox", 15)
            status, _, body = via(proxy, "GET", netloc, "/app.js")
            counts = proxy.end()
            expect(status == 200 and len(rec.entries) == kept and counts["unrecorded"] == [netloc],
                   f"record: a browser service is passed through, not recorded: {status} {counts}")
        finally:
            proxy.shutdown()
        sha = rec.save({"sites": [SITE_BY_ID["cnn"]._asdict()]})
        origin.shutdown()
        origin.server_close()
        arc = Archive.load(tmp / "site-rec", sha)
        expect([e["url"] for e in arc.entries][:2] == [f"https://{netloc}/", f"https://{netloc}/app.js"]
               and ["Content-Security-Policy", "script-src 'self'"] in arc.entries[0]["headers"]
               and not any(k.lower() == "set-cookie" for k, _ in arc.entries[0]["headers"]),
               f"the recording keeps what the site sent, but no cookie: {arc.entries}")
        proxy = SiteProxy(results, ca, archive=arc)
        try:
            proxy.begin("tokP", "cnn", "chromium", "Chrome", 15)
            status, h, body = via(proxy, "GET", netloc, "/", doc)
            expect(status == 200 and b'const B="/__glyph__/r/tokP"' in body
                   and "Content-Security-Policy" not in h and "Set-Cookie" not in h,
                   f"replay: the document: {status} {h} {body[:80]}")
            status, h, body = via(proxy, "GET", netloc, "/", {"Sec-Fetch-Dest": "iframe"})
            expect(status == 200 and b"<script>" not in body and h.get("Content-Security-Policy") == "script-src 'self'",
                   f"replay: a frame's document is left alone, its CSP kept: {h}")
            status, h, body = via(proxy, "GET", netloc, "/app.js")
            expect(status == 200 and gzip.decompress(body) == b"x = 1;", f"replay: the script: {status}")
            status, _, _ = via(proxy, "GET", netloc, "/new.js")
            expect(status == 404, f"replay: a request not in the recording: {status}")
            status, _, _ = via(proxy, "GET", "elsewhere.test", "/")
            expect("403" in str(status), f"replay: a CONNECT to a host not in the recording is refused: {status}")
            plain = http.client.HTTPConnection("127.0.0.1", proxy.port, timeout=10)
            try:
                plain.request("GET", "http://detectportal.firefox.com/success.txt")
                status = plain.getresponse().status
            finally:
                plain.close()
            expect(status == 403, f"replay: a plain-HTTP request to a browser service is refused: {status}")
            status, _, _ = via(proxy, "POST", netloc, BEACON_PATH + "tokP-load", body=b'{"nav": {"load": 5}}')
            got = results.wait("tokP-load", 5)
            expect(status == 204 and got and got[1] == {"nav": {"load": 5}}, f"beacon report: {status} {got}")
            snap = proxy.snapshot()
            counts = proxy.end()
            expect(counts["requests"] == 3 and counts["misses"] == 1 and counts["missed"] == [f"GET https://{netloc}/new.js"]
                   and counts["refused"] == ["elsewhere.test", "detectportal.firefox.com"] and counts["injected"] == 1
                   and snap["requests"] == 3 and isinstance(counts["document"], float), f"replay counts: {counts}")
            status, _, _ = via(proxy, "GET", netloc, "/app.js")
            expect(status == 503, f"between launches nothing is served: {status}")
        finally:
            proxy.shutdown()

        # lock: and the feature map.
        g = tmp / "g" / "glyph"
        (g / "distribution").mkdir(parents=True)
        (g / "glyph.exe").write_text("")
        (g / "distribution" / "policies.json").write_text(json.dumps({"policies": {
            "Preferences": {"a.b": {"Value": 1, "Status": "default"}}}}))
        exe, prefs = prepare_variant("G l", str(g / "glyph.exe"),
                                     ["lock:privacy.fingerprintingProtection=false", "lock:x.n=3", "lock:x.s=a b"],
                                     str(g / "glyph.exe"), tmp / "work")
        pol = json.loads((Path(exe).parent / "distribution" / "policies.json").read_text())["policies"]
        expect(pol["Preferences"] == {"a.b": {"Value": 1, "Status": "default"},
                                      "privacy.fingerprintingProtection": {"Value": False, "Status": "locked"},
                                      "x.n": {"Value": 3, "Status": "locked"}, "x.s": {"Value": "a b", "Status": "locked"}}
               and prefs == "", f"lock: in the Preferences policy: {pol}")
        try:
            prepare_variant("C l", str(tmp / "chrome.exe"), ["lock:a=1"], None, tmp / "work")
            failures.append("lock: accepted for Chrome")
        except ValueError:
            pass
    expect(parse_spec("X=Glyph+lock:a.b=1", {"Glyph": "g"}) == ("X", "Glyph", ["lock:a.b=1"]), "lock: parses")
    for bad in ("X=Glyph+lock:a", 'X=Glyph+lock:a="b'):
        try:
            parse_spec(bad, {"Glyph": "g"})
            failures.append(f"parse_spec accepted {bad!r}")
        except ValueError:
            pass
    expect(pref_value("pref:a=true") == ("a", True) and pref_value("lock:a=-2") == ("a", -2)
           and pref_value("pref:a=-Canvas,-X") == ("a", "-Canvas,-X"), "pref_value")
    expanded = expand_presets("Firefox;@features;Chrome").split(";")
    expect(expanded[0] == "Firefox" and expanded[1] == "Glyph" and expanded[-1] == "Chrome"
           and len(expanded) == len(FEATURE_MAP) + 2, f"@features: {expanded}")
    specs = [parse_spec(x, {"Glyph": "g"}) for x in expand_presets("@features").split(";")]
    expect(len({n for n, _, _ in specs}) == len(FEATURE_MAP) and all(b == "Glyph" for _, b, _ in specs)
           and all(len(m) >= 1 for _, _, m in specs[1:]), f"every feature map browser parses: {specs}")
    docs = Path(__file__).resolve().parent.parent.parent / "docs" / "BENCHMARKS.md"
    if docs.is_file():
        text = docs.read_text(encoding="utf-8")
        for n, changes, _ in FEATURE_MAP[1:]:
            expect(f"`{n}`" in text and all(f"`{c}`" in text for c in changes.split("+")),
                   f"docs/BENCHMARKS.md's feature cost map lists {n} and each of its changes")

    # Which empty site rows fail the job.
    specs_s = {"LibreWolf": ("LibreWolf", []), "LibreWolf matched": ("LibreWolf", ["matched"]), "Glyph": ("Glyph", [])}
    specs_s["Chrome"] = ("Chrome", [])
    stall = ("sites Chrome: espn: no load event within 120 s (exit code None): the first document had status 202 "
             "and none got the script (a challenge page, or not HTML: []); proxy: 31 requests served")
    other = "sites Chrome: espn: no load event within 120 s (exit code None): a document got the script, but its load"
    samples = {"site-espn-load": {"Chrome": [], "Glyph": [1.0], "LibreWolf": []},
               "site-espn-lcp": {"Chrome": [], "Glyph": [], "LibreWolf": []},
               "site-cnn-load": {"Chrome": [], "Glyph": [800.0], "LibreWolf": [1.0]},
               "site-cnn-lcp": {"Chrome": [], "Glyph": [5.0], "LibreWolf": [1.0]}}
    got = missing_results(samples, [stall, stall, stall.replace("Chrome:", "LibreWolf:"),
                                    stall.replace("espn", "cnn")], specs_s)
    expect(got == (["site-espn-load LibreWolf", "site-espn-lcp Glyph", "site-espn-lcp LibreWolf",
                    "site-cnn-load Chrome", "site-cnn-lcp Chrome"],
                   [f"site-espn-load Chrome: {ESPN_CHROME[1]}", f"site-espn-lcp Chrome: {ESPN_CHROME[1]}"]),
           f"site rows: ESPN's challenge for Chrome alone; a page with no LCP fails: {got}")
    got = missing_results({"site-espn-load": {"Chrome": []}}, [stall, other], specs_s)
    expect(got == (["site-espn-load Chrome"], []), f"another ESPN problem in Chrome still fails: {got}")
    got = missing_results({"site-espn-load": {"Chrome": []}}, [stall.replace("espn", "cnn")], specs_s)
    expect(got == (["site-espn-load Chrome"], []), f"another site's challenge does not excuse ESPN: {got}")
    got = missing_results({"site-espn-load": {"Chrome": []}}, [other], specs_s)
    expect(got == (["site-espn-load Chrome"], []), f"ESPN in Chrome without the challenge page fails: {got}")
    got = missing_results({"site-espn-load": {"Chrome uBO": []}}, [stall.replace("Chrome:", "Chrome uBO:")],
                          {"Chrome uBO": ("Chrome", ["ubo"])})
    expect(got == (["site-espn-load Chrome uBO"], []), f"only Chrome's own pass may miss ESPN: {got}")
    data = {"browsers": {"Glyph": {}, "Firefox": {}}, "runner": {}, "settings": {}, "errors": [],
            "summary": {"site-youtube-load": {"Glyph": summarize([1500.0]), "Firefox": summarize([1200.0])},
                        "site-cnn-memory": {"Glyph": summarize([700.0])}, "startup": {"Glyph": summarize([1.0])}},
            "on_demand_detail": [{"kind": "site", "browser": "Glyph", "misses": 2, "tcp": 0, "refused": ["x.test"]},
                                 {"kind": "site", "browser": "Glyph", "misses": 1, "tcp": 0, "refused": ["x.test"]}]}
    md = markdown_summary(data)
    expect("| youtube.com watch page | Glyph | - | 1500 | - | - | - |" in md and "Playback CPU" not in md
           and "| cnn.com front page | Glyph | - | - | - | 700 | - |" in md
           and "| Glyph | 2 | 3 | 1 | 0 |" in md, f"sites table: {md}")
    expect("youtube.com watch page: load event (ms) | Glyph" not in md and "load event: Glyph's median" not in md,
           "site rows stay out of the main table")
    report = [{"site": "cnn", "browser": "Firefox", "document_status": 200, "title": "CNN", "requests": 5,
               "bytes": 2**20}, {"site": "cnn", "browser": "Chrome", "error": "no load event"}]
    md = "\n".join(record_summary(report, "ab" * 32, [SITE_BY_ID["cnn"], SITE_BY_ID["bbc"]]))
    expect("| cnn.com front page | Firefox | 200 | CNN | 5 | 1.0 |  |" in md
           and "| cnn.com front page | Chrome | None |  | None | 0.0 | no load event |" in md
           and "No browser loaded: bbc" in md, f"recording report: {md}")

    # The machine's Root store is changed on a CI runner only, and the serial
    # is logged first, so the workflow's clean-up step can remove it.
    calls = []

    def fake_run(cmd, **_):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    try:
        trust_ca("ca.pem", "0a", env={}, run=fake_run)
        failures.append("trust_ca changed the Root store outside a CI runner")
    except RuntimeError:
        pass
    try:
        trust_ca("ca.pem", "0a", env={"GITHUB_ACTIONS": "false"}, run=fake_run)
        failures.append("trust_ca changed the Root store with GITHUB_ACTIONS=false")
    except RuntimeError:
        pass
    expect(not calls, f"no certutil call outside a CI runner: {calls}")
    with tempfile.TemporaryDirectory() as d:
        log = Path(d) / "ca.log"
        undo = trust_ca("ca.pem", "0a", env={"GITHUB_ACTIONS": "true", CA_LOG: str(log)}, run=fake_run)
        undo()
        expect(log.read_text(encoding="utf-8") == "0a\n" and calls == [
            ["certutil", "-addstore", "-f", "Root", "ca.pem"], ["certutil", "-delstore", "Root", "0a"]],
            f"trust_ca on a runner logs the serial, adds and removes it: {calls}")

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
    r.add_argument("--sites-archive", help="sites: a recording made by `bench.py record`")
    r.add_argument("--sites-sha256", help="sites: the SHA-256 of the recording's archive.json, which pins it")
    r.add_argument("--sites", default="", help="sites: comma-separated ids to measure (default: all; "
                                               + ", ".join(SITE_BY_ID) + ")")
    r.add_argument("--out", default="bench-results/results.json")
    r.add_argument("--summary", help="append the Markdown summary to this file ($GITHUB_STEP_SUMMARY)")
    r.add_argument("--source", default="", help="where the Glyph build came from, for the record")
    rec = sub.add_parser("record", help="record the real sites for --metrics sites (Windows; live network)")
    rec.add_argument("--browser", action="append", required=True, metavar="NAME=PATH",
                     help="a browser to record with; repeat")
    rec.add_argument("--out", required=True, help="an empty folder for the recording")
    rec.add_argument("--sites", default="", help="comma-separated ids (default: all)")
    rec.add_argument("--settle", type=int, default=MEMORY_SETTLE, choices=range(0, 601), metavar="0-600",
                     help="seconds after each load event the page reports again, as in a measured run")
    rec.add_argument("--summary", help="append the Markdown report to this file ($GITHUB_STEP_SUMMARY)")
    sub.add_parser("selftest", help="check the parts that need no browser")
    args = parser.parse_args()
    if args.cmd == "selftest":
        return selftest()
    if args.cmd == "record":
        return record_sites(args)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())

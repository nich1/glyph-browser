#!/usr/bin/env python3
"""Profile a Firefox-family browser's warm startup and idle time on Windows
with Gecko's own profiler, the way scripts/bench/bench.py measures them.

    profile.py run --exe PATH --out PROFILE.json [--warm S] [--idle S]
                   [--pref NAME=VALUE ...] [--work DIR]
    profile.py summarize PROFILE.json [--from MS] [--to MS] [--top N]
    profile.py selftest

`run` starts the browser on a new profile and a blank local page, waits
WARM seconds (0: no warm-up launch) and closes it by its window's close
button, as bench.py's warm startup does. It then starts the browser again
on that profile with the startup profiler on, waits for the page's load
event, idles IDLE seconds and closes the window again; Gecko writes the
profile of every process to PROFILE.json at shutdown. In Firefox 162's
tools/profiler/core/platform.cpp, profiler_init reads MOZ_PROFILER_STARTUP
(line 6303), _ENTRIES (6316), _INTERVAL (6375), _FEATURES (6405) and
_FILTERS (6419); profiler_shutdown writes to the file MOZ_PROFILER_SHUTDOWN
names (6495), and child processes get it emptied (6693-6694) so only the
parent writes, with every process's profile in it.
The milliseconds from starting the executable to the load event's report
are printed, the same measure as bench.py's warm startup, though the
profiler itself slows startup a little.

`summarize` prints, per process and thread, the CPU milliseconds the
profiler's samples carry (threadCPUDelta, from the `processcpu` feature),
and the functions with the most CPU, both within an optional window of
milliseconds from the parent process's start. Only the threads named in
THREADS are profiled, so the figures are theirs, not a whole process's. The file can also be opened
in profiler.firefox.com ("Load a profile from file"), which uploads
nothing unless asked to.

Nothing here connects anywhere but 127.0.0.1. Not run by CI: a diagnostic
for docs/perf/.
"""

import argparse
import http.server
import json
import os
import subprocess
import sys
import shutil
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench  # noqa: E402  (Win32, command, USER_JS)

PAGE = b"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>profile</title></head>
<body><p>profile</p><script>
addEventListener("load", () => fetch("/loaded?" + location.search.slice(1), {method: "POST"}));
</script></body></html>"""

# "processcpu" adds each sample's threadCPUDelta (feature list:
# tools/profiler/public/ProfilerState.h, PROFILER_FOR_EACH_FEATURE).
FEATURES = "js,stackwalk,processcpu"
THREADS = "GeckoMain,Compositor,Renderer,DOM Worker,StyleThread,Socket Thread,BgIOThreadPool,BackgroundThreadPool"


class Server:
    """Serves PAGE and records when each launch's load event reported."""

    def __init__(self):
        self.loaded = {}
        self.event = threading.Condition()
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(PAGE)))
                self.end_headers()
                self.wfile.write(PAGE)

            def do_POST(self):
                token = self.path.partition("?")[2]
                with outer.event:
                    outer.loaded.setdefault(token, time.perf_counter())
                    outer.event.notify_all()
                self.send_response(204)
                self.end_headers()

            def log_message(self, *args):
                pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def url(self, token):
        return f"http://127.0.0.1:{self.httpd.server_address[1]}/?{token}"

    def wait(self, token, timeout):
        with self.event:
            self.event.wait_for(lambda: token in self.loaded, timeout)
            return self.loaded.get(token)


def launch(win, server, exe, profile, token, env, idle, timeout=90):
    """One launch: returns milliseconds to the load event's report."""
    since = win.now()
    start = time.perf_counter()
    proc = subprocess.Popen(bench.command(exe, profile, server.url(token)), env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        loaded = server.wait(token, timeout)
        if loaded is None:
            raise RuntimeError(f"no load report within {timeout} s")
        time.sleep(idle)
        if not win.close_windows(win.tree(proc.pid, since)):
            raise RuntimeError("no window to close")
        # Writing the profile at shutdown takes a while with many processes.
        proc.wait(timeout=180)
        return (loaded - start) * 1000
    finally:
        win.kill_tree(proc.pid, since)


def run(args):
    win = bench.Win32()
    server = Server()
    work = Path(args.work or tempfile.mkdtemp(prefix="glyph-profile-"))
    try:
        return profile_in(args, win, server, work)
    finally:
        if not args.work:
            shutil.rmtree(work, ignore_errors=True)


def profile_in(args, win, server, work):
    profile = work / f"profile-{os.urandom(4).hex()}"
    profile.mkdir(parents=True)
    lines = [f'user_pref("{n}", {v});\n' for n, _, v in (p.partition("=") for p in args.pref)]
    (profile / "user.js").write_text(bench.USER_JS + "".join(lines), encoding="utf-8")
    if args.warm:
        ms = launch(win, server, args.exe, profile, "warmup", None, args.warm)
        print(f"warm-up launch: load event after {ms:.0f} ms, closed after {args.warm} s more")
    out = Path(args.out).resolve()
    env = dict(os.environ, MOZ_PROFILER_STARTUP="1", MOZ_PROFILER_SHUTDOWN=str(out),
               MOZ_PROFILER_STARTUP_FEATURES=FEATURES, MOZ_PROFILER_STARTUP_FILTERS=THREADS,
               MOZ_PROFILER_STARTUP_INTERVAL=str(args.interval),
               MOZ_PROFILER_STARTUP_ENTRIES=str(args.entries))
    ms = launch(win, server, args.exe, profile, "measured", env, args.idle)
    print(f"profiled launch: load event after {ms:.0f} ms; profile in {out}")
    return 0


# ---------------------------------------------------------------- summarize

def threads_of(profile):
    """Every thread of every process, with its process's start time (ms)."""
    found = []

    def walk(p):
        start = p["meta"].get("startTime", 0)
        for t in p.get("threads", []):
            found.append((start, t))
        for sub in p.get("processes", []):
            walk(sub)

    walk(profile)
    return found


def table(obj):
    """A Gecko profile table ({schema, data}) as a list of dicts."""
    schema = obj["schema"]
    keys = sorted(schema, key=schema.get)
    return [dict(zip(keys, row)) for row in obj["data"]]


def summarize_thread(t, offset, lo, hi, scale=1e-6):
    """(cpu ms, samples, Counter of self CPU by function, Counter of
    running CPU by function) for samples in [lo, hi) ms of the parent's
    timeline; OFFSET moves this process's times onto it. SCALE turns a
    threadCPUDelta into milliseconds (meta.sampleUnits: ns on Windows)."""
    strings = t.get("stringTable", [])
    frames = table(t["frameTable"]) if t.get("frameTable") else []
    stacks = table(t["stackTable"]) if t.get("stackTable") else []
    samples = table(t["samples"]) if t.get("samples") else []
    if samples and "threadCPUDelta" not in t["samples"]["schema"]:
        # Without it every sample would count as 0 ms: refuse instead.
        raise ValueError(f"thread {t.get('name')!r} has no threadCPUDelta: profile with the processcpu feature")
    names = [strings[f["location"]] if isinstance(f.get("location"), int) else "?" for f in frames]
    # Unsymbolicated native frames are bare addresses: one name for all.
    names = ["[native]" if n.startswith("0x") else n for n in names]
    cpu = 0.0
    own, running = Counter(), Counter()
    count = 0
    for s in samples:
        when = s.get("time", 0) + offset
        if not lo <= when < hi:
            continue
        # A sample's delta is null when there is no earlier sample to
        # compare with, and a row may omit trailing null columns.
        d = (s.get("threadCPUDelta") or 0) * scale
        cpu += d
        count += 1
        stack = s.get("stack")
        seen = set()
        first = True
        while stack is not None:
            name = names[stacks[stack]["frame"]]
            if first:
                own[name] += d
                first = False
            if name not in seen:
                running[name] += d
                seen.add(name)
            stack = stacks[stack]["prefix"]
    return cpu, count, own, running


SCALES = {"ns": 1e-6, "\u00b5s": 1e-3, "us": 1e-3}


def cpu_scale(meta):
    """Milliseconds per threadCPUDelta unit, from meta.sampleUnits; exits
    for a unit that is not time (Gecko can also give CPU cycles)."""
    units = meta.get("sampleUnits") or {}
    unit = units.get("threadCPUDelta")
    if unit not in SCALES:
        sys.exit(f"threadCPUDelta in {unit!r}: only ns and \u00b5s can be summed as time")
    return SCALES[unit]


def summarize(args):
    profile = json.loads(Path(args.file).read_text(encoding="utf-8"))
    base = profile["meta"].get("startTime", 0)
    scale = cpu_scale(profile["meta"])
    lo, hi = args.start, args.end
    rows = []
    for start, t in threads_of(profile):
        offset = start - base
        cpu, count, own, running = summarize_thread(t, offset, lo, hi, scale)
        rows.append((cpu, t.get("processName") or t.get("processType", "?"), t.get("pid"), t.get("name"),
                     count, own, running))
    rows.sort(key=lambda r: -r[0])
    print(f"window: {lo} to {hi} ms from the parent process's start")
    for cpu, proc, pid, name, count, own, running in rows:
        if cpu < args.min:
            continue
        print(f"\n{cpu:9.0f} ms CPU  {count:6d} samples  {proc} pid {pid}  {name}")
        for fn, ms in own.most_common(args.top):
            print(f"    self {ms:8.0f}  {fn[:150]}")
        for fn, ms in [r for r in running.most_common() if r[0] not in ("[native]", "(root)")][:args.top]:
            print(f"    on stack {ms:8.0f}  {fn[:150]}")
    return 0


def selftest():
    t = {
        "stringTable": ["root", "leaf"],
        "frameTable": {"schema": {"location": 0}, "data": [[0], [1]]},
        "stackTable": {"schema": {"prefix": 0, "frame": 1}, "data": [[None, 0], [0, 1]]},
        "samples": {"schema": {"stack": 0, "time": 1, "threadCPUDelta": 2},
                    "data": [[1, 10.0, 2000], [0, 20.0, 1000], [1, 99.0, 5000]]},
    }
    cpu, count, own, running = summarize_thread(t, 0, 0, 50, 1e-3)
    assert (cpu, count) == (3.0, 2), (cpu, count)
    assert own == Counter({"leaf": 2.0, "root": 1.0}), own
    assert running == Counter({"root": 3.0, "leaf": 2.0}), running
    # OFFSET moves samples: 60 and 70 fall in [0, 100), 149 does not.
    cpu, count, _, _ = summarize_thread(t, 50, 0, 100, 1e-3)
    assert (cpu, count) == (3.0, 2), (cpu, count)
    assert summarize_thread(t, 50, 0, 50, 1e-3)[:2] == (0.0, 0)
    # A sample at exactly HI is outside [LO, HI).
    assert summarize_thread(t, 0, 0, 20, 1e-3)[:2] == (2.0, 1)
    # A function twice on one stack (recursion) counts once on stack.
    r = dict(t, stackTable={"schema": {"prefix": 0, "frame": 1}, "data": [[None, 0], [0, 1], [1, 0]]},
             samples={"schema": {"stack": 0, "time": 1, "threadCPUDelta": 2}, "data": [[2, 1.0, 4000]]})
    _, _, own, running = summarize_thread(r, 0, 0, 10, 1e-3)
    assert own == Counter({"root": 4.0}), own
    assert running == Counter({"root": 4.0, "leaf": 4.0}), running
    # No threadCPUDelta column: refused, not summed as zero.
    bare = dict(t, samples={"schema": {"stack": 0, "time": 1}, "data": [[1, 10.0]]})
    try:
        summarize_thread(bare, 0, 0, 50)
    except ValueError:
        pass
    else:
        raise AssertionError("a thread without threadCPUDelta was summed")
    # Units: ns and microseconds scale to ms; anything else exits.
    assert cpu_scale({"sampleUnits": {"threadCPUDelta": "ns"}}) == 1e-6
    assert cpu_scale({"sampleUnits": {"threadCPUDelta": "\u00b5s"}}) == 1e-3
    for meta in ({"sampleUnits": {"threadCPUDelta": "variable CPU cycles"}}, {}):
        try:
            cpu_scale(meta)
        except SystemExit:
            pass
        else:
            raise AssertionError(f"unit of {meta} accepted")
    nested = {"meta": {"startTime": 5}, "threads": [t], "processes": [{"meta": {"startTime": 7}, "threads": [t]}]}
    assert [s for s, _ in threads_of(nested)] == [5, 7]
    print("profile.py selftest: ok")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--exe", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--warm", type=float, default=15, help="seconds of the warm-up launch; 0: none")
    r.add_argument("--idle", type=float, default=5, help="seconds to stay open after the load event")
    r.add_argument("--pref", action="append", default=[], help="NAME=VALUE, a user.js line (VALUE as JS)")
    r.add_argument("--work", help="folder for the profile (default: a new temporary folder)")
    r.add_argument("--interval", type=float, default=1, help="sampling interval, ms")
    r.add_argument("--entries", type=int, default=64 * 1024 * 1024, help="profiler buffer entries")
    s = sub.add_parser("summarize")
    s.add_argument("file")
    s.add_argument("--from", dest="start", type=float, default=0)
    s.add_argument("--to", dest="end", type=float, default=float("inf"))
    s.add_argument("--top", type=int, default=8)
    s.add_argument("--min", type=float, default=50, help="leave out threads under this many CPU ms")
    sub.add_parser("selftest")
    args = parser.parse_args()
    if args.cmd == "selftest":
        return selftest()
    return run(args) if args.cmd == "run" else summarize(args)


if __name__ == "__main__":
    sys.exit(main())

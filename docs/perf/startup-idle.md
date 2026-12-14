# Why Glyph's warm startup is slow and its tab process busy when idle

The Windows benchmark (`docs/BENCHMARKS.md`) measured, in run 49239446528,
Glyph's warm startup at about 5.6 s against Firefox 162.0's 1.0 s, and the
CPU time of Glyph's `tab` processes over two idle minutes at about 6 s
against Firefox's 0.16 s. LibreWolf matched Glyph on both.

**Cause.** Both come from bundled uBlock Origin with Glyph's filter-list
policy, on a profile it has not finished setting up. Glyph's own patches
and modules, its `glyph.cfg` and Firefox's session store are not the cause.
LibreWolf bundles uBlock Origin too, which is what the two share.

- **Warm startup.** The benchmark's first launch lasts 15 seconds. uBlock
  Origin has not yet written its compiled filter lists and its saved engine
  (the "selfie", scheduled `selfieDelayInSeconds`, 53, after the engine
  changes: uBlock Origin 1.77.4 `js/background.js:87`, `js/storage.js:1366-1369`) by
  then. On the measured launch it compiles every list again, and holds the
  page's request until it is done (`suspendUntilListsAreLoaded`, true where
  Firefox can suspend requests: `js/background.js:126`). The held requests
  go on when the lists are in memory (`js/storage.js:900-906`), or when
  `webRequest.start()` runs after the selfie or the lists have loaded
  (`js/start.js:408-434`, `js/traffic.js:1342-1363`).
  Glyph's window is painted before this; the page is what waits.
- **Idle.** The idle measurement starts on a new profile. In the two minutes
  measured, uBlock Origin's extension process (a `tab` process by its
  command line) is still writing the compressed list cache, optimising the
  network filter engine and creating the selfie: first-start work, done
  once per profile.

**Recommendation.** No patch. Measure uBlock Origin browsers on a profile
that uBlock Origin has finished setting up (the **warm** switch at 120
seconds or more; 90 was not always enough, below), and against Firefox with the same uBlock Origin
(`Firefox uBO=Firefox+ubo`), as `docs/perf/memory.md` recommends for
memory. Settings that would shorten the first-start work are listed under
[Options](#options).

## Evidence

### Benchmark: which part of Glyph costs the time

Run 49318569404, Glyph from Build (Windows x64) run 49263676482 (commit
ba3da57), one round, three warm launches each, one idle window each:

| Browser | Warm startup (ms, median) | Idle CPU, `tab` processes (ms) | Idle CPU, all (ms) |
|---|---|---|---|
| Glyph | 5704 | 6313 | 19500 |
| Glyph without uBlock Origin (`no-ubo`) | 961 | 78 | 11422 |
| Glyph without `glyph.cfg` (`no-cfg`) | 5743 | 6375 | 20188 |
| Firefox | 1055 | 63 | 15484 |
| Firefox with Glyph's uBlock Origin and policy (`ubo`) | 5780 | 6250 | 25219 |

Without uBlock Origin, Glyph starts faster than Firefox and its `tab`
processes are as quiet. Firefox given Glyph's uBlock Origin and policy is
as slow as Glyph. Removing `glyph.cfg` changes nothing. The `main` process's
idle CPU (11 to 19 s) is about the same in all five and is not part of the
gap.

### Benchmark: on a profile that has run 90 seconds

Run 49323123960, the same build, two rounds, **warm** 90 (the first launch
idles 90 s before it is closed; for idle and memory as well):

| Browser | Warm startup (ms) | Idle CPU, all (ms) | Idle CPU, `tab` processes, each round (ms) | Memory (MB) |
|---|---|---|---|---|
| Glyph | 1812 (n 6) | 3773 | 5048, 94 | 546 |
| Glyph without uBlock Origin | 812 (n 5) | 180 | 31, 16 | 403 |
| Glyph, uBlock Origin's default lists (`ubo-default-lists`) | 1683 (n 2) | 3164 | 4110, 62 | 523 |
| Firefox | 926 (n 4) | 805 | 47, 110 | 459 (n 1) |

With 90 seconds of first launch the warm-startup gap falls from 4.6 s to
0.9 s, and Glyph without uBlock Origin is again faster than Firefox. One
of Glyph's two idle rounds is still busy: on a profile's second launch
uBlock Origin schedules its list update `autoUpdateDelayAfterLaunch`, 37
s, after it is ready (`js/background.js:52`, `js/start.js:461-479`), and an
updated list is compiled again and invalidates the selfie, so the 90-second
first launch may also have closed before its selfie was written. uBlock
Origin's default lists behave the same, so this is not the choice of
lists. Eight launches across all browsers gave no report within 90 s and
are left out of the medians (the run's `errors`).

### Profiles: where the time goes

`scripts/bench/profile.py` ran the same launches locally (Windows 11, a
faster machine than the runner) with Gecko's startup profiler, on the same
Glyph build and on official Firefox 162.0 (`fetch-firefox.sh`'s verified
installer). Times are from the parent process's start.

| Launch | Page loaded (from the executable's start) | Window painted (`FirstContentfulPaint`, parent) | Page's `DOMComplete` | uBlock Origin's process, CPU in the first 4 s |
|---|---|---|---|---|
| Glyph, after a 15 s first launch | 3197 ms | 855 ms | 3154 ms | 2387 ms, still busy at 3 s |
| Glyph, after a 120 s first launch | 1340 ms | 955 ms | 1307 ms | 324 ms |
| Firefox, after a 15 s first launch | 917 ms | 1114 ms | 802 ms | 120 ms |

In the 15-second case, the extension process's samples are uBlock Origin
compiling lists from their text (`getCompiledFilterList`,
`compileFilters`, `StaticNetFilteringEngine.fromCompiled`, 676 ms on stack)
and writing caches; the parent process used 843 ms, less than Firefox's
1171 ms. Glyph's modules (`GlyphStrict`, `GlyphFirstRun`,
`GlyphDnsFiltering`, `GlyphFirstRunScreens`) were on the stack for under
5 ms in every profile, the idle one included.

The idle profile (new profile, 120 s from 17 s after the load) gives
uBlock Origin's process 2.8 s of CPU: `assetCacheWrite` and its
compression (`s14e-serializer.js`, 830 ms), `StaticNetFilteringEngine.optimize`
(666 ms) and the selfie.

After a first launch long enough for the selfie, Glyph's page still
arrives about 0.4 s after Firefox's on the local machine: uBlock Origin
loading its selfie while it holds the first request. That is the price of
filtering from the first request, the feature itself.

### Not explained

- The `main` process's idle CPU on the runner (11 to 19 s in two minutes
  for every Firefox-family browser) was not profiled; it is the same with
  and without Glyph's changes.
- How long a first launch must last before the next starts fast was not
  measured beyond 15, 90 (CI) and 120 seconds (local).
- Whether the busy idle round of run 49323123960 was uBlock Origin's list
  update was inferred from its code, not profiled.
- With the selfie in place Glyph's warm startup is still about 0.4 s
  (local) to 0.9 s (CI, possibly without a selfie) behind Firefox's.

## Options

These are settings, not patches; `settings/policies.json` belongs to the
settings investigation. uBlock Origin merges administrator values over its
hidden settings (`hiddenSettingsAdmin`, `js/storage.js:228-229`), read from
its managed storage (`js/storage.js:1391-1397`); which managed keys carry
them was not checked here.

1. Lower `selfieDelayInSeconds` (53) so a short first session already
   saves the engine. Costs some CPU in the first minute.
2. Drop `curben-phishing` from the policy, or accept it: it is the one list
   in Glyph's policy that uBlock Origin 1.77.4 does not ship
   (`assets/assets.json` gives it no local copy and marks it off by
   default), so a new profile downloads it before it can compile it.
3. `cacheStorageCompression` false (true by default, `js/background.js:56`)
   removes the compression step of cache writes (about a third of the idle
   CPU above) at the cost of a larger cache on disk.

## Reproducing

    gh workflow run bench.yml -f run-id=49263676482 -f rounds=1 \
      -f metrics=warm-startup,idle -f settings=own \
      -f "measure=Glyph;Glyph no-ubo=Glyph+no-ubo;Glyph no-cfg=Glyph+no-cfg;Firefox;Firefox uBO=Firefox+ubo"

    python scripts/bench/profile.py run --exe PATH/glyph.exe --out warm.json --warm 15 --idle 10
    python scripts/bench/profile.py summarize warm.json --to 4000

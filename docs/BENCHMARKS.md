# Benchmarks

How fast Glyph is next to official Firefox of the same version and Google
Chrome, measured the same way on every Windows build of main. The first use
is to know where Glyph stands; the second is to see how much of any gap with
Firefox comes from how Glyph is built. Mozilla's release builds use
profile-guided optimisation (PGO) and link-time optimisation (LTO). Every
Glyph build uses thin LTO; the nightly and release builds also use PGO,
and pull-request and push builds don't (`docs/BUILDING.md`, "Profile-guided
optimisation"). For that, repeatability across runs matters more than the
absolute numbers.

## Where it runs

`.github/workflows/bench.yml` runs `scripts/bench/bench.py` on a
`windows-2025` GitHub runner:

- after each successful "Build (Windows x64)" run of main: the push builds,
  without PGO, and the scheduled nightly build, with PGO. The run's
  summary names the build run; `gh run view <id> --json event` says which
  (`push` or `schedule`);
- on a pull request that changes the benchmark itself (the workflow or
  `scripts/bench/`), against main's latest Windows build;
- by hand (Actions, "Benchmark (Windows)", Run workflow), optionally with
  the run id of another Windows build of this repository, a number of
  rounds and the diagnostic switches below.

### Diagnostic switches

Run by hand, the workflow also takes (all passed to `bench.py run`):

- **metrics**: which of `startup`, `memory`, `speedometer` to run;
- **measure**: the browsers, separated by `;`. Besides `Glyph`, `Firefox`
  and `Chrome`, a browser can be a copy of Glyph or Firefox with changes,
  written `NAME=BASE+CHANGE+...`: `no-ubo` (no bundled uBlock Origin and no
  policies for it), `ubo` (Glyph's uBlock Origin file and Glyph's policies
  for it), `ubo-default-lists` (no filter-list policy: uBlock Origin's own
  defaults), `no-policies`, `no-cfg` (no `glyph.cfg`), and
  `pref:NAME=VALUE` (a line in the profile's `user.js`). For example
  `Firefox uBO=Firefox+ubo`;
- **settle**: seconds of idle before the memory readings (15 by default);
- **warm**: memory on a profile that has run once: the browser starts on
  it, idles that many seconds, and is closed by its window's close button
  before the measured launch;
- **procinfo**: Glyph and Firefox start with Marionette (without its
  automation preferences: `remote.prefs.recommended` false), and after the
  readings the benchmark records each process's type from
  `ChromeUtils.requestProcInfo`, about:memory's reports of every process,
  a few preferences and the active add-ons. The summary gains a table of
  memory by process type. Marionette itself is then part of what is
  measured, so compare totals from runs without it.

`docs/perf/memory.md` used these to explain Glyph's memory against Firefox.

Results are in the run's job summary and in its `bench-results` artifact
(`results.json`: every sample, the browsers' versions, the runner, the
errors). Nothing fails on the numbers: the job fails only when a measurement
produced no result at all for some browser.

## What is compared

| Browser | Where it comes from |
|---|---|
| Glyph | The `glyph-windows-x64` artifact of the build, unpacked. As shipped: its `glyph.cfg`, `policies.json` and bundled uBlock Origin all apply |
| Firefox | Official Firefox at the version in `version`, win64 en-US, from archive.mozilla.org. `scripts/bench/fetch-firefox.sh` checks `SHA512SUMS` against its signature with the key in `keys/` (as `scripts/fetch.sh` does for the source) and the installer against `SHA512SUMS`, then unpacks the installer's `core/` folder without installing |
| Chrome | The Google Chrome preinstalled on the runner image; its version is in the summary |

Speedometer 3.1 comes from WebKit's repository at a pinned commit
(`scripts/bench/fetch-speedometer.sh`) and is served from 127.0.0.1 by the
benchmark itself, never from browserbench.org.

## Method

Each measurement starts the browser as a user would: its executable, a new
empty profile folder and one URL on the command line. No WebDriver,
Marionette or DevTools connection is used. A driver adds its own start-up
cost, which differs between browsers, and Marionette changes the browser it
drives with its own set of preferences. Pages report back to a small HTTP
server the script runs on 127.0.0.1.

- **Cold startup**: milliseconds from starting the executable to the moment
  the local server receives the request a blank local page sends from its
  load event. Three launches per browser per round.
- **Memory**: a local page that embeds six of Speedometer's bundled web apps
  (a news site, a code editor, a chart, two TodoMVC apps, a stock chart) in
  iframes is loaded; once its load event has fired the browser idles for 15
  seconds, then the private working set (Task Manager's "Memory" column,
  `PrivateWorkingSetSize` from `GetProcessMemoryInfo`) of every process in
  the browser's process tree is summed. The median of three readings two
  seconds apart is the sample.
- **Speedometer 3.1**: a local page waits 10 seconds for the new profile's
  start-up work to settle, then opens Speedometer with
  `?startAutomatically&iterationCount=5` (both parameters are read in
  Speedometer's `resources/params.mjs`). A small script the server adds to
  Speedometer's `index.html` reads the score that Speedometer passes to
  `benchmarkClient.didFinishLastIteration` (`resources/main.mjs`,
  `resources/benchmark-runner.mjs`), the number its results page shows, and
  posts it to the local server.

Fairness:

- every launch gets a new profile folder, deleted afterwards;
- browsers take turns: round 1 runs Glyph, Firefox, Chrome; round 2 Firefox,
  Chrome, Glyph; and so on, so a slow minute on the shared machine does not
  land on one browser only. Three rounds by default;
- before the rounds, each browser is started once and not counted, so no
  browser pays alone for reading its files from disk for the first time;
- the same window size, 1024 by 768 at the top left of the screen (Chrome's
  `--window-size` and `--window-position`; Firefox's and Glyph's `-width`,
  `-height`, `-left`, `-top`, read by `BrowserContentHandler.sys.mjs`,
  `getFeatures`). The window size each browser's page reported is in the
  summary and in `results.json`. The two flags do not mean quite the same:
  in run 47715961885 Chrome's page saw an outer window of 1024 by 768 and a
  viewport of 1008 by 673, Firefox's and Glyph's an outer window of 1040 by
  776 and a viewport of 1024 by 683. Speedometer runs its apps in an iframe
  of fixed size (800 by 600), so its score is not affected;
- Firefox and Glyph get `-wait-for-browser`, so the process the benchmark
  starts stays the parent of the whole browser
  (`browser/app/winlauncher/LauncherProcessWin.cpp`, `ProcessCmdLine`) and
  memory covers every process;
- Chrome gets `--no-first-run` and `--no-default-browser-check`; Firefox and
  Glyph get a `user.js` with
  `datareporting.policy.dataSubmissionPolicyBypassNotification` and
  `termsofuse.bypassNotification` set to true, which stop official Firefox
  opening its data-reporting notice tab or terms-of-use dialog on a new
  profile (`toolkit/components/telemetry/app/TelemetryReportingPolicy.sys.mjs`,
  `_shouldNotifyDataReportingPolicy` and `_shouldShowTOU`). Glyph shows
  neither anyway: `glyph.cfg` locks
  `datareporting.policy.dataSubmissionEnabled` to false, which the notice
  checks (`TelemetryReportingPolicy.sys.mjs:866`), and Glyph is not built as
  `MOZILLA_OFFICIAL`, so `termsofuse.bypassNotification` already defaults to
  true (`browser/app/profile/firefox.js:1989-1993`). No other setting
  of any browser is changed.

A URL on the command line takes the place of the first-run welcome page in
Firefox and Glyph: `openBrowserWindow` in `BrowserContentHandler.sys.mjs`
asks for the default start pages (`getFirstWindowArgs`) only when it is given
no URL.

## Reading the results

The summary has, for each measurement and browser, the median, minimum and
maximum of the samples and the spread, (max - min) / median. Compare
medians. Treat a difference smaller than the spreads of the two browsers as
no difference. A second run of the same build is the best guide to the
noise; the "Run workflow" button makes one.

For Glyph against Firefox, the summary also gives Glyph's median as a share
of Firefox's. The two run the same engine at the same version, so a gap
there comes from how they are built (a push build of Glyph has thin LTO and
no PGO; the nightly has thin LTO and PGO; Mozilla's release builds use
both, with their own LTO settings) or from what Glyph turns on or off (uBlock Origin, its
settings). Chrome is there as an outside reference.

## PGO before and after

Measured on 2026-12-12 for pull request #126: a Windows build without PGO
(a pull-request build of 2149a08, run 48951123732) and one with it (of
0b80396, run 49007288125). Between the two commits the files that go into
the browser (`build/`, `patches/`, `settings/`, `branding/`, `extensions/`,
`version` and `scripts/apply*`) differ only in two comment lines of
`build/mozconfig`; the rest of the difference is CI. Each was benchmarked twice with five rounds against Firefox 162.0
(Chrome not measured). GitHub gave every PGO run a different CPU model from
its non-PGO pair, so the absolute numbers don't compare; Glyph's median as
a share of Firefox's in the same run does.

| Glyph / Firefox, median | Without PGO | With PGO |
|---|---|---|
| Speedometer 3.1 (higher is better) | 0.680, 0.673 | 0.852, 0.815 |
| Cold startup (lower is better) | 1.297, 1.273 | 1.173, 1.244 |
| Memory (lower is better) | 2.00, 2.24 | 2.38, 2.17 |

| Run | Build | CPU | Speedometer, Glyph / Firefox | Startup ms | Memory MB |
|---|---|---|---|---|---|
| 48964820482 | without PGO | Intel Xeon Platinum 8573C | 10.1 / 14.9 | 2463 / 1899 | 958 / 478 |
| 49036798849 | without PGO | Intel Xeon 6973P-C | 11.6 / 17.2 | 2216 / 1741 | 1094 / 489 |
| 49031377170 | with PGO | AMD EPYC 9V74 | 16.5 / 19.4 | 1744 / 1486 | 1150 / 484 |
| 49036801049 | with PGO | AMD EPYC 9V74 | 14.5 / 17.8 | 1923 / 1546 | 1052 / 485 |

PGO closes about half of Glyph's Speedometer gap with Firefox: from about
two thirds of Firefox's score to about five sixths, in both pairs. Startup
moves a little in Glyph's favour, by less than the spread between the two
runs of each build. Memory doesn't change: the two kinds of build overlap,
and Glyph's spread here (up to 29%) is larger than any difference
(`docs/perf/memory.md` explains what makes up Glyph's number). The rest of
the Speedometer gap was not traced; Glyph's builds still differ from
Mozilla's in other ways, among them thin LTO for C++ only and no
`MOZILLA_OFFICIAL` (`build/mozconfig`).

## Noise and limits

- GitHub's runners are shared virtual machines. Another tenant's load, disk
  speed and CPU model vary between runs; the CPU is in the summary. Compare
  runs on the same CPU model when it matters.
- The runners have no GPU. Browsers fall back to software rendering, so
  there are no graphics benchmarks (MotionMark and the like would measure
  the fallback, not the browser). Speedometer's score is lower than on a
  desktop for all three browsers.
- "Cold" startup is cold for the profile, not for the disk: Windows keeps
  the executables in its file cache after the warm-up start, and the runner
  cannot empty that cache.
- Firefox and Chrome are measured as they ship, with their own background
  work on a new profile (Chrome's component updates, Firefox's update check
  and remote settings) and network access. Glyph does what it ships to do,
  including uBlock Origin's filter list loading.
- Every launch is a browser's first start on a new profile, so first-start
  work counts in every sample. For Glyph that includes installing and
  starting the bundled uBlock Origin and loading its filter lists, which a
  user's browser does once; Firefox and Chrome have no such extension. Part
  of any gap between Glyph and Firefox may be this. The **warm** switch
  measures a profile that has started once; `docs/perf/memory.md` has the
  numbers.
- The process tree is every process started after the launch whose parent
  is the browser or one of its processes. Windows reuses process ids and a
  process keeps the id of a parent that has exited, so without the
  start-time condition an unrelated older process (the Actions runner's own)
  could be counted, and killed at the end of the run.
- Memory counts every process the browser started, its uBlock Origin
  extension process included for Glyph. It does not count memory shared
  between processes, so it is not the whole cost of a browser either.
- A pull request's benchmark runs its own scripts against main's build, so
  it shows whether the benchmark works, not how the pull request changes
  Glyph's speed.

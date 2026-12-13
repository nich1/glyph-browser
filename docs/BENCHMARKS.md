# Benchmarks

How fast Glyph is next to official Firefox of the same version and Google
Chrome, measured the same way on every Windows build of main. The first use
is to know where Glyph stands; the second is to see whether building with
profile-guided optimisation and link-time optimisation (which Mozilla's
release builds use and `build/mozconfig` does not) closes any gap with
Firefox. For that, repeatability across runs matters more than the absolute
numbers.

## Where it runs

`.github/workflows/bench.yml` runs `scripts/bench/bench.py` on a
`windows-2025` GitHub runner:

- after each successful "Build (Windows x64)" run of main;
- on a pull request that changes the benchmark itself (the workflow or
  `scripts/bench/`), against main's latest Windows build;
- by hand (Actions, "Benchmark (Windows)", Run workflow), optionally with
  the run id of another Windows build of this repository, a number of
  rounds and the diagnostic switches below.

The automatic runs measure cold startup, memory and Speedometer. The
measurements under "On demand" below (`jetstream`, `motionmark`,
`warm-startup`, `tabs`, `idle`, `video`) run only when a manual run's
**metrics** input names them, so the run after each build stays as long as
it was. They use the switches below too: **warm** applies to `idle`, and
sets the first launch's seconds for `warm-startup`; **settle** is the wait
before each `tabs` reading and before `idle` starts measuring. One more
input, **idle**, is the seconds `tabs` idles before its idle reading and
`idle` measures: `bench.py` defaults to 300 (five minutes), the workflow to
120, because five minutes in each of the two, per browser and round, add
half an hour to a three-round run with three browsers. The section
"Seconds per run" of a run's summary gives what each measurement costs, to
choose rounds and metrics that fit the job's `timeout-minutes`. All six
with three browsers took 38 to 50 minutes a round on GitHub runners: two
rounds fit in 150 minutes, three did not (run 49143942929 was stopped
during its last MotionMark). `results.json` is written after every round,
marked `"partial"`, so a run stopped by the limit keeps the rounds it
finished in the `bench-results` artifact; its summary is not written.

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

The on-demand measurements' files come from `scripts/bench/fetch-benchmark.sh`,
also served from 127.0.0.1, each fetched only when a run asks for it:

| What | Source | Licence |
|---|---|---|
| JetStream 2.2 | github.com/WebKit/JetStream, commit `332d8ee1e4d5`, the head of its `JetStream2.2` branch | Apple's BSD-style licence in `index.html` and `JetStreamDriver.js`; each test's files carry their authors' licence headers (`web-tooling-benchmark/` a `LICENSE` file) |
| MotionMark 1.3.3 | github.com/WebKit/MotionMark, commit `1836c190e3a6`, the head of its `motionmark-release-1.3.3` branch | Apple's BSD-style licence (`LICENSE`) |
| Video | "Artemis I Core Stage Arrival - Full Timelapse" from Wikimedia Commons, checked against its SHA-256: 1920 by 1080 VP9 with an Opus audio track, WebM, 124 seconds, 56 MB | Public domain (a NASA work) |

Git checks each repository's commit hash over its whole tree. Nothing is
committed to this repository or passed on: CI fetches the files and serves
them, unchanged on disk, to a browser on the same machine, which the BSD
licences allow without conditions (their conditions are for
redistribution).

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

### On demand

- **JetStream 2.2**: as Speedometer: a local page waits 10 seconds, then
  opens JetStream with `?report=true`, which makes `Driver.initialize` start
  the run by itself (`JetStreamDriver.js`, `initialize`). The score is the one
  the page shows, `geomean()` of every benchmark's score, which `Driver.start`
  computes and then passes on by calling `reportScoreToRunBenchmarkRunner`
  (`JetStreamDriver.js`, `start`). A small script the server adds to
  JetStream's `index.html` replaces that call and posts the same number. A
  benchmark that throws, or a file that cannot be loaded, is reported as a
  failure.
- **MotionMark 1.3.3**: a local page waits 10 seconds, then opens MotionMark.
  MotionMark has no parameter to start by itself, so the script the server
  adds to its `index.html` starts it as the "Run Benchmark" button does
  (`benchmarkController.startBenchmark()`, the button's `onclick`), once
  MotionMark has measured the display's frame rate
  (`frameRateDeterminationComplete`, `resources/runner/motionmark.js`).
  MotionMark targets the common rate nearest the one it measures over 300
  animation frames (`determineFrameRate`), and a score at another target is
  not comparable: in run 49138429385 it measured 45 for Glyph and 60 for
  Firefox and Chrome. So the script passes 60 on for every browser, and
  records the rate measured (`results.json`, `on_demand_detail`,
  `measured`). At
  the end the runner calls `didFinishLastIteration`
  (`resources/runner/benchmark-runner.js`, `runMultipleIterations`), whose
  `showResults` shows `scoreCalculator.score` (`motionmark.js`); the script
  posts the same number, with the confidence bounds, the frame rate used
  and the stage size (`results.json`, `on_demand_detail`). In a 1024 by 768
  window MotionMark picks its 900 by 600 "medium" stage
  (`determineCanvasSize`). About five minutes per run: eight tests of 30
  seconds each.
- **Warm startup**: cold startup's measure on a profile that has run once:
  the browser starts on a new profile, idles 15 seconds (the **warm**
  switch's seconds when set), and is closed by its window's close button,
  as for warm memory; then the measured launch starts on that profile.
  Three launches per browser per round, each with its own profile.
- **Memory with 1, 10 and 30 tabs** (`tabs`): the browser starts on a local
  page that holds one of Speedometer's apps in an iframe, the same apps as
  the memory measurement, taken in turn. More tabs are opened one at a time
  the way another program opens a link: the browser's executable is started
  again with the same profile and one URL, hands the URL to the running
  browser and exits. Firefox and Glyph find the running browser by the
  profile's path (`toolkit/xre/nsAppRunner.cpp:5729-5780`) and open one
  such URL in the existing window (`BrowserContentHandler.sys.mjs:1803-1819`)
  as a new tab (`browser.link.open_newwindow`, 3, `firefox.js:1124`, read in
  `BrowserDOMWindow.sys.mjs:286-295`, unless a Nimbus experiment sets the
  `externalLinkHandling` feature's `openBehavior`); with two URLs or more they would open
  a new window, hence one at a time. Chrome started on a profile already
  in use passes its URL to the browser running on it as well (this source
  was not read; the runs show it: every tab reports its load to the same
  server while one process tree is measured). Each tab reports its load
  event (which waits for its iframe) before the next is opened. The private
  working set of the tree is read as for memory, after the **settle**
  seconds: at 1, 10 and 30 tabs; after the **idle** seconds more at 30
  tabs; and after closing back to 1 tab, a leak check. To close, one more
  tab is opened on a local page that sends "close" on a `BroadcastChannel`;
  every tab but the first then reports that it is closing, calls
  `window.close()`, and reports again if it is still open three seconds
  later (a report sent from `pagehide` did not arrive from Edge's closing
  tabs in a local trial). A page may close its own tab when that
  tab has a single history entry, which a tab opened from the command line
  and never navigated has: in Firefox and Glyph `BrowsingContext::IsScriptClosable`
  (`docshell/base/BrowsingContext.cpp:357-360`), checked in
  `nsGlobalWindowOuter::CloseOuter` (`dom/base/nsGlobalWindowOuter.cpp:6090-6101`);
  in Chrome `DOMWindow::Close` refuses only when the page was not opened by
  a script and its history has more than one entry
  (`third_party/blink/renderer/core/frame/dom_window.cc:653-654` on
  Chromium's main branch, read on 2026-12-13). Each tab reports its history length, and the
  measurement fails if a tab has more than one entry, is not told to close
  within 60 seconds, or is still open. No setting of any browser changes. The other
  way, a page opening tabs with `window.open`, meets each browser's popup
  blocker, since no user has clicked: it would need Firefox's
  `dom.disable_open_during_load` (true, `firefox.js:1342`) turned off, its
  `dom.popup_maximum` (`StaticPrefList.yaml:2717`) raised, and Chrome's
  `--disable-popup-blocking` switch: three different changes to the
  browsers under test, so it was not used.
- **Idle background work** (`idle`): the browser starts on a blank local
  page (the startup page); from **settle** seconds after its load event, for
  the **idle** seconds, the benchmark samples the browser's process tree
  once a second and reports:
  - the CPU time (kernel plus user, `GetProcessTimes`) the tree used in
    that time. A handle to each process is kept from the first sample that
    sees it, so a process that exits before the end still counts; one that
    starts and ends between two samples is missed;
  - context switches onto the tree's threads, the nearest per-process count
    of wake-ups Windows gives without administrator rights or a trace
    session: each thread's count from `NtQuerySystemInformation`
    (`SystemProcessInformation`). A thread's last second before it exits is
    missed;
  - outbound TCP connections: the distinct (local address and port, remote
    address and port) of the tree's processes in `GetExtendedTcpTable`,
    neither listening nor to a loopback address (so not to the benchmark's
    own 127.0.0.1 server). A connection opened and closed between two
    samples is missed;
  - UDP endpoints: the tree's UDP sockets in `GetExtendedUdpTable` bound to
    a non-loopback address. UDP keeps no remote end, so these count
    sockets, not destinations.

  `results.json` (`on_demand_detail`) also has the CPU time per kind of
  process (Chrome's `--type`, the last argument of a Firefox or Glyph
  child process, "main" for the process started without one), read from
  each process's command line.

  This measures background work, not privacy: the summary gives counts,
  not where connections went. DNS lookups the browser hands to Windows are
  made by Windows' DNS client service, not a browser process, and do not
  appear; DNS over HTTPS does, as a TCP connection.
- **Video** (`video`): a local page plays the clip muted (no browser plays
  sound by itself without a user's gesture), looped, in a 960 by 540
  element, started by the page's own `play()` call once it listens for
  `playing` (with the `autoplay` attribute instead, run 49165146702 once saw
  Firefox not report playback within 90 seconds; a refused `play()` is now
  reported with its reason, and a start that never comes with the page's
  last visibility and media state). From the `playing` event, the tree's CPU time is measured as for
  `idle` over 60 seconds, with the same split by kind of process in
  `results.json`. The page then reports `getVideoPlaybackQuality()`'s
  dropped frames over the same 60 seconds, a row of its own: a browser that
  drops frames does less work. The measurement fails if the video is not
  1920 by 1080, stops, or the page was hidden. The codec is VP9 in WebM,
  which Firefox, Glyph and Chrome all decode in software on the runner,
  which has no GPU (H.264 in Firefox on Windows needs the system's Media
  Foundation decoder). The muted Opus track may still be decoded. Glyph's
  Fingerprinting Protection does not change `getVideoPlaybackQuality`: its
  target, `VideoElementPlaybackQuality` (`RFPTargets.inc:56`), is in neither
  default target list (`RFPTargetsDefault.inc`,
  `RFPTargetsDefaultBaseline.inc`).

The summary has a table of the median seconds one run of each measurement
took, per browser.

### Fairness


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
there comes from how they are built (Glyph's build has no profile-guided or
link-time optimisation) or from what Glyph turns on or off (uBlock Origin,
its settings). Chrome is there as an outside reference.

## Noise and limits

- GitHub's runners are shared virtual machines. Another tenant's load, disk
  speed and CPU model vary between runs; the CPU is in the summary. Compare
  runs on the same CPU model when it matters.
- The runners have no GPU. Browsers fall back to software rendering, so
  MotionMark, run on demand, measures software drawing (that is, it measures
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

# Benchmarks

How fast and how big Glyph is next to official Firefox of the same version
(the control), LibreWolf (the competitor) and Google Chrome, measured the same
way on Windows. The first use is to know where Glyph stands; the second is to
see how much of any gap with Firefox comes from how Glyph is built. Mozilla's
release builds use profile-guided optimisation (PGO) and link-time
optimisation (LTO). Every Glyph build uses thin LTO, on Windows
cross-language (Rust and C++ together); the nightly and release builds also
use PGO, on Windows for Rust too, and pull-request and push builds don't
(`docs/BUILDING.md`, "Profile-guided optimisation" and "Optimisation
flags"). For that,
repeatability across runs matters more than the absolute numbers. Only
performance and size are measured: no privacy or compatibility scores
(owner's decision of 2026-12-13).

## Where it runs

`.github/workflows/bench.yml` runs `scripts/bench/bench.py` on a
`windows-2025` GitHub runner:

- after each successful "Build (Windows x64)" run of main: the push builds,
  without PGO, and the scheduled nightly build, with PGO. The run's
  summary names the build run; `gh run view <id> --json event` says which
  (`push` or `schedule`);
- on a pull request that changes the benchmark itself (the workflow or
  `scripts/bench/`), against main's latest Windows build;
- by hand (Actions, "Benchmark (Windows)", Run workflow, or
  `gh workflow run bench.yml`), optionally with the run id of another Windows
  build of this repository, a number of rounds and the switches below.

The two automatic runs measure Glyph, Firefox and Chrome on their own
defaults, as before. The full suite, which adds LibreWolf and the
matched-settings pass, runs by hand: those are the manual run's defaults
(owner's decision of 2026-12-13). Every run, automatic or not, ends with the
size report.

The automatic runs measure cold startup, memory and Speedometer. The
measurements under "On demand" below (`jetstream`, `motionmark`,
`warm-startup`, `tabs`, `idle`, `video`), and the real sites (`sites`,
"Real sites" below), run only when a manual run's
**metrics** input names them, so the run after each build stays as long as
it was. They use the switches below too: **warm** applies to `idle`, and
sets the first launch's seconds for `warm-startup`; **settle** is the wait
before each `tabs` reading and before `idle` starts measuring. One more
input, **idle**, is the seconds `tabs` idles before its idle reading and
`idle` measures: `bench.py` defaults to 300 (five minutes), the workflow to
120, because five minutes in each of the two, per browser and round, add
half an hour to a three-round run with three browsers. The section
"Seconds per run" of a run's summary gives what each measurement costs, to
choose rounds and metrics that fit the job's `timeout-minutes` (330 for a
manual run). All six took 13 to 17 minutes per browser and round on
GitHub runners. A manual run measures seven browsers by default (Glyph,
Firefox, LibreWolf and Chrome, then the first three again with matched
settings), so one round of all six is about two hours and two rounds come
close to 330 minutes (run 49180835439, seven browsers and two rounds, lost
its runner after 264 minutes, cause unknown). With `settings` set to `own`
(four browsers), two rounds took 3 hours 24 minutes in run 49210940178,
80 minutes of it two runs that gave no score (see JetStream and
MotionMark below); three rounds would be about 3.5 hours without such
runs. `results.json` is written after every round, marked
`"partial"`, so a run stopped by the limit keeps the rounds it finished in
the `bench-results` artifact; its summary is not written.

### Diagnostic switches

Run by hand, the workflow also takes (all passed to `bench.py run`):

- **metrics**: which of `startup`, `memory`, `speedometer` to run;
- **measure**: the browsers, separated by `;`, by default
  `Glyph;Firefox;LibreWolf;Chrome`. LibreWolf is downloaded only when this
  names it. A browser can also be a copy of Glyph, Firefox or LibreWolf with
  changes, written `NAME=BASE+CHANGE+...`: `no-ubo` (no bundled uBlock Origin
  and no policies for it), `ubo` (Glyph's uBlock Origin file and Glyph's
  policies for it), `ubo-default-lists` (no filter-list policy: uBlock
  Origin's own defaults), `no-policies`, `no-cfg` (no `glyph.cfg`),
  `matched` (the matched settings below), `pref:NAME=VALUE` (a line in
  the profile's `user.js`) and `lock:NAME=VALUE` (the preference set and
  locked through the `Preferences` policy, merged into the copy's
  `policies.json`: for a preference Firefox resets at startup, which a
  `user.js` line cannot hold). For example `Firefox uBO=Firefox+ubo`.
  `@features` stands for the browsers of the feature cost map (below);
- **settings**: `own` measures the browsers as **measure** gives them, each
  on its own defaults; `matched` measures a copy of each Firefox-family
  browser with the `matched` change instead, named `<browser> matched`, and
  leaves Chrome out; `both` (the default) does the two in one run, so the two
  passes share the runner and interleave;
- **settle**: seconds of idle before the memory readings (15 by default);
- **warm**: memory on a profile that has run once: the browser starts on
  it, idles that many seconds, and is closed by its window's close button
  before the measured launch;
- **sites-recording**: for `sites`, `RUNID:SHA256`: replay the
  `sites-recording` artifact of run RUNID, whose `archive.json` must have that
  SHA-256 (both are in the recording run's summary). Empty, the run records
  the sites first (Real sites, below);
- **procinfo**: Glyph, Firefox and LibreWolf start with Marionette (without its
  automation preferences: `remote.prefs.recommended` false), and after the
  readings the benchmark records each process's type from
  `ChromeUtils.requestProcInfo`, about:memory's reports of every process,
  a few preferences and the active add-ons. The summary gains a table of
  memory by process type. Marionette itself is then part of what is
  measured, so compare totals from runs without it.

`docs/perf/memory.md` used these to explain Glyph's memory against Firefox.
With **procinfo**, the preferences recorded include the ones the matched pass
sets, so a run can show that it took effect in each browser.

Results are in the run's job summary and in its `bench-results` artifact
(`results.json`: every sample, the browsers' versions, the runner, the
errors, and the size report under `size`). Nothing fails on the numbers: the job fails only when a measurement
produced no result at all for some browser. One exception, `MAY_FAIL` in
`bench.py`: LibreWolf's own-defaults Speedometer may give no result when
every error of it is Speedometer's "0-time total" (see Noise and limits),
and its own-defaults video when every error of it is a refused `play()`
(see Video under "On demand"). A
hang or any other error still fails the job, and the summary names the
allowed one under "Allowed to give no result".

## On your own PC

`scripts/bench/run-on-pc.ps1` runs the same harness on a Windows PC, for
the owner's final run (owner's decision of 2026-12-13: CI plus a final run
on the owner's own PC, on demand). It calls the same `bench.py run` and
`size.py report` as the workflow's manual run, with the same defaults for
what is measured (Glyph, Firefox, LibreWolf and Chrome; settings `both`;
startup, memory and Speedometer; three rounds), and writes `results.json` and `summary.md` in
the same format as the `bench-results` artifact. A PC run and a CI run can
so be read with the same tools; `results.json`'s `runner` names the PC's
CPU and memory, and its `source` starts with `PC run:`.

From a clone of this repository, in PowerShell (Windows PowerShell 5.1 or
PowerShell 7), first check what it needs, without downloading or running
anything (when Glyph is to come from CI, `gh auth status` asks
api.github.com whether `gh` is signed in):

```
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\bench\run-on-pc.ps1 -CheckOnly
```

then run it the same way without `-CheckOnly`. `Get-Help
scripts\bench\run-on-pc.ps1 -Full` lists every option. `-ExecutionPolicy
Bypass` applies to that one command only; nothing changes the PC's policy.

**What it needs** (it checks each and stops with a message naming what is
missing). None of it needs administrator rights except, possibly, 7-Zip's
installer; the script itself never asks for them:

- 64-bit Windows 10 or 11;
- Python 3.10 or newer (python.org, "Install for me only"). `bench.py` and
  `size.py` use only Python's standard library; their selftests pass on
  3.14;
- Git for Windows: its own `bash.exe` (never WSL's) runs the same download
  and verification scripts CI runs, with its `curl`, `gpg`, `sha256sum` and
  `sha512sum`;
- 7-Zip (`7z.exe` on `PATH` or in its usual folders), which those scripts
  use to unpack Firefox's installer and LibreWolf's zip;
- GitHub CLI (`gh`), signed in by the owner (`gh auth login`), only to
  download a Glyph build from CI. The script never signs in itself, reads no
  stored credential and passes no token;
- Google Chrome installed, to measure Chrome. The script uses the installed
  copy and never installs or updates it; without one, Chrome is left out
  with a warning;
- about 5 GB free where the work folder is (checked; the space a run uses
  was not measured on a PC), a PC that is plugged in, and every browser
  closed: the script stops while `chrome`, `firefox`, `glyph`, `librewolf` or
  `msedge` runs, unless given `-AllowRunningBrowsers`. The same defaults'
  benchmark job took 70 and 110 minutes on GitHub runners (runs
  50645242738 and 50645260981, "First report" below); a PC may differ.

**Which Glyph.** One of:

- by default, the `glyph-windows-x64` artifact of the latest successful
  scheduled (PGO) "Build (Windows x64)" run of main, the build the
  published nightly is made from (DECISIONS.md, Channels). The manual
  workflow run defaults instead to main's latest push build, which has no
  PGO (Where it runs, above). `-GlyphRun ID` picks another run. Downloaded
  with `gh run download` from github.com. GitHub artifacts carry no
  signature: what vouches for it is the owner's signed-in `gh` over HTTPS,
  and the script's checks, as the workflow's "Pick the build" step makes
  them, that the run is a successful "Build (Windows x64)" run of code
  from this repository, never a fork's (`head_repository.full_name`, read
  with `gh api`). It prints the zip's SHA-256;
- `-GlyphPackage FILE`: a Glyph package zip already on the PC (the
  artifact's `glyph-*.win64.zip`), optionally checked against
  `-GlyphSha256`;
- `-GlyphExe PATH`: an installed Glyph. Its folder is copied into the work
  folder and the copy is measured, so the installed Glyph is never
  started.

Firefox is then fetched at the version the Glyph build is based on (its
`application.ini`), not this checkout's `version` file, so the control
always matches: an installed Glyph 1.0 (Firefox 162.0) is measured against
Firefox 162.0. `fetch-firefox.sh` takes that version from
`GLYPH_BENCH_FIREFOX_VERSION`, which only this script sets.

**What it downloads, from where, checked how.** The same scripts as CI,
unchanged in what they check:

| What | From | Checked by |
|---|---|---|
| Glyph (unless `-GlyphPackage` or `-GlyphExe`) | github.com, this repository's Actions artifact | `gh` over HTTPS; the run must be a successful "Build (Windows x64)" run of this repository's code, not a fork's |
| Firefox | archive.mozilla.org | `fetch-firefox.sh`: `SHA512SUMS` signed by the key in `keys/`, the installer against `SHA512SUMS` |
| LibreWolf | dl.librewolf.net | `fetch-librewolf.sh`: the pinned SHA-256, the published `.sha256sum` and the signature by the pinned key |
| Speedometer 3.1 | github.com/WebKit/Speedometer | `fetch-speedometer.sh`: git checks the pinned commit's hash |
| JetStream, MotionMark, the video (only when `-Metrics` names them) | as in the table under "What is compared" | `fetch-benchmark.sh` |

Every measured page is then served from 127.0.0.1, as on CI. The script
does not block the browsers' own background connections; whatever they
make on CI (Noise and limits, below) they can make on the PC too.

**Where it writes.**

- A work folder, `%TEMP%\glyph-bench-<date-time>` (`-WorkDir`): the
  downloads, the unpacked browsers and, because the script points `TEMP`,
  `TMP` and `TMPDIR` there for the run, every profile `bench.py` makes and
  the throwaway `gpg` keyrings of the fetch scripts. It is deleted at the
  end, also when the run fails or is stopped with Ctrl+C (`-KeepWorkDir`
  keeps it), after any process still running from it, or whose command
  line names it (Chrome on a profile there), is ended.
- The two must not overlap: the script refuses a results folder inside the
  work folder or the other way round, and a work folder inside this
  checkout, before creating anything. Relative paths count from
  PowerShell's current location.
- The results, `%USERPROFILE%\glyph-bench\<date-time>` (`-OutDir`):
  `results.json`, `summary.md` and `outside-work-folder.md`.

**Your own profiles are not used.** Every launch gets a new, empty
profile folder in the work folder, named on the command line
(`--user-data-dir` for Chrome, `-profile` for the others: `bench.py`'s
`command`). The script itself reads no stored credential and passes no
token; `gh`, when it downloads Glyph, uses the sign-in that `gh auth
login` stored for it, which the script never reads. The
real-site measurement (`sites`) cannot run: its replay adds a certificate
authority to Windows' Root store, which `bench.py` does only on a GitHub
runner (`may_trust_ca`; Replay, below), and the script refuses `sites`
before downloading anything.

What the browsers themselves write outside the profile folder they are
given was not audited against their source. So the owner can see what
changed in the likely places, the script writes `outside-work-folder.md`:
files changed under `%APPDATA%` and `%LOCALAPPDATA%`'s `Mozilla`, `Glyph`,
`LibreWolf` and `Google\Chrome\User Data` folders and under any
`Mozilla*`, `Glyph*` or `LibreWolf*` folder in `%ProgramData%` since the
run started; registry
keys added under `HKCU\Software\Mozilla`, `Glyph`, `LibreWolf` and
`Google\Chrome`; and scheduled tasks added. It lists them and deletes none:
the same places hold the owner's own browsers' state.

While it runs, the script asks Windows not to sleep or turn the display
off (`SetThreadExecutionState`, for its own process; undone at the end).

**Comparing with CI.** The PC is not a GitHub runner: it likely has a GPU (then
MotionMark measures hardware drawing, not the software fallback), a
different CPU, other programs and its own Chrome version. Compare each
browser's median as a share of Firefox's in the same run, as "PGO before
and after" does for runs on different CPUs, rather than raw numbers across
machines.

## What is compared

On CI (a PC run, `run-on-pc.ps1`, differs where "On your own PC" says:
Firefox at the Glyph build's own Firefox version, and the PC's installed
Chrome):

| Browser | Where it comes from |
|---|---|
| Glyph | The `glyph-windows-x64` artifact of the build, unpacked. As shipped: its `glyph.cfg`, `policies.json` and bundled uBlock Origin all apply |
| Firefox | Official Firefox at the version in `version`, win64 en-US, from archive.mozilla.org. `scripts/bench/fetch-firefox.sh` checks `SHA512SUMS` against its signature with the key in `keys/` (as `scripts/fetch.sh` does for the source) and the installer against `SHA512SUMS`, then unpacks the installer's `core/` folder without installing |
| LibreWolf | LibreWolf's Windows x64 portable zip at the release pinned in `scripts/bench/fetch-librewolf.sh` (161.0.1-1), from dl.librewolf.net, the host LibreWolf's release pages link to. The zip must match the SHA-256 pinned in the script, the `.sha256sum` LibreWolf publishes beside it, and the `.sig` beside it: a detached OpenPGP signature checked with `keys/librewolf-maintainers.asc`, whose primary key must be `662E 3CDD 6FE3 2900 2D0C A5BB 4033 9DD8 2B12 EF16` ("LibreWolf Maintainers", the fingerprint in LibreWolf's FAQ; LibreWolf signs with an ed25519 subkey of it). Only the zip's `LibreWolf/` folder, the browser, is used, not its portable launcher. As shipped: its `librewolf.cfg` and `policies.json` apply |
| Chrome | The Google Chrome preinstalled on the runner image; its version is in the summary |

The versions table of the summary and `results.json` give each browser's
version and build id from its `application.ini`.

**LibreWolf lags Firefox.** The owner chose LibreWolf's current Windows
release, which on 2026-12-13 was 161.0.1-1, the one librewolf.net's Windows
download page links, while the control is Firefox 162.0. LibreWolf had
already published a 162.0-1 build on its release host (codeberg.org's
librewolf/bsys6 releases, 2026-12-07) that the Windows page did not yet
offer. Until the pin moves to 162, LibreWolf runs an older engine than Glyph
and Firefox: a small gap between LibreWolf and the other two may be a change
between Firefox 161 and 162, not LibreWolf's settings or build. Rerun when
the pin moves (owner's decision of 2026-12-13).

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
  not comparable: in run 49138429385 it chose 45 for Glyph and 60 for
  Firefox and Chrome. So the script passes 60 on for every browser, and
  records the common rate MotionMark would have targeted (`results.json`,
  `on_demand_detail`, `would_target`; `null` when detection failed, which
  MotionMark reports by passing no rate: `detectFrameRate`). It is that
  rounded rate, not the rate measured. At
  the end the runner calls `didFinishLastIteration`
  (`resources/runner/benchmark-runner.js`, `runMultipleIterations`), whose
  `showResults` shows `scoreCalculator.score` (`motionmark.js`); the script
  posts the same number, with the confidence bounds, the frame rate used
  and the stage size (`results.json`, `on_demand_detail`). In a 1024 by 768
  window MotionMark picks its 900 by 600 "medium" stage
  (`determineCanvasSize`). About five minutes per run: eight tests of 30
  seconds each. JetStream and MotionMark fail after 15 minutes without a
  score. In run 49210940178 one of two LibreWolf JetStream runs and one of
  two Glyph MotionMark runs gave no score within the 40 minutes allowed
  then; the cause was not found.
- **Warm startup**: cold startup's measure on a profile that has run once:
  the browser starts on a new profile, idles 15 seconds (the **warm**
  switch's seconds when set), and is closed by its window's close button,
  as for warm memory; then the measured launch starts on that profile.
  Three launches per browser per round, each with its own profile. A
  15-second first launch ends before uBlock Origin saves its compiled
  engine, so Glyph's measured launch compiles its lists again
  (`docs/perf/startup-idle.md`).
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
  tabs; and after closing back to 1 tab. That last reading is one to
  compare, not a leak test: the summary gives, per browser, its median
  back at 1 tab minus its median with 1 tab at the start, in MB and as a
  share of its median at 30 tabs (caches a browser keeps on purpose count
  as much as a leak would). It is often below zero: the first reading
  includes start-up work that the browser has since released. To close, one more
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
  last visibility and media state. In run 49210940178 one Firefox video
  run failed with no state at all: the page itself never ran in 90
  seconds, as when a launch of any measurement ends in "no report within
  90 s", which every Firefox-family browser does now and then). Once playback has started, the script
  begins the CPU window (the tree's CPU time, as for `idle`, over 60
  seconds, with the same split by kind of process in `results.json`) and
  then answers the page, which asks every 100 ms; the page takes its
  first `getVideoPlaybackQuality()` reading then and its second 60 seconds
  later, and reports the difference, since the counts run from the
  element's load. The frame window so starts up to about 0.1 s after the
  CPU window. Dropped frames are a row of their own: a browser that drops
  frames does less work. The measurement fails if the video is not
  1920 by 1080, stops, or the page was hidden. The codec is VP9 in WebM,
  which Firefox, Glyph and Chrome all decode in software on the runner,
  which has no GPU (H.264 in Firefox on Windows needs the system's Media
  Foundation decoder). The muted Opus track may still be decoded. With
  Resist Fingerprinting on, as in LibreWolf's own settings,
  `getVideoPlaybackQuality()` is made up from the play time
  (`HTMLVideoElement.cpp:452-456`, `nsRFPService.cpp:963-990`): at 1080p it
  gives 0 dropped frames whatever happens
  (`privacy.resistFingerprinting.target_video_res`, 1080). LibreWolf's
  dropped-frames row would mean nothing. On its own defaults LibreWolf does
  not play the video at all: its `media.autoplay.default` of 5
  (`defaultPref` in `librewolf.cfg`, line 489 of the 161.0.1-1 build)
  refuses the page's `play()` with `NotAllowedError`, so the job allows
  that run to give no result (`MAY_FAIL`). The matched settings set the
  preference to Firefox's default, 1, under which a muted video plays
  (`StaticPrefList.yaml:12595-12600`), and turn Resist Fingerprinting off:
  "LibreWolf matched" has real CPU time and frame counts. Glyph's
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
- LibreWolf is started like Firefox and Glyph: `librewolf.exe` is Firefox's
  launcher under LibreWolf's name, so it gets the same `-wait-for-browser`,
  `-profile`, `-width`, `-height`, `-left` and `-top`;
- Chrome gets `--no-first-run` and `--no-default-browser-check`; Firefox,
  LibreWolf and Glyph get a `user.js` with
  `datareporting.policy.dataSubmissionPolicyBypassNotification` and
  `termsofuse.bypassNotification` set to true, which stop official Firefox
  opening its data-reporting notice tab or terms-of-use dialog on a new
  profile (`toolkit/components/telemetry/app/TelemetryReportingPolicy.sys.mjs`,
  `_shouldNotifyDataReportingPolicy` and `_shouldShowTOU`). Glyph shows
  neither anyway: `glyph.cfg` locks
  `datareporting.policy.dataSubmissionEnabled` to false, which the notice
  checks (`TelemetryReportingPolicy.sys.mjs:866`), and Glyph is not built as
  `MOZILLA_OFFICIAL`, so `termsofuse.bypassNotification` already defaults to
  true (`browser/app/profile/firefox.js:1989-1993`). LibreWolf shows neither
  either: its `librewolf.cfg` locks both preferences to true (lines 658 and
  666 of the copy in the 161.0.1-1 Windows build), so the same `user.js`
  changes nothing there, and LibreWolf needs nothing more for a fair start:
  its `policies.json` already sets `SkipOnboarding` and `SkipTermsOfUse`, and
  the URL on the command line replaces its start page as it does Firefox's.
  No other setting of any browser is changed in the own-defaults pass.

A URL on the command line takes the place of the first-run welcome page in
Firefox, LibreWolf and Glyph: `openBrowserWindow` in `BrowserContentHandler.sys.mjs`
asks for the default start pages (`getFirstWindowArgs`) only when it is given
no URL.

## Settings passes

The owner asked for two passes (2026-12-13): each browser on its own
defaults, and the Firefox-family browsers with their settings matched.

**Own defaults** is each browser as a user gets it. Glyph, Firefox and
LibreWolf differ in settings as much as in builds, so this pass alone cannot
say which a gap comes from.

**Matched** (the `matched` change, `MATCHED_POLICIES` and `MATCHED_PREFS` in
`scripts/bench/bench.py`) gives Glyph, Firefox and LibreWolf one shared value
for each setting that differs between their defaults and plausibly costs
time, and leaves every other setting at the browser's own default. The values
are Firefox's defaults, the control's, except for telemetry and new-tab
content, which are off in two of the three, and uBlock Origin, which two of
the three ship. Chrome is not part of this pass.

The list was drawn from Glyph's `settings/glyph.cfg` and
`settings/policies.json`, LibreWolf's `librewolf.cfg` and
`distribution/policies.json` in its 161.0.1-1 Windows build, and Firefox
162.0's own defaults:

| Setting | Glyph | Firefox | LibreWolf | Matched | Set by | Why it can matter |
|---|---|---|---|---|---|---|
| Telemetry and data reporting upload | off (locked prefs, `DisableTelemetry`) | on | off (locked prefs, `DisableTelemetry`) | off: the `DisableTelemetry` policy, which locks `datareporting.healthreport.uploadEnabled`, `datareporting.policy.dataSubmissionEnabled`, `datareporting.usage.uploadEnabled` and `toolkit.telemetry.archive.enabled` off (`Policies.sys.mjs:1457-1478`) | policy | Firefox records telemetry and may send it while it runs |
| Sponsored and recommended new-tab content | off (`FirefoxHome` policy) | on | off (`FirefoxHome` policy) | `FirefoxHome` with `SponsoredTopSites`, `SponsoredStories` and `Stories` false (`Policies.sys.mjs:2059-2099`), merged into each browser's own `FirefoxHome`; `browser.topsites.contile.enabled` false (`firefox.js:1983`) | policy, `user.js` | Firefox can preload a new tab page in the background (`browser.newtab.preload`, `NewTabPagePreloading.sys.mjs`), and these decide what it fetches and draws. The benchmark never opens a new tab itself |
| Tracking protection level | standard | standard | strict (`pref("browser.contentblocking.category", "strict")`) | standard: `browser.contentblocking.category` set to `standard` and locked through the `Preferences` policy (`Policies.sys.mjs:2959-2964`, `:3021-3022`). LibreWolf's `.cfg` writes `strict` as a user value after `user.js` is read (`Preferences.cpp:5069`, `:5080`; `nsReadConfig.cpp:80-81`), so only a locked default wins: a locked preference reads its default (`Preferences.cpp:1291`) | policy | Strict blocks more trackers and partitions more; each check costs a little on every request |
| Content blocker | uBlock Origin, bundled, Glyph's filter lists | none | uBlock Origin, installed from addons.mozilla.org on the first start of each profile, LibreWolf's lists | uBlock Origin in all three: Glyph's file, Glyph's policies for it and its filter lists (the `ubo` change) | `distribution/` | An extension and its filter lists cost startup and memory. For LibreWolf this also stops each new profile from downloading uBlock Origin during a measurement |
| Page-started playback | muted allowed (Firefox's default) | muted allowed: `media.autoplay.default` 1 (`StaticPrefList.yaml:12595-12600`) | all blocked: `defaultPref("media.autoplay.default", 5)` | 1, Firefox's default (`user.js`) | `user.js` | LibreWolf refuses the video measurement's `play()` without it |
| Resist Fingerprinting | off | off | on (`defaultPref`) | off: `privacy.resistFingerprinting` false (`StaticPrefList.yaml:18781`) | `user.js` | It coarsens the clock pages read to 16.667 ms (`nsRFPService.cpp:538`, `:553-561`; 1 ms otherwise, `StaticPrefList.yaml:18856-18858`), which Speedometer times itself with, and resizes new windows |
| Fingerprinting Protection | on in all windows (`defaultPref`), with Glyph's canvas noise on every readback | private windows only | not set (Firefox's default) | off: `privacy.fingerprintingProtection` false (`StaticPrefList.yaml:18797`) and locked, through the `Preferences` policy | policy | Canvas readback noise and the other protections cost time on the pages that use them |

Two of these need a locked default rather than a `user.js` line. When
Firefox applies the standard category at startup it clears the user values of
the preferences that category leaves at their defaults,
`privacy.fingerprintingProtection` among them
(`ContentBlockingPrefs.sys.mjs:297`, `:448-450`), so a user value of false
would leave Glyph's default of true in force. `privacy.resistFingerprinting`
is not one the `Preferences` policy may set (its `allowedPrefixes`), and no
browser locks it, so a `user.js` line decides it. Each browser's own
policies are kept, with the matched ones merged in. A run with
**procinfo** records `browser.contentblocking.category`,
`privacy.trackingprotection.enabled`, `privacy.fingerprintingProtection`,
`privacy.resistFingerprinting` and `datareporting.healthreport.uploadEnabled`
as each browser saw them, and its active add-ons, in `results.json`.

What the matched pass cannot match:

- **Telemetry compiled out.** Glyph is built with `MOZ_TELEMETRY_REPORTING`
  empty (`build/mozconfig`) and patches telemetry recording off
  (`patches/privacy/telemetry-recording-off.patch`,
  `telemetry-glean-upload-off.patch`); LibreWolf's build does the same (its
  `assets/mozconfig.new` at tag 161.0.1-1, and the patch Glyph's is taken
  from). Official Firefox keeps recording telemetry in memory with uploads
  off: no setting removes that code.
- **Builds.** Each browser is its own build: Mozilla's official build with
  profile-guided optimisation, Glyph's (`build/mozconfig`), and LibreWolf's,
  which adds `--enable-hardening`, `--enable-stl-hardening` and
  `-ftrivial-auto-var-init=zero` (its `assets/mozconfig.new`), and any code
  a browser removes or patches.
- **The engine version** while LibreWolf's pin is 161 (above).
- **Other settings left as each ships**, because they do not reach what the
  benchmark measures or are not about privacy versus speed: LibreWolf's
  disk cache off (the benchmark's server sends every file with
  `Cache-Control: no-store`, so no browser caches them), its clearing on
  shutdown (every launch is a new profile), its HTTPS-Only Mode (127.0.0.1
  is always exempt, `nsHTTPSOnlyUtils.cpp:896-899`), DNS over HTTPS (Glyph
  on, the others off; the benchmark's pages use an IP address), and Safe
  Browsing (on in Firefox only, where it downloads its lists in the
  background; left as Firefox ships it because it is a security default,
  which is open for the owner to change).

## Real sites

On demand (`sites` in **metrics**): page loads of ten real sites, YouTube
among them (the owner's choice of ten real sites, 2026-12-13). Every
measured load is served from a recording on 127.0.0.1, so each browser gets
the same pages in every round and every run that replays the same
recording, and no measured load reaches the internet.

| Id | Page | URL |
|---|---|---|
| `youtube` | youtube.com watch page | https://www.youtube.com/watch?v=aqz-KE-bpKQ |
| `wikipedia` | en.wikipedia.org article | https://en.wikipedia.org/wiki/Web_browser |
| `espn` | espn.com front page | https://www.espn.com/ |
| `amazon` | amazon.com product page | https://www.amazon.com/dp/0131103628 |
| `cnn` | cnn.com front page | https://www.cnn.com/ |
| `guardian` | theguardian.com front page | https://www.theguardian.com/international |
| `github` | github.com repository page | https://github.com/python/cpython |
| `mdn` | developer.mozilla.org article | https://developer.mozilla.org/en-US/docs/Web/JavaScript |
| `bbc` | bbc.com/news | https://www.bbc.com/news |
| `imdb` | imdb.com title page | https://www.imdb.com/title/tt0111161/ |

Three sites first proposed were swapped: reddit.com's front page,
nytimes.com's front page and a stackoverflow.com question answered every
browser's recording load from a GitHub runner with 403 and no page (run
49267809122), though they load from a home connection: they refuse the
runners' data-centre addresses. The benchmark does not try to get past such
a block. espn.com's front page (a large, ad-heavy front page, for reddit's),
theguardian.com's front page (a newspaper, for The New York Times') and an
MDN article (a developer reference page, for Stack Overflow's) stand in. A
site that starts refusing later shows up in the recording's table, per site
and browser, as a problem: an error status, no document, no load event, a
first document with a 2xx status other than 200 (a challenge page), a title
such as "Just a moment...". The recording step fails only when no browser
loaded a site at all; a problem for one browser is reported and the step
goes on, so read the table before trusting a recording.

Three sites answer a runner other than a home connection, and are measured
as they answer rather than worked around:

- **YouTube does not play its video to a runner.** The watch page loads,
  but in the recordings of Chrome, Glyph and LibreWolf its player response
  (in the page, `playabilityStatus`) is `LOGIN_REQUIRED`, "Sign in to
  confirm you're not a bot" (run 49276587622; Firefox's own recording load
  of YouTube stalled with no document there, and its replays were served
  the Firefox-family copies of the others; in run 49371505665's recording
  Firefox got the page too). The player shows that message
  instead of the video and requests no media, so there is nothing to record
  or replay, and a live load would get the same answer. The YouTube rows are
  the watch page's load with that message where the player would be. No
  site's video is played; playback CPU is measured by `video` (above), on a
  local file.
- **espn.com challenges every browser and refuses Chrome.** Its first
  document is CloudFront's bot challenge (status 202) for all four browsers.
  Glyph, Firefox and LibreWolf pass it and get the page; Chrome is then
  answered 403, so Chrome's recording has no ESPN page and its replay gets
  the challenge page again and no load event. ESPN's rows for Chrome's own
  pass may stay empty without failing the job, and only when every problem
  noted for that pair names the cause: the launch's first document had
  status 202 and no document got the script (`SITE_MAY_FAIL`, `ESPN_CHROME`).
  An ESPN launch of Chrome that fails any other way still fails the job.
- **imdb.com challenges every browser.** Its first document is also a 202
  challenge page for all four browsers, and all four pass it: the page that
  follows is IMDb's, and it is what the readings measure. A replay serves
  the challenge page, then the page, as recorded. In run 49371505665 one
  LibreWolf replay launch was served the challenge page and the page did
  not follow; it is a failed launch, and the other round measured it.

### Recording

A manual run whose metrics name `sites` and whose **sites-recording** input
is empty first runs the workflow's "Record the real sites" step, the only
step in which a browser loads these sites from the internet:
`bench.py record` loads each site once in each browser downloaded for the
run (Firefox and Chrome first, then Glyph, then LibreWolf if it is
measured), each on a new profile, through the benchmark's proxy in
recording mode. The proxy fetches every request from the site and keeps the
response, except the browsers' own services (below). Each load waits for the page's load event, then the **settle**
seconds, then 10 more for late requests. The recording is a folder: each response body once, named
by its SHA-256, under `bodies/`, and `archive.json`, which lists every
request with its response's status, headers and body hash, and which browser
and site it came from. The SHA-256 of `archive.json` therefore pins the
whole recording. The step prints it in the summary, with a table per site
and browser of the document's status, the page's title, the requests and
bytes, and anything that looks like a block rather than the site (an error
status, a 2xx challenge page, a title such as "Just a moment..."). The folder is uploaded as the
run's `sites-recording` artifact, kept 7 days. The recordings are copies
of third-party pages (their text, images and scripts), kept as GitHub
Actions artifacts of this public repository; keeping them 7 days was the
owner's choice of 2026-12-14.

What a recording keeps, per response: the request's method and URL (query
included), the SHA-256 of its body (not the body), its `Range` header, the
response's status, reason, headers and body, and which browser and site it
came from. It keeps no request headers (so no cookies or other credentials
the browsers sent) and no `Set-Cookie` from the sites (`UNRECORDED_HEADERS`;
the browser still gets them while recording, so the page behaves as it
would). Requests to the browsers' own services are passed through while
recording but never written to it, and refused (403) in a replay: updates, Safe Browsing,
telemetry, remote settings, captive-portal checks, add-on and component
downloads, Glyph's DNS over HTTPS and uBlock Origin's filter lists
(`SERVICE_HOSTS` and `SERVICE_SUFFIXES` in `bench.py`, the hosts the browsers
alone reached on every site in run 49276587622's recording). A site's own
URLs can still carry what the site put in them, such as an anonymous
session id.

A later manual run replays that recording with **sites-recording** set to
`RUNID:SHA256`: the workflow downloads the artifact, and `bench.py` refuses
it unless `archive.json` has that SHA-256, every body has its own, and it
was recorded for the sites asked for at the same URLs. So builds can be
compared on the same pages for as long as the artifact lasts. `archive.json`
also carries a format version (`ARCHIVE_VERSION`, now 2), which `bench.py`
checks, with every entry's keys and that each body is named by 64
lowercase hex digits. A change to the sites, their URLs (`SITES`) or what a
recording keeps (a new version) needs a new recording.

### Replay

`bench.py run --metrics sites --sites-archive DIR --sites-sha256 HEX`
starts the same proxy in replay mode. Every site launch, in every browser:

1. a new profile; the browser is started on a local page that waits 10
   seconds for the new profile's start-up work, as Speedometer's does, then
   opens the site in the same tab (`location.replace`);
2. the browser reaches the site through the proxy on 127.0.0.1. The proxy
   answers each `CONNECT` itself and speaks TLS to the browser with a
   certificate for the host asked for, signed by a certificate authority
   made for the run with `openssl` (its key stays in the run's temporary
   folder). The run adds that authority to Windows' machine-wide Root store
   with `certutil -addstore` before the first launch and removes it at the
   end (the runner is an administrator). The workflow's "Remove the replay
   certificate authority" step, which runs whatever happened (`if:
   always()`, a failed or cancelled run included), removes every replay
   authority again and shows in its log that `certutil -store Root SERIAL`
   finds none. This trust step is for CI runners only: `bench.py` refuses
   it unless `GITHUB_ACTIONS` is `true` (`may_trust_ca`), so neither
   `bench.py run --metrics sites` nor `bench.py record` changes the Root
   store of a person's own PC. Doing that would need a separate, explicit
   opt-in flag, which does not exist;
3. the proxy serves each request from the recording and nothing else: a
   request it does not have gets 404, and a `CONNECT` to a host the
   recording has nothing for, or to a browser service, gets 403. Nothing is
   fetched from the internet during a measurement;
4. once the page's load event is over and the **settle** seconds have
   passed, the readings below are taken; then the browser is ended.

How a request finds its response (`Archive.match`): first the responses
recorded for the same method and URL, those with the same request body and
`Range` header first; failing that, those for the same method, host and
path, the ones sharing the most query parameters with the request first (a
video player's session parameters differ between runs). Among equals, a copy
recorded by a browser of the same family (Gecko or Chromium) comes first, so
a site that sends Chrome and Firefox different files for the same URL does
so in the replay too; then the first not yet served in this launch, in
recorded order, so a repeated request (polling, a stream's segments) gets
the recorded sequence, the last one again once all are served.

How each browser is pointed at the proxy, for the real sites only (no other
measurement uses it):

- Chrome: `--proxy-server=http://127.0.0.1:PORT`. Chrome finds the
  authority in Windows' Root store as it finds an administrator's own (this
  source was not read; the runs show it: Chrome's pages load).
- Glyph, Firefox and LibreWolf: lines in the profile's `user.js`:
  `network.proxy.type` 1 with `network.proxy.http`, `http_port`, `ssl` and
  `ssl_port` (the manual proxy, `PROXYCONFIG_MANUAL` in
  `nsIProtocolProxyService.idl:334`; read at `nsProtocolProxyService.cpp:1014-1060`,
  defaults at `all.js:1409-1412`), which leaves 127.0.0.1 itself alone
  (`network.proxy.allow_hijacking_localhost` false,
  `StaticPrefList.yaml:15636`, read at `nsProtocolProxyService.cpp:1178-1187`);
  and two of Firefox's defaults that LibreWolf changes with `defaultPref`,
  so a `user.js` line wins: `security.enterprise_roots.enabled` true
  (`StaticPrefList.yaml:19620`), which imports certificates an administrator
  added to Windows' machine-wide `ROOT` store
  (`EnterpriseRoots.cpp:147-216`), and
  `security.cert_pinning.enforcement_level` 1 (`StaticPrefList.yaml:19543`),
  under which key pinning does not apply to a chain ending at such a root
  (`PublicKeyPinningService.cpp:31-35`, "AllowUserCAMITM";
  `NSSCertDBTrustDomain.cpp:1311-1332`). Glyph locks
  `network.proxy.failover_direct` and `network.proxy.allow_bypass` off
  (`settings/glyph.cfg`), so none of its requests leave the proxy; Firefox
  and LibreWolf keep their own values, and the replay refuses whatever is
  not in the recording either way.

No other setting changes. The same proxy, recording and page script serve
every browser.

What the proxy changes, the same for every browser, recording or replaying:

- it adds one inline script to each top-level document with status 200 (a
  request with `Sec-Fetch-Dest: document`), after the `<meta charset>` if
  one is in the first 2048 bytes, so the charset stays where a browser looks
  for it, else after `<head>`, else after `<html>`, else after a leading
  doctype. The script reports to the page's own origin, on a path the proxy
  answers itself (`/__glyph__/r/`), so no browser treats the reports as
  requests to another site or to the local network. A challenge page (202)
  or a redirect gets no script, and neither does a document with a
  Content-Security-Policy `<meta>` element, which is served as recorded and
  counted as not given the script (`not_injected` in `results.json`);
- it drops `Content-Security-Policy` only from a document it gave the
  script (the policy would refuse it); every other response keeps its
  policy. It drops `Content-Security-Policy-Report-Only`, `Alt-Svc`, `NEL`,
  `Report-To` and `Reporting-Endpoints` from everything: they change nothing
  a page does, only point at endpoints a replay cannot answer;
- it speaks HTTP/1.1 only, to the browser and to the sites, where a site
  would offer HTTP/2 or HTTP/3, and with almost no latency: a replay
  measures what the browser does with the pages, not the network;
- while recording, it asks the sites for gzip at most (identity for a
  document), so it can read every document it adds the script to; a replay
  serves the bodies as recorded;
- WebSockets and long-lived streams are not recorded: a page's WebSocket
  gets the proxy's 404.

The pages' own JavaScript still runs: what a page picks at random or by the
clock (an ad rotation, an experiment) can differ between launches, and a
request for something the recording does not have gets 404. The summary
counts, per browser, the requests not in the recording, the hosts refused
and the TCP connections to other machines that the browser's processes had
open at one moment: when sampled after settling, once per launch, from
Windows' TCP table, as for `idle`. That is a snapshot, not a watch over the
whole launch, and it does not see UDP; what shows that nothing is fetched is
the proxy, which has no route to the internet in a replay.

### Readings

Per site and browser, one sample per round:

- **DOMContentLoaded** and **load**: `domContentLoadedEventEnd` and
  `loadEventEnd` of the page's `PerformanceNavigationTiming` entry,
  milliseconds from the start of the navigation the start page makes, as the
  page reports them once its load event is over. Firefox keeps these timings
  under Resist Fingerprinting but coarsens them (`ReduceTimePrecisionAsMSecs`,
  `PerformanceNavigationTiming.cpp:26`), as it coarsens every clock
  (LibreWolf's own defaults, Glyph's Strict mode: 16.667 ms). `results.json`
  also has the same two readings on the script's own clock: from the moment
  the proxy served the document to the moment the page's report reached it
  (`clock`), which no browser setting coarsens;
- **LCP**: the `startTime` of the last `largest-contentful-paint` entry the
  page's `PerformanceObserver` saw by the end of the **settle** seconds.
  Firefox has it on by default (`dom.enable_largest_contentful_paint`,
  `StaticPrefList.yaml:3001`). A browser that reports none for a site in
  every round fails the job, as for any other row;
- **memory**: the private working set of the browser's whole process tree
  after the **settle** seconds, read as for memory (the median of three
  readings two seconds apart);
- **requests**: the requests the proxy served the browser by then, its
  reports not counted. This is where uBlock Origin shows (below);

`results.json` (`on_demand_detail`, kind `site`) has, per launch, the
navigation timing, the page's title and address, the requests and bytes
served, the first requests not in the recording, the hosts refused, the
documents given the script and those not, the first document's status, and
the TCP connections open when sampled. A launch that gave no load event is
named in the summary's failed runs with what the proxy saw of it: no
document served; a first document with its status and none given the
script (a challenge page); or a document given the script whose load event
did not come. The summary's "Real sites"
table has the medians.

### uBlock Origin changes what is loaded

uBlock Origin blocks ads and trackers, so a browser with it loads fewer
requests, less script and fewer frames than one without, on the same
recording. That is part of what each browser costs on a real page, not
noise to correct for: Glyph and LibreWolf ship uBlock Origin, Firefox and
Chrome do not. To see how much of a gap comes from it, measure a copy of the
same browser with only that changed, on the same recording: `Glyph
no-ubo=Glyph+no-ubo` beside Glyph, or `Firefox uBO=Firefox+ubo` beside
Firefox. The requests column shows the blocking; the other columns its
effect. The proof run below measured Glyph and `Glyph no-ubo` side by side.
A recording is made by browsers with and without uBlock Origin, so it has
the requests either kind makes.

Observation, per site, without a claim of its cause (run 49371505665,
`Glyph` against `Glyph no-ubo`, the table below):

- DOMContentLoaded was later with uBlock Origin on all ten sites, by 46 to
  468 ms (Wikipedia 362 against 260 ms, CNN 1632 against 1164 ms).
- Load came sooner with it on ESPN (1189 against 2180 ms) and IMDb (2063
  against 6242 ms), the two sites where it also cut the requests most (146
  against 288, 109 against 754); later on the other eight (CNN's 21783 ms
  is footnoted below). Amazon's requests fell too (49 against 158).
- Memory was higher with it on nine sites, by 51 to 240 MB, and lower on
  IMDb (761 against 840 MB).
- On the other sites the requests were within a few of each other.
- LibreWolf, which also ships uBlock Origin, was faster than `Glyph no-ubo`
  on most sites. Each launch is a new profile, so the readings include
  uBlock Origin's first start on that profile, which the earlier finding
  (#109) showed costs startup time.

### Proof runs

- Recording: run 49371505665, `archive.json` SHA-256
  `565d666d7e57969bc2894a74e98672313436921ed8a5e567d80ba8d31059e215`
  (format version 2), made by Glyph, Firefox, Chrome and LibreWolf, each
  loading each site once. ESPN answered all four with 202 and Chrome did not
  get past it; IMDb answered all four with 202 and every browser's page
  followed (above). Every other site's first document was 200, or a 302 to
  the page.
- Replay of that recording in the same run, 2 rounds, settings `own`,
  passed. Medians:

| Site | Browser | DOMContentLoaded (ms) | Load (ms) | LCP (ms) | Memory (MB) | Requests |
|---|---|---:|---:|---:|---:|---:|
| youtube.com watch page | Glyph | 1548 | 1611 | 864 | 862 | 168 |
| youtube.com watch page | Firefox | 1097 | 1149 | 1295 | 706 | 173 |
| youtube.com watch page | LibreWolf | 1108 | 1167 | 358 | 607 | 158 |
| youtube.com watch page | Chrome | 448 | 1256 | 172 | 412 | 171 |
| youtube.com watch page | Glyph no-ubo | 1304 | 1345 | 333 | 606 | 167 |
| en.wikipedia.org article | Glyph | 362 | 459 | 383 | 607 | 42 |
| en.wikipedia.org article | Firefox | 209 | 294 | 255 | 424 | 35 |
| en.wikipedia.org article | LibreWolf | 175 | 267 | 217 | 378 | 33 |
| en.wikipedia.org article | Chrome | 224 | 261 | 212 | 193 | 36 |
| en.wikipedia.org article | Glyph no-ubo | 260 | 366 | 306 | 367 | 34 |
| espn.com front page | Glyph | 438 | 1189 | 510 | 741 | 146 |
| espn.com front page | Firefox | 250 | 2052 | 398 | 828 | 290 |
| espn.com front page | LibreWolf | 250 | 1508 | 358 | 705 | 258 |
| espn.com front page | Chrome | - | - | - | - | - |
| espn.com front page | Glyph no-ubo | 356 | 2180 | 802 | 690 | 288 |
| amazon.com product page | Glyph | 264 | 454 | 252 | 564 | 49 |
| amazon.com product page | Firefox | 166 | 344 | 152 | 460 | 159 |
| amazon.com product page | LibreWolf | 150 | 317 | 175 | 393 | 142 |
| amazon.com product page | Chrome | 193 | 276 | 190 | 204 | 162 |
| amazon.com product page | Glyph no-ubo | 185 | 372 | 204 | 392 | 158 |
| cnn.com front page | Glyph | 1632 | 21783 | 973 | 917 | 148 |
| cnn.com front page | Firefox | 1310 | 8165 | 982 | 999 | 202 |
| cnn.com front page | LibreWolf | 992 | 1492 | 1100 | 635 | 143 |
| cnn.com front page | Chrome | 1586 | 3194 | 1644 | 849 | 241 |
| cnn.com front page | Glyph no-ubo | 1164 | 2278 | 1209 | 831 | 156 |
| theguardian.com front page | Glyph | 564 | 1289 | 681 | 527 | 106 |
| theguardian.com front page | Firefox | 384 | 641 | 416 | 438 | 99 |
| theguardian.com front page | LibreWolf | 425 | 658 | 458 | 390 | 95 |
| theguardian.com front page | Chrome | 355 | 612 | 210 | 219 | 100 |
| theguardian.com front page | Glyph no-ubo | 488 | 808 | 432 | 375 | 96 |
| github.com repository page | Glyph | 996 | 1335 | 971 | 584 | 153 |
| github.com repository page | Firefox | 670 | 904 | 788 | 495 | 146 |
| github.com repository page | LibreWolf | 642 | 817 | 1008 | 441 | 143 |
| github.com repository page | Chrome | 606 | 960 | 430 | 227 | 152 |
| github.com repository page | Glyph no-ubo | 794 | 948 | 762 | 431 | 146 |
| developer.mozilla.org article | Glyph | 296 | 420 | 318 | 499 | 71 |
| developer.mozilla.org article | Firefox | 818 | 908 | 986 | 387 | 69 |
| developer.mozilla.org article | LibreWolf | 183 | 242 | 300 | 337 | 66 |
| developer.mozilla.org article | Chrome | 231 | 342 | 290 | 168 | 72 |
| developer.mozilla.org article | Glyph no-ubo | 250 | 339 | 412 | 331 | 68 |
| bbc.com/news | Glyph | 547 | 1346 | 699 | 568 | 100 |
| bbc.com/news | Firefox | 386 | 608 | 278 | 480 | 95 |
| bbc.com/news | LibreWolf | 383 | 683 | 208 | 407 | 96 |
| bbc.com/news | Chrome | 337 | 444 | 320 | 193 | 69 |
| bbc.com/news | Glyph no-ubo | 478 | 788 | 384 | 397 | 94 |
| imdb.com title page | Glyph | 1342 | 2063 | 888 | 761 | 109 |
| imdb.com title page | Firefox | 868 | 5664 | 1465 | 1061 | 764 |
| imdb.com title page | LibreWolf | 883 | 4750 | 417 | 887 | 692 |
| imdb.com title page | Chrome | 954 | 4264 | 456 | 528 | 345 |
| imdb.com title page | Glyph no-ubo | 1029 | 6242 | 1091 | 840 | 754 |

  Footnotes:
  - Glyph on IMDb and BBC, LibreWolf on IMDb and `Glyph no-ubo` on YouTube
    gave no load event in one of the two rounds, so their rows are one
    round each; Chrome on ESPN gave none in either (the allowance above).
    The failed launches were classified as: no top-level document served
    (Glyph on IMDb, `Glyph no-ubo` on YouTube); first document 202 and none
    given the script (Chrome on ESPN twice, LibreWolf on IMDb); a document
    given the script whose load event did not come (Glyph on BBC).
  - Glyph's CNN load median, 21783 ms, is the middle of 9374 and 34192 ms.
  - Firefox had 3 outbound TCP connections open when sampled in each of its
    20 launches; the other browsers had none. That is a snapshot after
    settling, not a watch (Readings); the proxy refused every host not in
    the recording. The requests not in the recording and the hosts refused
    are mostly each browser's own background requests (Firefox's
    telemetry, Chrome's component updates, Glyph's DNS over HTTPS and
    filter lists).
  - The "Remove the replay certificate authority" step logged
    `Replay authorities added: 2; left in LocalMachine\Root: 0`, after
    `certutil -store Root <serial>` found neither (`NTE_NOT_FOUND`); runs
    49276587622, 49297388625, 49297395238 and 49348532601 logged the same.
- Earlier runs: 49267809122 and 49276587622 failed (sites that refuse
  runners, YouTube's playback, Chrome on ESPN) and led to the swaps and
  allowances above; 49348532601 failed because refusing the browsers'
  services while recording left LibreWolf without most pages.
- Feature cost map, `@features`, metrics `startup,memory,sites`, 2 rounds,
  settings `own`: run 49297395238, passed, on the earlier recording of run
  49276587622 (format version 1, which `bench.py` now refuses). Startup and
  memory:

| Metric | Browser | Median | Min | Max | Spread | Runs |
|---|---|---:|---:|---:|---:|---:|
| Cold startup to page load (ms) | Glyph | 2408 | 2275 | 2470 | 8.1% | 6 |
| Cold startup to page load (ms) | Glyph no-ubo | 2113 | 1989 | 2159 | 8.1% | 5 |
| Cold startup to page load (ms) | Glyph ubo-default-lists | 2434 | 2393 | 4560 | 89.1% | 6 |
| Cold startup to page load (ms) | Glyph strict | 2447 | 2313 | 2512 | 8.1% | 6 |
| Cold startup to page load (ms) | Glyph no-fpp | 2433 | 2344 | 2469 | 5.2% | 6 |
| Cold startup to page load (ms) | Glyph no-canvas-noise | 2398 | 2322 | 2511 | 7.9% | 6 |
| Cold startup to page load (ms) | Glyph speculative | 2357 | 2316 | 2436 | 5.1% | 5 |
| Cold startup to page load (ms) | Glyph no-doh | 2490 | 2420 | 2628 | 8.3% | 6 |
| Cold startup to page load (ms) | Glyph no-cfg | 2366 | 2154 | 4313 | 91.2% | 6 |
| Private working set, whole process tree (MB) | Glyph | 953 | 836 | 1070 | 24.6% | 2 |
| Private working set, whole process tree (MB) | Glyph no-ubo | 428 | 426 | 431 | 1.2% | 2 |
| Private working set, whole process tree (MB) | Glyph ubo-default-lists | 915 | 813 | 1017 | 22.3% | 2 |
| Private working set, whole process tree (MB) | Glyph strict | 846 | 846 | 846 | 0.0% | 1 |
| Private working set, whole process tree (MB) | Glyph no-fpp | 1042 | 832 | 1251 | 40.3% | 2 |
| Private working set, whole process tree (MB) | Glyph no-canvas-noise | 904 | 844 | 963 | 13.2% | 2 |
| Private working set, whole process tree (MB) | Glyph speculative | 902 | 834 | 969 | 15.0% | 2 |
| Private working set, whole process tree (MB) | Glyph no-doh | 931 | 891 | 971 | 8.7% | 2 |
| Private working set, whole process tree (MB) | Glyph no-cfg | 873 | 761 | 984 | 25.5% | 2 |

  Footnotes:
  - `Glyph strict`'s memory is from 1 run of 2 (the other gave no reading),
    so its spread of 0.0% means nothing.
  - In that run's real-site table `Glyph no-doh`'s Guardian
    DOMContentLoaded median was 18.8 s, against 0.6 to 2.7 s for the other
    copies. No other run has measured it, so it is an outlier to check, not
    a cost of turning DNS over HTTPS off.
  - Its real-site medians per feature are in that run's summary and in the
    pull request (#133). A few Glyph launches gave no load event within
    120 seconds (one round each; the other round measured them). The
    clean-up step again left no replay authority behind.


## Feature cost map

What each of Glyph's own features costs: Glyph as shipped, then a copy of it
with one feature changed, each measured the same way. `--measure @features`
(the workflow's **measure** input, `@features`) stands for all of them
(`FEATURE_MAP` in `bench.py`); with **settings** `own`, so no matched copies
are added. A run with **metrics** `startup,memory,speedometer,sites` (and a
**sites-recording**) gives each feature's cost in startup, memory,
Speedometer and every real-site reading: compare each row's medians with
Glyph's. The switches come from `patches/`, `settings/glyph.cfg`,
`settings/policies.json` and `docs/DECISIONS.md`; each changed
preference's Firefox default is from Firefox 162.0.1's source.

| Feature | Glyph ships | Browser in the run | Toggled by | Measured |
|---|---|---|---|---|
| uBlock Origin | bundled in `distribution/extensions/`, installed by the `ExtensionSettings` policy (`settings/policies.json`) | `Glyph no-ubo` | `no-ubo`: the file and its policies removed | every chosen metric; the sites' requests show the blocking |
| Glyph's filter lists | uBlock Origin's lists chosen by the `3rdparty` policy (`settings/policies.json`) | `Glyph ubo-default-lists` | `ubo-default-lists`: that policy removed, so uBlock Origin uses its own defaults | every chosen metric |
| Strict mode | off; the switch in Settings (`patches/ui/040-strict-mode-module.patch`, `080-strict-mode-settings.patch`) writes `browser.contentblocking.category` "strict" and `privacy.resistFingerprinting` true | `Glyph strict` | `pref:browser.contentblocking.category=strict` and `pref:privacy.resistFingerprinting=true`: the two values the switch writes. With a user value for the category, Firefox applies the strict list at startup (`ContentBlockingPrefs.sys.mjs:413-424`; the list, `firefox.js:2843`). The switch's own record (`glyph.strict.saved`) is not written, so the Strict module changes nothing more, as with the switch on and its letterboxing left off (Glyph's default) | every chosen metric; Resist Fingerprinting coarsens the pages' clocks (Real sites, Readings) |
| Fingerprinting Protection in all windows | `defaultPref("privacy.fingerprintingProtection", true)` (`settings/glyph.cfg`) | `Glyph no-fpp` | `lock:privacy.fingerprintingProtection=false`: locked, through the `Preferences` policy, because Firefox clears its user value when it applies the standard category (as for the matched settings above). Firefox's baseline protections stay (`privacy.baselineFingerprintingProtection` true, `StaticPrefList.yaml:18827`; `nsRFPService.cpp:279-292`), as in Firefox, their canvas noise target among them (`RFPTargetsDefaultBaseline.inc`) | every chosen metric |
| Canvas noise | Fingerprinting Protection's `CanvasRandomization` and `EfficientCanvasRandomization` targets (`RFPTargetsDefault.inc`), which Glyph's patches extend to every readback (`patches/fingerprinting/canvas-randomize-readback.patch`, `canvas-randomize-webgl-todataurl.patch`) | `Glyph no-canvas-noise` | `pref:privacy.fingerprintingProtection.overrides=-CanvasRandomization,-EfficientCanvasRandomization`: both targets removed from Fingerprinting Protection's set (`all.js:791`; `nsRFPService.cpp:356-376`, `:2690-2746`), the set Glyph uses in every window (`nsRFPService.cpp:279-292`, `:314-319`) | every chosen metric; only pages that read a canvas back can differ |
| No prefetch or speculative connections | off (`settings/glyph.cfg`, "Off: link prefetch and speculative connections") | `Glyph speculative` | Firefox's defaults again: `pref:network.prefetch-next=true` (`all.js:1332`), `pref:network.dns.disablePrefetch=false` (`StaticPrefList.yaml:16199`), `pref:network.dns.disablePrefetchFromHTTPS=false` (`:16030`), `pref:network.http.speculative-parallel-limit=20` (`all.js:1212`), `pref:network.preconnect=true` (`StaticPrefList.yaml:15926`), `pref:network.early-hints.preconnect.enabled=true` (`:15958`), `pref:browser.urlbar.speculativeConnect.enabled=true` (`firefox.js:458`), `pref:browser.places.speculativeConnect.enabled=true` (`firefox.js:1688`) | every chosen metric; on the real sites a speculative connection goes to the proxy like any other |
| DNS over HTTPS | `defaultPref("doh-rollout.mode", 2)` with Quad9 (`settings/glyph.cfg`) | `Glyph no-doh` | `pref:network.trr.mode=5`: off by choice. Any `network.trr.mode` other than 0 is used instead of `doh-rollout.mode` (`TRRServiceBase.cpp:115-145`) | every chosen metric. The benchmark's own pages use 127.0.0.1 and the real sites go through the proxy; whether a proxied load still looks names up was not checked, so read this row as DNS over HTTPS's start-up and background cost |
| All of `glyph.cfg` | every preference in `settings/glyph.cfg` | `Glyph no-cfg` | `no-cfg`: `glyph.cfg` and the file that loads it removed | every chosen metric: the whole of Glyph's preferences at once, for reference |

Not in the map: Safe Browsing (off in Glyph) and the background
connections Glyph removes, which need the network to matter; telemetry,
compiled out (no setting brings it back); the size of each feature (the
size report measures each browser as shipped, not the copies).

## Size

`scripts/bench/size.py`, run after the benchmark, reports for each browser:

- the **download**: the file the run downloaded. For Glyph, the build's
  package zip; for Firefox, `Firefox Setup <version>.exe`; for LibreWolf, the
  portable zip, which also holds its portable launcher and updater. Chrome
  has none: the runner's copy is preinstalled and its installer is not
  available. The downloads are packed differently (Glyph's zip, Firefox's
  LZMA-compressed installer, LibreWolf's zip with its launcher), so the
  Download column is not a measure of the browser and does not compare
  across browsers; the folder does;
- the **folder**: every file under the executable's folder, the browser as
  it would sit on disk. Chrome's is `chrome.exe`'s folder with only the
  newest version folder, the one that runs;
- **xul.dll**, the engine library, for the Firefox-family browsers;
- **omni.ja** (the platform's files) and **browser/omni.ja** (the
  browser's), each with its size and, per top-level directory inside it, the
  file count and the bytes as stored in the archive and unpacked. A build
  with profile-guided optimisation writes omni.ja in a layout Python's
  `zipfile` cannot read; `scripts/ci/omnija.py` reads both.

For Glyph and LibreWolf it then lists the largest differences from Firefox:
top-level entries of the install folder and of its `browser/` folder, and
directories two levels deep in each omni.ja (as stored). The omni.ja files
and `browser/` appear only through what is inside them, so no row counts
twice, and the main executable is one row (`(main executable)`) whatever
its name, so `glyph.exe` against `firefox.exe` is a difference in size, not
a removal and an addition. A part Glyph removes (the AI and translation code
patched out, say) shows there only if it was files of its own; code removed
from inside `xul.dll` shows only as a smaller `xul.dll`, and a feature turned
off by a setting shrinks nothing. Builds differ in more than removals, so
read a difference as a lead to check, not a cause: LibreWolf ships every
language in its omni.ja files, for one, and Glyph ships English only.

The numbers are in the summary (MB of 2^20 bytes) and in `results.json`
under `size`, in bytes.

## Reading the results

The summary has, for each measurement and browser, the median, minimum and
maximum of the samples and the spread, (max - min) / median. Compare
medians. Treat a difference smaller than the spreads of the two browsers as
no difference. A second run of the same build is the best guide to the
noise; the "Run workflow" button makes one.

Compare a matched browser with the other matched ones, and an own-defaults
browser with the other own-defaults ones: a matched copy runs a profile and
policies that are not what any user gets.

For Glyph against Firefox, the summary also gives Glyph's median as a share
of Firefox's. The two run the same engine at the same version, so a gap
there comes from how they are built (a push build of Glyph has thin
cross-language LTO and no PGO; the nightly has thin cross-language LTO and
PGO of C++ and Rust; Mozilla's release builds use full cross-language LTO
and the same PGO) or from what Glyph turns on or off (uBlock Origin, its
settings). LibreWolf is the competitor: next to Firefox it shows what
another privacy fork of the same engine costs, on its own defaults and with
settings matched. Chrome is there as an outside reference.

## First report

Measured on 2026-12-20 on GitHub runners; the owner's own PC run, with
`scripts/bench/run-on-pc.ps1` (On your own PC, above), is still to come.

**What was measured.** Glyph 162.0.1, the scheduled (nightly, PGO) build of
main at aa374ff (Build (Windows x64) run 50583060319, build id
20261220065347); official Firefox 162.0.1 (build 20261214154921);
LibreWolf 161.0.1-1, the pinned release, an engine one version behind
(LibreWolf lags Firefox, above); and the runner's Chrome 159.0.8154.59.
Two manual runs of the full suite on that build, with the workflow's
defaults (four browsers, settings `both`, startup, memory and Speedometer,
three rounds): run 50645242738 (an AMD EPYC 9V74) and run 50645260981 (an
AMD EPYC 7763). The automatic run after the same build, run 50601081500
(Intel Xeon Platinum 8573C; Glyph, Firefox and Chrome, own defaults only),
is a third reading of the own-defaults pass.

The two runs had different CPUs, so their absolute numbers do not compare
with each other; within a run they do. Each cell is the median, then the
spread, (max - min) / median, then the number of samples, as the summary
gives them. "-" is no result.

**Own defaults**

| Metric | Browser | Run 50645242738 | Run 50645260981 | Run 50601081500 |
|---|---|---:|---:|---:|
| Cold startup (ms, lower is better) | Glyph | 1881, 102.8%, 9 | 2121, 7.0%, 9 | 2092, 54.3%, 9 |
| | Firefox | 1545, 30.4%, 8 | 1836, 7.3%, 9 | 1754, 24.2%, 9 |
| | LibreWolf | 1923, 39.6%, 9 | 2156, 7.4%, 9 | not measured |
| | Chrome | 1830, 129.6%, 9 | 1193, 27.5%, 9 | 1356, 26.7%, 9 |
| Memory (MB, lower is better) | Glyph | 1035, 0.9%, 3 | 968, 7.8%, 3 | 1040, 15.2%, 3 |
| | Firefox | 475, 1.6%, 3 | 475, 1.6%, 3 | 477, 3.4%, 3 |
| | LibreWolf | 733, 1.9%, 3 | 962, 31.8%, 3 | not measured |
| | Chrome | 271, 4.9%, 3 | 274, 4.1%, 3 | 273, 2.3%, 3 |
| Speedometer 3.1 (higher is better) | Glyph | 14.4, 12.9%, 3 | 11.8, 5.6%, 3 | 15.7, 5.4%, 2 |
| | Firefox | 18.1, 4.0%, 2 | 14.1, 0.0%, 2 | 18.5, 0.6%, 3 |
| | LibreWolf | -, 0 | -, 0 | not measured |
| | Chrome | 20.3, 4.0%, 3 | 16.0, 2.5%, 3 | 20.9, 2.7%, 3 |

**Matched settings** (Chrome is not part of this pass; Settings passes,
above)

| Metric | Browser | Run 50645242738 | Run 50645260981 |
|---|---|---:|---:|
| Cold startup (ms) | Glyph matched | 1856, 70.7%, 9 | 2147, 2.6%, 9 |
| | Firefox matched | 2087, 33.4%, 8 | 2236, 56.3%, 7 |
| | LibreWolf matched | 2157, 47.7%, 8 | 2428, 25.1%, 9 |
| Memory (MB) | Glyph matched | 1013, 6.5%, 3 | 1095, 18.2%, 3 |
| | Firefox matched | 977, 20.8%, 3 | 1247, 0.0%, 2 |
| | LibreWolf matched | 757, 2.3%, 2 | 948, 33.2%, 3 |
| Speedometer 3.1 | Glyph matched | 15.9, 4.7%, 3 | 12.0, 2.8%, 3 |
| | Firefox matched | 16.4, 8.2%, 3 | 12.4, 3.6%, 3 |
| | LibreWolf matched | 14.7, 14.5%, 3 | 11.6, 4.5%, 2 |

**Glyph's median as a share of Firefox's in the same run** (the comparison
that holds across CPUs; "PGO before and after", above):

| Metric | Pass | 50645242738 | 50645260981 | 50601081500 |
|---|---|---:|---:|---:|
| Cold startup | own | 1.22 | 1.16 | 1.19 |
| Cold startup | matched | 0.89 | 0.96 | |
| Memory | own | 2.18 | 2.04 | 2.18 |
| Memory | matched | 1.04 | 0.88 | |
| Speedometer | own | 0.80 | 0.84 | 0.85 |
| Speedometer | matched | 0.97 | 0.97 | |

**What the numbers show.** The rule under "Reading the results" treats a
difference smaller than the spreads of the two browsers as no difference.
Here the gap is measured against the second browser's median: smaller
than both spreads is **no difference**, larger than both is **a
difference**, and between the two spreads the rule does not settle it. A
spread from two samples (n=2) says little.

- **Speedometer, own defaults:** a difference in all three runs: Glyph
  scored 0.80, 0.84 and 0.85 of Firefox, a gap of 15 to 20% against
  spreads of at most 12.9%. Firefox's medians in both manual runs, and
  Glyph's in run 50601081500, are from two runs each (n=2), whose spreads
  (4.0%, 0.0% and 5.4%) mean little. Chrome scored above Firefox in all
  three, a difference each time. LibreWolf gave no own-defaults score in
  either manual run: every attempt stopped with Speedometer's "invalid
  0-time total", the allowed failure of its Resist Fingerprinting clock
  (Noise and limits, below).
- **Speedometer, matched:** Glyph scored 0.97 of Firefox in both runs. In
  run 50645242738 that 2.7% gap is no difference (spreads 4.7% and 8.2%);
  in run 50645260981 the 3.0% gap lies between the spreads (2.8% and
  3.6%), which the rule does not settle. Against own defaults, the ratio
  moves for different reasons in the two runs: in run 50645242738 Glyph
  matched scored 10.2% more than Glyph and Firefox matched 9.6% less than
  Firefox; in run 50645260981 Glyph matched scored 2.1% more (no
  difference) and Firefox matched 11.9% less (a difference). So the
  settings the matched pass gives every browser (the matched table under
  Settings passes) cost
  Firefox Speedometer score in both runs; whether they also help Glyph is
  not settled by these two runs. Which setting costs what is for the
  feature cost map. LibreWolf matched scored 0.90 and 0.94 of Firefox
  matched: between the spreads in run 50645242738 (8.2% and 14.5%), a
  difference in run 50645260981 (6.1% against 3.6% and 4.5%), where
  LibreWolf matched's median is from two runs (n=2).
- **Memory, own defaults:** a difference in all three runs: Glyph used
  2.04 to 2.18 times Firefox's memory, against spreads of at most 15.2%;
  `docs/perf/memory.md` traces that to uBlock Origin compiling its filter
  lists on each new profile. LibreWolf used 733 MB (a difference from both
  Glyph and Firefox) in run 50645242738, and 962 MB, no difference from
  Glyph's 968 MB, in run 50645260981, with a spread of 31.8% there.
- **Memory, matched** (uBlock Origin in all three): in run 50645242738
  Glyph's 1013 MB against Firefox's 977 MB is no difference (3.7% against
  spreads of 6.5% and 20.8%). In run 50645260981 Glyph's 1095 MB is 12.2%
  under Firefox's 1247 MB, between Glyph's spread (18.2%) and Firefox's
  (0.0%, from two readings, n=2): not settled. LibreWolf matched was the
  lowest median in both runs: 757 MB, a difference from both in run
  50645242738, where it is two readings (n=2); 948 MB in run 50645260981,
  no difference from Glyph and not settled against Firefox.
- **Cold startup, own defaults:** Glyph took 1.22, 1.16 and 1.19 times
  Firefox's time. Only run 50645260981 shows a difference (15.5% against
  spreads of 7.0% and 7.3%); in the other two, outlying launches give
  Glyph spreads of 102.8% and 54.3%, larger than the gap, so by the rule
  they show no difference. LibreWolf was 2.2% and 1.6% from Glyph: no
  difference. Chrome had the lowest median in runs 50645260981 and
  50601081500: a difference from Firefox in the first (35.0% against 27.5%
  and 7.3%), no difference in the second (22.7% against 26.7% and 24.2%);
  in run 50645242738 its median was above Firefox's, with a spread of
  129.6%.
- **Cold startup, matched:** in run 50645242738 Glyph (0.89 of Firefox)
  and LibreWolf (1.03) are no difference from Firefox. In run 50645260981
  LibreWolf (1.09) is no difference, and Glyph (0.96, a 4.0% gap) lies
  between Glyph's spread of 2.6% and Firefox's of 56.3%: not settled.

**Failures**, which the sample counts above already leave out
(`results.json`, `errors`, of each run):

- run 50645242738: one Firefox Speedometer run gave no result within 2400
  s; one Firefox, one Firefox matched and one LibreWolf matched startup
  launch gave no report within 90 s; one LibreWolf matched memory run did
  not load its pages within 120 s; LibreWolf's three own-defaults
  Speedometer runs stopped with "0-time total" (allowed, `MAY_FAIL`);
- run 50645260981: one Firefox and one LibreWolf matched Speedometer run
  gave no result within 2400 s; two Firefox matched startup launches gave
  no report within 90 s; one Firefox matched memory run did not load its
  pages within 120 s; LibreWolf's own-defaults Speedometer as above;
- run 50601081500: one Glyph Speedometer run gave no result within 2400 s.

Apart from LibreWolf's allowed Speedometer failures, these are three kinds
of a launch that never reported back (a startup with no report within 90
s, a memory page that did not load within 120 s, a Speedometer run with no
result within 2400 s), a few in each run and all in Firefox-family
browsers; Noise and limits, below, describes them, cause not found.

**Size**, the same in both runs (MB of 2^20 bytes; Download, above, does not
compare across browsers):

| Browser | Download | Folder | xul.dll |
|---|---:|---:|---:|
| Glyph | 135.7 (package zip) | 348.2 | 166.8 |
| Firefox | 93.0 (installer) | 361.7 | 174.0 |
| LibreWolf | 164.7 (portable zip) | 490.0 | 175.5 |
| Chrome | none | 525.7 | |

**Not covered here:** the real sites and the on-demand measurements
(JetStream, MotionMark, warm startup, tabs, idle, video) were not run on
this build; the proof runs under Real sites and the feature cost map are on
older builds. LibreWolf was 161, not 162. Every launch is a browser's
first start on a new profile (Noise and limits).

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
the Speedometer gap was not traced then. Glyph's Windows builds then had
thin LTO for C++ only and PGO for C++ only.

Since pull request #135, Windows builds use Mozilla's Rust (1.95.0),
cross-language thin LTO and Rust PGO, and `--enable-rust-simd`
(`docs/BUILDING.md`, "Optimisation flags"). Speedometer as Glyph's median
over Firefox's in the same run:

| Run | Build | CPU | Own defaults | Matched |
|---|---|---|---|---|
| 49385409967 | main's code with PGO, before #135 (build 49343107576) | AMD EPYC 9V45 | 21.35 / 24.41 = 0.87 | 20.85 / 22.64 = 0.92 |
| 49409659868 | the same build | AMD EPYC 7763 | 11.67 / 13.83 = 0.84 | 11.64 / 11.98 = 0.97 |
| 49433575546 | #135 with PGO (build 49387512380) | AMD EPYC 9V45 | 18.87 / 20.81 = 0.91 | 19.71 / 19.76 = 1.00 |
| 49383222662 | #135's build options with PGO (build 49343114823) | AMD EPYC 9V74 | 15.79 / 18.38 = 0.86 | 15.52 / 15.80 = 0.98 |

#135 adds a few points: about 2 to 3 on own defaults and about 5 matched,
where Glyph reaches Firefox's score. That is near the noise between runs
(the same build gave 0.87 and 0.84), so read it as "no worse, probably a
little better". Full LTO, which Mozilla's release builds also use, did not
fit a free runner (`docs/BUILDING.md`, "Optimisation flags"). Glyph's
builds still differ from Mozilla's in having no `MOZILLA_OFFICIAL`, no crash
reporter and no debug symbols (`build/mozconfig`).

## Noise and limits

- GitHub's runners are shared virtual machines. Another tenant's load, disk
  speed and CPU model vary between runs; the CPU is in the summary. Compare
  runs on the same CPU model when it matters.
- The runners have no GPU. Browsers fall back to software rendering, so
  MotionMark, run on demand, measures software drawing (that is, it measures
  the fallback, not the browser). Speedometer's score is lower than on a
  desktop for every browser.
- "Cold" startup is cold for the profile, not for the disk: Windows keeps
  the executables in its file cache after the warm-up start, and the runner
  cannot empty that cache.
- Firefox and Chrome are measured as they ship, with their own background
  work on a new profile (Chrome's component updates, Firefox's update check
  and remote settings) and network access. Glyph does what it ships to do,
  including uBlock Origin's filter list loading. On its own defaults,
  LibreWolf installs uBlock Origin from addons.mozilla.org on every new
  profile (its `ExtensionSettings` policy has an `install_url`), so each of
  its launches downloads the extension.
- On its own defaults LibreWolf runs with Resist Fingerprinting, which
  coarsens the clock to 16.667 ms (`nsRFPService.cpp:538`, `:553-561`).
  Speedometer measures each step with that clock, so LibreWolf's own-defaults
  Speedometer score is measured with a coarser ruler than the others'; use
  the matched pass to compare Speedometer. That clock can also measure a
  whole suite as 0 ms, and Speedometer then stops with "Got invalid 0-time
  total for suite": two of three rounds in run 49152081928, three of three
  in 49164474268, and on a desktop Ryzen 9 9900X. So LibreWolf's
  own-defaults Speedometer, unchanged, is the one run allowed to give no
  result without failing the job, and only when every error of it is that
  one (`MAY_FAIL` in `bench.py`); its errors are still listed in the
  summary.
- Now and then a launch of any browser gives no report (in run 49152081928:
  Glyph, Firefox and both LibreWolf passes, a few launches out of hundreds,
  one Speedometer run that never finished). The browser's window is open
  with few processes and the page never reports; the cause was not found.
  More than one round leaves room for it: the job fails only when a browser
  has no result at all for a metric. Resist Fingerprinting also sizes
  new windows itself (LibreWolf sets `privacy.window.maxInnerWidth` and
  `maxInnerHeight`), so its window may differ from the requested 1024 by
  768: the summary gives the size each page saw.
- Every launch is a browser's first start on a new profile, so first-start
  work counts in every sample. For Glyph that includes installing and
  starting the bundled uBlock Origin and loading its filter lists, which a
  user's browser does once; Firefox and Chrome have no such extension. Part
  of any gap between Glyph and Firefox may be this. The **warm** switch
  measures a profile that has started once; `docs/perf/memory.md` has the
  numbers for memory, `docs/perf/startup-idle.md` for warm startup and
  idle.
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

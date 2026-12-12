# Why Glyph uses about twice Firefox's memory

The Windows benchmark (`docs/BENCHMARKS.md`) has measured Glyph at about
1.05 GB against official Firefox 161.0.1's 0.49 GB. That number is the
summed private working set of every browser process, read 15 seconds after
a page with six of Speedometer's apps has loaded, on a new profile.

**Cause.** The cause is uBlock Origin, and above all its first start on a new profile. The
benchmark compares Glyph, which has uBlock Origin, with a Firefox that does not. On
a new profile, 15 seconds after the page loads, uBlock Origin is still compiling its
filter lists for the first time, and that alone is about 650 MB in its
extension process. Without uBlock Origin, Glyph uses less memory than Firefox.
Firefox given the same uBlock Origin and policy uses about as much as Glyph.
On a profile that has started once, Glyph's uBlock Origin takes about 150 MB.
Glyph then uses 547 MB against Firefox's 461 MB, and Firefox with the same uBlock Origin uses 614 MB.

**Recommendation.** No product change. Report memory as the benchmark now
can: on a profile that has started once (the **warm** switch), and against
Firefox with the same uBlock Origin. The options that would trade privacy for memory
are listed under [Options](#options-for-the-owner), each with its cost.

## Method

All numbers are from the "Benchmark (Windows)" workflow on a `windows-2025`
runner (4 CPUs, 16 GB). Each was taken against the same Glyph build,
`glyph-161.0.1.en-US.win64.zip` from Build (Windows x64) run 48602695299
(commit 29e9985), and official Firefox 161.0.1. The workflow ran
`scripts/bench/bench.py` with the switches added for this investigation
(documented in `docs/BENCHMARKS.md`, "Diagnostic switches"):

- **The same measurement for every browser.** Each browser gets the same
  page, wait and readings. Each launch gets a new profile, unless **warm**
  is set. **warm** starts the browser on a profile and leaves it for 120
  seconds, closes it with its window's close button, then measures on that
  profile.
- **Browsers made from Glyph or Firefox with one change.** These copy the
  installation folder and change one thing:
  - `no-ubo`: no bundled uBlock Origin, and no policies for it;
  - `ubo`: Glyph's own uBlock Origin file and Glyph's policies for it, copied into Firefox's `distribution/`;
  - `ubo-default-lists`: no filter-list policy, so uBlock Origin uses its own default lists;
  - `no-cfg` and `no-policies`: no `glyph.cfg`, and no `policies.json`.
- **about:memory-style detail** (the **procinfo** switch). Glyph and
  Firefox start with Marionette, with `remote.prefs.recommended` set to false
  so that Marionette changes no preference. After the readings, a chrome
  script records each process's type (`ChromeUtils.requestProcInfo`) and
  about:memory's reports for every process
  (`nsIMemoryReporterManager.getReports`). It also records a few
  preferences and the active add-ons. The per-process private working set is
  joined to the process type by pid.

Three rounds per run. Each browser takes its turn in every round, in a
rotating order. Medians are shown, and all samples are in each run's
`bench-results` artifact.

| Run | Profile | Idle before the readings | procinfo |
|---|---|---|---|
| [A, 48705480234](https://github.com/nich1/glyph-browser/actions/runs/48705480234) | new | 15 s | yes |
| [B, 48705500808](https://github.com/nich1/glyph-browser/actions/runs/48705500808) | started once (warm 120 s) | 15 s | yes |
| [C, 48707472837](https://github.com/nich1/glyph-browser/actions/runs/48707472837) | new | 120 s | no |
| [D, 48712776134](https://github.com/nich1/glyph-browser/actions/runs/48712776134) | started once (warm 120 s) | 15 s | yes |

## Results

### Totals (MB, median of the samples; n is the number of samples)

| Browser | A: new, 15 s | B: warm | C: new, 120 s | D: warm |
|---|---:|---:|---:|---:|
| Glyph, as shipped | 1111 (1013-1250) | 547 (546-547) | 493 (484-510) | 550 (542-554) |
| Firefox | 473 (464-515) | 461 (n=2) | 424 (n=2) | 453 (n=1) |
| Glyph without uBlock Origin | 437 (433-439) | 406 (406-423) | 388 (385-488) | |
| Glyph without uBlock Origin, `glyph.cfg` or policies | 394 (374-417) | 384 (372-396) | | |
| Firefox + Glyph's uBlock Origin and lists | 1069 (n=1) | 614 (n=2) | | 596 (n=2) |
| Firefox + uBlock Origin, its default lists | 1014 (886-1307) | (no sample) | 846 (n=2) | 569 (n=2) |
| Glyph, uBlock Origin's default lists | | | 752 (497-793) | 527 (523-529) |

Some samples are missing, and run B ended in failure: its Firefox with
uBlock Origin's default lists had no sample at all, and `bench.py` exits 1
when a browser has none. The failures were of three kinds:

- "pages did not load" with exit code 0 (runs A to D);
- "pages did not load" with exit code None, the browser still running
  (run A);
- warm-up launches that sent no report within 90 seconds (runs A, B, C
  and D).

In the exit-code-0 failures, the launcher had exited and no browser process
was left in its tree. Only official Firefox and its copies did this, on new
profiles and on warm ones alike. It was first taken for a browser restarting
itself, which the tree walk could not follow. That fix is in (see
[Benchmark fixes](#benchmark-fixes)), but run D still had the early exits,
so their cause is not known. They lose samples but do not change the
ones taken.

### By process type (MB, median private working set)

| Browser | Run | Main | Extensions | Web content | about:newtab | GPU | Other |
|---|---|---:|---:|---:|---:|---:|---:|
| Glyph | A | 242 | **647** | 100 | 47 | 39 | 35 |
| Firefox | A | 222 | 26 | 93 | 46 | 40 | 35 |
| Glyph without uBlock Origin | A | 197 | 28 | 93 | 47 | 38 | 35 |
| Glyph without uBlock Origin, `glyph.cfg` or policies | A | 215 | 26 | 94 | 9 | 39 | 32 |
| Firefox + Glyph's uBlock Origin and lists | A (n=1) | 268 | **564** | 100 | 46 | 51 | 40 |
| Firefox + uBlock Origin, its default lists | A | 320 | **346** | 98 | 53 | 40 | 38 |
| Glyph | B | 173 | 149 | 102 | 46 | 48 | 32 |
| Glyph, uBlock Origin's default lists | D | 169 | 130 | 102 | 45 | 49 | 32 |
| Firefox + uBlock Origin, its default lists | D (n=2) | 214 | 131 | 98 | 47 | 48 | 31 |
| Glyph without uBlock Origin | B | 171 | 26 | 91 | 45 | 49 | 32 |
| Firefox | B | 210 | 26 | 94 | 45 | 51 | 34 |
| Firefox + Glyph's uBlock Origin and lists | B | 236 | 152 | 100 | 47 | 52 | 27 |

"Extensions" is the one extension process. It holds uBlock Origin's
background page and Firefox's built-in add-ons, which take about 26 MB with
no uBlock Origin. "Other" is the three preallocated content processes, the
RDD and utility processes, and the launcher.

about:memory's reports agree. In run A, Glyph's extension process had 407 MB
of explicit allocations. Of that, 267 MB was uBlock Origin's `background.html`
window and 130 MB was `js-non-window`. Its heap-allocated total was 621 MB
and its private bytes 787 MB. In run B, the same process had 140 MB
explicit: 106 MB in `background.html` and 24 MB in `js-non-window`. Firefox
with Glyph's uBlock Origin was within 2 MB of that, at 142 MB, 106 MB and
26 MB. In one run A sample, the memory reports ran after a garbage collection: the
heap had fallen to 36 MB while the private working set read a few seconds
earlier was 705 MB. Most of the first-start memory is garbage
from the first compile. It has not yet been collected or given back to the
system.

## The hypotheses

### 1. Measurement: are the two measured alike?

Mostly yes, with two problems.

- **Alike.** Both get the same page, the same 15 seconds of idle, the same
  window, and a new profile with the same `user.js`. Both have the same process
  tree rule. Their preferences match where it matters
  (procinfo, run A): `dom.ipc.processCount` 8,
  `dom.ipc.processCount.webIsolated` 4, `fission.autostart` true,
  `fission.webContentIsolationStrategy` 1, `dom.ipc.processPrelaunch.enabled`
  true, `browser.newtab.preload` true. Both run the same process set: main,
  GPU, one web content process for the local pages, about:newtab, the
  extension process, three preallocated, RDD, utility.
- **Not alike: uBlock Origin.** Firefox was measured without uBlock Origin.
  A new profile also catches uBlock Origin in its first filter-list compile.
  That is the whole gap, below.
- **A bug that could inflate a sample or kill the run.** Windows reuses
  process ids, and a process keeps its parent's id after the parent exits.
  The tree walk took every process naming the browser's id as its parent,
  however old. An unrelated process, such as the Actions runner's own, could
  therefore be counted in the memory total. At the end of the launch it was
  killed with the browser. That fits the failed runs on main:
  48637703269, 48602612333, 48495159436, 48434752144 and 48417430412 all
  ended in the Benchmark step with "The hosted runner lost communication with
  the server". Their logs did not survive, so this is the likely cause, not a
  proven one. The fix is under [Benchmark fixes](#benchmark-fixes).

### 2. uBlock Origin's filter lists

Glyph's list policy is uBlock Origin's own default selection plus
`curben-phishing` (`settings/policies.json`; uBlock Origin 1.77.4's
`assets/assets.json`). The defaults include the malware list `urlhaus-1`.
Every default list is bundled in the extension file. `curben-phishing` is
not, so uBlock Origin downloads it on the first start.

- Without uBlock Origin, Glyph is at 437 MB, against Firefox's 473 MB (run A).
- Firefox with Glyph's uBlock Origin and the same policy has a 564 MB
  extension process (run A, one sample). With uBlock Origin's default lists
  it has 346 MB. Glyph's own extension process is 647 MB.
- On a profile that has started once, Glyph's lists cost the same in both
  browsers: about 150 MB for the extension process (runs B and D).
- **The phishing list's settled cost** is about 22 MB (run D, warm). With
  uBlock Origin's default lists, the extension process is 130 MB in Glyph
  and 131 MB in Firefox, against 152 MB and 151 MB with Glyph's lists. The
  totals are Glyph 527 against 550 MB and Firefox with uBlock Origin 569
  against 596 MB.
- **On the first start,** one sample suggests that the phishing list makes
  the first compile larger: Firefox's extension process was 564 MB with
  Glyph's lists against 346 MB with the defaults (run A; only one sample
  with Glyph's lists). Run C points the other way: after 120 seconds on a
  new profile, the default-lists variants were higher (Glyph 752 MB with the
  defaults against 493 MB with its own lists). The list's share of the
  first-start peak is not established.

### 3. A first-run cost

Yes: this is most of the gap. Run A measures 15 seconds after the page
loads. That is about 20 seconds after launch on the runner, while uBlock
Origin is compiling its lists for the first time. uBlock Origin saves a
compiled copy ("selfie") 53 seconds after it is ready (`selfieDelayInSeconds`,
`src/js/background.js` at tag 1.77.4). It loads that copy on later starts
(`src/js/start.js:406-411`), so later starts skip the compile.

- On a profile that has started once (run B), Glyph is at 547 MB, against 1111 MB on a new one.
- On a new profile left for 120 seconds (run C), Glyph is at 493 MB. Its first-compile garbage has been collected and given back by then.
- With uBlock Origin's default lists, 120 seconds on a new profile is not
  enough (run C: Glyph 752 MB, Firefox 846 MB). The samples are spread
  widely, from 497 to 793 MB. A first-start list update is a likely cause:
  uBlock Origin runs one 37 seconds after launch (`autoUpdateDelayAfterLaunch`,
  `src/js/background.js`). It was not looked into further.

The first-run screens play no part. A URL on the command line takes the
place of the welcome page (`docs/BENCHMARKS.md`), and procinfo found no
about:welcome document in any process.

### 4. Glyph's settings

They make no difference to memory, or make Glyph use less.

- Glyph without uBlock Origin (with `glyph.cfg` and its other policies):
  437 MB, against Firefox's 473 MB (run A), and 406 against 461 (run B).
- Glyph's process preferences are Firefox's (hypothesis 1). `glyph.cfg`
  sets none of `dom.ipc.processCount`, fission or prelaunch.
- Fingerprinting protection is on in Glyph and off in Firefox, which is the
  difference procinfo found. It is inside the noise: the web content
  process is 93 MB in both (run A, Glyph without uBlock Origin against
  Firefox).
- Without `glyph.cfg` and policies, Glyph has no about:newtab process
  preloaded: that slot holds about:blank at 9 MB, against about:newtab at
  47 MB. Which of the removed settings causes this was not traced, because
  it makes Glyph smaller, not larger.

### 5. The build

Glyph's build as measured here, a push build of main (thin LTO, no PGO, no
debug symbols, not `MOZILLA_OFFICIAL`), uses no more memory than Mozilla's.
The nightly and release builds have used PGO since pull request #126
(`docs/BUILDING.md`, "Profile-guided optimisation"); `docs/BENCHMARKS.md`,
"PGO before and after", compares the two kinds of build, memory included. Glyph without uBlock Origin, `glyph.cfg`
or policies is at 394 MB, against Firefox's 473 MB (run A), and 384 against 461 (run B). Code
from `xul.dll` is in shared image pages, which a private working set does not
count, so code size has little effect on this number. The build's effect
is on speed (Speedometer), not memory.

## Cause

Two things add up to the reported gap of about 1.05 against 0.49 GB:

1. The comparison is Glyph *with* uBlock Origin against Firefox *without*
   it. uBlock Origin's settled cost is about 125 MB in the extension process
   (149 MB against 26 MB, run B). Firefox given the same uBlock Origin is at 614 MB, above Glyph's 547.
2. Every sample is uBlock Origin's first start. Its first compile of the
   filter lists, `curben-phishing` among them, holds about 500 MB more than
   its settled state 15 seconds after the page loads. A user pays that once, on the first launch of a profile,
   for under a minute. After that only a list update recompiles a list.

Glyph's engine, build and settings are not the cause. Without uBlock Origin,
Glyph uses about 8 % less memory than Firefox.

## Recommendation

- **No product change.** Firefox given the same uBlock Origin uses as much
  memory as Glyph, or more. Glyph's own settings and build make it lighter.
- **Benchmark:** report memory on a warm profile alongside the new-profile
  number. Add "Firefox + uBlock Origin" (`Firefox uBO=Firefox+ubo`) to the
  default browsers, so that the headline compares like with like. Both are
  switches now. Making them the default doubles the memory part of the run,
  about 10 minutes. That is the owner's choice for `bench.yml`, so this pull
  request leaves the defaults as they were.

## Options for the owner

Options B to D trade privacy for memory, and none of them is recommended. A is the recommendation.

| Option | Memory saved | Cost to privacy |
|---|---|---|
| A. Keep everything (recommended) | none | none |
| B. Drop `curben-phishing` from the list policy | about 22 MB settled (run D); its share of the first-start peak is unclear | uBlock Origin's phishing list is Glyph's only phishing protection, because Safe Browsing is off (DECISIONS.md, Security). Phishing pages would load unwarned |
| C. Ship uBlock Origin's own defaults and no list policy | as B | As B. Also, uBlock Origin would no longer reset the user's list choice at every launch, which `toOverwrite` does |
| D. Turn off uBlock Origin | about 125 MB settled, about 650 MB on a new profile | No ad or tracker blocking, and no malware or phishing lists. Contradicts DECISIONS.md (Privacy, Ad and tracker blocking) |

## Benchmark fixes

In `scripts/bench/bench.py`:

- **Stale parent ids.** The tree takes only processes created at or after
  the moment just before the launch (`GetProcessTimes`), and never this
  script or its ancestors. An older process that names a reused id as its
  parent is no longer counted or killed. `bench.py selftest` covers the case.
- **Restarts.** Every process found in the tree remains a starting point for
  the walk. A browser whose main process starts a new one and exits is
  still followed (selftest, and a local test with dummy processes). Each
  such process is remembered with its creation time. If its id later
  belongs to a process with another creation time, that process is not
  taken, nor are the processes it started. A process whose creation time
  cannot be read is left out and named in the log. This did
  not stop official Firefox's early exits described under Results.
- **Switches** for this investigation: `--measure` (browsers with changes),
  `--metrics`, `--settle`, `--warm` and `--procinfo`. The workflow passes
  them on as inputs of a manual run. Pull requests and builds of main run
  the benchmark exactly as before.

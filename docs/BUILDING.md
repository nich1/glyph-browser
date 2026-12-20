# Building Glyph

How a Glyph build is made, on CI and on your own machine, as the repository
stands today. `main` builds Linux x64 and Windows x64. For now the result
is Firefox 162.0.1 with Mozilla's unofficial branding and Glyph's settings;
Glyph's own branding and patches come in milestone M1 (`docs/PLAN.md`).

## What a build does

| Step | Command | What happens |
|---|---|---|
| 1. Fetch | `bash scripts/fetch.sh` | Downloads `firefox-<version>.source.tar.xz` and its `.asc` for the version in `version` from archive.mozilla.org into `downloads/`. Imports `keys/mozilla-software-releases.asc` into a throwaway keyring, checks the key's fingerprint, then checks the signature. Only then deletes `firefox-src/` and unpacks the source into it |
| 2. Apply | `bash scripts/apply.sh` | Applies every `patches/**/*.patch` with `git apply -p1`, in byte-wise sorted path order. Installs `settings/glyph.cfg` and `settings/policies.json` (each only if present) through a generated `firefox-src/glyph/moz.build`, a `DIRS += ["glyph"]` block appended to `firefox-src/moz.build`, and a short block of entries in `browser/installer/package-manifest.in` |
| 3. Toolchains | `./mach --no-interactive bootstrap --application-choice browser` | Mozilla's pinned clang, sysroot, cbindgen, node, sccache and so on, into `~/.mozbuild` |
| 4. Build | `MOZCONFIG=<abs path>/build/mozconfig ./mach build` | Compiles with the options in `build/mozconfig` into `firefox-src/obj-glyph/` |
| 5. Package | `MOZCONFIG=<abs path>/build/mozconfig ./mach package` | Writes `obj-glyph/dist/glyph-*.tar.*` (top folder `glyph/`, executable `glyph`) |
| 6. Check | `python3 ../scripts/check-package.py obj-glyph/dist/glyph-*.tar.* --run` | Confirms `glyph.cfg`, `defaults/pref/glyph-autoconfig.js` (inside `omni.ja`) and `distribution/policies.json` are in the package, then starts the browser headless and reads back every `lockPref`, every `defaultPref` (from before Marionette's recommended preferences, for the ones it changes) and every policy |

Steps 3 to 6 run inside `firefox-src/`. Step 2 first applies the patches in
`patches/branding/` (Glyph's names) and then `patches/privacy/` (telemetry
and other pings off); the header of `scripts/apply.sh` lists everything else
it does, such as the branding, the extensions and the Windows app manifest.

`scripts/apply.sh` is a driver: each feature is a small stage in
`scripts/apply.d/` (`10-patches.sh`, `30-updater.sh`, `60-settings.sh` and so
on), run in name order, and its header says what a stage may define. Likewise
`scripts/check-package.py` reads the package and starts the browser, and the
checks for each feature are modules in `scripts/checks/`. A new feature adds a
stage or a module instead of editing the middle of a shared script.

`build/mozconfig` in brief: release, optimised, link-time optimisation
(cross-language Rust and C++ on Windows, see "Optimisation flags"), SIMD in
Rust's text decoder, no debug build, **no debug symbols**, no tests, no crash reporter, sccache as
the compiler cache, object directory `obj-glyph`. The nightly and release
builds of Linux and Windows add profile-guided optimisation, which
`build/mozconfig` turns on from `GLYPH_PGO`: see "Profile-guided
optimisation" below. The updater is built, because `keys/update/` holds
Glyph's update certificates: see "The updater gate" below.

## The updater gate

Firefox's updater is built only when `keys/update/` holds Glyph's two public
certificates, under the names of Firefox's six updater certificates
(`release_primary.der`, `release_secondary.der` and so on;
`keys/update/README.md`).
`scripts/apply.sh` runs `scripts/updater.sh`, which logs the decision
(`Updater: OFF, because keys/update/ has no Glyph certificates` or
`Updater: ON` with both certificates' SHA-256 fingerprints), copies the
six over Firefox's, and writes it to
`firefox-src/.glyph-updater`, which `build/mozconfig` reads. With the gate
open the build has `--enable-updater`, Firefox's release update channel and
the MAR channel ID `glyph-release` (or `glyph-nightly` with
`GLYPH_UPDATE_CHANNEL=nightly`); Windows also has
`--disable-maintenance-service` and `--disable-update-agent`
(`build/mozconfig.win64`), and macOS `--disable-update-agent`
(`build/mozconfig.macos`). The three build workflows set
`GLYPH_UPDATE_CHANNEL=nightly` for pushes and pull requests, and `release`
only when called (`workflow_call`) or started by hand with `channel: release`
(docs/release.md, section 2). The gate open, it also writes the build's update
version, Firefox's version and the commit count (`161.0.1.812`), into the
updater and the update service, and as `update_version=` in
`firefox-src/.glyph-updater`, for the build's MAR (`mar -V`) and the feed's
`appVersion`; this needs the checkout's full history, and `apply.sh` stops in a
shallow clone (`patches/updater/030-update-version.patch`). Some of the six without the others, slots that
disagree, or a
certificate that is not RSA-4096 in DER form, stops `apply.sh` before it
touches the tree. `bash scripts/updater.sh state` prints which way the gate
stands; `scripts/check.sh` runs its selftest. docs/DEFAULTS.md, "Security:
Updates", lists the options, patches and preferences.

## Building locally on Linux

AGENTS.md says not to start a full build unless the task asks for one. When
you do:

**You need**

- `bash`, `curl`, `gpg`, `tar` with xz support, `git` (`apply.sh` uses
  `git apply`), `python3`, and `sha256sum` or `shasum`.
- Disk: tens of gigabytes free; no exact figure has been measured
  here. The source, the object directory and `~/.mozbuild` all take space (the
  CI cache of `~/.mozbuild`, without its `toolchains/`, is about 1.6 GB
  compressed).
- Memory: the CI runner has 16 GB of RAM and still gets 16 GB of swap added
  (see Troubleshooting). Plan for at least that much RAM plus swap.
- Time: on CI's 4-core runner, the build step with the current
  `build/mozconfig` and an empty compiler cache took about 63 minutes (run
  47499163909). A warm-cache build has not yet been measured with these
  options; with the earlier options (debug symbols on) it took about 10
  minutes (run 47497769002). Packaging adds 2 to 3 minutes.

**Commands**, from the repository root:

```sh
bash scripts/fetch.sh
bash scripts/apply.sh
cd firefox-src
./mach --no-interactive bootstrap --application-choice browser
export MOZCONFIG="$(cd .. && pwd)/build/mozconfig"
./mach build
./mach package
python3 ../scripts/check-package.py obj-glyph/dist/glyph-*.tar.* --run
./obj-glyph/dist/bin/glyph
```

Notes:

- `MOZCONFIG` must be set for both `mach build` and `mach package`; CI passes
  an absolute path (`.github/workflows/build-linux.yml`).
- The build uses sccache (`--with-ccache=sccache`), which `mach bootstrap`
  installs in `~/.mozbuild/sccache`.
- CI turns off mach's own build telemetry before bootstrapping. To do the
  same locally: `mkdir -p ~/.mozbuild && printf '[build]\ntelemetry = false\n' > ~/.mozbuild/machrc`.
- `scripts/fetch.sh` always deletes and re-creates `firefox-src/`, and the
  object directory lives inside it (`MOZ_OBJDIR=@TOPSRCDIR@/obj-glyph`). Re-
  fetching therefore throws away the object directory; the next build starts
  from scratch, helped only by sccache. The tarball in `downloads/` is reused.
- `scripts/apply.sh` is safe to re-run with the same patches, settings,
  `apply.sh` and stages (it does nothing). After changing any of them, run
  `bash scripts/fetch.sh` again for a clean tree first.

## Windows and macOS

**Windows x64** is cross-compiled on `ubuntu-24.04`
(`--target=x86_64-pc-windows-msvc`, `--enable-bootstrap`) by
`.github/workflows/build-windows.yml` with `build/mozconfig.win64`. `./mach
package` writes two files into `obj-glyph-win64/dist/`, each uploaded as its
own artifact:

| Artifact | File | What it is |
|---|---|---|
| `glyph-windows-x64` | `glyph-<version>.en-US.win64.zip` | The browser in a `glyph/` folder; run `glyph\glyph.exe` from anywhere |
| `glyph-windows-x64-installer` | `glyph-<version>.en-US.win64.installer.exe` | The full installer: installs for the current user into `%LOCALAPPDATA%\Programs\Glyph`, with no administrator prompt (`patches/updater/020-windows-per-user-install.patch`), with a Start menu entry and an uninstaller (Settings > Apps). An earlier install in Program Files is updated in place, after a prompt. `/S` installs silently. Unsigned: code signing is not set up yet |
| `glyph-windows-x64-settings` | `settings/`, `extensions/extensions.json` | The settings the build was made from, which `test-windows.yml` compares the package with |
| `glyph-windows-x64-update` | `application.ini`; with the updater on, also the MAR and `update-version.txt` | See "The unsigned MAR" below |

The installer comes from the same `./mach package`: on a Windows target it
builds `setup.exe` with NSIS (`makensis`, which configure bootstraps) and packs
it with the zip's files behind a 7-Zip self-extractor
(`toolkit/mozapps/installer/windows/nsis/makensis.mk`). The build's smoke test
checks both without running them (`scripts/check-package.py`,
`scripts/ci/check-installer.py`); `test-windows.yml` runs them on Windows (see
"Windows at runtime" below).

**macOS** builds on CI: `.github/workflows/build-macos.yml` builds twice,
in parallel, on `macos-15` Apple Silicon runners (3 cores, 7 GB RAM each),
with `build/mozconfig.macos`, which sources `build/mozconfig` and adds the
target that `GLYPH_MACOS_ARCH` picks:

| Matrix job | `GLYPH_MACOS_ARCH` | Target | Artifacts |
|---|---|---|---|
| `build (macos-arm64)` | `aarch64` (also when unset) | `aarch64-apple-darwin`, native | `glyph-macos`, `glyph-macos-update` |
| `build (macos-x86_64)` | `x86_64` | `x86_64-apple-darwin`, cross-compiled for Intel Macs | `glyph-macos-x86_64`, `glyph-macos-x86_64-update` |

They are two downloads, not one universal app, so neither build waits for
the other. The macOS SDK comes from `scripts/macos-sdk.py`, not from `mach
bootstrap` (see Troubleshooting, "mach bootstrap: HTTP Error 403"); the
Intel build uses the same bootstrapped clang and lld and the same SDK, plus
Homebrew's `nasm`, which an x86 target needs (for AV1, FFVPX, JPEG and VPX)
and bootstrap on an arm64 host does not fetch; it adds Rust's
`x86_64-apple-darwin` standard library with `rustup target add`, because
`mach bootstrap` adds Rust targets only for Windows and Android. GitHub's
only Intel macOS runner, `macos-15-intel`, goes in fall 2027, which is why
the Intel build is cross-compiled instead.
The arm64 build step took 94 and 103 minutes (runs 47579532707 and
47552448997), with no compiler cache kept between runs; neither architecture
keeps one. In the first run of both, side by side (run 50549410170, Firefox
162.0, one sample each), the build step took 92 minutes for arm64 and 80
for the cross-compiled x86_64.
Each build job checks with `lipo -archs` that `glyph` and `XUL` are built
for its CPU only and uploads the `.dmg`. The arm64 job also starts the app
(`--version`, a headless screenshot), mounts the `.dmg` and runs
`scripts/check-package.py --run` on the `Glyph.app` inside it (settings in
`Contents/Resources`, the `glyph` executable in `Contents/MacOS`). The
Intel build job only starts its app with `--version`, under Rosetta 2 (it
fails if the runner has none); its full smoke test, the same checks on the
disk image's app, is the `smoke-intel` job on a `macos-15-intel` runner, a
real Intel Mac.
Under Rosetta the headless screenshot was written but the browser then
aborted on shutdown inside Rosetta itself (`assertion failed
[arm_interval().contains(address)]`, run 50549410170). When GitHub retires
`macos-15-intel` (fall 2027) that job has nowhere to run. The arm64 app is
unsigned apart from the linker's ad-hoc signature, the x86_64 app is not
signed at all (`codesign -dv`), so macOS asks for a one-time approval in
System Settings. Each job also uploads its unsigned MAR (see "The unsigned
MAR" below), made from a `.tar` of the disk image's `Glyph.app`. The arm64
job also uploads `glyph-macos-settings`, the settings the build was made
from, which `test-macos.yml` compares both apps with (see "macOS at runtime"
below); `test-macos.yml` tests both builds, each on a runner of its CPU.
Besides pushes and pull requests, it runs once a day at 00:17 UTC on `main`
for the nightly, unless `main`'s head already has a macOS build that
succeeded or is still running, or a scheduled one one of whose build jobs
failed (the run's `changed` job, `scripts/ci/macos-build-needed.sh`, then
cancels it); like the push builds, without profile-guided optimisation.

## The unsigned MAR

Each build job ends by running `scripts/ci/make-mar.sh` on its package (the
Linux tarball, the Windows zip, a `.tar` of the macOS `Glyph.app`) and
uploads the result as `glyph-linux-x64-update`, `glyph-windows-x64-update`,
`glyph-macos-update` or `glyph-macos-x86_64-update`:

- `application.ini` from the package, always; the feed reads its build ID and
  Firefox version (docs/release.md, section 1.7);
- with the updater gate on, the unsigned complete MAR, stamped with the
  build's MAR channel and update version, named as the release and the
  nightly name their assets: `glyph-<version>-<platform>.complete.mar` for a
  release (`glyph-0.1.1-161.0.1-win64.complete.mar`), and
  `glyph-nightly-<YYYYMMDD>-<sha7>-<platform>.complete.mar` otherwise
  (`YYYYMMDD` is the commit's UTC date, which `nightly.yml` also uses); and
  `update-version.txt`, the update version alone on one line. On Windows and
  Linux the script runs `scripts/release/feed.py` on the MAR, so a name or a
  version the feed would refuse fails the build. With the gate on, it also
  fails unless the package's own update channel (`channel-prefs.js`, or the
  macOS `ChannelPrefs` framework) is the build's.

Each job checks its `channel` and `glyph_version` inputs first
(`make-mar.sh check-inputs`), so a release build without a usable version
fails in its first minute.

With the gate off there is no MAR: Firefox builds the `mar` tool only with
the updater. The Linux job, with the gate on, also uploads
`glyph-linux-x64-mar-tools`: `signmar`, the libraries it loads and the host
`mar` tool, which the release's signing job runs; the job first signs a copy
of the MAR with them and a throwaway TEST key. `bash scripts/ci/make-mar.sh
selftest`, run by `scripts/check.sh`, tries each refusal.

## The Flatpak

The Flatpak bundle is made from a finished Linux tarball, not from the
source: `.github/workflows/flatpak.yml`, which `nightly.yml` and
`release.yml` call on the tarball they staged (docs/release.md, section
1.8). To make one by hand on a Linux machine with `flatpak` and
`flatpak-builder` (Ubuntu 24.04: `sudo apt-get install flatpak
flatpak-builder`):

```
bash scripts/ci/flatpak.sh deps     # Flathub, then the runtime, SDK and base app at the pinned commits
bash scripts/ci/flatpak.sh build --tarball glyph-<...>.linux-x86_64.tar.xz --stem 1.0.1-162.0.1 --out out/
flatpak install --user out/glyph-1.0.1-162.0.1-linux-x86_64.flatpak
flatpak run io.github.nich1.Glyph
```

`--stem` names the file and is the metainfo's version: Glyph's version for a
release (Flatpak branch `stable`) or `nightly-YYYYMMDD-sha7` (branch
`nightly`). `deps` installs into your user installation and needs about
1.5 GB; it fails if Flathub's `.flatpakrepo` file or any installed commit
differs from `flatpak/flathub-pins.txt`. `bash scripts/ci/flatpak.sh
pins-current` prints Flathub's current commits, to move the pins (the
runtime gets security updates; users always get the current runtime from
Flathub, the pins fix only what CI builds with). Moving to a new runtime
version means changing `runtime-version` and `base-version` in the manifest
and the pins together; `bash scripts/ci/flatpak.sh selftest` checks they
agree. Inside the Flatpak Glyph's own updater is off
(`flatpak/disable-updates.py`), and its profile is in
`~/.var/app/io.github.nich1.Glyph/config/glyph/glyph` (seen on CI).

## How CI builds

`.github/workflows/build-linux.yml` runs on `ubuntu-24.04` with a 350-minute
timeout, on pull requests, on pushes to `main`, by hand
(`workflow_dispatch`), and once a day at 00:17 UTC on `main` for the
nightly, with profile-guided optimisation, unless `main` has not changed
(see "Profile-guided optimisation" below). A
newer push to a pull request cancels its older run; runs on `main` always
finish.

**Steps**

1. Check out (no token left on disk), free disk space, add 16 GB of swap and
   stop `systemd-oomd`.
2. `bash scripts/fetch.sh`, then `bash scripts/apply.sh`.
3. Restore the toolchain cache, write `~/.mozbuild/machrc` with telemetry off,
   run `mach bootstrap`.
4. Restore the compiler cache, `./mach build`, print sccache statistics, save
   the compiler cache, delete superseded entries, save the toolchain cache.
   A PGO build first makes the instrumented build and runs the training
   (the "PGO 1/3" and "PGO 2/3" steps), then builds from the profile, and
   saves no compiler cache.
5. `./mach package`.
6. Smoke test: `glyph --version`, a headless screenshot of `about:blank`,
   and `scripts/check-package.py ... --run`.
7. On failure only, print memory diagnostics (`free`, `dmesg` OOM lines,
   `systemd-oomd` log).
8. Write measurements to the job summary, upload the package.

**Caches**

| Cache | Path | Key | Saved when |
|---|---|---|---|
| Toolchains | `~/.mozbuild`, minus `toolchains/`, `srcdirs/` and `machrc` | `mozbuild-linux-x64-<Firefox version>` | From `main` only (not pull requests), after a successful bootstrap that missed the cache |
| Compiler (sccache) | `~/.cache/sccache`, capped at 3G (`SCCACHE_CACHE_SIZE`; 20G in a PGO build, which saves nothing) | `sccache-linux-x64-<version>-<hash of build/mozconfig>-<run id>-<attempt>` | `main`: whenever anything missed. Pull request: only after more than 300 misses. Never from a PGO or release build |

GitHub scopes caches by branch: a run restores its own branch's newest entry,
then `main`'s. The sccache restore falls back first to the same version and
`build/mozconfig` hash, then to the same Firefox version; a version bump starts
cold. After saving, the job deletes its own branch's older sccache entries (a
pull request never deletes `main`'s; a run on `main` deletes `main`'s older
ones). The 3G cap is meant to keep `main`'s entry, the toolchains and a couple
of pull-request entries under the repository's 10 GB cache limit; stale
entries can still push the total over, and GitHub then evicts the least
recently used. "From `main` only" in the table means "not from a pull
request": a manual (`workflow_dispatch`) run on another branch saves too.

**Docs-only changes skip the build.** The workflow ignores changes under
`docs/`, `.claude/`, any `*.md` and `LICENSE`. A change that touches anything
else as well still builds. `.github/workflows/checks.yml` (`scripts/check.sh`)
runs on every pull request regardless.

**Preflight.** `.github/workflows/preflight.yml` runs the same triggers and
docs-only filter, and stops before compiling: for Linux (`build/mozconfig`),
Windows cross-compiled on Linux (`build/mozconfig.win64`) and macOS
(`build/mozconfig.macos`, skipped while that file doesn't exist) it fetches and
verifies the source, runs `scripts/apply.sh`, bootstraps and runs `./mach
configure`, which also reads every `moz.build`. A bad mozconfig option, patch,
branding file or `apply.sh` change fails there in minutes rather than after a
full build; compile errors still only show in the builds. On a configure
failure the job prints the end of `config.log`; its summary lists each step's
time. It restores the toolchain cache on Linux but never saves it, and
downloads the source each time: caching the 820 MB tarball would crowd the
compiler cache out of the repository's 10 GB allowance to save about 45 s.

**Updater proof.** `.github/workflows/updater-proof.yml` runs on pull
requests that touch the updater's files (`build/mozconfig`, `keys/update/`,
`patches/updater/`, `scripts/apply.sh`, `scripts/updater.sh`, its own
scripts, `version`) and by hand. It makes three throwaway RSA-4096 TEST keys
on the runner, opens the gate with two of them, builds and packages Linux x64
(restoring the caches, never saving them), then runs
`scripts/ci/updater-proof.sh`: it checks configure's record
(`scripts/ci/check-updater-config.py`), the certificates compiled into the
updater, `update-settings.ini` and the update URL; makes complete MARs with
`./mach repackage mar`, signs them with `signmar` (those for the primary key
through the release's `scripts/release/sign-mars.sh`, which must also refuse
a signed MAR, a wrong key and a wrong passphrase), and has the built updater
apply each to a fresh copy of the package. Signed with the primary or the
recovery key, the update installs; unsigned, signed with the unrelated key,
stamped with Mozilla's channel, an older version, or Mozilla's own 161.0.1
MAR, it is refused (`update.status` `failed: 19`, `22` or `23`) and the
install is unchanged. A second job configures the Windows cross build with
the gate open. The TEST private keys never leave the runner.

**Windows at runtime.** The Windows build is cross-compiled, so its own job
can only inspect the zip. `.github/workflows/test-windows.yml` runs after each
successful Windows build of `main`, or by hand with the run id of any Windows
build of a branch here, a pull request's included (`gh workflow run
test-windows.yml --ref <branch> -f run-id=<id>`; never a fork's), or
called by another workflow (`workflow_call` with `sha`, the commit built) on
that run's own Windows build: on a
`windows-2025` runner it unpacks `glyph-windows-x64` and runs
`scripts/check-package.py <unpacked>/glyph --run`, whose first start also
checks that the profile is made in `%APPDATA%\Glyph\Glyph` and nothing in
`%APPDATA%\Mozilla\Firefox`. It then runs the installer from
`glyph-windows-x64-installer` silently (`/S`), checks the install folder,
uninstall entry (under HKLM or HKCU) and Start menu shortcut, that it
installed into `%LOCALAPPDATA%\Programs\Glyph` and not Program Files, and runs the same
check on the installed copy. Last, the compatibility smoke test, for information only.

**macOS at runtime.** `build-macos.yml` checks its disk image on the runner
that built it, where Glyph has already started. `.github/workflows/test-macos.yml`
runs the runtime checks on both disk images, the Apple-silicon one on a fresh
`macos-15` runner and the Intel one on a fresh `macos-15-intel` runner (a
matrix, `runtime (macos-arm64)` and `runtime (macos-x86_64)`, after a `pick
macOS build` job that chooses the one build run both test), after each successful
macOS build of `main` (push or scheduled), or by hand with the run id of any
macOS build of a branch here (`gh workflow run test-macos.yml --ref <branch>
-f run-id=<id>`; never a fork's), or called by `release.yml` on that run's
own macOS build. A pull request that changes `test-macos.yml` runs it too, on
that pull request's own macOS build of its head commit if one has passed,
otherwise on `main`'s latest. Each row checks that its runner and its
app's `glyph` and `XUL` are of the row's CPU alone (`uname -m`, `lipo
-archs`), so the Intel app never runs under Rosetta 2, and the disk image's
layout (one `Glyph.app` and the link to `/Applications`), copies `Glyph.app` into
`/Applications` as the README says, and runs `scripts/check-package.py
/Applications/Glyph.app --run`, whose first start also checks that the
profile is made in `~/Library/Application Support/Glyph` and nothing in
Firefox's `~/Library/Application Support/Firefox`, `~/Library/Caches/Firefox`
or `~/Library/Application Support/Mozilla`. Then the same runtime checks as
`test-windows.yml`; the network ones run with the group `glyphnet`, whose
connections a packet-filter (pf) rule refuses everywhere but the loopback
interface, after a self-test of the rule. On `macos-15` the rule's reset
makes a refused connection fail at once; on `macos-15-intel` no reset
reached the socket and the self-test's connection waited for its timeout
(run 50645951195), so there the self-test requires only that the connection
fails and that the rule counted it. As `scripts/ci/net_guard.py` does
on Linux, the rule must refuse something during the network harness check,
which sends past the proxy on purpose, and nothing during the others. Not
covered: name lookups (through macOS's `mDNSResponder`), ICMP, and what
system daemons such as `trustd` or `nsurlsessiond` fetch for the browser.
Not run on macOS: the Windows
installer checks, and `tests/runtime/update_check.py`, because macOS gets no
updates yet (`docs/DECISIONS.md`, Releases). macOS results do not gate a
merge (`.claude/skills/merge/SKILL.md`); `nightly.yml` publishes a macOS build
only if this test passed for it, both rows: an Intel failure leaves both
disk images out of that night's nightly and blocks a release
(`docs/release.md`, sections 1.5 and 2). A build run from before the Intel
build has no `glyph-macos-x86_64`, so testing one by hand fails the Intel row.

**Artifact:** `glyph-linux-x64`, the `glyph-*.tar.*` from `obj-glyph/dist/`,
kept 7 days, with `glyph-linux-x64-update` and, with the updater on,
`glyph-linux-x64-mar-tools` (see "The unsigned MAR").

**Measurements** in the job summary ("S1 measurements"): Firefox version;
minutes for fetch, bootstrap and build; swap in use and disk free at the end;
size of the object directory, `~/.mozbuild` and the compiler cache; compiler
cache hit rate (hits and misses) and which entry it was restored from; whether
the toolchain cache hit.

## Profile-guided optimisation

Profile-guided optimisation (PGO) builds the browser twice: first with
counters in its code, then, after that build has run a set of pages, again
with the counts telling the compiler which code is hot. Mozilla's release
builds use it; Glyph's nightly and release builds of Linux and Windows do
too. macOS does not, its nightly included: it gets no updates yet
(`docs/DECISIONS.md`, Releases).

**Which builds.** `GLYPH_PGO_BUILD` is true in `build-linux.yml` and
`build-windows.yml` for:

- the scheduled run, once a day at 00:17 UTC on `main`, which is the
  nightly's build (`docs/DECISIONS.md`, Channels). Its first job,
  `changed`, compares `main` with the commit of the workflow's last
  successful scheduled build; when they are the same it cancels the run, so
  nothing is built and `test-windows.yml`, `compat.yml` and `bench.yml`,
  which start only after a successful run, don't start. `nightly.yml`
  publishes only these builds, at 09:00 (`docs/release.md`, section 2);
- release builds: `release.yml` calls both with `pgo: true`;
- a run by hand with `pgo` ticked:
  `gh workflow run build-linux.yml --ref <branch> -f pgo=true`. It publishes
  nothing, like any other build run.

Pull-request and push builds don't use it. It about doubles a build's time,
and its objects are no use to any other build's cache (see "Costs" below).

**The three stages.** `build/mozconfig` reads `GLYPH_PGO`:

1. `generate`: `--enable-profile-generate`, an instrumented build without
   LTO (`build/moz.configure/lto-pgo.configure:338-340` turns LTO off for it),
   then `./mach package`, as `./mach build` packages it with `MOZ_PGO=1`
   (`python/mozbuild/mozbuild/build_commands.py:343-352`);
2. the training run: Firefox's own `build/pgo/profileserver.py` with the
   instrumented package, through `scripts/ci/pgo-profile.py`. Its pages
   (Speedometer 2 and 3, the web audio benchmark, Talos pages, image
   decoding) come from the Firefox source and are served on `localhost`
   ports 8888 and 8000; Mozilla's `pgo-extended-corpus` (JetStream) is not
   used. The run writes the raw profile (`.profraw`, one file per process)
   and the jar log, the order in which startup reads `omni.ja`. Its profile
   has Firefox's test preferences, from `testing/profiles`; one of them,
   `extensions.installDistroAddons` false
   (`testing/profiles/unittest-required/user.js:96`), keeps the bundled
   uBlock Origin from being installed
   (`toolkit/mozapps/extensions/internal/XPIProvider.sys.mjs:3371` skips
   `installDistributionAddons`), so the training runs without it;
3. `use`: `--enable-profile-use`, with `--with-pgo-profile-path` set to the
   merged profile and `--with-pgo-jarlog` to the jar log, and the build's
   usual LTO (see below). `GLYPH_PGO_PROFILE` and `GLYPH_PGO_JARLOG` give the two files; they
   must stay in place for `./mach package` and the MAR, because those read
   the same mozconfig.

**Windows** builds with Rust 1.95.0 (`build/rust-version.win64`) and
`GLYPH_CROSS_LTO=1` (set in `build/mozconfig.win64`),
so its PGO and LTO are `cross`: `--enable-profile-generate=cross` and
`--enable-profile-use=cross` instrument and optimise the Rust code too, and
`--enable-lto=cross` (thin) optimises Rust and C++ together, as Mozilla's
release builds do (see "Optimisation flags"). That works because rustc
1.95.0's LLVM (22) is not newer than the bootstrapped clang's, whose
`llvm-profdata` merges both languages' profile data and whose linker reads
rustc's bitcode; `scripts/ci/rust-toolchain.sh check-llvm` checks it right
after bootstrap in each job of `build-windows.yml`, and after configure in
`preflight.yml` (windows-cross) and `updater-proof.yml`.

**Linux** (and macOS) stays C++ only, thin LTO without `cross`: it builds
with rustup's stable Rust, whose LLVM is newer than the bootstrapped
clang's, so the profile data and bitcode rustc writes are not readable by
clang's tools (the "Not an int attribute" link failure of run 47724731318,
`build/mozconfig`).

**Linux** runs all three stages in its one build job. After the "PGO 1/3"
step, "PGO 2/3" runs the training under Xvfb (as Firefox's Linux profile
job does, `taskcluster/kinds/generate-profile/kind.yml`, `NEED_XVFB`) and
under `scripts/ci/net_guard.py`, merges the profile with the bootstrapped
`llvm-profdata`, deletes the instrumented object directory and puts
`GLYPH_PGO=use` in the job's environment. The usual "Build" step is then the
optimised build, and "PGO 3/3: check the optimised build" reads
`config.status` (the profile and jar log are configured, the profile
generator is not) and fails if `libxul.so` still has LLVM's counter
sections. The merged profile and the jar log are uploaded as
`glyph-linux-x64-pgo-profile`.

**Windows** needs Windows for the training run, so it takes three jobs:
`pgo-instrumented` (cross-compiled on Linux; uploads the zip and a tarball
of the Firefox files the run reads, from `scripts/ci/pgo-profile.py
paths`, as `glyph-windows-x64-pgo-instrumented`), `pgo-profile` (a
`windows-2025` runner, which has a desktop session; uploads the raw profile
and the jar log as `glyph-windows-x64-pgo-profile`) and `build`, which merges
the raw profile with its own `llvm-profdata` before configuring: the Windows
runner has no `llvm-profdata`, and the build job's is the one from the
same bootstrapped clang that built the instrumented code. Firefox
splits its own Windows PGO the same way; Floorp does too, on GitHub's
runners. A push or pull-request build skips both PGO jobs and starts `build`
at once.

**Only local pages.** The training run must reach nothing beyond the
runner:

- `scripts/ci/pgo-profile.py` adds proxy prefs to the profile
  `profileserver.py` makes, pointing every request at a proxy on
  `127.0.0.1` that refuses it and records it
  (`tests/runtime/newtab_network_check.py`, `RefusingProxy` and
  `proxy_prefs`). The training pages are on `localhost`, which never goes
  through a proxy while `network.proxy.allow_hijacking_localhost` is false
  (`netwerk/base/nsProtocolProxyService.cpp:1178-1188`). The log lists the
  requests the proxy refused;
- on Linux the run is under `scripts/ci/net_guard.py run --allow-dns-file
  tests/runtime/startup_dns.txt`: a packet beyond the machine, or a name
  lookup the file does not list, fails the step;
- on Windows, `net_guard.py` has no version (issue #115), and the job
  guards connections and name lookups apart:
  - connections: a Windows Firewall rule blocks the instrumented
    `glyph.exe` from every address but `127.0.0.0/8` and `::1`, and Windows
    records each connection it blocks in the Security log (event 5157,
    turned on with `auditpol`);
  - name lookups: Windows' DNS Client service (`svchost.exe`) sends them
    for `glyph.exe`, so that rule does not cover them. For the run, a second
    rule blocks port 53 beyond the machine for every program, so no lookup
    leaves it. The DNS Client's own log (event 3006, logged in the process
    that asks) and the Security log's record of process creation (event
    4688) give the names `glyph.exe` asked for;
  - the job first shows each part works, with a copy of `curl.exe` as the
    probe: the runner's own `curl.exe` reaches `github.com`, the copy under
    the same kind of rule does not and its blocked connection is recorded,
    its lookup of a made-up name is in the DNS log under its process id,
    and with port 53 blocked a new name does not resolve;
  - it fails if `glyph.exe` had a connection blocked, or looked up a name
    `tests/runtime/startup_dns.txt` does not list, as `net_guard.py`
    checks on Linux. "Restore the network" removes the rules afterwards;
    the audit settings stay on the runner, which GitHub discards after
    the job.

**Caches.** A Linux PGO build restores `main`'s compiler cache but never
saves one: its C++ objects are instrumented or shaped by that night's
profile, so no other build could use them, and a saved copy would push
`main`'s out of the repository's 10 GB. Rust objects, which PGO leaves as
they are, still come from the cache; `SCCACHE_CACHE_SIZE` is 20G in a PGO
build so the instrumented build's objects don't evict them before the
optimised build. Windows has no compiler cache.

**Costs.** Measured on GitHub's runners on 2026-12-12 (pull request #126;
the run ids are in its description):

| | Without PGO | With PGO |
|---|---|---|
| Linux build job | 29-37 min with `main`'s compiler cache; 62-103 min of build without it | 129-202 min over four runs (146 for the one that passed every step): instrumented build and package 61-97, training 2-3, optimised build 61-97 |
| Windows build | one job, 73-122 min | three jobs in a row: instrumented 87 min (135 in an earlier run), training 5 (of which the run 4), optimised 140; 234 min from start to finish |
| Disk (Linux) | | the instrumented object directory is deleted before the optimised build; 115 GB free after "Free disk space" |
| Artifacts | | profile about 100 MB merged on Linux; on Windows 114 raw profiles, about 2.2 GB, uploaded as a 275 MB artifact; instrumented Windows build and training files kept 3 days |

The scheduled builds start at 00:17 UTC so that the slower of the two,
Windows, and `test-windows.yml` after it, finish before `nightly.yml` runs
at 09:00. Each stays well inside GitHub's 6-hour job limit (the build jobs
have a 350-minute timeout). In both measured Linux runs the compiler cache
served 98% of the Rust compiles and 3% of the C and C++ ones, so the spread
between them is the runners' own speed.

**How LibreWolf and Floorp do it.** Floorp runs all three stages on
GitHub's runners: everything is built on `ubuntu-latest` (Windows
cross-compiled), the Windows training run happens on `windows-latest` with
MozillaBuild and `mach`, and only the merged profile and jar log move
between jobs; it uses cross-language PGO and LTO
(`Floorp-Projects/Floorp-Runtime`, `.github/workflows/`). LibreWolf's CI
(`codeberg.org/librewolf/bsys6`) runs no training: it builds with
`--enable-profile-use` and profiles committed to the repository
(`assets/<platform>.profdata`, Git LFS), and its source does not say how they
are made. Glyph trains on every nightly instead, so the profile always
matches the code it is used for.

## Optimisation flags

How Glyph's Windows build compares with Mozilla's own Windows x64 release
build of the same Firefox (`win64-shippable/opt`,
`taskcluster/kinds/build/windows.yml:577-633`, whose mozconfig is
`browser/config/mozconfigs/win64/release` and the files it reads):

| | Mozilla's release | Glyph (Windows) |
|---|---|---|
| Compilers | clang 22 (`linux64-clang`, `taskcluster/kinds/toolchain/clang.yml:174-188`), Rust 1.95.0 (`linux64-rust-cross`, `taskcluster/kinds/toolchain/rust.yml:133-157`) | the same clang, bootstrapped; Rust 1.95.0 from rustup (`build/rust-version.win64`, `scripts/ci/rust-toolchain.sh`) |
| LTO | `MOZ_LTO=cross` (`build/mozconfig.common:25-30`), which becomes `cross,full` for a PGO build in automation on Windows and Linux x64 (`build/moz.configure/lto-pgo.configure:325-334`) | `cross` (thin) in every build (`GLYPH_CROSS_LTO=1`, set in `build/mozconfig.win64`). Not full: the build step of a PGO build with `cross,full` ran 2 hours on a free runner, then the runner lost contact (run 49343043346) |
| PGO | C++ and Rust, `--enable-profile-use=cross` (`build/mozconfig.common:27`) | the same in PGO builds (nightly, release, by hand); none in pull-request and push builds |
| `--enable-rust-simd` | yes (`build/mozconfig.rust:1`) | yes |
| `--enable-release`, optimise level, Rust opt-level 2 and `codegen-units=1` | defaults of a release build | the same defaults |

Rust's version is what makes cross-language LTO and Rust PGO possible: the
bootstrapped clang reads the bitcode and profile data rustc's LLVM writes,
so rustc's LLVM must not be newer than clang's. `scripts/ci/rust-toolchain.sh
check-llvm` fails the job when it is, minutes in: right after bootstrap in
`build-windows.yml`, after configure in `preflight.yml` and
`updater-proof.yml`. Linux and macOS keep thin C++-only LTO and rustup's
stable Rust.

What is left different, and does not change the code that runs in a page:
Mozilla builds with debug symbols, the crash reporter, tests, the clang
static-analysis plugin and `MOZILLA_OFFICIAL`; Glyph builds without them.

## Getting a build without building

Download the artifact of the latest successful `main` run (needs `gh` logged in):

```sh
run=$(gh run list --repo nich1/glyph-browser --workflow build-linux.yml \
  --branch main --status success --limit 1 --json databaseId --jq '.[0].databaseId')
gh run view "$run" --repo nich1/glyph-browser   # check the commit it built
gh run download "$run" --repo nich1/glyph-browser --name glyph-linux-x64 --dir glyph-build
cd glyph-build && tar -xf glyph-*.tar.* && ./glyph/glyph
```

Artifacts expire after 7 days; if the latest green run is older, there is
nothing to download. Check which commit the run built: a run from before
`scripts/apply.sh` existed is stock Firefox without Glyph's settings. Builds
are not code-signed; their updater is on the nightly channel (see "The
updater gate").

## CI constraints

What the free GitHub-hosted runners allow, measured on this repository.
Plan changes to the build workflows around these numbers; each one names the
run it came from (`gh run view <id> --repo nich1/glyph-browser`).

| Constraint | Value | Source |
|---|---|---|
| Linux and Windows runner (`ubuntu-24.04`) | 4 vCPU, 16 GB RAM (mach: "4 jobs for 4 cores based on 15.3 GiB RAM"), plus the 16 GB swap file the workflows add | Run 47499163909, Build step |
| macOS runner (`macos-15`, Apple Silicon) | 3 cores, 7 GB RAM; the build swaps heavily: mach reported 18,637 MB swapped in | Run 47506387116, "Runner resources" and Build steps |
| Linux build step, empty compiler cache (0.06 % hits) | 62 to 103 minutes on the same runner type: 62 (47499163909), 83 (47518976805), 99 (47516430663), 103 (47518585114) | Build step durations of those runs |
| Linux build step, partly warm cache (14 % hits) | 57 and 60 minutes | Runs 47516818642, 47522900197 |
| macOS build step, no cache | 2 h 08 min (7,669 s); the whole job 2 h 21 min | Run 47506387116 |
| Windows job (cross-compiled on Linux, no cache) | 1 h 38 min, of which the build step 88 min | Run 47518585131 |
| Cache storage | 10 GB per repository; past that GitHub evicts the least recently used entries. The Linux job caps sccache at 3G (`SCCACHE_CACHE_SIZE`) to fit `main`'s entry, the toolchains and a few pull-request entries | `build-linux.yml`, "Caches" above |
| Debug symbols | Off (`--disable-debug-symbols` in `build/mozconfig`): with them the `libxul` link exhausted memory and runners were lost | Troubleshooting below |

**One pending run per concurrency group.** Each build workflow has a
concurrency group per branch. GitHub keeps at most one running and one
pending run in a group; a newer queued run cancels and replaces the pending
one, unless the group sets `queue: max`, which none of ours does
([docs](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)).
On a pull request the running build is cancelled too
(`cancel-in-progress` is true only for `pull_request`). On `main` the
running build finishes, so a burst of merges builds the first merge and the
latest one, not those in between. `scripts/check.sh` checks that every
`build-*.yml` uses that `cancel-in-progress` expression, the same
`paths-ignore` list and `persist-credentials: false`.

## Troubleshooting

**"The hosted runner lost communication with the server."** The runner most
likely ran out of memory and stopped responding; on this repository it
happened during the `libxul` link. The
job ends there, so the "Memory diagnostics" step does not run. The workflow
already adds 16 GB of swap and stops `systemd-oomd`, and `build/mozconfig` has
`--disable-debug-symbols` because debug symbols make that link much heavier
and runners were lost with them on. Don't turn debug symbols back on without a
plan for memory. If it happens anyway, re-run the job and note the step it died
in; PLAN.md's S1 gate lists the fallbacks (a self-hosted or larger runner).

**A patch fails to apply.** `scripts/apply.sh` stops at the first failing
patch and prints a banner: `apply.sh: FAILED to apply <patch>`, git's error,
how many patches applied before it, and that nothing from this patch was
applied. Refresh the patch against the Firefox version in `version`, then run
`bash scripts/fetch.sh` and `bash scripts/apply.sh` again (an interrupted or changed
apply refuses to continue on the same tree). If git's error mentions
whitespace, check line endings: `.gitattributes` marks `*.patch` as `-text`,
so git stores patches byte for byte and will not convert CRLF to LF for you.
`scripts/check.sh` fails on any tracked or untracked (not ignored) text file with CRLF endings.

**fetch.sh: verification failure.**

| Message | Meaning | What to do |
|---|---|---|
| `Key in keys/ has fingerprint X, expected Y` | `keys/mozilla-software-releases.asc` is not the key `fetch.sh` pins (`scripts/check.sh` checks this too) | Restore the key from `main`. Never change the pinned fingerprint to match |
| `Signature check failed for firefox-<v>.source.tar.xz` | The tarball does not verify against Mozilla's key | `fetch.sh` reuses a tarball already in `downloads/`. Delete `downloads/firefox-<v>.source.tar.xz` and run again. If it still fails, stop: do not build that source |
| A `curl` error | Network failure, or no such version on archive.mozilla.org | Check `version` and the connection |

`fetch.sh` needs `gpg` installed; without it the script stops with a
command-not-found error before verifying anything.

**mach bootstrap: HTTP Error 403 (the macOS SDK).** Firefox's `mach
bootstrap` downloads the macOS SDK from an Apple package pinned in
`taskcluster/kinds/toolchain/macos-sdk.yml`. Apple removes old packages, and
it stopped serving the one Firefox 162.0 pins (`macosx64-sdk-27.2`) between
2026-12-17 and 2026-12-19 (#159). The macOS jobs therefore get the SDK from `scripts/macos-sdk.py
install firefox-src ~/.mozbuild`, which runs Firefox's own `unpack-sdk.py`
(download, sha512 check, extraction) on a package Apple still serves, and
prints the SDK's path; the jobs pass it to configure as `MACOS_SDK_DIR` and
run `mach bootstrap ... --exclude MacOSX27.2.sdk`. Editing Firefox's pin
instead would change the index of every toolchain built with the SDK,
Mozilla's macOS clang included, and bootstrap could no longer download them
(the script's header has the lines). To build locally on a Mac, do the same:

```
sdk="$(python3 scripts/macos-sdk.py install firefox-src ~/.mozbuild)" && export MACOS_SDK_DIR="$sdk"
(cd firefox-src && ./mach --no-interactive bootstrap --application-choice browser --exclude MacOSX27.2.sdk)
```

What stops the build, and what to do:

| Where | Message | What to do |
|---|---|---|
| Preflight, macOS: "Check the macOS SDK package is still served" | `Apple no longer serves <url>` | Apple rotated the package again. Find the current one below and update `PACKAGE_*` in `scripts/macos-sdk.py` |
| `macos-sdk.py` | `... no longer pins macosx64-sdk-27.2 to the package this step replaces` | A new Firefox changed its pin. If `curl -sI` on Firefox's new address answers 200, delete the "Unpack the macOS SDK" steps, the `--exclude` and `scripts/macos-sdk.py`; otherwise update `FIREFOX_*` (and `PACKAGE_*` if needed) |
| `macos-sdk.py` | `... no longer requires macOS SDK 27.2` | Firefox raised its minimum (`mac_sdk_min_version` in `build/moz.configure/toolchain.configure`); the SDK in `PACKAGE_*` must be at least that version |
| `macos-sdk.py` | `downloading or unpacking ... failed` | A 403 means Apple rotated the package; a sha512 mismatch (`(actual) ... != (expected) ...`) means the file changed under the same address: stop and look, never pin a hash you have not checked |

Finding the current package: in Firefox's source, `./mach python
build/macosx/catalog.py` lists the products in Apple's software catalog;
the Command Line Tools products hold a `CLTools_macOSNMOS_SDK.pkg`. Download
it over HTTPS from `swcdn.apple.com`, check its size against the catalog's
`Size` and its xar table of contents against the catalog's `Digest` (the
SHA-1 of that table as stored, compressed, which lists a SHA-1 of each
member's archived bytes), list it with
`catalog.py <product>/<package id>` to see which `MacOSX*.sdk` it holds, and
take its sha512. The header of `scripts/macos-sdk.py` records how the current
pin was checked; update it with the new one.

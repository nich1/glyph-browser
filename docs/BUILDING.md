# Building Glyph

How a Glyph build is made, on CI and on your own machine, as the repository
stands today. Linux x64 is the only platform `main` builds. For now the result
is Firefox 161.0.1 with Mozilla's unofficial branding and Glyph's settings;
Glyph's own branding and patches come in milestone M1 (`docs/PLAN.md`).

## What a build does

| Step | Command | What happens |
|---|---|---|
| 1. Fetch | `bash scripts/fetch.sh` | Downloads `firefox-<version>.source.tar.xz` and its `.asc` for the version in `version` from archive.mozilla.org into `downloads/`. Imports `keys/mozilla-software-releases.asc` into a throwaway keyring, checks the key's fingerprint, then checks the signature. Only then deletes `firefox-src/` and unpacks the source into it |
| 2. Apply | `bash scripts/apply.sh` | Runs the stages in `scripts/apply.d/` in name order: applies every `patches/**/*.patch` with `git apply -p1` in byte-wise sorted path order and runs `scripts/apply-fixups.py`, installs `branding/glyph/`, installs `settings/glyph.cfg` and `settings/policies.json` (each only if present), and downloads, verifies and installs the extensions pinned in `extensions/extensions.json`. Files for the package go through a generated `firefox-src/glyph/moz.build`, a `DIRS += ["glyph"]` block appended to `firefox-src/moz.build`, and a short block of entries in `browser/installer/package-manifest.in` |
| 3. Toolchains | `./mach --no-interactive bootstrap --application-choice browser` | Mozilla's pinned clang, sysroot, cbindgen, node, sccache and so on, into `~/.mozbuild` |
| 4. Build | `MOZCONFIG=<abs path>/build/mozconfig ./mach build` | Compiles with the options in `build/mozconfig` into `firefox-src/obj-glyph/` |
| 5. Package | `MOZCONFIG=<abs path>/build/mozconfig ./mach package` | Writes `obj-glyph/dist/firefox-*.tar.*` |
| 6. Check | `python3 ../scripts/check-package.py obj-glyph/dist/firefox-*.tar.* --run` | Runs the checks in `scripts/checks/`: the branding, settings, extensions and telemetry removal are in the package, then starts the browser headless and reads back every `lockPref`, policy, extension state and telemetry switch |

Steps 3 to 6 run inside `firefox-src/`. There are no patches on `main` yet,
so step 2 currently only installs the settings.

`build/mozconfig` in brief: release, optimised, no debug build, **no debug
symbols**, no tests, no crash reporter, no updater, sccache as the compiler
cache, object directory `obj-glyph`.

## Building locally on Linux

AGENTS.md says not to start a full build unless the task asks for one. When
you do:

**You need**

- `bash`, `curl`, `gpg`, `tar` with xz support, `git` (`apply.sh` uses
  `git apply`), `python3`, and `sha256sum` or `shasum`.
- Disk: `README.md` says about 40 GB free; that figure has not been measured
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
python3 ../scripts/check-package.py obj-glyph/dist/firefox-*.tar.* --run
./obj-glyph/dist/bin/firefox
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
- `scripts/apply.sh` is safe to re-run with the same inputs (it does
  nothing): the driver, every stage in `scripts/apply.d/` and every file a
  stage declares in its `stage_inputs` (patches, `scripts/apply-fixups.py`,
  `scripts/fetch-extensions.py`, branding, settings, extension pins, `version`).
  After changing any of them, run `bash scripts/fetch.sh` again for a clean
  tree first.

## Adding a build step

`scripts/apply.sh` is a driver; each feature is a stage file in
`scripts/apply.d/` (`10-patches.sh`, `20-fixups.sh`, `30-branding.sh`,
`40-settings.sh`, `50-extensions.sh`), run in name order. To add one, add a
file with a free number; do not edit the driver or another stage. A stage
defines `stage_inputs` (prints every repository file it reads, for the
repeat-run fingerprint; it calls `uses PATH` before reading one, which fails
if the path was not declared), optionally `stage_prepare` (runs before any
stage changes `firefox-src/`: downloads, validation) and `stage_apply`. To
ship a file in the package it calls `install_glyph_file DEST [SOURCE]`, which
adds the `glyph/moz.build` and packaging-manifest lines for it. The contract
and the helpers are in the header of `scripts/apply.sh`.

`scripts/check-package.py` works the same way: each feature's checks are a
module in `scripts/checks/` with `static_checks`, and optionally `READ_BACK`
(JavaScript run in the browser), `read_back_args` and `runtime_checks`. The
contract is in the core's docstring.

## Windows and macOS

Not on `main` yet. Two open pull requests, both still being tried on CI:

| Pull request | Approach | Adds |
|---|---|---|
| #2, Windows x64 | Cross-compile on `ubuntu-24.04` (`--target=x86_64-pc-windows-msvc`, `--enable-bootstrap`) | `build/mozconfig.win64`, `.github/workflows/build-windows.yml`, a zip artifact |
| #4, macOS | Native build on a `macos-15` Apple Silicon runner (`--target=aarch64-apple-darwin`) | `build/mozconfig.macos`, `.github/workflows/build-macos.yml`, a `.dmg` artifact |

Until one of them merges, this guide covers Linux only.

## How CI builds

`.github/workflows/build-linux.yml` runs on `ubuntu-24.04` with a 350-minute
timeout, on pull requests, on pushes to `main`, and by hand
(`workflow_dispatch`). A newer run on the same branch cancels the older one.

**Steps**

1. Check out (no token left on disk), free disk space, add 16 GB of swap and
   stop `systemd-oomd`.
2. `bash scripts/fetch.sh`, then `bash scripts/apply.sh`.
3. Restore the toolchain cache, write `~/.mozbuild/machrc` with telemetry off,
   run `mach bootstrap`.
4. Restore the compiler cache, `./mach build`, print sccache statistics, save
   the compiler cache, delete superseded entries, save the toolchain cache.
5. `./mach package`.
6. Smoke test: `firefox --version`, a headless screenshot of `about:blank`,
   and `scripts/check-package.py ... --run`.
7. On failure only, print memory diagnostics (`free`, `dmesg` OOM lines,
   `systemd-oomd` log).
8. Write measurements to the job summary, upload the package.

**Caches**

| Cache | Path | Key | Saved when |
|---|---|---|---|
| Toolchains | `~/.mozbuild`, minus `toolchains/`, `srcdirs/` and `machrc` | `mozbuild-linux-x64-<Firefox version>` | From `main` only (not pull requests), after a successful bootstrap that missed the cache |
| Compiler (sccache) | `~/.cache/sccache`, capped at 3G (`SCCACHE_CACHE_SIZE`) | `sccache-linux-x64-<version>-<hash of build/mozconfig>-<run id>-<attempt>` | `main`: whenever anything missed. Pull request: only after more than 300 misses |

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

**Artifact:** `glyph-linux-x64`, the `firefox-*.tar.*` from `obj-glyph/dist/`,
kept 7 days.

**Measurements** in the job summary ("S1 measurements"): Firefox version;
minutes for fetch, bootstrap and build; swap in use and disk free at the end;
size of the object directory, `~/.mozbuild` and the compiler cache; compiler
cache hit rate (hits and misses) and which entry it was restored from; whether
the toolchain cache hit.

## Getting a build without building

Download the artifact of the latest successful `main` run (needs `gh` logged in):

```sh
run=$(gh run list --repo nich1/glyph-browser --workflow build-linux.yml \
  --branch main --status success --limit 1 --json databaseId --jq '.[0].databaseId')
gh run view "$run" --repo nich1/glyph-browser   # check the commit it built
gh run download "$run" --repo nich1/glyph-browser --name glyph-linux-x64 --dir glyph-build
cd glyph-build && tar -xf firefox-*.tar.* && ./firefox/firefox
```

Artifacts expire after 7 days; if the latest green run is older, there is
nothing to download. Check which commit the run built: a run from before
`scripts/apply.sh` existed is stock Firefox without Glyph's settings. Builds
are unsigned and have no updater.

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

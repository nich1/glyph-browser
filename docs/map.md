# Glyph: feature map

What exists, where, and how to exercise it. Update this file in the same change
that adds, moves or removes an area. `scripts/check.sh` fails if a top-level
folder has no row, if a row names a path that does not exist and is not
marked planned, if a row's description is longer than 300 characters, or
if it names a file in backticks that is not in the repository.

A row describes a folder and its entry points, not every file in it. Each file
says what it is in its own first lines, so adding a file does not edit this
map. Parallel changes that each listed their new file here kept conflicting.

## Areas

| Path | What it holds | Status |
|---|---|---|
| `version` | The pinned Firefox release version | In use: 162.0.1 |
| `keys/` | Mozilla's release signing key, used to verify the source; LibreWolf's signing key, used to verify the LibreWolf the benchmark compares with (`scripts/bench/fetch-librewolf.sh`); Glyph's update certificates (`update/`) | In use |
| `scripts/` | Build and check scripts, each described in its header. Entry points: `check.sh`, the one verification command; `fetch.sh` gets the Firefox source; `apply.sh` applies Glyph (a stage per feature in `apply.d`); `check-package.py` checks a package (`checks/`); `ledger.py` checks `docs/ledger/` | In use |
| `build/` | `mozconfig`, the Firefox build options; `mozconfig.macos` adds the macOS target, Apple silicon or Intel (`GLYPH_MACOS_ARCH`) | In use: Glyph branding, executable `glyph` |
| `.github/` | CI workflows, each described in its header. `checks.yml` runs `scripts/check.sh` on every pull request; one `build-*.yml` per platform (about 80 minutes on Linux); `preflight.yml` configures all three; `nightly.yml` and `release.yml` publish; `upstream-watch.yml` watches for Firefox releases | In use |
| `docs/` | Product and process documents, each described in its first lines. Start with `DECISIONS.md` (authoritative), `PLAN.md` (milestones) and `BUILDING.md`; `DEFAULTS.md` maps decisions to Firefox settings; `ledger/` records what went wrong in each pull request, `ledger.md` how | In use |
| `.claude/` | Agent roles (`agents/`) and procedures (`skills/`) | In use |
| `patches/` | One small patch per change, in a folder per area (`branding/`, `fingerprinting/`, `privacy/`, `ui/`); each patch's header says what it changes and where it came from. `scripts/apply-fixups.py` runs after them | In use: `branding/`, `fingerprinting/`, `privacy/`, `ui/` |
| `settings/` | `glyph.cfg` preferences and `policies.json` enterprise policies | In use |
| `branding/` | `glyph/`: Glyph names, icons, installer art; profile in Glyph's own folder | In use: icons from the Glyph logo |
| `flatpak/` | The Linux Flatpak: the manifest `io.github.nich1.Glyph.yml` (repackages the Linux tarball), desktop file, metainfo, launcher, `disable-updates.py` (Glyph's updater off) and the Flathub pins. Built by `scripts/ci/flatpak.sh` in `.github/workflows/flatpak.yml` | In use |
| `extensions/` | `extensions.json` pins each bundled extension (uBlock Origin): download URLs, size, SHA-256. `scripts/fetch-extensions.py` downloads and verifies them for `scripts/apply.sh` | In use |
| `tests/` | `compat/`: the top-sites smoke test run by `compat.yml` after each Linux build of main, and `MANUAL.md`, the checklist run by hand before a release. `runtime/`: manual checks of a built Glyph's behaviour | In use (M2, first slice) |

## Milestones

From [PLAN.md](PLAN.md).

| Milestone | Status |
|---|---|
| M0 S1: Linux x64 build on CI | Done |
| M0 S1: Windows and macOS builds | Open |
| M0 S2: DRM (Netflix; Spotify dropped 2026-12-08) | Open |
| M0 S3: updater recipe | Open |
| M0 S4: LibreWolf audit | Open |
| M1: v0.1, Firefox with Glyph's defaults | Open |
| M2: compatibility harness | Open |
| M3: v0.2, Glyph's own UI | Open |
| M4: release pipeline | Open |
| M5: upstream factory | Open |

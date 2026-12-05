# Glyph: feature map

What exists, where, and how to exercise it. Update this file in the same change
that adds, moves or removes an area. `scripts/check.sh` fails if a top-level
folder has no row, or if a row names a path that does not exist and is not
marked planned.

## Areas

| Path | What it holds | Status |
|---|---|---|
| `version` | The pinned Firefox release version | In use: 161.0.1 |
| `keys/` | Mozilla's release signing key, used to verify the source | In use |
| `scripts/` | `fetch.sh` downloads and verifies the Firefox source; `apply.sh` installs Glyph's patches, branding and settings into it; `check-package.py` checks a built package; `fetch-extensions.py` downloads and verifies the pinned extensions; `upstream.sh` looks for new Firefox releases; `make-placeholder-icons.py` drew the placeholder icons in `branding/glyph/`; `ledger.py` checks and summarises the factory ledger; `check.sh` is the one verification command; `ci/one-file.sh` prints the one file a glob matches, for workflow steps; `ci/check-installer.py` checks the Windows installer's contents | In use |
| `build/` | `mozconfig`, the Firefox build options | In use: Glyph branding, executable `glyph` |
| `.github/` | `build-linux.yml` builds Linux x64 (about 80 minutes); `build-windows.yml` cross-compiles Windows x64 into a zip and an installer, which `test-windows.yml` runs on Windows after each build of main; `preflight.yml` fetches, applies and runs `mach configure` for Linux, Windows and macOS in minutes, without compiling; `checks.yml` runs `scripts/check.sh`; `upstream-watch.yml` opens an issue when Firefox releases; `compat.yml` runs the top-sites smoke test on each Linux build of main | In use |
| `docs/` | `PLAN.md` (milestones), `DECISIONS.md` (product decisions, authoritative), `BUILDING.md` (how to build, CI, troubleshooting), `DEFAULTS.md`, `upstream.md`, `librewolf-audit.md`, `site-interventions.md` (how site fixes reach Glyph), `spikes/`, `ledger.md` (every problem found after a change was called done, and its process fix), this map | In use |
| `.claude/` | Agent roles (`agents/`) and procedures (`skills/`) | In use |
| `patches/` | One small patch per change: `branding/`, `privacy/`, `ui/`. `branding/` sets the vendor, keeps Firefox in the user agent, names the Windows installer Glyph and keys profile reset to the executable name; `privacy/` has the compile-time telemetry removal (Health Report, Normandy, Telemetry recording, Glean upload, mach telemetry, pingsender) and the no-op `runtime.setUninstallURL`; `scripts/apply-fixups.py` runs after them | In use: `branding/`, `privacy/`; `ui/` planned (M1) |
| `settings/` | `glyph.cfg` preferences and `policies.json` enterprise policies | In use |
| `branding/` | `glyph/`: Glyph names, icons, installer art; profile in Glyph's own folder | In use: placeholder icons |
| `extensions/` | `extensions.json` pins each bundled extension (uBlock Origin 1.77.4): download URLs, size, SHA-256. `scripts/fetch-extensions.py` downloads and verifies it; `scripts/apply.sh` ships it as `distribution/extensions/<id>.xpi`; `scripts/check-package.py --run` checks it is installed, enabled and has its lists | In use |
| `tests/` | `compat/`: the top-sites smoke test (`sites.json`, `run.py`), run by `compat.yml` after each Linux build on main, and `MANUAL.md`, the checklist run by hand before a release | In use (M2, first slice) |

## Milestones

From [PLAN.md](PLAN.md).

| Milestone | Status |
|---|---|
| M0 S1: Linux x64 build on CI | Done |
| M0 S1: Windows and macOS builds | Open |
| M0 S2: DRM (Netflix, Spotify) | Open |
| M0 S3: updater recipe | Open |
| M0 S4: LibreWolf audit | Open |
| M1: v0.1, Firefox with Glyph's defaults | Open |
| M2: compatibility harness | Open |
| M3: v0.2, Glyph's own UI | Open |
| M4: release pipeline | Open |
| M5: upstream factory | Open |

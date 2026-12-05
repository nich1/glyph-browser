# Glyph: feature map

What exists, where, and how to exercise it. Update this file in the same change
that adds, moves or removes an area. `scripts/check.sh` fails if a top-level
folder has no row (a row for the folder itself or for a path inside it), or if
a row names a path that does not exist and is not marked planned.

One row per path, sorted by path: a new file or folder gets its own new row,
so parallel changes add lines instead of editing the same one. Describe a
path in its own row, not in its folder's.

## Areas

| Path | What it holds | Status |
|---|---|---|
| `.claude/` | Agent roles (`agents/`) and procedures (`skills/`) | In use |
| `.github/` | Workflows: `build-linux.yml` builds Linux x64 (about 80 minutes); `preflight.yml` fetches, applies and runs `mach configure` for Linux, Windows and macOS in minutes, without compiling; `checks.yml` runs `scripts/check.sh`; `upstream-watch.yml` opens an issue when Firefox releases; `compat.yml` runs the top-sites smoke test on each Linux build of main | In use |
| `branding/` | `glyph/`: Glyph names, icons, installer art; profile in Glyph's own folder | In use: placeholder icons |
| `build/` | `mozconfig`, the Firefox build options | In use: Glyph branding, executable still `firefox` |
| `docs/` | `PLAN.md` (milestones), `DECISIONS.md` (product decisions, authoritative), `BUILDING.md` (how to build, CI, troubleshooting), `DEFAULTS.md`, `upstream.md`, `librewolf-audit.md`, `spikes/`, this map | In use |
| `extensions/` | `extensions.json` pins each bundled extension (uBlock Origin 1.77.4): download URLs, size, SHA-256 | In use |
| `keys/` | Mozilla's release signing key, used to verify the source | In use |
| `patches/` | One small patch per change: `branding/`, `privacy/`, `ui/` | In use |
| `patches/branding/` | Sets the vendor and keeps Firefox in the user agent | In use |
| `patches/privacy/` | Compile-time telemetry removal (Health Report, Normandy, Telemetry recording, Glean upload, mach telemetry, pingsender) and the no-op `runtime.setUninstallURL` | In use |
| `patches/ui/` | Glyph's own interface changes | Planned (M1) |
| `scripts/apply-fixups.py` | Run by `apply.d/20-fixups.sh`: cargo checksums of patched vendored crates, Glean pings follow the data-collection switch | In use |
| `scripts/apply.d/` | `apply.sh`'s stages, one file per feature, run in name order; each file's header says what it does | In use |
| `scripts/apply.d/10-patches.sh` | Applies `patches/**/*.patch` | In use |
| `scripts/apply.d/20-fixups.sh` | Runs `apply-fixups.py` | In use |
| `scripts/apply.d/30-branding.sh` | Installs `branding/glyph/` | In use |
| `scripts/apply.d/40-settings.sh` | Installs `settings/glyph.cfg` and `settings/policies.json` | In use |
| `scripts/apply.d/50-extensions.sh` | Downloads, verifies and ships each extension in `extensions/extensions.json` as `distribution/extensions/<id>.xpi` | In use |
| `scripts/apply.sh` | Turns `firefox-src/` into Glyph: the driver that runs the stages in `apply.d/`, with the repeat-run check and the shared `glyph/moz.build` and packaging-manifest helpers | In use |
| `scripts/check-package.py` | Checks a built package: the core (package reader, Marionette client, browser launch, profile location) that runs the modules in `checks/` | In use |
| `scripts/check.sh` | The one verification command | In use |
| `scripts/checks/` | `check-package.py`'s checks, one module per feature; each module's docstring says what it checks | In use |
| `scripts/checks/branding.py` | `application.ini`, `Services.appinfo`, the user agent | In use |
| `scripts/checks/extensions.py` | Each pinned extension is shipped, installed, signed, enabled and has its lists | In use |
| `scripts/checks/settings.py` | `glyph.cfg`, autoconfig and `policies.json` are shipped; locked prefs and policies take effect | In use |
| `scripts/checks/telemetry.py` | No `pingsender`; telemetry recording, Normandy and telemetry reporting compiled out | In use |
| `scripts/fetch-extensions.py` | Downloads and verifies the pinned extensions | In use |
| `scripts/fetch.sh` | Downloads and verifies the Firefox source | In use |
| `scripts/make-placeholder-icons.py` | Drew the placeholder icons in `branding/glyph/` | In use |
| `scripts/upstream.sh` | Looks for new Firefox releases | In use |
| `settings/` | `glyph.cfg` preferences and `policies.json` enterprise policies | In use |
| `tests/` | `compat/`: the top-sites smoke test (`sites.json`, `run.py`), run by `compat.yml` after each Linux build on main | In use (M2, first slice) |
| `version` | The pinned Firefox release version | In use: 161.0.1 |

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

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
| `scripts/` | `fetch.sh` downloads and verifies the Firefox source; `fetch-extensions.py` downloads and verifies the pinned extensions; `check.sh` is the one verification command | In use |
| `build/` | `mozconfig`, the Firefox build options | In use: stock Firefox, unofficial branding |
| `.github/` | `build-linux.yml` builds Linux x64 (about 80 minutes); `checks.yml` runs `scripts/check.sh` | In use |
| `docs/` | `PLAN.md` (milestones), `DECISIONS.md` (product decisions, authoritative), this map | In use |
| `.claude/` | Agent roles (`agents/`) and procedures (`skills/`) | In use |
| `patches/` | One small patch per change: `branding/`, `privacy/`, `ui/` | Planned (M1) |
| `settings/` | `glyph.cfg` preferences and `policies.json` enterprise policies | Planned (M1, track C) |
| `branding/` | Glyph names, icons, installer art | Planned (M1) |
| `extensions/` | `extensions.json` pins each bundled extension (uBlock Origin 1.77.4): download URLs, size, SHA-256. `scripts/fetch-extensions.py` downloads and verifies it; `scripts/apply.sh` ships it as `distribution/extensions/<id>.xpi`; `scripts/check-package.py --run` checks it is installed, enabled and has its lists | In use |
| `tests/` | `compat/`, the top-sites smoke test | Planned (M2) |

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

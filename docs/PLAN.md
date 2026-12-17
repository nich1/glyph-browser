# Glyph: attack plan

Glyph is a desktop browser built on Firefox (Gecko). It removes all telemetry, bundles uBlock Origin, and ships defaults that work out of the box, with stricter protection a click away. The decisions behind it are in [DECISIONS.md](DECISIONS.md).

**v1 means:** signed builds for Windows, macOS and Linux that update themselves, follow every Firefox security release within days, and play Netflix. Spotify is not a v1 requirement (DECISIONS, *Works by default*). Glyph 1.0, the version number, ships before this bar is met: without code signing, macOS updates or a Linux distribution package, which stay goals for later releases (DECISIONS, *Versions*, chosen 2026-12-17).

## How the repository is shaped

Glyph is a **patch set**, not a copy of Firefox's source in git. The repository holds only what Glyph changes. The build downloads the Firefox release source for a pinned version and applies Glyph's patches and settings on top. LibreWolf works the same way.

```
glyph-browser/
  version                 pinned Firefox version
  keys/                   Mozilla's release signing key, to verify the source
  build/mozconfig         Firefox build options
  patches/                one small patch per change, in folders: branding/, privacy/, ui/
  settings/glyph.cfg      default and locked preferences (Firefox autoconfig)
  settings/policies.json  enterprise policies: extensions, updates, removed features
  branding/glyph/         names, icons, installer art
  extensions/             pinned uBlock Origin version and its checksum
  scripts/                fetch, patch, build, package
  tests/compat/           top-sites smoke test
  .github/workflows/      build matrix, upstream watcher, release
  docs/
```

This matters for the automation that tracks upstream: moving to a new Firefox version means re-applying each patch. When one fails, that one patch is the whole problem, small enough for an agent to fix in isolation.

## Milestones

### M0: prove the risky parts (this week)

Four spikes. Each answers one question within a fixed effort budget before we build on it.

| Spike | Question | Done when |
|---|---|---|
| **S1. Build on CI** | Can a free GitHub Actions runner build a stock Firefox release? | A workflow produces a runnable Linux x64 build, with measured time and disk use. Then try Windows and macOS, both on native runners and cross-compiled from Linux, which is how Mozilla's own CI builds them. |
| **S2. DRM** | Does Widevine play Netflix and Spotify in a rebranded Firefox build? | Tested first in LibreWolf with DRM turned on (you, today), then on the S1 build on each platform. Note the video resolution Netflix serves. Result for Spotify, 2026-12-08: about half its audio licenses refused (403), as on LibreWolf; dropped as a requirement. |
| **S3. Updater** | Can Firefox's built-in updater install updates signed with our key from a static feed? | A written recipe now; once S1 exists, a local update from 0.0.1 to 0.0.2 on Linux, then on Windows. |
| **S4. LibreWolf audit** | Which LibreWolf patches and preferences do we take, adapt or skip? | A table with every patch and preference sorted into take, adapt or skip, each with a reason tied to a Glyph decision. |

**Go/no-go gates:**
- **S1 fails on free runners:** decide between a self-hosted runner on your PC (free, but it uses your machine) and paid larger runners. Nothing else is blocked; local builds still work.
- **S2 fails:** stop and investigate. Netflix is a must, so this outranks every feature.

### M1: v0.1, Firefox with Glyph's defaults (no new UI)

- Glyph name, icons and its own profile folder, so it never touches a Firefox profile.
- Telemetry, studies, crash upload, Pocket, sponsored content, Firefox Suggest and Mozilla account prompts removed, using the patches S4 chose.
- `glyph.cfg` and `policies.json` implement every decision in DECISIONS.md. Each preference name is checked against the pinned Firefox source, never written from memory.
- uBlock Origin bundled, with its malware and phishing lists on.
- Linux and Windows builds from CI, unsigned.
- **Exit:** you use it as your daily browser for a week and list what breaks.

### M2: compatibility harness

- A smoke test in CI drives Glyph through Firefox's WebDriver (geckodriver). It loads a list of top sites (Claude, Spotify, YouTube, Google Docs, GitHub, Reddit, news sites, a bank's public pages) and records load success, console errors and a screenshot for each.
- A manual checklist for sites that need a login or DRM (Netflix), run before each release.
- A mechanism for fixing specific broken sites, building on Firefox's own site interventions.

### M3: v0.2, Glyph's own UI

- Per-site shield panel in the address bar, extending Firefox's existing tracking-protection panel rather than replacing it.
- First-run screen: search suggestions on or off, and the DNS provider (Quad9 preselected).
- A Strict switch: resistFingerprinting plus stricter blocking, for people who want LibreWolf-level protection.

### M4: release pipeline

- The updater goes live, with the update feed on GitHub Pages.
- A release workflow publishes Windows installers, macOS disk images, and Linux tarballs, Flatpak or AppImage.
- macOS signing and notarization: deferred (decided 2026-12-04). Until then, Mac users have to approve Glyph in System Settings the first time they open it, and the release notes say how.
- A README, including the plain-language note that Glyph doesn't use Safe Browsing.

### M5: the upstream factory

- A scheduled workflow watches Mozilla's release data for new Firefox versions.
- On each new version it bumps `version`, applies the patches, builds, runs the smoke test and drafts a release.
- A patch that no longer applies opens an issue naming that patch, for an agent to fix.
- Security releases take a fast lane, targeting a release within 72 hours of Mozilla's.

**v1 = M1 to M5 complete on all three platforms.** (The plan's v1, not version 1.0; see the top of this page.)

## Tonight's workstreams (after the weekly reset at 06:00 UTC)

These can run in parallel because none writes another's files. Each agent gets one verification pass, and at most two.

| Track | Work | Files it owns |
|---|---|---|
| A | S1: Linux build on GitHub Actions | `.github/workflows/`, `scripts/` |
| B | S4: LibreWolf patch and preference audit | `docs/librewolf-audit.md` |
| C | Defaults: turn DECISIONS.md into `glyph.cfg` and `policies.json`, with every preference checked against the pinned Firefox source | `settings/`, `docs/DEFAULTS.md` |
| D | S3: the updater recipe (research only until track A has a build) | `docs/spikes/updater.md` |

Track C should finish after track B, or reconcile with it at the end, because B may turn up preferences that C missed.

## What only you can do

1. **Today, about 10 minutes:** in LibreWolf, turn on DRM (Settings → General → Play DRM-controlled content) and try Netflix and Spotify. This is the cheapest early signal for S2.
2. ~~Create the public GitHub repository~~ Done: [nich1/glyph-browser](https://github.com/nich1/glyph-browser). The first S1 run starts from the initial setup pull request.

## Risks

| Risk | Mitigation |
|---|---|
| Firefox doesn't fit on free CI runners | S1 answers this first; fall back to a self-hosted runner |
| DRM doesn't work in a rebranded build | S2 before any feature work |
| Losing or leaking the update signing key | Keep it in GitHub encrypted secrets with an offline backup; never in the repository |
| Patches break on every Firefox release | Keep patches small and separate; prefer settings over patches wherever possible |
| Trademark: Firefox's name and logo | Build with Glyph's own branding from the first build |
| uBlock Origin's licence (GPLv3) | Ship it unmodified as a separate add-on file, which counts as distribution alongside Glyph, not as part of Glyph's code |

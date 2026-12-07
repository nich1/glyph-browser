# Compatibility smoke test

The first slice of M2 (`docs/PLAN.md`): load a list of top sites in a Glyph
build and report what works.

| File | What it is |
|---|---|
| `sites.json` | The sites: public pages only, no logins, no DRM playback |
| `run.py` | The runner. Python standard library only; drives the browser over Marionette with the client in `scripts/check-package.py` |
| `test_run.py` | Unit tests for the report and the run loop, with a fake browser |
| `MANUAL.md` | The manual pre-release checklist for sites that need a login, DRM or a human (Claude, Spotify, Netflix, captchas...) |

## What it records

For each site: whether it loaded (`document.readyState` reached `complete`
within the page-load timeout, 45 s by default, with no error page), the final
URL, the HTTP status of the top-level document
(`PerformanceNavigationTiming.responseStatus`), the title, the number of
error-level console messages from web content during the visit (report-only
CSP messages counted apart, see below), and a
screenshot of the viewport (the window is 1366x768). Title and screenshot
are taken 3 s after the load (`--settle`), for pages that keep rendering.

It also reads back every `lockPref` line of `glyph.cfg`, plus the prefs the
Firefox Suggest policy sets, once after startup and once after the last
site, and reports value and lock. `browser.urlbar.quicksuggest.enabled` comes
first: `docs/DEFAULTS.md` notes its lock was not yet confirmed in a running
build.

A site that fails is reported, not fatal. The run exits 1 if the harness
breaks or the browser dies and cannot be restarted, 2 if the browser does
not start, and 3 if Mozilla's site fixes are not live (the `webcompat@mozilla.org`
add-on is not active, or `extensions.webcompat.enable_interventions` is not
`true`); with 3, every site is still visited first. A browser that crashes on one site is restarted for the rest.

## On CI

`.github/workflows/compat.yml` runs after each successful `Build (Linux x64)`
run on `main`, on that run's `glyph-linux-x64` artifact. The summary is on the
run's page; screenshots and `results.json` are in its `compat-results`
artifact. To run it by hand:

    gh workflow run compat.yml                     # latest successful build on main
    gh workflow run compat.yml -f run-id=<run id>  # a specific build run

## Locally

    python3 tests/compat/run.py --browser /path/to/glyph/glyph --out compat-results
    python3 tests/compat/run.py --browser ... --only GitHub Wikipedia --timeout 20
    python3 tests/compat/test_run.py

Any Firefox-based browser works for trying the runner; the settings table
then compares that browser against Glyph's `glyph.cfg`.

## Limits

- Marionette sets its own recommended prefs at startup
  (`remote.prefs.recommended`), so the browser under test is not exactly the
  one users run.
- The console count comes from the browser's console service, which keeps
  the last 250 messages; a busy page can overflow it (shown as `≥N`). It
  includes CSP and cookie rejections, not just script errors; the categories
  are in `results.json`.
- Messages from a site's Report-Only CSP (categories `CSP_CSPRO*`, and the
  rate-limit notice `CSP_tooManyReports`) are logged at error level but block
  nothing. They are counted in `console_report_only`, not `console_errors`,
  and the report shows them as `N (+M report-only)`. A site trialling a
  policy can log hundreds (Wikipedia did on 2026-12-05).
- Results from CI runners are not what users see: sites may block or
  challenge datacenter addresses, and serve region-specific pages.

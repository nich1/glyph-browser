# Runtime check: the shield

How Glyph's shield in the trust panel is checked in a built browser: the
section and its uBlock Origin row
([`090-shield-section.patch`](../../patches/ui/090-shield-section.patch)), the
"Stricter fingerprinting protection" switch
([`100-shield-stricter.patch`](../../patches/ui/100-shield-stricter.patch)) and
Strict mode in the shield
([`110-shield-strict.patch`](../../patches/ui/110-shield-strict.patch));
[design](../../docs/shield.md), section 9, rows 2 to 5.

[`shield_check.py`](shield_check.py) runs it over Marionette:

```sh
python3 tests/runtime/shield_check.py --browser <path to glyph> [--out <dir>]
```

CI runs it after the Linux build (`build-linux.yml`, step "Shield in the trust
panel") and in the Windows runtime test (`test-windows.yml`). Its docstring
lists every check; this page says what the checks judge, what the harness sets
and why that cannot decide the result, and how stock Firefox fails.

## What each switch must write, and clear

| Switch | Writes when used | Cleared when used again | Checks (prefix) |
|---|---|---|---|
| Stricter fingerprinting protection (Standard) | `glyph.shield.stricterSites` = the site; `glyph.shield.stricterWritten` = Glyph's two entries; Glyph's two entries appended to `privacy.fingerprintingProtection.granularOverrides` after the entries already there; no permission | both Glyph prefs have no user value; Firefox's pref holds only the entries that were there before | `stricter: on:`, `stricter: off:` |
| Resist fingerprinting on this site (Strict) | `site,*.site` appended to `glyph.strict.exemptedDomains`, and copied into `privacy.resistFingerprinting.exemptedDomains` after Firefox's default entry; no permission | only the site's entries go; with Strict turned off and Glyph's list cleared, neither pref has a user value | `rfp off:`, `rfp on:`, `strict off again:` |
| Firefox's tracker switch (under Strict) | the `trackingprotection` permission for the site, `ALLOW_ACTION`, `EXPIRE_NEVER` (`toolkit/components/antitracking/ContentBlockingAllowList.sys.mjs:52-62`, `:71-86`); no judged pref | no `trackingprotection` or `trackingprotection-pb` permission left; no judged pref changed | `etp under Strict:`, `etp off under Strict:`, `etp on again:` |

Every switch's accessible name, read through `nsIAccessibilityService`,
includes the host the panel shows: the uBlock Origin row, Firefox's switch in
Standard, in a private window, and on and off under Strict, the Stricter
switch off and on, and the Resist fingerprinting switch on and off.

## Nothing is written from a private window

In a private window the Stricter and Resist fingerprinting switches are
hidden, and a click on each writes no pref. Firefox's tracker switch is the one
switch a private window offers: it writes `trackingprotection-pb` for the
private principal only, as a session permission, and nothing for the
normal-window principal. Firefox gives any private principal's permission a
session expiry (`extensions/permissions/PermissionManager.cpp:2025-2033`),
writes only lasting ones to disk (`:2157-2161`), and drops every private one
when the last private window closes (`:3213-3216`). Once the window is closed,
the check requires the judged prefs (below) to be as they were before it
opened, the test hosts to have exactly the permissions they had, and no site
on Firefox's tracker allow list.

## What the check judges, and what the harness sets

Judged prefs are those whose name starts with one of `JUDGED_PREFIXES`:
`glyph.shield.`, `glyph.strict.`, `privacy.fingerprintingProtection`,
`privacy.baselineFingerprintingProtection`, `privacy.resistFingerprinting`,
`privacy.trackingprotection`, `browser.contentblocking.category` and
`network.cookie.cookieBehavior`, plus the `trackingprotection` and
`trackingprotection-pb` permissions. `start_prefs()` refuses to start a
profile that sets any of them, and the first checks (`harness:`) fail if the
browser starts with one set, if Marionette's recommended prefs were applied,
or if a site is on the tracker allow list. Two values are allowed at start,
because Firefox writes them itself in a new profile:
`browser.contentblocking.category` = `standard`, for every profile whose prefs
match Standard (`browser/components/protections/ContentBlockingPrefs.sys.mjs:384-397`,
from `init` at `:519-521`), and
`privacy.trackingprotection.allow_list.hasMigratedCategoryPrefs` = true, a
one-time marker its exception list service writes when it starts, after
which it changes nothing more while the category is `standard`
(`netwerk/url-classifier/UrlClassifierExceptionListService.sys.mjs:219`,
`:264-285`). The Linux build's first run of this check had the marker set
(Build (Linux x64) run 48951219897); the stock run did not, as the service
had not started yet.

What the harness sets, and why each cannot change the answer:

| Setting | Why | Why it cannot decide a result |
|---|---|---|
| `marionette.port` 0 (`tests/compat/run.py`) | Marionette picks a free port | Not read by any switch or by the trust panel |
| `remote.prefs.recommended` false | Without it Marionette sets its recommended prefs on the default branch, `privacy.trackingprotection.enabled` and `.pbmode.enabled` false among them (`remote/shared/RecommendedPreferences.sys.mjs:382-383`, applied at `:519-575`), which makes Firefox re-derive the tracking protection category and turns tracking protection off in private windows | It removes harness values; the browser then runs Glyph's own defaults. It also leaves `extensions.installDistroAddons` at Firefox's default, true (`toolkit/mozapps/extensions/internal/XPIProvider.sys.mjs:3371`), so the bundled uBlock Origin is installed as for a user |
| `network.dns.localDomains` = the three test hosts | Resolves `glyph-stricter.test`, `glyph-frame.test` and `glyph-stricter.example` to this machine (`netwerk/dns/nsDNSService2.cpp`) | Name resolution only; the switches read the page's host, not how it was resolved |
| `dom.security.https_first` false | The test pages are served over http:// only | Decides only whether the load is tried over https first |
| `MOZ_HEADLESS`, `MOZ_REMOTE_ALLOW_SYSTEM_ACCESS` (`run.py`) | Headless run; chrome-context scripts | Environment for the run; no pref |

The check's own scripts then write what each step needs (an earlier entry in
Firefox's overrides pref, an earlier Strict exception, locks, Strict on and
off) and undo it; those are the inputs under test, not harness settings.

## On stock Firefox

[`stock-firefox.yml`](../../.github/workflows/stock-firefox.yml) downloads
official Firefox of the version in `version` for Linux x64 from
archive.mozilla.org, checks it against Mozilla's signed `SHA512SUMS`
(`scripts/bench/fetch-firefox.sh`), runs the check and requires exit status 1,
the line `FAIL: the trust panel has #glyph-shield-section`, and the three
`harness:` checks passing, so the failure is the build's and not the
harness's. It runs on pull requests that change the check, its driver, the
download script or `version`.

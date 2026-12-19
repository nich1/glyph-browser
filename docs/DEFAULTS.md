# Glyph defaults

How each line of [DECISIONS.md](DECISIONS.md) maps to Firefox settings, checked against the pinned Firefox source, **Firefox 162.0.1**.

- [`settings/glyph.cfg`](../settings/glyph.cfg) holds preferences (Firefox autoconfig). `defaultPref` sets a default the user can change. `lockPref` is used where a decision says a feature is removed or off, and for `network.proxy.allow_bypass` and `network.proxy.failover_direct`, so a system request that fails through the user's proxy is not sent again without it ([Proxy](#background-connections-through-the-users-proxy)).
- [`settings/policies.json`](../settings/policies.json) holds enterprise policies, for things a policy does better than a preference.

Every location below is a `path:line` in the Firefox 162.0.1 source tree. "Upstream" is Firefox 162.0.1's own default on desktop. Measurements of a Glyph build name the version they were made on. A preference can be defined in more than one place: `StaticPrefList.yaml` sets the compiled-in default, `all.js` applies to all apps, and `browser/app/profile/firefox.js` overrides both for desktop Firefox. Where `firefox.js` defines a value, that value is the upstream default.

Totals: 127 preferences (66 `lockPref`, 61 `defaultPref`) and 14 top-level policies.

## Summary by decision

| Section | Decision | How | Details |
|---|---|---|---|
| Foundation | Base: Firefox patch set, LibreWolf patches where they fit | Not a setting | Build track |
| Foundation | Release train | Not a setting | Build and release automation |
| Foundation | Platforms: Windows, macOS, Linux | Not a setting | Each preference below notes any platform guard |
| Foundation | Build: GitHub Actions | Not a setting | Build track |
| Foundation | Name and licence | Not a setting | Branding track |
| Philosophy | Works by default, stricter on demand | Preferences, plus a patch for the UI | [Philosophy](#philosophy-works-by-default-stricter-on-demand) |
| Philosophy | Shield: "Report broken site" hidden, because it reports to Mozilla | Policy | [Report broken site](#report-broken-site-hidden) |
| Security | Updates: own auto-updater, key and feed; release and nightly channels; Windows per user; every 6 hours, background download, install on restart | Build options gated on Glyph's certificates, three patches, preferences | [Updates](#security-updates) |
| Security | Safe Browsing: off; uBlock Origin's malware and phishing lists instead | Preferences; uBlock Origin's managed storage | [Safe Browsing](#security-safe-browsing-off), [uBlock Origin](#privacy-ublock-origin-bundled-and-security-its-malware-and-phishing-lists) |
| Security | Certificate revocation: CRLite | Preferences (upstream default, pinned) | [CRLite](#security-certificate-revocation-crlite) |
| Security | JIT: on everywhere for v1 | Upstream default, nothing set | [JIT and site isolation](#security-jit-and-site-isolation) |
| Security | Site isolation: unchanged | Upstream default, nothing set | [JIT and site isolation](#security-jit-and-site-isolation) |
| Security | Code signing: later | Not a setting | Release track |
| Privacy | Telemetry: none; no studies or crash upload; crash reports stay local | Preferences and policies; crash copy button needs a patch | [Telemetry](#privacy-telemetry), [Studies](#privacy-telemetry-studies), [Crash reports](#privacy-telemetry-crash-reports) |
| Privacy | Ad and tracker blocking: uBlock Origin, bundled | The pinned XPI in the package, and a policy | [uBlock Origin](#privacy-ublock-origin-bundled-and-security-its-malware-and-phishing-lists); Firefox's own tracking protection stays at upstream defaults |
| Privacy | Fingerprinting: randomize per site in all windows | Preferences | [Fingerprinting](#privacy-fingerprinting) |
| Privacy | Cookies: partitioned per site, clearing on exit off | Preferences (upstream defaults, pinned) | [Cookies](#privacy-cookies) |
| Privacy | DNS: DoH, Quad9 preselected, system DNS fallback | Preferences; first-run choice needs a patch | [DNS](#privacy-dns) |
| Privacy | Default search: DuckDuckGo | Policy | [Search](#privacy-default-search-and-background-connections-search-suggestions) |
| Privacy | AI features: off, as LibreWolf does; page translation off and Smart Window's prompts removed (2026-12-12); the remaining AI startup code, data collections, about:translations and new-tab inferred personalization removed or locked off (2026-12-13) | Policy, preferences and patches | [AI features](#privacy-ai-features) |
| Background connections | Keep: update checks, CRLite, blocklists, extension updates, uBlock lists, captive portal | Upstream defaults, nothing removed | [Keep](#background-connections-keep) |
| Background connections | Keep: a request that fails through the user's proxy is not retried or sent without it (no line of its own; issue #118) | Two locked preferences | [Through the user's proxy](#background-connections-through-the-users-proxy) |
| Background connections | On, with a first-run toggle: search suggestions | Preferences; toggle needs a patch | [Search](#privacy-default-search-and-background-connections-search-suggestions) |
| Background connections | Only when needed: OpenH264 when a site first needs it, push once a site has a subscription, Widevine after DRM is on; no connection at startup until the feature has been used | A preference and two patches | [Only when needed](#background-connections-only-when-needed) |
| Background connections | Location: OS services, after permission | Preference | [Location](#background-connections-location) |
| Background connections | Off: link prefetch and speculative connections | Preferences | [Prefetch](#background-connections-off-prefetch-and-speculative-connections) |
| Background connections | Off: the region lookup | Preference | [Region lookup](#background-connections-off-region-lookup) |
| Background connections | No new tab feed on the network: weather and wallpapers off, the rest checked | Preferences | [New tab page](#background-connections-new-tab-page) |
| Background connections | Removed: telemetry, studies, crash upload, Pocket, sponsored content, Firefox Suggest, Mozilla account, VPN and Relay promotions, system add-on updates, the uninstall survey | Preferences, policies and patches | [Removed](#background-connections-removed) |
| Usability | DRM: asks on the first site | Preference (Firefox's own prompt) | [DRM](#usability-drm) |
| Usability | Extensions: anything from addons.mozilla.org | Policy and preferences | [Extensions](#usability-extensions) |
| Usability | Sync: none | Preference | [Mozilla account and Sync](#mozilla-account-and-sync) |
| Usability | New tab shortcuts: Ground News, with its logo | Preferences and a patch | [New tab shortcuts](#usability-new-tab-shortcuts) |
| Usability | Theme: dark | Preference | [Theme](#usability-theme) |
| Usability | New tab widgets that load from the network: hidden | Preferences | [New tab page](#background-connections-new-tab-page) |
| Usability | Bookmarks toolbar: always shown | Preference | [Bookmarks toolbar](#usability-bookmarks-toolbar) |
| Usability | Picture-in-Picture: the button on videos hidden; the right-click menu item stays | Preference | [Picture-in-Picture](#usability-picture-in-picture) |
| Usability | First-run screen: Glyph's screens in about:welcome | Preferences, branding and a patch | [First-run screen](#usability-first-run-screen) |

## Philosophy: works by default, stricter on demand

The defaults below stay inside Firefox's "Standard" Enhanced Tracking Protection category, which is the one Mozilla tests for site compatibility. Glyph changes default values, not user values, and `ContentBlockingPrefs` decides the category by looking only for user values (`browser/components/protections/ContentBlockingPrefs.sys.mjs:275`, `:364`). So the browser still reports "Standard" with Fingerprinting Protection on in all windows.

`policies.json` does not use the `Cookies` or `EnableTrackingProtection` policies, because either one forces the category to "Custom" (`ContentBlockingPrefs.sys.mjs:407`).

The per-site shield and the Strict switch are new UI: see [Needs a patch](#needs-a-patch-or-later-track).

### Report broken site: hidden

Firefox's "Report broken site" sends the report to Mozilla: with `datareporting.healthreport.uploadEnabled` locked false (see [Telemetry](#privacy-telemetry)), `ReportBrokenSite.enabled` is false (`browser/components/reportbrokensite/ReportBrokenSite.sys.mjs:420-426`) and the command opens a tab on webcompat.com with the page's address and details instead (`:721-742`). The shield decision hides it ([design](shield.md), section 4). Firefox 162 shows it in the Help menu, the app menu's Help view and the protections panel. The protections panel is not what the address bar's shield opens by default in 162: `browser.urlbar.trustPanel.featureGate` is true (`browser/app/profile/firefox.js:528`), which hides the panel's icon (`browser/themes/shared/identity-block/identity-block.css:346-356`) and makes `showProtectionsPopup` return at once (`browser/base/content/browser-siteProtections.js:2683-2685`); the trust panel opens instead, and it has no Report broken site button (`browser/components/controlcenter/content/trustPanel.inc.xhtml`).

| Policy | Value | What it hides | Verified at |
|---|---|---|---|
| `DisableFeedbackCommands` | true | Disallows the `feedbackCommands` feature. Hidden, each time the protections panel, the Help menu or the app menu opens (`ReportBrokenSite.sys.mjs:436-441`, `:574-578`; `browser/base/content/browser-siteProtections.js:1832`): the `cmd_reportBrokenSite` command (`ReportBrokenSite.sys.mjs:680-682`), and with it the protections panel's "Report broken site" button (when that panel is used) and the separator above it, which copy the command's attributes (`protectionsPanel.inc.xhtml:51-57`; `dom/xul/XULBroadcastManager.cpp:91-95`, `:432-452`), and Help > Report broken site (`ReportBrokenSite.sys.mjs:698-701`), which the app menu's Help view then leaves out (`browser/components/customizableui/content/panelUI.js:841-844`). Disabled, not hidden: Help > Share ideas and feedback (`browser/base/content/utilityOverlay.js:547-549`) and Help > Report deceptive site / This isn't a deceptive site (`browser/base/content/browser-safebrowsing.js:32-44`). The About dialog's "Submit Feedback" link, which the policy does not cover (`browser/base/content/aboutDialog.js:175-183`), is removed by `patches/ui/130-about-dialog-glyph.patch` | Schema `policies-schema.json:1452`; code `Policies.sys.mjs:1261-1267` |

## Security: Updates

**Gate.** The updater is built only once `keys/update/` holds Glyph's two public certificates (`keys/update/README.md`). Until the owner commits them, `scripts/updater.sh` logs `Updater: OFF` and `build/mozconfig` keeps `--disable-updater`, so no build trusts a key that does not exist yet. The preferences and patches below are in every build, but do nothing without the updater: the `[AppUpdate]` section of `application.ini` is only written `#if MOZ_UPDATER` (`build/application.ini.in:53-56`), and no update service runs.

**Build, once the gate is open** (`build/mozconfig`, `build/mozconfig.win64`):

| Option | Why | Verified at |
|---|---|---|
| `--enable-updater` | Builds the updater, `update-settings.ini` and the `[AppUpdate]` section | `build/moz.configure/update-programs.configure:40-41`, `build/moz.build:116-120` |
| `--enable-update-channel=release`, for release and nightly builds alike | Firefox's release defaults (`modules/libpref/init/all.js:2991`, `:4025`, `:4036`) and the `release_*.der` certificate slots | `build/moz.configure/init.configure:1184-1202`, `toolkit/mozapps/update/updater/moz.build:110-128` |
| `MAR_CHANNEL_ID`, `ACCEPTED_MAR_CHANNEL_IDS` = `glyph-release` or `glyph-nightly` | The updater refuses a MAR stamped with another channel, Mozilla's included (error 22) | `update-programs.configure:146-160`, `toolkit/mozapps/update/updater/archivereader.cpp:119-149` |
| `--disable-maintenance-service`, `--disable-update-agent` (Windows) | The service runs only Mozilla-signed updaters; the agent needs it and starts Nimbus and a Glean ping | `update-programs.configure:189-253` |
| `--disable-bits-download` (Windows) | Updates download with Firefox's own downloader (`nsIIncrementalDownload`), not Windows' Background Intelligent Transfer Service (BITS); `app.update.BITS.enabled` is then not defined | `toolkit/moz.configure:2181-2196`; `toolkit/mozapps/update/UpdateService.sys.mjs:855-858`, `:6447`; `browser/app/profile/firefox.js:176-180` |

The nightly channel differs from release only in the default of `app.update.channel`, which `scripts/updater.sh` sets to `nightly` (`GLYPH_UPDATE_CHANNEL=nightly`) by making `browser/app/generate_channel_prefs.py:35` substitute `nightly` for `@MOZ_UPDATE_CHANNEL@` in `browser/app/profile/channel-prefs.js` (`browser/app/moz.build:37-43`), and on macOS by making the `ChannelPrefs` framework, which sets the pref there, return `nightly` (`toolkit/mozapps/macos-frameworks/ChannelPrefs/ChannelPrefs.mm:9-18`, `modules/libpref/Preferences.cpp:6213-6232`). That pref is the update URL's `%CHANNEL%` (`toolkit/modules/UpdateUtils.sys.mjs:36-41`).

**Keys.** `keys/update/` holds Glyph's certificates under the names of Firefox's six updater certificates (`release_primary.der`, `nightly_aurora_level3_primary.der` and `dep1.der` the signing key; `release_secondary.der`, `nightly_aurora_level3_secondary.der` and `dep2.der` the recovery key). `scripts/updater.sh` copies each over its namesake in `toolkit/mozapps/update/updater/`, so no channel falls back to a Mozilla key (`moz.build:110-128`). It refuses a set with files missing, primary or secondary slots that disagree, a certificate that is not DER or not RSA-4096, the same key in both, or one of Firefox's own keys.

**Patches.** [`patches/updater/010-update-url.patch`](../patches/updater/010-update-url.patch): the update URL is `https://nich1.github.io/glyph-updates/update/%CHANNEL%/%BUILD_TARGET%/update.xml` (`build/application.ini.in:55`), so a check's URL holds only the channel and the build target, not the version, locale, OS version, CPU or memory (Firefox still appends `force=1` to a check the user starts, `UpdateService.sys.mjs`, `getUpdateURL`). [`patches/updater/020-windows-per-user-install.patch`](../patches/updater/020-windows-per-user-install.patch): the Windows installer installs into `%LOCALAPPDATA%\Programs\Glyph` (not `%LOCALAPPDATA%\Glyph`, which holds profile data) and asks for elevation only when the folder needs it (an earlier install in Program Files). [`patches/updater/030-update-version.patch`](../patches/updater/030-update-version.patch): each build has its own update version, Firefox's version and a build number (`161.0.1.812`), which `scripts/updater.sh` writes into the updater and the update service; the build number is the commit count, so it grows with every commit on main. The updater refuses a MAR whose version is not higher than its own, an equal one included (error 23; Firefox refuses only a lower one, `toolkit/mozapps/update/updater/archivereader.cpp:161-165`), and the browser skips an offered update whose `appVersion` is not higher, whatever its build ID (Firefox takes an equal version with another build ID, `toolkit/mozapps/update/UpdateService.sys.mjs:1955-1964`). So a signed older Glyph build on the same Firefox version cannot be installed again. `Services.appinfo.version` and the user agent stay Firefox's.

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `app.update.interval` | `defaultPref` 21600 (6 hours) | 21600 in official branding, 86400 in unofficial; 21600 when unset | `browser/branding/official/pref/firefox-branding.js:11`; fallback `toolkit/mozapps/update/nsUpdateService.manifest:1` |
| `app.update.auto` | `defaultPref` true | true (not Windows); on Windows a per-installation file, default true, which this pref seeds | `browser/app/profile/firefox.js:156`; `toolkit/modules/UpdateUtils.sys.mjs:573-576` |
| `app.update.staging.enabled` | `defaultPref` true | true | `browser/app/profile/firefox.js:161` |
| `app.update.checkInstallTime.days` | `defaultPref` 63 | 63 official, 2 unofficial; read with no fallback when the updater is built | `browser/branding/official/pref/firefox-branding.js:40`; `browser/components/BrowserGlue.sys.mjs:452-476` |
| `app.update.badgeWaitTime` | `defaultPref` 345600 (4 days) | 345600 official | `browser/branding/official/pref/firefox-branding.js:44`; used at `toolkit/mozapps/update/UpdateListener.sys.mjs:68-69` |
| `app.update.promptWaitTime` | `defaultPref` 691200 (8 days) | 691200 official; 43200 when unset | `browser/branding/official/pref/firefox-branding.js:13`; `toolkit/mozapps/update/UpdateService.sys.mjs:2357-2360` |
| `app.update.url.manual`, `app.update.url.details` | `defaultPref` `https://github.com/nich1/glyph-browser/releases` | mozilla.org pages | `browser/branding/official/pref/firefox-branding.js:30-31`; opened only on a click (`UpdateListener.sys.mjs:178-183`, `browser/base/content/aboutDialog-appUpdater.js:57`) |

Left at upstream defaults: `app.update.log` (false). `app.update.BITS.enabled` does not exist in Glyph's Windows build: see `--disable-bits-download` above.

## Security: Safe Browsing off

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `browser.safebrowsing.malware.enabled` | `defaultPref` false | true | `modules/libpref/init/StaticPrefList.yaml:1987` |
| `browser.safebrowsing.phishing.enabled` | `defaultPref` false | true | `modules/libpref/init/StaticPrefList.yaml:1993` |
| `browser.safebrowsing.downloads.enabled` | `defaultPref` false | true | `modules/libpref/init/all.js:3358` |
| `browser.safebrowsing.downloads.remote.enabled` | `defaultPref` false | true | `modules/libpref/init/all.js:3359` |

The README must say this plainly: **turning Safe Browsing off also turns off download reputation checks.** The download protection feature is only active when both `browser.safebrowsing.downloads.enabled` and `browser.safebrowsing.malware.enabled` are true (`toolkit/components/url-classifier/SafeBrowsing.sys.mjs:81-84`), and the remote lookup of unknown executables to Google is `browser.safebrowsing.downloads.remote.enabled`. With the features off, the list manager does not register Google's tables, so no list updates go to Google either: each feature's update flag defaults to its enabled flag (`SafeBrowsing.sys.mjs:40-56`, `:496-523`).

`browser.safebrowsing.globalCache.enabled` and `browser.safebrowsing.realTime.enabled` default to on only in Nightly builds (`modules/libpref/init/StaticPrefList.yaml:1999`, `:2005`); Glyph pins them false so an upstream change shows up.

These are `defaultPref`, not `lockPref`, because the decision is "off, revisit if users ask", not "removed". Mozilla's own tracking protection lists (shavar) and `browser.safebrowsing.blockedURIs.enabled` stay at upstream defaults.

## Security: Certificate revocation (CRLite)

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `security.pki.crlite_mode` | `defaultPref` 2 (enforce) | 2 | `modules/libpref/init/StaticPrefList.yaml:19701` |
| `security.remote_settings.crlite_filters.enabled` | `defaultPref` true | true | `modules/libpref/init/all.js:58` |

Firefox 162 already enforces CRLite. Glyph pins both values so that a change in a future Firefox shows up when the pin is reviewed. Mode 2 means Firefox does not fetch OCSP for DV certificates chaining to the Mozilla root store; OCSP stays at upstream defaults for the rest (`StaticPrefList.yaml:19694-19699`).

## Security: JIT and site isolation

Left at upstream defaults on purpose. Glyph sets nothing for them.

| Preference | Upstream | Verified at |
|---|---|---|
| `javascript.options.baselinejit` | true | `modules/libpref/init/StaticPrefList.yaml:9822` |
| `javascript.options.ion` | true | `modules/libpref/init/StaticPrefList.yaml:9828` |
| `fission.autostart` | true | `modules/libpref/init/StaticPrefList.yaml:6933` |

## Privacy: Telemetry

All locked, because the decision removes telemetry.

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `datareporting.healthreport.uploadEnabled` | `lockPref` false | true | `modules/libpref/init/all.js:3748` (compiled default false at `StaticPrefList.yaml:2557`) |
| `datareporting.policy.dataSubmissionEnabled` | `lockPref` false | true | `modules/libpref/init/all.js:3732` |
| `datareporting.usage.uploadEnabled` | `lockPref` false | true | `modules/libpref/init/all.js:3749` |
| `toolkit.telemetry.enabled` | `lockPref` false | false on release, true on the "default" channel of unofficial builds; set and locked in C++ | `modules/libpref/Preferences.cpp:4584`, `:4660-4665` |
| `toolkit.telemetry.unified` | `lockPref` false | true | `modules/libpref/init/all.js:520` |
| `toolkit.telemetry.server` | `lockPref` `data:,` | `https://incoming.telemetry.mozilla.org` | `modules/libpref/init/all.js:516` |
| `toolkit.telemetry.archive.enabled` | `lockPref` false | true | `browser/app/profile/firefox.js:2724` |
| `toolkit.telemetry.newProfilePing.enabled` | `lockPref` false | true | `browser/app/profile/firefox.js:2734` |
| `toolkit.telemetry.shutdownPingSender.enabled` | `lockPref` false | true | `browser/app/profile/firefox.js:2726` |
| `toolkit.telemetry.firstShutdownPing.enabled` | `lockPref` false | true | `browser/app/profile/firefox.js:2732` |
| `toolkit.telemetry.bhrPing.enabled` | `lockPref` false | true | `browser/app/profile/firefox.js:2736` |
| `toolkit.telemetry.user_characteristics_ping.opt-out` | `lockPref` true | false | `modules/libpref/init/all.js:546` |
| `browser.newtabpage.activity-stream.feeds.telemetry` | `lockPref` false | true | Defined in code: feed `telemetry` at `browser/extensions/newtab/lib/ActivityStream.sys.mjs:2823`, prefixed `feeds.` at `:2969`, branch `browser.newtabpage.activity-stream.` at `browser/extensions/newtab/lib/ActivityStreamPrefs.sys.mjs:28` |
| `browser.newtabpage.activity-stream.telemetry` | `lockPref` false | true | Defined in code: `browser/extensions/newtab/lib/ActivityStream.sys.mjs:1031` |
| `default-browser-agent.enabled` (Windows) | `lockPref` false | true | `browser/app/profile/firefox.js:3710` (inside `#ifdef XP_WIN`) |

The newtab preferences are defined in code rather than a prefs file. The newtab code keeps any default that autoconfig has already set (`browser/extensions/newtab/lib/ActivityStreamPrefs.sys.mjs:76-87`), so `lockPref` works for them.

| Policy | Value | What it does | Verified at |
|---|---|---|---|
| `DisableTelemetry` | true | Locks the three upload prefs and `toolkit.telemetry.archive.enabled` off, blocks `about:telemetry` | Schema `browser/components/enterprisepolicies/schemas/policies-schema.json:1733`; code `browser/components/enterprisepolicies/Policies.sys.mjs:1457` |
| `DisableDefaultBrowserAgent` | true | Windows: the default browser agent reads this itself and does nothing | Schema `policies-schema.json:1412`; code `Policies.sys.mjs:1224` |

The preferences and policies are a second layer. Telemetry is also compiled out by the patches in [`patches/privacy/`](../patches/privacy/), from LibreWolf:

| Patch | What it removes |
|---|---|
| `telemetry-no-healthreport-normandy.patch` | Builds without `MOZ_SERVICES_HEALTHREPORT` and `MOZ_NORMANDY` (`browser/moz.configure:6`, `:10`). `build/mozconfig` sets `MOZ_TELEMETRY_REPORTING` empty (`toolkit/moz.configure:1224-1228`). |
| `telemetry-recording-off.patch` | Telemetry starts with recording off in every process and can't be turned on (`toolkit/components/telemetry/core/Telemetry.cpp`). |
| `telemetry-glean-upload-off.patch` | glean-core reports upload as disabled, and the fake-success uploader is always compiled in. `scripts/apply-fixups.py` fixes the crate's cargo checksums and sets `follows_collection_enabled: true` in every Glean `*.yaml`. |
| `telemetry-mach-off.patch` | mach, the build tool, never sends its own telemetry. |
| `telemetry-remove-pingsender.patch` | The `pingsender` helper is neither built nor shipped. |

`scripts/check-package.py --run` checks the result in the packaged browser: no `pingsender`, `Services.telemetry.canRecordBase` and `canRecordExtended` false even after setting them, `AppConstants.MOZ_NORMANDY` and `MOZ_TELEMETRY_REPORTING` false.

DAP telemetry (`toolkit/components/dap/DAPTelemetrySender.sys.mjs:26`) and personalised extension recommendations (`browser.discovery.enabled`, gated on the upload pref at `toolkit/mozapps/extensions/content/aboutaddons-utils.mjs:75-77`) both check `datareporting.healthreport.uploadEnabled`, so locking it turns them off without further prefs.

## Privacy: Telemetry (studies)

| Policy | Value | What it does | Verified at |
|---|---|---|---|
| `DisableFirefoxStudies` | true | Disallows Shield (Normandy and Nimbus studies) and locks CFR extension and feature recommendations off | Schema `policies-schema.json:1491`; code `Policies.sys.mjs:1297-1309` |
| `DisableRemoteImprovements` | true | Disallows Nimbus rollouts | Schema `policies-schema.json:1640`; code `Policies.sys.mjs:1399-1402` |
| `UserMessaging.FirefoxLabs` | false | Disallows Firefox Labs, the last Nimbus feature still enabled | Schema `policies-schema.json:4360`; code `Policies.sys.mjs:3932-3933` |

Nimbus counts as enabled while any of studies, rollouts or Labs is allowed (`toolkit/components/nimbus/ExperimentAPI.sys.mjs:510-526`), so all three are needed to stop it fetching. Firefox itself treats rollouts as part of the studies opt-out: a user who turned studies off also gets rollouts turned off (`toolkit/components/nimbus/lib/Migrations.sys.mjs:117-123`).

## Privacy: Telemetry (crash reports)

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `browser.tabs.crashReporting.sendReport` | `lockPref` false | true | `browser/app/profile/firefox.js:2972` |
| `browser.crashReports.unsubmittedCheck.enabled` | `lockPref` false | false on release, true on Nightly | `browser/app/profile/firefox.js:3114`, `:3116` |
| `browser.crashReports.unsubmittedCheck.autoSubmit2` | `lockPref` false | false | `browser/app/profile/firefox.js:3124` |
| `browser.crashReports.onDemand` | `lockPref` false | true | `modules/libpref/init/StaticPrefList.yaml:1529` |

These stop every in-browser path that sends a crash report: the tab-crash page checkbox, the unsubmitted-reports notification, automatic submission, and developer-requested crash pulls. Dumps are still written and listed in `about:crashes`. The crash reporter client that appears after a full browser crash and the Submit buttons in `about:crashes` send to the server URL compiled into `application.ini` (`build/application.ini.in:50`, from `MOZ_CRASHREPORTER_URL` at `toolkit/moz.configure:3418`); see [Needs a patch](#needs-a-patch-or-later-track).

## Privacy: Fingerprinting

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `privacy.fingerprintingProtection` | `defaultPref` true | false | `modules/libpref/init/StaticPrefList.yaml:18797` |
| `privacy.fingerprintingProtection.pbmode` | `defaultPref` true | true | `modules/libpref/init/StaticPrefList.yaml:18803` |
| `privacy.resistFingerprinting` | `defaultPref` false | false | `modules/libpref/init/StaticPrefList.yaml:18781` |
| `privacy.resistFingerprinting.pbmode` | `defaultPref` false | false | `modules/libpref/init/StaticPrefList.yaml:18789` |

Upstream turns Fingerprinting Protection on only in private windows; Glyph turns it on in all windows. Its default target set includes per-site canvas randomization (`toolkit/components/resistfingerprinting/RFPTargetsDefault.inc:8-9`). `privacy.fingerprintingProtection.overrides` (`modules/libpref/init/all.js:791`) is left empty, and Mozilla's remote webcompat overrides stay on so sites keep working. resistFingerprinting stays off until the Strict switch exists.

### Patches

Five patches taken from LibreWolf 161.0.1-1 (commit `20ab89daf0db65407314a4da4f3d02b92f983864`), marked "take" in [librewolf-audit.md](librewolf-audit.md#2-patches), and one of Glyph's own that extends the canvas one. Each patch's header names its source. How to check them by hand in a built Glyph: [tests/runtime/fingerprinting.md](../tests/runtime/fingerprinting.md).

| Patch | Effect | Site-compatibility risk |
|---|---|---|
| [`fingerprinting/branding-not-web-accessible.patch`](../patches/fingerprinting/branding-not-web-accessible.patch) (LibreWolf `limit-access.patch`, from Tor Browser) | Web pages can no longer load `chrome://branding/` files (logos, wordmark). Firefox registers the folder as `contentaccessible=yes` (`browser/branding/official/content/jar.mn:6`, and the same line in Glyph's `branding/glyph/content/jar.mn`), so any page could load `chrome://branding/content/about-logo.png` and tell Glyph apart from Firefox by its size or pixels, whatever the user agent says. The check sits in `nsScriptSecurityManager::CheckLoadURIFlags` (`caps/nsScriptSecurityManager.cpp:1053`): only privileged `about:` pages may load these files, not `about:blank`, `about:srcdoc` or `about:reader`; everything else gets `NS_ERROR_DOM_BAD_URI`. | None expected: no website should depend on the browser's logo. Extension pages (`moz-extension://`) are blocked as well; an extension that shows the browser's own logo would show a broken image. |
| [`fingerprinting/canvas-randomize-readback.patch`](../patches/fingerprinting/canvas-randomize-readback.patch) (LibreWolf `fpp-canvas-fix.patch`) | Fingerprinting Protection's per-site canvas noise also covers `getImageData()`, WebGL `readPixels()` and `getBufferSubData()`, and the image buffer the 2D and WebGL contexts hand out. With Firefox's default targets both `CanvasRandomization` and `EfficientCanvasRandomization` are on (`toolkit/components/resistfingerprinting/RFPTargetsDefault.inc:8-9`), so `CanvasUtils::ImageExtractionResult` returns `EfficientRandomize` (`dom/canvas/CanvasUtils.cpp:385-389`, and `:551-557` for `OffscreenCanvas`). Stock 161 changes no pixels for that value: its PNG encoder only adds a 16-byte `deBG` chunk derived from the key (`image/encoders/png/nsPNGEncoder.cpp:106-107`, `:586`), so a fingerprinting script could read exact pixels through `getImageData()`. With the patch a 2D canvas's `toDataURL` and `toBlob` pixels are noised once, in `GetImageBuffer`, as `getImageData()`'s are, and so are a WebGL canvas's `toBlob` and a WebGL `OffscreenCanvas`'s `convertToBlob` (both through `ClientWebGLContext::GetImageBuffer`). A WebGL canvas's `toDataURL` takes another path, which the next row covers. Checked by `tests/runtime/canvas_noise_check.py`. The noise is keyed per site and per session, like the existing randomisation. | **Medium.** Pages that read canvas pixels back get a few slightly changed pixel values, in every window. Canvas image editors, colour pickers, pixel-exact games and client-side image processing (QR decoding, image comparison) could show subtle differences. `EfficientCanvasRandomization` is also in Firefox's baseline target set (`RFPTargetsDefaultBaseline.inc:8`, `privacy.baselineFingerprintingProtection` defaults to true at `modules/libpref/init/StaticPrefList.yaml:18827`), so turning Fingerprinting Protection off does not remove the noise; a site-specific exception (the tracking protection allow list) or the canvas-extraction permission does. Not yet covered: a canvas handed to a worker with `transferControlToOffscreen()`, read on the page, is not noised (issue #128). Needs the M2 compatibility test with canvas-heavy sites before release, as the audit says. |
| [`fingerprinting/canvas-randomize-webgl-todataurl.patch`](../patches/fingerprinting/canvas-randomize-webgl-todataurl.patch) (Glyph's own) | A WebGL canvas's `toDataURL` gets the same per-site, per-session noise as its `toBlob`. `toDataURL` asks the context for an encoded stream (`dom/base/ImageEncoder.cpp:367`), and `ClientWebGLContext::GetInputStream` noises only for `Randomize` (`dom/canvas/ClientWebGLContext.cpp:1466`), so with the readback patch alone it returned exact pixels under `EfficientRandomize` (Linux build of `main` at 893b9e4, run 48937054453: "WebGL toDataURL pixels: 0 pixels changed"). The patch treats `EfficientRandomize` like `Randomize` there; `gfxUtils::GetInputStreamWithRandomNoise` noises the same buffer `toBlob` does, once (`gfx/thebes/gfxUtils.cpp:1602-1629`). LibreWolf 162.0 (`fpp-canvas-fix.patch`, commit `e76866096bef6915999d382d821c56bbb2a61d4c`) does not change this function. Checked by `tests/runtime/canvas_noise_check.py`: `toDataURL`, `toBlob` and `convertToBlob` on WebGL are noised, differ between two sites, agree with each other, and are exact for a site with the canvas permission or a tracking protection exception. | **Low**, on top of the row above: the same few changed pixel values now also reach pages that export a WebGL canvas with `toDataURL` (3D viewers and map or chart libraries saving a snapshot). The same exits apply. |
| [`fingerprinting/letterboxing-restore.patch`](../patches/fingerprinting/letterboxing-restore.patch) (LibreWolf `letterboxing-restore.patch`) | Letterboxing keeps rounding content sizes after a session with several tabs is restored: `RFPHelper` also observes the selected tab's browser stack on `TabSelect`. | None by default: the code runs only while `privacy.resistFingerprinting.letterboxing` is on (read at `toolkit/components/resistfingerprinting/RFPHelper.sys.mjs:12`), which Glyph leaves off; it is for the future Strict switch. |
| [`fingerprinting/window-round-gtk.patch`](../patches/fingerprinting/window-round-gtk.patch) (LibreWolf `window-round.patch`) | On Linux (GTK), resistFingerprinting's rounding of a new window's content size subtracts the window's outer-to-inner size difference, so the rounded size comes out right. | None by default: `AppWindow::ForceRoundedDimensions` runs only under resistFingerprinting's `RoundWindowSize` target (`xpfe/appshell/AppWindow.cpp:2273-2280`), which Glyph leaves off; it is for the future Strict switch. |
| [`privacy/clear-alt-svc-on-shutdown.patch`](../patches/privacy/clear-alt-svc-on-shutdown.patch) (LibreWolf `clear-alt-svc.patch`) | When the cache is cleared on shutdown, the HTTP Alt-Svc mappings (alternative endpoints that servers advertise, which can recognise a returning browser) are cleared too, at network teardown in `nsHttpHandler::Observe`. | None by default: `CacheObserver::ClearCacheOnShutdown()` (`netwerk/cache2/CacheObserver.h:74`) is true only when `privacy.sanitize.sanitizeOnShutdown` (default false, `modules/libpref/init/StaticPrefList.yaml:18998`) and `privacy.clearOnShutdown_v2.cache` are both on, and [Cookies](#privacy-cookies) leaves clearing on exit off. A user who turns it on reconnects over the default protocol on the next start until the server advertises again. |

Not taken from the same area: `canvas-permission.patch` (the audit skips it; canvas prompts belong to the Strict switch).

## Privacy: Cookies

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `network.cookie.cookieBehavior` | `defaultPref` 5 (partition foreign, Total Cookie Protection) | 5 | `browser/app/profile/firefox.js:2742` (compiled default 0 at `StaticPrefList.yaml:15086`) |
| `network.cookie.cookieBehavior.pbmode` | `defaultPref` 5 | 5 | `browser/app/profile/firefox.js:2745` (`StaticPrefList.yaml:15099`) |
| `privacy.sanitize.sanitizeOnShutdown` | `defaultPref` false | false | `modules/libpref/init/StaticPrefList.yaml:18998` |

All three are upstream defaults, pinned.

## Privacy: DNS

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `network.trr.mode` | not set (Firefox's 0: `doh-rollout.mode` decides) | 0 | `modules/libpref/init/StaticPrefList.yaml:16536-16539` |
| `doh-rollout.mode` | `defaultPref` 2 (DoH first, system DNS fallback); set to 0 on the default branch by `GlyphDnsFiltering` while a filtering network is detected | not set | `netwerk/dns/TRRServiceBase.h:25`, read at `TRRServiceBase.cpp:140-145` |
| `doh-rollout.disable-heuristics` | `defaultPref` true: Firefox's DoH rollout (`DoHController`), which Glyph does not start ([`privacy/doh-no-remote-settings.patch`](../patches/privacy/doh-no-remote-settings.patch)), would return before running its checks or writing `doh-rollout.mode` or `doh-rollout.uri`, with or without an active policy | not set (read as false) | `toolkit/components/doh/DoHController.sys.mjs:86`, read at `:218` |
| `network.trr.uri` | `defaultPref` `https://dns.quad9.net/dns-query` | empty | `modules/libpref/init/all.js:3244` |
| `network.trr.custom_uri` | not set (Firefox's empty default) | empty | `modules/libpref/init/all.js:3247` |
| `network.trr.default_provider_uri` | `defaultPref` `https://dns.quad9.net/dns-query` | `https://mozilla.cloudflare-dns.com/dns-query` | `modules/libpref/init/StaticPrefList.yaml:16542` |
| `doh-rollout.provider-list` | `defaultPref` Quad9 (`https://dns.quad9.net/dns-query`), Mullvad (`https://dns.mullvad.net/dns-query`) and Cloudflare (`https://cloudflare-dns.com/dns-query`), as a JSON array of `{uri, UIName}` | not set; DoHConfig's provider list is then empty, since Glyph removed its Remote Settings source | read by `toolkit/components/doh/DoHConfig.sys.mjs:64-74`, `:96-107`, `:128-134` |

`network.trr.mode` takes precedence over the DoH rollout's `doh-rollout.mode` whenever it is not 0 (`netwerk/dns/TRRServiceBase.cpp:129-145`), and a non-empty `network.trr.uri` takes precedence over the rollout URI and the default provider (`TRRServiceBase.cpp:98-111`). **Settings' provider menu** (decision of 2026-12-11) lists Quad9 (the default), Mullvad and Cloudflare, plus Custom, the first-run screen's providers with the same addresses ([`ui/070-first-run-choices-module.patch`](../patches/ui/070-first-run-choices-module.patch)). The menu (`dohProviderSelect`, `browser/components/preferences/config/privacy.mjs:3659-3750`) lists DoHConfig's provider list (`:3671-3697`), which in Glyph comes only from `doh-rollout.provider-list` ([`privacy/doh-no-remote-settings.patch`](../patches/privacy/doh-no-remote-settings.patch)); the list's first entry is the one marked as the default (`fallbackProviderURI`, `DoHConfig.sys.mjs:115-117`; `privacy.mjs:3673`, `:3688-3689`). The menu shows "Custom" whenever `network.trr.uri` equals `network.trr.custom_uri` or is not in the list (`privacy.mjs:3705-3717`), so `network.trr.custom_uri` keeps Firefox's empty default: with Quad9 there, as Glyph set it before, Quad9 showed as Custom. Picking a provider writes `network.trr.uri` (`:3731-3732`); picking Custom and entering an address writes both (`:3639-3657`). The first-run module writes only `network.trr.uri`. A profile from before this change whose first-run provider was also written to `network.trr.custom_uri` has that copy cleared at startup by `GlyphFirstRun`, so the menu shows the provider by name; `network.trr.uri`, the provider in use, is not changed, and a custom address stays. Checked by `tests/runtime/doh_remote_settings_check.py` (the menu, each choice, the first-run choices and both kinds of existing profile) and `tests/runtime/firstrun_check.py`. `default_provider_uri` is set as well so that Firefox's "default" provider is also Quad9. The `DNSOverHTTPS` policy is not used because the user must be able to change the provider.

The first-run screens offer the DNS behaviour and the provider ([`ui/120-first-run-screens.patch`](../patches/ui/120-first-run-screens.patch)); a user who skips them keeps these defaults.

Filtering networks ([`ui/140-dns-filtering-detection.patch`](../patches/ui/140-dns-filtering-detection.patch)): while the effective `network.trr.mode` is 0, `GlyphDnsFiltering` runs Firefox's own filtering-network checks from `toolkit/components/doh/DoHHeuristics.sys.mjs` (canary domain, Google and YouTube SafeSearch, Zscaler, parental controls, enterprise policy, VPN, DNS proxy, NRPT) at startup and after network changes, and sets the default-branch `doh-rollout.mode` to 0 while any of them trips, 2 otherwise. It does not call `Heuristics.run()`, whose provider-steering step loads `DoHConfig.sys.mjs` and its Remote Settings collections; the patch exports the private check functions instead. The last result is stored as the bool user pref `glyph.dns.filteringNetwork` and applied at startup until that launch's check finishes. A user value of `network.trr.mode` (the first-run screen's "Always" 2 or "Use the network's DNS" 5, or Settings' Custom and Off) stops the checks. `GlyphFirstRun` records the first-run DNS choice in `glyph.dns.firstRunChoice` (`always`, `auto` or `network`), clears it when `network.trr.mode` is later changed to another behaviour, and at startup sets `network.trr.mode` back to the recorded choice when it has no user value and is not locked. Checked by `tests/runtime/dns_filtering_check.py`.

## Privacy: Default search and Background connections: search suggestions

| Policy | Value | What it does | Verified at |
|---|---|---|---|
| `SearchEngines.Default` | `"DuckDuckGo"` | Sets the default engine once per change of the policy value; the user can pick another engine afterwards | Schema `policies-schema.json:3981` (available on release since Firefox 139); code `Policies.sys.mjs:3442-3444` |

The engine name matches Firefox's built-in search configuration, where DuckDuckGo is available in every region and locale and has a suggestions URL (`services/settings/dumps/main/search-config-v2.json:757`, suggestions at `:770`).

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `browser.search.suggest.enabled` | `defaultPref` true | true | `modules/libpref/init/all.js:3436` |
| `browser.urlbar.suggest.searches` | `defaultPref` true | true | `browser/app/profile/firefox.js:510` |

The `SearchSuggestEnabled` policy is not used because it locks both prefs (`Policies.sys.mjs:3520`), and the decision wants a user toggle. The toggle is the first-run screens' last screen ([`ui/120-first-run-screens.patch`](../patches/ui/120-first-run-screens.patch)).

## Privacy: AI features

Every AI feature is off, as LibreWolf does (chosen 2026-12-11). LibreWolf 161.0.1-1 blocks every feature of Firefox's AI Controls except Translations, which its `AIControls` policy keeps available ([librewolf-audit.md](librewolf-audit.md), section 4) and whose model collections its Remote Settings allowlist lets download (`translations-models`, `translations-wasm` and their `-v2` versions, in `librewolf.services.settings.allowedCollections`, `settings/librewolf.cfg:1005` of that tag). Glyph went further on 2026-12-12: page translation is off too, and Smart Window's prompt list is removed. Every AI Controls feature, Translations included, is blocked and locked. On 2026-12-13 the owner chose to remove or lock off what was left: the AI code that still ran at startup, the AI data collections Remote Settings could still import or sync, about:translations, and the new tab's inferred personalization.

**The policy.** `AIControls` with `Default` blocked and locked, and no entry of its own for any feature, so `Default` applies to all eight (`param[key] ?? defaultItem`, `Policies.sys.mjs:195`). For each of its eight features Firefox sets the feature's AI Controls pref, and for some a feature pref, on the default branch, locked when the entry is (`browser/components/enterprisepolicies/Policies.sys.mjs:158-218`); `Default` also sets `browser.ai.control.default` (`:211-217`). Schema at `policies-schema.json:62`.

| Feature (policy key) | AI Controls pref (upstream at `modules/libpref/init/all.js`) | Feature prefs the policy locks (upstream) |
|---|---|---|
| (`Default`) | `browser.ai.control.default` locked `"blocked"` (`"available"`, `:3625`) | |
| Chatbot in the sidebar (`SidebarChatbot`) | `browser.ai.control.sidebarChatbot` locked `"blocked"` (`"default"`, `:3630`) | `browser.ml.chat.enabled` false (true, `browser/app/profile/firefox.js:2410`), `browser.ml.chat.page` false (true, `firefox.js:2414`) |
| Translations (`Translations`) | `browser.ai.control.translations` locked `"blocked"` (`"default"`, `:3626`) | `browser.translations.enable` false (true, `firefox.js:2713`, over `all.js:3581`) |
| PDF alt text (`PDFAltText`) | `browser.ai.control.pdfjsAltText` locked `"blocked"` (`:3623`) | `pdfjs.enableAltText` false (true on desktop, `toolkit/components/pdfjs/PdfJsOverridePrefs.js:38`, over `PdfJsDefaultPrefs.js:34`) |
| Link preview key points (`LinkPreviewKeyPoints`) | `browser.ai.control.linkPreviewKeyPoints` locked `"blocked"` (`:3629`) | `browser.ml.linkPreview.enabled` false (true, `firefox.js:2434`) |
| Smart tab groups (`SmartTabGroups`) | `browser.ai.control.smartTabGroups` locked `"blocked"` (`:3628`) | `browser.tabs.groups.smart.userEnabled` false (true, `firefox.js:1250`) |
| Smart Window (`SmartWindow`) | `browser.ai.control.smartWindow` locked `"blocked"` (`:3631`) | none |
| Speech recognition (`SpeechRecognition`) | `browser.ai.control.speechRecognition` locked `"blocked"` (`:3632`), read in C++ (`dom/media/webspeech/recognition/SpeechRecognition.cpp:514`) | none |
| AI widgets (`CustomWidgets`) | `browser.ai.control.generatedWidgets` locked `"blocked"` (`:3633`) | none |

**The preferences** (`settings/glyph.cfg`), for what the policy does not reach:

| Preference | Glyph | Upstream | Verified at | Why |
|---|---|---|---|---|
| `browser.ml.enable` | `lockPref` false | true | `modules/libpref/init/all.js:3632` | The ML inference engine: `createEngine()` and `getMLEngineParent()` refuse to start it (`toolkit/components/ml/content/EngineProcess.sys.mjs:1227-1232`), so its WASM runtime (Remote Settings `ml-onnx-runtime`) and models (`browser.ml.modelHubRootUrl`, `https://model-hub.mozilla.org/`, `all.js:3636`) are not fetched. PDF alt text, link previews, smart tab groups, address form detection, Firefox Suggest's ML, semantic history and Smart Window all create their engines through it. Translations uses its own engine, not gated by it (`EngineProcess.sys.mjs:1220-1222`) |
| `browser.ml.llama.hwInference` | `lockPref` false | true | `all.js:3644` | With it on, `createEngine()` sends llama.cpp pipelines to the hardware text generation engine without asking `browser.ml.enable` (`EngineProcess.sys.mjs:1399-1404`, `textgeneration/TextGenerationEngine.sys.mjs:258-263`) |
| `extensions.ml.enabled` | `lockPref` false | true | `all.js:1764` | The trial ML API for extensions; Firefox's own global AI switch turns it off (`browser/components/preferences/config/aiFeatures.mjs:142`) |
| `browser.ml.chat.menu` | `lockPref` false | true | `browser/app/profile/firefox.js:2413` | The context menu's chatbot entry, which can show without a provider while it is on (`browser/components/genai/GenAI.sys.mjs:1709-1712`) |
| `browser.ml.pageAssist.enabled` | `lockPref` false | false | `firefox.js:2447` | The Page Assist sidebar tool (`browser/components/sidebar/browser-sidebar.js:215-217`) |
| `sidebar.main.tools` | `defaultPref` `"opentabs,bookmarks,history,syncedtabs,passwords"` | `""`, which a new profile fills with Firefox's list, `aichat` included | `firefox.js:2363`; list at `browser/components/sidebar/SidebarManager.sys.mjs:29-30`, used when the pref is empty (`:278-280`) | The sidebar launcher's tools without the chatbot. The chatbot's context menu entries also need `aichat` in this list (`GenAI.sys.mjs:410`, `:1712`) |
| `browser.smartwindow.enabled` | `lockPref` false | false | `firefox.js:2450` | Smart Window is allowed only while this is on (`browser/components/aiwindow/ui/modules/AIWindow.sys.mjs:1155-1157`) |
| `browser.smartwindow.aitab.enabled` | `lockPref` false | Nightly only | `modules/libpref/init/StaticPrefList.yaml:2110` | about:smartpage, Smart Window's generated pages |
| `browser.smartwindow.firstrun.singlePageWithAutoModel` | `lockPref` false | true | `firefox.js:2469` | Smart Window's first run picking a model automatically (`browser/components/aiwindow/models/Utils.sys.mjs:18`) |
| `browser.smartwindow.autoTabGrouping.enabled` | `lockPref` false | true | `firefox.js:2480` | Smart Window's automatic tab grouping |
| `browser.smartwindow.autoTabGrouping.preloadModels` | `lockPref` false | true | `firefox.js:2481` | Its model preloading |
| `browser.smartwindow.smartformfill.enabled` | `lockPref` false | true | `firefox.js:2493` | Smart Window's form filling from open tabs |
| `browser.smartwindow.agent.enabled` | `lockPref` false | true | `firefox.js:2520` | Smart Window's monitor agent |
| `browser.smartwindow.agent.suggestions.enabled` | `lockPref` false | true | `firefox.js:2535` | Its generated task names and conditions (`browser/components/aiwindow/models/agents/MonitorSetup.sys.mjs:44`) |
| `browser.smartwindow.searchTheWebFast` | `lockPref` false | true | `firefox.js:2544` | Smart Window's web search snippets from Exa, through Mozilla's endpoint (`firefox.js:2539`) |
| `browser.smartwindow.searchTheWebAnswers` | `lockPref` false | false | `firefox.js:2549` | Its written answers from the same service |
| `browser.smartwindow.location.enabled` | `lockPref` false | true | `firefox.js:2553` | Smart Window's approximate location from Merino |
| `browser.pageextractor.googledocs.enabled` | `lockPref` false | true | `all.js:3664` | The page extractor's Google Docs reader, which fetches a document's plain view for AI features (`toolkit/components/pageextractor/GoogleDocsExtraction.sys.mjs:16-18`) |
| `browser.pageextractor.youtube.enabled` | `lockPref` false | true | `all.js:3656` | Its YouTube reader (`toolkit/components/pageextractor/YouTubeExtraction.sys.mjs:25-27`) |
| `browser.tabs.groups.smart.enabled` | `lockPref` false | true | `firefox.js:1221` | Smart tab groups, besides the user switch the policy locks |
| `browser.widgets.generated.enabled` | `lockPref` false | false | `firefox.js:2575` | AI widgets; the policy's `CustomWidgets` sets only its AI Controls pref (`Policies.sys.mjs:188`). It also keeps the widgets sidebar tool from being added (`firefox.js:2576-2579`) |
| `media.webspeech.recognition.enable` | `lockPref` false | true on desktop | `StaticPrefList.yaml:13773` | The Web Speech API's speech recognition, which runs on-device models; pages no longer see `SpeechRecognition` (`dom/webidl/SpeechRecognition.webidl:49`) |
| `extensions.formautofill.useml` | `lockPref` false | true on Windows and macOS outside the release and ESR channels, false elsewhere | `all.js:4034-4043` | ML in address form detection. Glyph builds on the default channel, so upstream would be true on Windows and macOS |
| `places.semanticHistory.featureGate` | `lockPref` false | false (Nightly true) | `firefox.js:800-804` | Semantic history search (embeddings of visited pages) |
| `places.semanticHistory.smartwindow.featureGate` | `lockPref` false | false | `firefox.js:2474` | The same for Smart Window |
| `browser.urlbar.quicksuggest.mlEnabled` | `lockPref` false | false | `firefox.js:681` | Firefox Suggest's ML backend |
| `browser.urlbar.yelp.mlEnabled` | `lockPref` false | false | `firefox.js:851` | Yelp suggestions from that backend |
| `browser.translations.enable` | `lockPref` false | true | `firefox.js:2713` (false in `all.js:3581`) | Page translation. The policy locks it too; the lock keeps it off under another `policies.json`. While it is false the `Translations` and `TranslationsEngine` actors are not registered (`toolkit/modules/ActorManagerParent.sys.mjs:647`, `:110`, `:925-945`), so no page is offered or translated, and Translations counts as blocked (`toolkit/components/translations/TranslationsFeature.sys.mjs:78-89`); the app menu's Translate items follow it (`browser/base/content/browser.js:2483-2488`) |
| `browser.translations.select.enable` | `lockPref` false | true | `firefox.js:2717` (false in `all.js:3585`) | Translating a selection from the context menu (`browser/base/content/nsContextMenu.sys.mjs:2792-2801`) |
| `browser.translations.quickAction.enabled` | `lockPref` false | true | `firefox.js:2720` | The address bar's Translate quick action, which opens about:translations (`browser/components/urlbar/QuickActionsLoaderDefault.sys.mjs:298-312`) |
| `browser.translations.automaticallyPopup` | `lockPref` false | true | `all.js:3606` | The offer to translate that pops up on a page in another language (`toolkit/components/translations/actors/TranslationsParent.sys.mjs:1743`) |
| `browser.preferences.aiControls` | `lockPref` false | true | `firefox.js:1556` | Settings' AI Controls pane, removed with its category button (`browser/components/preferences/preferences.js:284-291`, `widgets/setting-pane/setting-pane.mjs:116-130`) |
| `browser.newtabpage.activity-stream.feeds.inferredpersonalizationfeed` | `lockPref` false | true | `browser/extensions/newtab/lib/ActivityStream.sys.mjs:2884-2889` (the pref is `feeds.` and the name, `:2968-2971`); read at `lib/Store.sys.mjs:133-137`, `:100-107` | The new tab's inferred personalization feed is never created (2026-12-13). Created, it ranks stories with an interest vector it builds from the stories shown and clicked, which it keeps in `places.sqlite` (`moz_newtab_story_impression`, `moz_newtab_story_click`), and while enabled it can look the computer's location up at Merino and read Remote Settings' `newtab-location-interest-grid` (below) |
| `browser.newtabpage.activity-stream.discoverystream.sections.personalization.inferred.enabled` | `lockPref` false | computed: true where the region is on `…inferred.region-config`, which is empty (`firefox.js:2201`), so false | `ActivityStream.sys.mjs:1323-1328`, `:261-266`; autoconfig's default is kept (`:3244-3250`) | The feature's system switch; the feed and the stories request need it with the next one (`lib/InferredPersonalizationFeed.sys.mjs:154-159`, `lib/DiscoveryStreamFeed.sys.mjs:2313-2315`) |
| `browser.newtabpage.activity-stream.discoverystream.sections.personalization.inferred.user.enabled` | `lockPref` false | true | `firefox.js:2205` (over `ActivityStream.sys.mjs:1404-1409`, false) | The user's switch, which the new tab page can set (`allowSetFromContent`, `:1408`) |

**The patches.**

- [`privacy/ml-remove-openai-backend.patch`](../patches/privacy/ml-remove-openai-backend.patch) is LibreWolf's `remove-openai.patch`, unchanged: the ML engine's OpenAI backend, which Smart Window's chat runs on, is no longer a backend or packaged.
- [`privacy/smartwindow-no-prompts.patch`](../patches/privacy/smartwindow-no-prompts.patch) removes Smart Window's prompts, the Remote Settings collection `ai-window-prompts`. Before it, `AIWindow.init`, which runs in every window at startup (`browser/components/aiwindow/ui/aiwindow.manifest:6`), read them (`AIWindow.sys.mjs:164`, through `browser/components/aiwindow/models/Utils.sys.mjs:686-707` and `:91-110`), which imported the packaged dump (`services/settings/dumps/main/moz.build:8`) into the profile with no request; and because Firefox ships that dump, a Remote Settings poll that lists a change to the collection makes a client for it and syncs it (`services/settings/remote-settings.sys.mjs:188-217`, the client lookup a poll uses). Now `AIWindow.init` reads nothing, Smart Window's record reader returns no records and creates no Remote Settings client, the dump is not packaged, and Remote Settings skips the collection in a poll and in its startup bundle.
- [`privacy/ai-no-remote-settings-collections.patch`](../patches/privacy/ai-no-remote-settings-collections.patch) adds seven AI collections to the set Remote Settings skips in a poll and in its startup bundle (2026-12-13): Smart Window's `ai-window-telemetry-prompts`, `ai-window-telemetry-triggers` (`browser/components/aiwindow/models/TelemetryUtils.sys.mjs:57-58`) and `ai-window-aitab` (`browser/components/aiwindow/ui/modules/AITabHeadingFont.sys.mjs:11`), and the ML engine's `ml-onnx-runtime`, `ml-inference-options`, `ml-model-allow-deny-list` (`toolkit/components/ml/actors/MLEngineParent.sys.mjs:50`, `:56-57`) and `ml-inference-words-block-list` (`toolkit/components/ml/content/Utils.sys.mjs:62`). Firefox ships no dump of any of them, and nothing in Glyph reads them, but a bundle that carries them imported them and a poll that listed them synced them. It adds to the set after it is declared, so it does not depend on the order the other patches that extend the set apply in.
- [`privacy/ai-no-startup-hooks.patch`](../patches/privacy/ai-no-startup-hooks.patch) removes the AI code's startup hooks (2026-12-13): `AIWindow.init` in every window, `AIWindow.onFirstWindowReady`, `MonitorAgent.init` and `FxaSignedInWatcher.init` (`browser/components/aiwindow/ui/aiwindow.manifest`, with the uninit and unload lines that undo them), and `LinkPreview.init` and `GenAI.init` (`browser/components/BrowserComponents.manifest:73`, `:206`). With Smart Window, link previews and the chatbot locked off, each only set up state, observers and Glean metrics nothing else reads; the patch's header traces each one.
- [`privacy/translations-off.patch`](../patches/privacy/translations-off.patch) stops the translations Remote Settings collections being read while page translation is off. Opening Settings reads the language models' collection whatever the prefs (`browser/components/preferences/main.js:254`, `:776`, `:409-410`), and so does about:translations as it loads (`toolkit/components/translations/content/about-translations.mjs:550`); Firefox ships no dump of it, so that read pulls it from Mozilla's server (`services/settings/RemoteSettingsClient.sys.mjs:498-519`). Now TranslationsParent creates its two clients (`translations-models-v2`, `translations-wasm-v2`) only while Translations is enabled, the dumps of the older `translations-models` and `translations-wasm`, which Firefox 162 does not read, are not packaged, and Remote Settings skips all four in a poll and in its startup bundle.
- [`privacy/translations-no-about-page.patch`](../patches/privacy/translations-no-about-page.patch) removes about:translations (2026-12-13): its about: module (`docshell/base/nsAboutRedirector.cpp:228-235`, `docshell/build/components.conf:45`) and its page files (`toolkit/components/translations/jar.mn:6-8`), so the address fails as an about: page Firefox does not have; the app menu's More tools button for it (`browser/base/content/appmenu-viewcache.inc.xhtml:496-499`); and `TranslationsParent.openAboutTranslationsPage`, the opener of that button's command and the Translate quick action, now opens nothing.

**UI entry points.** With the policy and these prefs, no page is offered translation and the context menu has no "Translate selection" item, the chatbot sidebar tool and its View > Sidebar item are not shown (`browser-sidebar.js:79-82`, `:106-110`), the content area and tab context menus offer no chatbot (`GenAI.sys.mjs:1698-1729`) and no "Preview link", Settings has no AI Controls pane, the app menu has no "New Smart Window" item (`browser/components/customizableui/content/panelUI.js:1252`) and its More tools has no Translations button, and about:translations does not exist.

**Not covered.** Some AI modules still load when something else asks for them, though no startup hook starts them: `AIWindow.sys.mjs`, which `browser.js` imports, and `AIWindowToolbarButtons.sys.mjs`, which `AIWindow.updateImmersiveView` loads on every location change to keep Smart Window's ask button hidden (`browser/base/content/browser.js:2353`, `AIWindow.sys.mjs:1019-1024`); `GenAI.sys.mjs`, which initializes itself on import (`browser/components/genai/GenAI.sys.mjs:2654`), and `LinkPreview.sys.mjs` when a context menu or the selection panel first needs them, and LinkPreview again as a window closes (`browser/base/content/browser-init.js:1113-1115`). The sidebar launcher reads the chatbot's provider, and so loads GenAI, before it checks whether the chatbot tool is shown (`browser/components/sidebar/sidebar-main.mjs:768-776`); a fresh profile's launcher did not load it during the runtime check, so this is not patched. The AboutTranslations actor stays registered (`toolkit/modules/ActorManagerParent.sys.mjs:821-834`); it matches only about:translations. Remote Settings' summary of dump dates (`last_modified.json`) still names the removed dumps, because it is generated from every dump in the source (`services/settings/dumps/gen_last_modified.py:79-83`); only a client with local data reads it (`RemoteSettingsClient.sys.mjs:532-559`), and Glyph creates none for them. Firefox Suggest's ML and semantic history are also off through their own decisions and region gates; the locks keep them off if those change. Data an earlier Glyph build stored stays in the profile: ML engine models until removed in about:addons; Smart Window's prompts and translation models with no way to remove them in the browser, since Settings' delete path reads the models' collection, which now rejects; and rows in the new tab's story tables, which the inferred personalization feed cleared when history was cleared (`InferredPersonalizationFeed.sys.mjs:823-825`) and which nothing clears now that the feed is not created, though nothing adds to them either.

`tests/runtime/ai_off_check.py` checks all of this in the built browser: each pref and the policy in force, no startup hook for the AI code (none of them listed in the category manager after startup's idle tasks, the modules only they loaded not loaded, GenAI's included, and none of their state present), about:translations failing as an unknown about: page with nothing opening it, the inferred personalization feed not created after about:newtab opens, no chrome error from the AI code once a second window has opened and closed and the context menus and Settings have opened, each AI Controls feature blocked, Translations included, the Translations actor not registered on a page, the ML engine refusing to start (also for a llama.cpp pipeline), no request to the model hub, no ML, Smart Window prompts or translations Remote Settings collection touched from startup to the end of the run (Settings and about:translations opened), none of their dumps packaged, a Remote Settings poll and startup bundle that list them, the seven collections of 2026-12-13 included, skipping them while still syncing a control collection, no request to Merino or the stories feed, and the entry points gone. CI runs it after the Linux build, under `scripts/ci/net_guard.py`, and in the Windows runtime test.

## Privacy: uBlock Origin, bundled, and Security: its malware and phishing lists

uBlock Origin is pinned in [`extensions/extensions.json`](../extensions/extensions.json): version 1.77.4, the AMO-signed file from addons.mozilla.org (the same bytes as uBlock Origin's GitHub release asset), with its size and SHA-256. The XPI is not committed. `scripts/apply.sh` runs `scripts/fetch-extensions.py`, which downloads it into `downloads/extensions/` and stops the build if the size or hash differ, then ships it in the package as `distribution/extensions/uBlock0@raymondhill.net.xpi`.

**Install mechanism.** Firefox copies every `<id>.xpi` in the installation's `distribution/extensions/` into a new profile at startup (`installDistributionAddons`, `toolkit/mozapps/extensions/internal/XPIProvider.sys.mjs:3197`, run from `checkForChanges` at `:3371` while `extensions.installDistroAddons` is true, its default). The file name must be the add-on ID (`getExpectedID`, `XPIProvider.sys.mjs:308`). The copy must be signed (`XPIInstall.sys.mjs:4367-4374`), which the AMO file is, and it is installed into the profile, so it is enabled at once and not treated as a sideload (`XPIDatabase.sys.mjs:3292`, `:3372`). Firefox records that it did this (`extensions.installedDistroAddon.<id>`) and never reinstalls it in that profile, except after an application update brings a newer pinned version (`XPIInstall.sys.mjs:4378-4400`). The add-on itself is not downloaded at first launch, and because it is a normal AMO add-on with no `update_url` in its manifest, Firefox's extension update check keeps it current from AMO. One request does follow the install: Firefox asks AMO's API for the add-on's listing metadata (`XPIInstall.sys.mjs:4421-4424`, URL `extensions.getAddons.get.url` at `browser/app/profile/firefox.js:40`, on while `extensions.getAddons.cache.enabled` is true, `:39`), the same request the daily add-on update check makes (`toolkit/mozapps/extensions/AddonManager.sys.mjs:1389`). It counts as an extension update check.

The alternative, `ExtensionSettings` with an `install_url`, would need a `file://` URL to the installation directory, which differs per machine, and `installAddonFromURL` re-reads a `file://` source on every startup (`toolkit/components/enterprisepolicies/PoliciesHelpers.sys.mjs:793-802`).

| Policy `ExtensionSettings` → `uBlock0@raymondhill.net` | Glyph | Effect | Verified at |
|---|---|---|---|
| `installation_mode` | `normal_installed` | The user can disable uBlock Origin but not remove it. No `install_url`: the add-on manager starts, and installs the distribution copy, at profile startup (`toolkit/xre/nsXREDirProvider.cpp:711`), before the policy's `onBeforeUIStartup` runs at `final-ui-startup` (`Policies.sys.mjs:1835`, `toolkit/components/enterprisepolicies/EnterprisePoliciesParent.sys.mjs:413-414`), so the policy finds it installed and installs nothing. Only if it were missing would Firefox fetch uBlock Origin from AMO. | Schema `policies-schema.json:2274-2297`; code `browser/components/enterprisepolicies/Policies.sys.mjs:1878-1917` (`installAddonFromRepository` only when no add-on is installed, `:1895-1909`; `disallowFeature("uninstall-extension:…")` at `:1911`); enforced in `XPIDatabase.sys.mjs:853` |
| `private_browsing` | true | uBlock Origin runs in private windows, re-granted at every startup, so its malware and phishing lists cover them too | Schema `policies-schema.json:2343`; code `toolkit/components/extensions/Extension.sys.mjs:4370-4375` |
| `default_area` | `navbar` | Its button starts on the toolbar | Schema `policies-schema.json:2313`; code `toolkit/components/extensions/ExtensionActions.sys.mjs:547-549` |

**Lists.** Firefox serves the `3rdparty` policy to the extension as `storage.managed` (`Policies.sys.mjs:152-155`, `toolkit/components/extensions/parent/ext-storage.js:83-86`). uBlock Origin 1.77.4 reads these managed keys (`platform/common/managed_storage.json` in gorhill/uBlock at tag 1.77.4, identical to the copy in the XPI): `adminSettings`, `advancedSettings`, `userSettings`, `disableDashboard`, `disabledPopupPanelParts`, `toAdd` (only `trustedSiteDirectives`) and `toOverwrite` (`filters`, `filterLists`, `trustedSiteDirectives`). **There is no key that adds a list to the user's selection.** Both `toOverwrite.filterLists` and `adminSettings.selectedFilterLists` replace the whole selection, and uBlock Origin applies them at every launch (`src/js/storage.js:1386-1453`, called from `src/js/start.js:348`).

Glyph uses `toOverwrite.filterLists` with uBlock Origin's own default selection plus the phishing list:

| Token | List | uBlock Origin's default | Verified at (`assets/assets.json`, tag 1.77.4) |
|---|---|---|---|
| `user-filters` | My filters | on | `src/js/background.js:216` |
| `ublock-filters`, `ublock-privacy`, `ublock-unbreak`, `ublock-quick-fixes` | uBlock filters | on | `assets/assets.json` |
| `ublock-badware` | uBlock filters: Badware risks | on | `:58` |
| `easylist`, `easyprivacy`, `plowe-0` | EasyList, EasyPrivacy, Peter Lowe's list | on | `assets/assets.json` |
| `urlhaus-1` | Online Malicious URL Blocklist | on | `:249` |
| `curben-phishing` | Phishing URL Blocklist | **off** (`"off": true`, `:266`) | `:263` |

The default set is every list in that `assets.json` with `content` "filters" and no `"off": true`; a uBlock Origin update that changes its defaults needs this list revisited.

**Owner decision needed:** because the selection is overwritten at every launch, (1) a list the user adds or removes in uBlock Origin's settings comes back as Glyph set it at the next launch, and (2) uBlock Origin's first-run choice of regional lists for the user's language (`autoSelectRegionalFilterLists`, `src/js/storage.js:683`, used only when no selection is stored, `:450-461`) never happens. The user's own filters ("My filters") are kept. The alternatives are to leave `curben-phishing` off (the two malware lists are on by default without any policy) until uBlock Origin offers an additive key, or a small patch.

The phishing list is not inside the XPI: uBlock Origin downloads it on first run, and keeps it updated, from the list's own third-party hosts (curbengh.github.io, malware-filter.gitlab.io, phishing-filter.pages.dev, per uBlock Origin's `assets/assets.json`). These are among the "uBlock Origin list updates" in the Keep list. Until that first download completes, phishing protection is absent.

## Background connections: Keep

Nothing is set; these are left at upstream defaults so they keep working.

| Connection | Preference that keeps it on | Upstream | Verified at |
|---|---|---|---|
| Captive portal check | `network.captive-portal-service.enabled` | true | `browser/app/profile/firefox.js:1519`; URL `captivedetect.canonicalURL` at `modules/libpref/init/all.js:3263` |
| Network connectivity service's plain DNS lookups of `example.org`, `cloudflare-dns.com` and `ipv4only.arpa` (decision of 2026-12-11, issue #119) | `network.connectivity-service.enabled`; `network.connectivity-service.nat64-check` for `ipv4only.arpa` | true, true | `modules/libpref/init/all.js:3237`; names `network.connectivity-service.DNSv4.domain`, `.DNSv6.domain`, `.DNS_HTTPS.domain` at `all.js:3238-3240`; `StaticPrefList.yaml:17477-17480`. `RecheckDNS` returns at once while the service is off, then asks the system resolver for each name, with DoH turned off for the lookup (`RESOLVE_TRR_DISABLED_MODE`), and for `ipv4only.arpa` only while the NAT64 check is on (`netwerk/base/NetworkConnectivityService.cpp:355-404`). Listed in `tests/runtime/startup_dns.txt` |
| Remote Settings' backup domain `firefox-settings.mozilla-backup.org` (decision of 2026-12-11, issue #121) | `network.essential_domains_fallback` | true | `modules/libpref/init/StaticPrefList.yaml:17961-17964`. When a request of the browser's own (system principal, not a page or frame load, `netwerk/protocol/http/nsHttpChannel.cpp:9224-9232`) fails while the browser has connectivity, the channel retries it on the host's fallback (`:9575-9598`). The mapping comes from the `moz-essential-domain-fallbacks` collection (`netwerk/base/EssentialDomainsRemoteSettings.sys.mjs:42-57`), whose packaged copy maps `firefox.settings.services.mozilla.com` to this host (`services/settings/dumps/main/moz-essential-domain-fallbacks.json`). The same list maps seven other hosts to backups (Remote Settings' attachments and signature certificates, `addons.mozilla.org`, `versioncheck.addons.mozilla.org`, `aus5.mozilla.org`, `archive.mozilla.org`, `download.mozilla.org`); the decision covers only this one. `tests/runtime/newtab_network_check.py` allows it whether or not a run reaches it, as long as every channel to it was the browser's own |
| CRLite | `security.remote_settings.crlite_filters.enabled` | true | `modules/libpref/init/all.js:58` |
| Extension update checks | `extensions.update.enabled`, `extensions.update.autoUpdateDefault` | true, true | `browser/app/profile/firefox.js:236`, `:55` (pinned in `glyph.cfg`) |
| Blocklists from Mozilla, uBlock Origin list updates | Remote settings and the extension's own fetches | on | Not changed; uBlock Origin itself updates from AMO through the extension update check |
| Mozilla's site-fix lists (Remote Settings collections `webcompat-interventions` and `fingerprinting-protection-overrides`) | Remote settings, the same daily sync as the blocklists | on | Not changed; kept by the owner's decision of 2026-12-05. See [site-interventions.md](site-interventions.md) |
| Update checks to Glyph's feed | The updater, once `keys/update/` opens the gate | every 6 hours | [Updates](#security-updates) |

## Background connections: through the user's proxy

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `network.proxy.allow_bypass` | `lockPref` false | true, false only in builds with `--enable-proxy-bypass-protection` | `modules/libpref/init/StaticPrefList.yaml:16409-16416` (bool, mirrored as `StaticPrefs::network_proxy_allow_bypass`); build option at `toolkit/moz.configure:1935-1946` |
| `network.proxy.failover_direct` | `lockPref` false | true in builds with direct failover, Firefox's default (`--disable-proxy-direct-failover` removes the preference) | `modules/libpref/init/StaticPrefList.yaml:16399-16405` (bool, inside `#ifdef MOZ_PROXY_DIRECT_FAILOVER`, mirrored as `StaticPrefs::network_proxy_failover_direct`); build option at `toolkit/moz.configure:1948-1963` |

Firefox's Remote Settings, which carries CRLite, the blocklists and the site-fix lists of the Keep list, fetches through `Utils.fetch`. When a request fails through a proxy, it retries it once with `bypassProxy` set (`services/settings/Utils.sys.mjs:253-267`, `:298`), unless the request already had it, the browser is shutting down or offline, the request did not use a proxy, or this preference is false (`:255-261`). A channel with `bypassProxy` never asks the proxy service (`netwerk/protocol/http/nsHttpChannel.cpp:8074-8076`), so the retry leaves with the user's own address, to Mozilla's servers, against the user's proxy choice (issue #118). Glyph locks the preference false. Every reader of it in Firefox 162.0.1, outside tests, and what each does with false:

| Reader | With false |
|---|---|
| `ServiceRequest.bypassProxyEnabled` (`toolkit/modules/ServiceRequest.sys.mjs:149-151`) | false: `ServiceRequest.open` does not set `bypassProxy` even when asked (`:133-135`), and Remote Settings' retry is not made (`Utils.sys.mjs:260`) |
| `HttpBaseChannel::BypassProxy` (`netwerk/protocol/http/HttpBaseChannel.cpp:4145-4147`) | false for every channel: proxy resolution always runs (`nsHttpChannel.cpp:8074-8076`); a content process sends the same value to the parent (`HttpChannelChild.cpp:2716`), whose `DoAsyncOpen` receives it and does not use it (`HttpChannelParent.cpp:430`) |
| `HttpBaseChannel::SetBypassProxy` (`HttpBaseChannel.cpp:4157-4166`) | refuses, `NS_ERROR_FAILURE` |

The second way out is the failover. When a request's proxy refuses the connection, cannot be found, times out or resets it, the channel asks the proxy service for the proxy's failover (`nsHttpChannel.cpp:9797-9802`, `:3992-4026`). With none (a single proxy, as the manual settings give unless an extension adds more, has no next entry: `netwerk/base/nsProtocolProxyService.cpp:1748`), a request with `beConservative` set is sent again with no proxy while `network.proxy.failover_direct` is true (`nsHttpChannel.cpp:4004-4014`). Every `ServiceRequest` sets `beConservative` (`ServiceRequest.sys.mjs:131`), so this covers Remote Settings, the plugin and add-on checks above, and the update check, which sets it too (`toolkit/mozapps/update/UpdateService.sys.mjs:5654`). Its only reader is that line. With it false:

- such a request fails, as any other request whose proxy is down already does: a request without `beConservative` never fails over to no proxy;
- a proxy list with more entries (from a PAC file, the system settings or an extension) still moves to its next entry, `DIRECT` included if the list names it, because the proxy service returns that entry before the preference is read (`nsProtocolProxyService.cpp:1748-1754`);
- ordinary page loads are unchanged: they are not `beConservative`.

The only callers that ask for `bypassProxy` are Remote Settings (`Utils.sys.mjs:266`, `:298`) and telemetry's ping sender (`toolkit/components/telemetry/app/TelemetrySend.sys.mjs:1450-1469`), which Glyph turns off ([Telemetry](#privacy-telemetry)) and which also checks `bypassProxyEnabled` (`:1455`) first. The other users of `ServiceRequest` never pass it: the plugin update checks (`toolkit/modules/GMPInstallManager.sys.mjs:75`, `:96`), add-on metadata and update checks (`toolkit/mozapps/extensions/internal/AddonRepository.sys.mjs:469`, `AddonUpdateChecker.sys.mjs:264`), `ProductAddonChecker.sys.mjs:105`, `:237`, `:461`, and the WebCompat add-on's own `moz-extension:` reads (`browser/extensions/webcompat/experiment-apis/remoteSettings.js:38-42`). What stays the same with the lock:

- Remote Settings through a proxy that works: the request succeeds through it, and the retry is only for a failed request.
- Users with no proxy: a request that used no proxy is never retried (`Utils.sys.mjs:259`), and `ServiceRequest` sets nothing more.
- Users with a working proxy or none: neither preference is read; both act only after a request failed through a proxy.
- The updater uses a plain `XMLHttpRequest` (`toolkit/mozapps/update/UpdateService.sys.mjs:5646`) with no `bypassProxy`. Its update check sets `beConservative` (`:5654`), so with the user's proxy down the check now fails instead of going to Glyph's feed without the proxy; it runs again at the next interval.
- The captive portal check uses a plain `XMLHttpRequest` (`toolkit/components/captivedetect/CaptiveDetect.sys.mjs:39`) with neither flag; it and `netwerk/base/CaptivePortalService.cpp` read neither preference.
- A host the user wants reached without the proxy: the proxy settings' "No proxy for" list (`network.proxy.no_proxies_on`, `modules/libpref/init/all.js:1417`) is applied by the proxy service itself (`netwerk/base/nsProtocolProxyService.cpp:2258-2261`), whatever these preferences are. That is why they are locked: nothing a user needs depends on them.

This is about HTTP requests that fail through the proxy. It does not change what never used the proxy: plain DNS lookups to the system resolver (the connectivity service and the filtering-network checks, `tests/runtime/startup_dns.txt`, issue #119), and connections a page makes outside HTTP, such as WebRTC's.

It is a preference rather than the build option because `--enable-proxy-bypass-protection` (`toolkit/moz.configure:1935-1946`) also changes other things: it turns off the "Share URL" menu item (`browser/app/profile/firefox.js:3733-3736`), shows "Email Link" on macOS (`browser/base/content/browser-menubar.inc.xhtml:48`), stops remote addresses in the GTK file picker (`widget/gtk/nsFilePicker.cpp:697-701`), and skips the host name lookup in the profile lock (`toolkit/profile/nsProfileLock.cpp:319`).

**Checked by** `tests/runtime/proxy_bypass_check.py`, in a profile that sets neither preference, in one that sets both true, and in one whose proxy port nothing listens on: both read false, locked and from the `glyph.cfg` Firefox loaded; no channel accepts `bypassProxy`; a Remote Settings poll of Mozilla's server is neither retried without the proxy (through a proxy that refuses it) nor failed over to no proxy (with the proxy unreachable); and Remote Settings still syncs through a working proxy and, with no proxy, from a local server. The check sets neither preference itself, unlike the other network checks' harness. On Linux CI it runs under `scripts/ci/net_guard.py`, which fails on any lookup or packet beyond the machine. CI runs it after the Linux build and in the Windows runtime test.

## Background connections: Location

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `geo.provider.network.url` | `defaultPref` empty | Google Location Service URL on macOS and Linux; not defined on Windows | `modules/libpref/init/all.js:3063` (inside `#if !defined(ANDROID) && !defined(XP_WIN)`) |

The OS providers stay at upstream defaults: `geo.provider.ms-windows-location` (`all.js:3082`), `geo.provider.use_corelocation` (`all.js:3077`) and `geo.provider.use_geoclue` (`StaticPrefList.yaml:7409`), chosen in `toolkit/components/geolocation/GeolocationService.cpp:85-125`. With the network URL empty, the network provider refuses to send a request (`dom/system/NetworkGeolocationProvider.sys.mjs:323-329`), which also stops the GeoClue provider's network fallback on Linux (`dom/system/linux/GeoclueLocationProvider.cpp:14`). Sites still need permission first, which is Firefox's normal behaviour.

## Background connections: Off (prefetch and speculative connections)

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `network.prefetch-next` | `defaultPref` false | true | `modules/libpref/init/all.js:1332` |
| `network.dns.disablePrefetch` | `defaultPref` true | false | `modules/libpref/init/StaticPrefList.yaml:16199` |
| `network.dns.disablePrefetchFromHTTPS` | `defaultPref` true | false | `modules/libpref/init/StaticPrefList.yaml:16030` |
| `network.http.speculative-parallel-limit` | `defaultPref` 0 | 20 | `modules/libpref/init/all.js:1212` |
| `browser.urlbar.speculativeConnect.enabled` | `defaultPref` false | true | `browser/app/profile/firefox.js:458` |
| `browser.places.speculativeConnect.enabled` | `defaultPref` false | true | `browser/app/profile/firefox.js:1688` |
| `network.preconnect` | `defaultPref` false | true | `modules/libpref/init/StaticPrefList.yaml:15926` |
| `network.early-hints.preconnect.enabled` | `defaultPref` false | true | `modules/libpref/init/StaticPrefList.yaml:15958` |
| `browser.pagethumbnails.capturing_disabled` | `defaultPref` true | unset, read as false (`toolkit/components/thumbnails/PageThumbs.sys.mjs:627-635`) | `BackgroundPageThumbs.sys.mjs:87`, `:130`; `PageThumbs.sys.mjs:188`, `:401` |

**Background page screenshots.** A new tab tile that has no bundled icon and no favicon of at least `MIN_FAVICON_SIZE` gets a screenshot (`browser/extensions/newtab/lib/TopSitesFeed.sys.mjs:2352-2368`). Firefox takes it with `BackgroundPageThumbs.captureIfMissing` (`browser/extensions/newtab/lib/Screenshots.sys.mjs:41-45`), which loads the site in a hidden browser: a connection the user never asked for, the same kind as a speculative one. With capturing off, those calls return before loading anything, and the tile shows a letter. It also stops storing page thumbnails on disk: for Ctrl+Tab (`browser/components/tabbrowser/content/browser-ctrlTab.js:113-117`, whose live preview still draws through `captureToCanvas`, `:132`), of visited top sites (`browser/base/content/browser-thumbnails.js:134`), and for the AI window's history (`browser/components/aiwindow/models/HistoryThumbnails.sys.mjs:36`). Places previews would stop too, but they are already off by default. The tab hover, drag-and-drop and Windows taskbar previews take other paths and keep working. The new tab never drew an ordinary screenshot anyway, only custom ones, so tiles look the same. See also [New tab shortcuts](#usability-new-tab-shortcuts): Ground News's logo is bundled, so its tile needs neither.

There is no `network.predictor.*` switch to set in 162: the only remaining predictor pref, `network.predictor.enable-hover-on-ssl`, is already false (`StaticPrefList.yaml:15669`). The `NetworkPrediction` policy is not used because it locks the DNS prefetch prefs (`Policies.sys.mjs:2586`), and "off" is a default, not a removal.

Not fully off: the search bar and the new-tab search box call `speculativeConnect` without a pref gate (`browser/components/search/content/searchbar.js:612`, `browser/actors/ContentSearchParent.sys.mjs:504`). With `speculative-parallel-limit` at 0 no socket opens, but when ECH is on an HTTPS-record DNS query is still sent to the resolver first (`netwerk/protocol/http/nsHttpConnectionMgr.cpp:3856-3861`). Removing that needs a patch.

## Background connections: Off (region lookup)

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `browser.region.network.url` | `defaultPref` empty | `https://location.services.mozilla.com/v1/country?key=%MOZILLA_API_KEY%` | `modules/libpref/init/all.js:3087`; read at `toolkit/modules/Region.sys.mjs:378-383` |

Firefox looks up the computer's country at `location.services.mozilla.com`: on a profile with no stored region, at startup (`Region.sys.mjs:189-195`), on the region update timer (`browser.region.update.enabled`, `all.js:3092`; timer at `Region.sys.mjs:179-187`, which runs the lookup at `:797-801`), and, in Firefox but no longer in Glyph (#111), when the time zone changes (`toolkit/components/doh/DoHConfig.sys.mjs:279-282`). Every one goes through `_fetchRegion` to `#getRegion`, which returns before sending anything when the address is empty (`Region.sys.mjs:378-383`). The optional Wi-Fi scan before it (`browser.region.network.scan`, `all.js:3089`) is off upstream. In a Glyph build of 161.0.1, a fresh profile asked for its region about 31 seconds after startup, with the address set and the region already stored, from the update timer (`tests/runtime/newtab_network_check.py`, Windows, 2026-12-08). `browser.region.update.enabled` is left on: with the address empty its timer sends nothing.

What having no region changes: Firefox keeps no home region (`Region.home` stays empty unless the user sets `browser.search.region`). The default search engine is set by policy either way ([Search](#privacy-default-search-and-background-connections-search-suggestions)). The new tab treats a region-less profile as unresolved and offers no widget through a remote (Nimbus) config (`browser/extensions/newtab/common/WidgetsRegistry.mjs:636-638`, `:801-817`). In Firefox, `DoHConfigController.loadRegion` waits for a region before it loads Firefox's built-in DoH provider list from Remote Settings (`toolkit/components/doh/DoHConfig.sys.mjs:183-227`), so without a region that list stayed empty: measured in a fresh profile of a Glyph build of 161.0.1 (`DoHConfigController.currentConfig.providerList` empty; Cloudflare and NextDNS with `browser.search.region` set to US). Glyph no longer loads that list at all, with or without a region ([`privacy/doh-no-remote-settings.patch`](../patches/privacy/doh-no-remote-settings.patch), #111): `DoHConfig` reads preferences only, and its provider list comes from `doh-rollout.provider-list`, which Glyph does not set. Glyph's own provider, Quad9, is set by preference and not affected. Settings in 162 is the redesigned page (`browser.settings-redesign.enabled`, `firefox.js:3965`), whose DNS provider menu is built from that list (`dohProviderSelect`, `browser/components/preferences/config/privacy.mjs:3660-3750`). Glyph now sets `doh-rollout.provider-list` to its own three providers, so the menu lists Quad9, Mullvad and Cloudflare, plus Custom, with or without a region (see [DNS](#privacy-dns)); Firefox's Cloudflare and NextDNS entries from `doh-providers` do not appear.

## Background connections: Only when needed

Push, OpenH264 and Widevine connect only when needed: in a fresh profile, nothing at startup. Once a feature has been used, it connects at startup as upstream does (owner confirmation pending: DECISIONS.md does not yet say whether that is allowed): push while a subscription exists, OpenH264's updates after its first download, Widevine's while DRM is on.

| Setting or patch | Glyph | Upstream | Verified at |
|---|---|---|---|
| `media.gmp-gmpopenh264.autoupdate` | `defaultPref` false | not defined, read as true (`toolkit/modules/GMPInstallManager.sys.mjs:537-541`) | key `media.{0}.autoupdate`, `toolkit/modules/GMPUtils.sys.mjs:171`, with the id `gmp-gmpopenh264` (`GMPUtils.sys.mjs:13`); read at `GMPInstallManager.sys.mjs:626-637` and, with the patch below, `toolkit/mozapps/extensions/internal/GMPProvider.sys.mjs:347-359` |
| [`privacy/gmp-download-when-needed.patch`](../patches/privacy/gmp-download-when-needed.patch) | The startup plugin check runs only when DRM is on or OpenH264's updates are on; a default autoupdate value counts for the add-on manager; Google's update service is asked only about a plugin Firefox would install; the first WebRTC connection turns OpenH264's updates on and installs it | the check runs at every startup's first idle moment and asks Google about Widevine with DRM off | `browser/components/BrowserGlue.sys.mjs:1239-1247`, `GMPProvider.sys.mjs:347-359`, `toolkit/modules/GMPInstallManager.sys.mjs:391-430`, `browser/actors/WebRTCParent.sys.mjs:40-78` |
| [`privacy/push-connect-on-subscription.patch`](../patches/privacy/push-connect-on-subscription.patch) | The push service connects at startup only while a push subscription exists; otherwise at the first request to the push server | connects at startup | `dom/push/PushService.sys.mjs:236-275`, `:1106-1125`, `:1256-1265` |

**Push.** Firefox starts the push service in a late startup idle task (`BrowserGlue.sys.mjs:978-991`) and connects to `dom.push.serverURL` (`wss://push.services.mozilla.com/`, `modules/libpref/init/all.js:3185`) as soon as it is running and online (`PushService.sys.mjs:236-275`), with no subscription. Remote Settings uses that connection for its change broadcasts (`services/settings/remote-settings.sys.mjs:763-767`). No preference defers it: `dom.push.connection.enabled` (`all.js:3202`) false refuses every subscription (`PushService.sys.mjs:1106-1111`). With the patch, the service starts and opens its database as before, but connects only if the database holds an unexpired subscription; otherwise the first request to the push server (a page's subscription, or the removal of an old one) connects first, with the broadcast listeners, before it is sent. Every request the service sends goes through that point (`_sendRequest`) or waits for a connection (`reportDeliveryError` and broadcast subscriptions, `PushService.sys.mjs:1021`, `:1256-1265`). If the database cannot be read at that moment, the service connects as upstream does, instead of shutting push down for the session (`PushService.sys.mjs:114-121`). Once connected, removing the last subscription does not close the connection; it closes when the browser quits or goes offline (`_changeStateOfflineEvent` disconnects), and coming back online, like the next startup, reconnects only if a subscription exists. A page can subscribe only with notification permission, and never from a third-party context (`dom/push/PushManager.cpp:241-257`). Remote Settings' broadcast subscription waits in the listener file (`dom/push/PushBroadcastService.sys.mjs:147-165`) and is sent with the first connection. **Cost:** Remote Settings' poll at startup comes from the push connection's hello (`services/settings/remote-settings.sys.mjs:775-790`). Without that connection it learns of changes only from its own timer, every 24 hours (`services.settings.poll_interval`, `all.js:1725`; `toolkit/components/timermanager/UpdateTimerManager.sys.mjs:393-406`, which in a new profile fires soon after first use), so a blocklist or CRLite change can take up to a day instead of minutes. Firefox 162 turns on declarative Web Push and `window.pushManager` by default (`dom.push.declarative.enabled` and `dom.push.window_pushmanager.enabled`, true at `modules/libpref/init/StaticPrefList.yaml:4406`, `:4422`; false in 161). Both reach the push server through the same `PushService`, which is unchanged in 162 (`dom/push/PushService.sys.mjs`), so the push patch still holds: no connection at startup until a subscription exists, and otherwise none before the first request to the push server.

**OpenH264.** At the first idle moment of every startup, Firefox asks Mozilla's plugin service (`media.gmp-manager.url`, `aus5.mozilla.org`, `all.js:3460`) and Google's update service for Widevine (`media.gmp-manager.chromium-update-url`, `browser/app/profile/firefox.js:2671`; asked for each listed plugin that allows it, before Firefox looks at whether the plugin is wanted, `GMPInstallManager.sys.mjs:391-430`), then downloads OpenH264 from `ciscobinary.openh264.org`. Firefox has no download on demand for OpenH264: WebRTC offers H.264 only if OpenH264 or a hardware encoder is already available (`dom/media/webrtc/jsapi/DefaultCodecPreferences.cpp:23-42`; the hardware one where the graphics feature `FEATURE_WEBRTC_HW_ACCELERATION_H264` is allowed, `gfx/thebes/gfxPlatform.cpp:3043-3048`, which this change did not measure). Setting `media.gmp-gmpopenh264.enabled` (`firefox.js:2695`) false would stop OpenH264 for good. So Glyph turns its automatic updates off, which Firefox's own startup check honours (`GMPInstallManager.sys.mjs:626-637`), and the patch:

1. skips the startup check while DRM is off and OpenH264's updates are off, so neither update service is asked at startup;
2. makes the add-on manager's periodic update check (`toolkit/mozapps/extensions/AddonManager.sys.mjs:1390-1423`) honour the default too: it asks `applyBackgroundUpdates`, which counted only a user value (`GMPUtils.sys.mjs:289-291`) and otherwise followed `extensions.update.autoUpdateDefault` (`AddonManager.sys.mjs:4596-4616`), so it would have downloaded OpenH264 a day after the last plugin check;
3. asks Google's update service only about plugins Firefox would install: `adjustForChromiumUpdateService` asked it about every listed plugin that allows it (Widevine, `media.gmp-widevinecdm.allow-chromium-update`, `firefox.js:2675`), hidden or not (called from `checkForAddons`, `GMPInstallManager.sys.mjs:374`; `:391-430`), so any plugin check, OpenH264's included, asked about Widevine with DRM off. It now skips a plugin `GMPUtils.isPluginHidden` reports hidden (`GMPUtils.sys.mjs:27-41`; `isEME`, `GMPInstallManager.sys.mjs:769`), which is the test the install step already makes (`:603`);
4. on the first WebRTC connection a site starts (the permission request `createOffer` and `createAnswer` send, `dom/media/PeerConnection.sys.mjs:926-951`, received at `WebRTCParent.sys.mjs:40-78`), turns OpenH264's updates on and runs the plugin check at once, as Firefox does for Widevine (`GMPProvider.sys.mjs:557-574`). It does this once per profile, and records it in `glyph.openh264.requested`, so a user who turns the updates off afterwards keeps them off: Firefox cannot tell a user's false from Glyph's default false, because setting a pref to its default value clears the user value (`modules/libpref/Preferences.cpp:940-943`). It does nothing if OpenH264 is turned off (`media.gmp-gmpopenh264.enabled`, Never Activate in about:addons). A user who turns the updates off before any site has used WebRTC cannot be told apart from the default; Never Activate is the way to keep OpenH264 out. A private window's first connection does the same as any other: OpenH264 is a browser-wide plugin that upstream installs at startup in every profile, and what stays in the profile is the plugin and two prefs saying it was wanted, not which site asked.

**How this differs from "when a site first needs it".** The trigger is the first WebRTC connection any site starts, audio-only and data-only ones included, not the first one that needs H.264: Firefox does not know a call needs H.264 until it negotiates, and by then the offer is made. That first connection goes without OpenH264's H.264 (a far end that accepts only H.264 cannot send or receive video in it); connections made after the download have it. From then on OpenH264's updates stay on (a user value in the profile), and Firefox keeps it updated at startup as upstream does. A user can also turn its updates on, or check for it, in about:addons (Plugins).

**Widevine.** While `media.eme.enabled` is false ([DRM](#usability-drm)), Firefox treats Widevine as hidden and never downloads it (`GMPUtils.sys.mjs:27-41`), but its startup check still asked Google's update service about it; the patch's first and third changes remove that. Turning DRM on starts a plugin check after a 10-second delay (`GMPProvider.sys.mjs:29`, `:515-548`, `:557-574`), and a site that asks for Widevine while it is missing starts it at once (`:636-637`). With DRM on, the startup check runs again, so Widevine is kept updated; it still skips OpenH264 until a site has needed it.

**Checked by** `tests/runtime/newtab_network_check.py`: in a fresh profile, with and without a home region, nothing reaches the push server, the plugin service, Google's update service, the OpenH264 or Widevine downloads or the region lookup within 45 seconds; then, in order: a WebRTC connection with OpenH264 disabled runs no plugin check; a page's first WebRTC connection, with DRM still off, reaches OpenH264's download and nothing of Widevine's (Google's update service, its downloads); with OpenH264's updates turned off by the user, a further WebRTC connection runs no plugin check and keeps that choice; turning DRM on reaches the Widevine download and not OpenH264's; a push subscription from a page with notification permission reaches the push server, with the broadcast listeners; and after a restart, a profile with a stored push subscription connects to the push server. The proxy refuses all of them, so the test sees each attempt, not a finished download.

## Background connections: New tab page

`docs/DECISIONS.md` allows no connection from the new tab page, so no new tab feed reaches the network. Two did in a fresh profile, and are off:

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `browser.newtabpage.activity-stream.feeds.weatherfeed` | `defaultPref` false | true | `browser/extensions/newtab/lib/ActivityStream.sys.mjs:2859-2863` (the pref is `feeds.` and the name, `:2968-2971`); read at `lib/Store.sys.mjs:134` |
| `browser.newtabpage.activity-stream.system.showWeather` | `defaultPref` false | true where the region is on `discoverystream.region-weather-config` (the US among them; since Firefox 162 the locale no longer counts) | `ActivityStream.sys.mjs:860-865`, `:368-370`; `browser/app/profile/firefox.js:2045` |
| `browser.newtabpage.activity-stream.widgets.system.weather.enabled` | `defaultPref` false | as `system.showWeather` | `ActivityStream.sys.mjs:1808-1813` |
| `browser.newtabpage.activity-stream.newtabWallpapers.enabled` | `defaultPref` false | true | `browser/app/profile/firefox.js:2086`; read at `lib/Wallpapers/WallpaperFeed.sys.mjs:168` |
| `browser.newtabpage.activity-stream.widgets.system.pictureOfTheDay.enabled` | `defaultPref` false | computed per market (`marketGate`, `ActivityStream.sys.mjs:570-596`; region block `PL`, `firefox.js:2074`); true in a fresh US en-US profile | `ActivityStream.sys.mjs:2118-2125` |
| `browser.newtabpage.activity-stream.widgets.system.crossword.enabled` | `defaultPref` false | computed per market (`marketGate`; locales en-CA, en-GB and en-US, region block `PL`, `firefox.js:2079-2080`); true in a fresh US en-US profile | `ActivityStream.sys.mjs:2055-2062` |

**Weather.** With the new tab's Nova layout (`browser.newtabpage.activity-stream.nova.enabled`, `true` and locked, `firefox.js:2276`) the weather widget is on when `widgets.weather.enabled` and a system pref are both true (`lib/WeatherFeed.sys.mjs:74-86`). When it is, the weather feed asks Mozilla's Merino service for a forecast as the browser starts (`WeatherFeed.sys.mjs:253-257`, `:398-405`; `browser.urlbar.merino.weather.reportEndpointURL`, `https://merino.services.mozilla.com/api/v1/suggest`, `firefox.js:781`). With no location chosen, it first asks Merino where the computer is: Merino looks up its IP address (`browser/components/urlbar/private/GeolocationUtils.sys.mjs:32-33`, `:84-88`, called at `WeatherFeed.sys.mjs:365`). Neither uses Firefox's geolocation service. A Glyph build of 161.0.1 did both in a US profile (`tests/runtime/newtab_network_check.py`).

With `feeds.weatherfeed` off, Activity Stream never starts the feed (`Store.sys.mjs:132-137`), so nothing is fetched and no location is looked up. The two system prefs hide the widget (`browser/extensions/newtab/common/WidgetsRegistry.mjs:856-863`, read by `content-src/components/Base/Base.jsx:1031`) and its toggles: in the new tab's widget panel (`WidgetsRegistry.mjs:801-807`) and, when the widgets section is hidden, in Settings > Home (`lib/AboutPreferences.sys.mjs:291-313`). Firefox computes the system prefs from the region at startup, but keeps a default autoconfig has set (`ActivityStream.sys.mjs:3244-3250`; `lib/ActivityStreamPrefs.sys.mjs:82-86`). None is locked, as weather is not on the Removed list: a user who sets all three back to true in `about:config` gets the forecast, and the connections, back. The `FirefoxHome` policy's `Weather` key would lock `showWeather` and `widgets.weather.enabled` (`browser/components/enterprisepolicies/Policies.sys.mjs:2038-2051`); it is not used.

**Widgets that load from the network are hidden** (owner's decision of 2026-12-08). A widget shows, and has a toggle in the new tab's widget panel, only while it is addable (`WidgetsRegistry.mjs:801-817`, `:835-843`; panel at `content-src/components/Nova/CustomizeMenu/WidgetsManagementPanel/WidgetsManagementPanel.jsx:37-41`; drawn only when enabled, which needs addable, `WidgetsRegistry.mjs:896-902`, `content-src/components/Widgets/Widgets.jsx:281-286`). It is addable when its system pref is true, or, in a profile with a region, when a remote (Nimbus) config reveals it (`WidgetsRegistry.mjs:805-816`); with the region lookup off, a fresh profile has no region. A toggle is also shown, region or not, when the `newtabWidgets` Nimbus feature's `widgetsConfig` names the widget (`WidgetsRegistry.mjs:839-843`; filled at `lib/PrefsFeed.sys.mjs:810-811`). In 162.0.1 that feature's variables name only the lists, timer and clocks widgets (`toolkit/components/nimbus/FeatureManifest.yaml:1952-1980`), none that loads from the network, so it reveals none unless a later Mozilla rollout adds one; Glyph turns studies off (`DisableFirefoxStudies`) but not rollouts (`nimbus.rollouts.enabled`, `firefox.js:2328`), and the runtime check would not see such a rollout. Weather is hidden by the prefs above. Picture of the day (Merino) and the crossword (a page framed from Merino's widget list) were offered in a US en-US profile; their system prefs false hide them. Stocks, travel, horoscopes, solitaire, Wrexham AFC and recent searches (whose trending tab asks the search engine) have system prefs that are false upstream, not computed (`ActivityStream.sys.mjs:2064-2116`). Settings > Home has no row for any of these but Weather, whose row is hidden (above); its "Widgets" switch and "Manage widgets" link open the same panel (`lib/AboutPreferences.sys.mjs:257-286`). Lists, focus timer and clocks keep their data in the profile and stay offered. The runtime check reads which widgets the panel offers from Activity Stream's own state, with the panel's own functions.

**Wallpapers.** The new tab page loaded four wallpaper images from Remote Settings' attachments (`firefox-settings-attachments.cdn.mozilla.net/main-workspace/newtab-wallpapers-v2/`) as it opened, with no wallpaper chosen. That host is on the Keep list for CRLite and blocklists, not for wallpapers. With `newtabWallpapers.enabled` off the wallpaper feed does not start its Remote Settings client (`WallpaperFeed.sys.mjs:167-217`) and the page draws no wallpaper picker (`Base.jsx:276-309`). This also takes away the picker's own colours and uploaded images, which are local. Settings > Home still shows its "Choose wallpaper" link, which opens the new tab's customize panel (`AboutPreferences.sys.mjs:469-477`).

**The rest, at Glyph's defaults, in a fresh US profile** (values read from the running browser):

| Feed or widget | Network | Glyph |
|---|---|---|
| Stories (Pocket), sponsored stories and shortcuts, ads | Merino, `ads.mozilla.org` | Off: `FirefoxHome` policy (`Stories`, `SponsoredStories`, `SponsoredTopSites`), `browser.topsites.contile.enabled` locked; `unifiedAds.adsFeed.enabled` false (`ActivityStream.sys.mjs:806`) |
| Topic selection | Merino | Off upstream: `discoverystream.topicSelection.enabled` computes to false, its region list being empty (`:2479-2484`, `:440-445`; `firefox.js:2185`) |
| Inferred personalization | Merino (its location, and the stories request that carries its interest vector), Remote Settings' `newtab-location-interest-grid` | Off and locked, its feed never created (2026-12-13; [AI features](#privacy-ai-features)). Upstream its system switch computes to false, its region list being empty (`:1323-1328`, `:261-266`; `firefox.js:2201`), but the feed was created at every start |
| Picture of the day widget | Merino (`widgets.pictureOfTheDay.endpoint`, `:912`), then the image | Hidden: `widgets.system.pictureOfTheDay.enabled` false (above); upstream offered it in the widget panel |
| Crossword widget, a framed widget | Merino (`widgets.framed.endpoint.prod`, `:2184`), then a page from `*.mozgcp.net` or `*.mozilla.com` (`:2200-2205`) | Hidden: `widgets.system.crossword.enabled` false (above); upstream offered it for en-US, en-GB and en-CA |
| Lists, focus timer, clocks widgets | None: kept in the profile | Not on, offered |
| Stocks, travel, horoscopes, solitaire, Wrexham AFC, recent searches widgets | Merino or a framed page | Not offered (system prefs false) |
| Trending searches | The default engine's trending address | None: `browser.urlbar.trending.featureGate` is on (`firefox.js:543`), but DuckDuckGo has no trending address in Firefox's search configuration (`services/settings/dumps/main/search-config-v2.json`, `search-config-v3.json`) |

Remote Settings also syncs the new tab's own collections with the blocklists (`newtab-section-layouts`, `newtab-sections-ordering`, `newtab-frecency-boosted-sponsor`, `tippytop`, `top-sites`, `sites-classification`), which is not a new tab feed and is not decided yet. Firefox's region lookup, which gates the weather widget among other things, is off ([Region lookup](#background-connections-off-region-lookup)).

`tests/runtime/newtab_network_check.py` opens about:newtab and about:home in a fresh profile, sends every request to a local proxy that records and refuses it, and fails on a request to Merino or another new tab service, on any request from the two pages, on a host outside the Keep list, or on a widget that loads from the network being offered. It also fails on any request that tries to reach the network without the proxy, and on Linux CI it runs under `scripts/ci/net_guard.py`, which refuses and reports any packet the browser sends beyond the machine and any name it looks up (issue #115); `tests/runtime/network_guard_check.py` proves both catch such a request. A second fresh profile checks startup ([Only when needed](#background-connections-only-when-needed)). CI runs it after the Linux build and in the Windows runtime test.

## Background connections: Removed

### Telemetry, studies, crash upload

See [Telemetry](#privacy-telemetry), [Studies](#privacy-telemetry-studies) and [Crash reports](#privacy-telemetry-crash-reports).

### System add-on updates

Firefox checks `aus5.mozilla.org` daily for newer versions of its built-in add-ons (such as WebCompat) and installs them between releases. That would put code in Glyph that did not pass through its patch set and package checks, so Glyph turns it off; the built-in add-ons update with each Glyph release, built from the next Firefox release. The site-fix *lists* (`webcompat-interventions`, `fingerprinting-protection-overrides`) still arrive through Remote Settings on the same daily check as the blocklists in [Keep](#background-connections-keep).

| Policy | Value | Effect | Verified at |
|---|---|---|---|
| `DisableSystemAddonUpdate` | true | Disallows the `SysAddonUpdate` feature; `AddonManager.systemUpdateEnabled()` then returns false and no system add-on update check runs | Schema `policies-schema.json:1720`; code `Policies.sys.mjs:1449-1454`; check `toolkit/mozapps/extensions/AddonManager.sys.mjs:1350-1358` |
| `lockPref` `extensions.systemAddon.update.enabled` | false (upstream true) | The same check reads this first (`AddonManager.sys.mjs:1352`, name at `:31`), so updates stay off if another `policies.json` replaces Glyph's | `browser/app/profile/firefox.js:59` |

### Windows installer: pings and the uninstall survey

The Windows installer and uninstaller (`browser/installer/windows/nsis/`) are built from Firefox's own NSIS scripts. Two patches in [`patches/privacy/`](../patches/privacy/) remove what they would send or open:

| Patch | What it removes | Verified at |
|---|---|---|
| `installer-no-telemetry-pings.patch` | The install ping (`nsJSON::Set /http` to `incoming.telemetry.mozilla.org`) and the uninstall ping (`HttpPostFile::Post` to the same host) | `telemetry.nsh:48-53`, `installer.nsi:860-863`, `:1814-1817`, `:1034-1043`, `uninstaller.nsi:330-402`, `defines.nsi.in:152` |
| `uninstaller-no-survey.patch` | The finish page's opt-in "Tell Mozilla why you uninstalled" checkbox and the Mozilla survey it opened in Edge | `uninstaller.nsi:153`, `:202-205`, `:216-223`, `:1123-1144`; label `browser/locales/en-US/installer/custom.properties:76` |

`scripts/try-checks.py pings` fails the Windows build, before and after compiling the installer, and the upstream trial if any of them comes back.

### Windows installer: registry keys and folders

[`patches/branding/060-registry-keys-glyph.patch`](../patches/branding/060-registry-keys-glyph.patch) makes the installer and uninstaller use the keys and folders the browser uses; its header lists every site, changed or left, with the lines.

| What | Where (HKCU or `%APPDATA%`) | Browser side |
|---|---|---|
| Launcher settings | `Software\Glyph\Glyph\Launcher` | `toolkit/xre/LauncherRegistryInfo.cpp:145-147` (vendor and basename) |
| Installer prefs | `Software\Glyph\Glyph\Installer\<install hash>` | `browser/components/installerprefs/InstallerPrefs.sys.mjs:45-53` (vendor and `glyph`; keys are case-insensitive) |
| Taskbar IDs, reinstall marker | `Software\Mozilla\Glyph` (unchanged) | `widget/windows/WinTaskbar.cpp:259-262`, `ReinstallCheck.sys.mjs` (patch 050) |
| Profile the uninstaller offers to refresh | `%APPDATA%\Glyph\Glyph\installs.ini` | the profile root, vendor and name |

Glyph builds without the maintenance service (`build/mozconfig.win64`), with or without the updater: the installer no longer cleans the maintenance service's logs. Only the stub installer (`stub.nsh`, `test_stub.nsi`), which Firefox builds for 32-bit Windows only, still names `Mozilla\Firefox`; `scripts/try-checks.py pings` fails if any other installer source does, or includes one of those.

### Pocket

Firefox 162 does not ship Pocket's save button or `extensions.pocket.*` prefs (none appear in `browser/app/profile/firefox.js` or `modules/libpref/init/all.js`), and the `DisablePocket` policy is deprecated and does nothing (`browser/components/enterprisepolicies/content/aboutPolicies.js:446`; no handler in `Policies.sys.mjs`). What remains of Pocket is the new tab stories feed, formerly "Recommended by Pocket", which `FirefoxHome.Stories` locks off:

| Policy | Value | Pref it sets (locked) | Upstream | Verified at |
|---|---|---|---|---|
| `FirefoxHome.Stories` | false | `browser.newtabpage.activity-stream.feeds.section.topstories` | true (`browser/extensions/newtab/lib/ActivityStream.sys.mjs:195`, `:1091`) | Schema `policies-schema.json:2376`; code `Policies.sys.mjs:2080-2085` |

### Sponsored content

| Setting | Value | Pref it sets (locked) | Upstream | Verified at |
|---|---|---|---|---|
| Policy `FirefoxHome.SponsoredTopSites` | false | `browser.newtabpage.activity-stream.showSponsoredTopSites` | true (`ActivityStream.sys.mjs:709`) | `Policies.sys.mjs:2059-2064` |
| Policy `FirefoxHome.SponsoredStories` | false | `browser.newtabpage.activity-stream.showSponsored` | true (`ActivityStream.sys.mjs:694`) | `Policies.sys.mjs:2094-2099` |
| (same policy, both sponsored keys locked) | | `browser.newtabpage.activity-stream.showSponsoredCheckboxes` locked false | true (`ActivityStream.sys.mjs:2663`) | `Policies.sys.mjs:2100-2114` |
| `lockPref` | false | `browser.topsites.contile.enabled` (sponsored tiles service) | true | `browser/app/profile/firefox.js:1983` |

### Firefox Suggest

| Policy | Value | Pref it sets (locked) | Upstream | Verified at |
|---|---|---|---|---|
| `FirefoxSuggest.WebSuggestions` | false | `browser.urlbar.suggest.quicksuggest.all`; from Firefox 146 this turns Suggest off completely (schema note) | false, sticky; Suggest turns itself on by region | `firefox.js:598`; code `Policies.sys.mjs:2143-2147` |
| `FirefoxSuggest.SponsoredSuggestions` | false | `browser.urlbar.suggest.quicksuggest.sponsored` | false, sticky | `firefox.js:610`; code `Policies.sys.mjs:2150-2154` |
| `FirefoxSuggest.OnlineEnabled` | false | `browser.urlbar.quicksuggest.online.enabled` | true | `firefox.js:631`; code `Policies.sys.mjs:2157-2161` |

Schema at `policies-schema.json:2494`. A policy is used instead of `glyph.cfg` because Firefox Suggest rewrites its own default-branch prefs at startup according to the user's region (`browser/components/urlbar/QuickSuggest.sys.mjs:104-111`, `:998-1001`), which would override autoconfig defaults. The policy applies after Suggest's initialisation (`Policies.sys.mjs:2141`).

`glyph.cfg` also sets `lockPref("browser.urlbar.quicksuggest.enabled", false)` (upstream false, `firefox.js:634`). Suggest's region rewrite (`QuickSuggest.sys.mjs:998-1001`) writes the default branch, and Firefox ignores default-branch writes to a locked pref (`modules/libpref/Preferences.cpp:906-909`), so the component stays off and does not sync its data. Not yet confirmed in a running build; the compatibility-test track should read the pref back after startup.

### Mozilla account

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `identity.fxaccounts.enabled` | `lockPref` false | true | `browser/app/profile/firefox.js:2606` |

This is a preference, not the `DisableAccounts` or `DisableFirefoxAccounts` policy, because both policies also lock `browser.aboutwelcome.enabled` to false (`Policies.sys.mjs:1121-1129`, `:1269-1283`), which would block the first-run screen Glyph needs for its DNS and search-suggestion choices.

### VPN and Relay promotions

| Setting | Glyph | Upstream | Verified at |
|---|---|---|---|
| `browser.vpn_promo.enabled` | `lockPref` false | true | `browser/app/profile/firefox.js:2866` |
| `browser.promo.relay.enabled` | `lockPref` false | true | `browser/app/profile/firefox.js:2876` |
| `browser.contentblocking.report.hide_vpn_banner` | `lockPref` true | false | `browser/app/profile/firefox.js:2878` |
| `identity.fxaccounts.toolbar.pxiToolbarEnabled` (VPN, Relay and Monitor cards in the account menu) | `lockPref` false | true | `browser/app/profile/firefox.js:3272` |
| `signon.firefoxRelay.feature` (Relay email masks in the password manager) | `lockPref` `"disabled"` | `"available"` | `browser/app/profile/firefox.js:3087` (values listed at `:3082-3086`) |
| Policy `UserMessaging.MoreFromMozilla` false (locks `browser.preferences.moreFromMozilla`, upstream true at `firefox.js:1554`) | locked false | true | Schema `policies-schema.json:4360`; code `Policies.sys.mjs:3925-3930` |
| Policy `IPProtectionAvailable` false (locks `browser.ipProtection.enabled`, the built-in VPN, upstream false at `firefox.js:3894` but switchable remotely) | locked false | false | Schema `policies-schema.json:2859`; code `Policies.sys.mjs:2457-2464` |

## Usability: DRM

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `media.eme.enabled` | `defaultPref` false (never locked) | true on Windows and macOS, false on Linux | `modules/libpref/init/StaticPrefList.yaml:12832` |

**How Firefox behaves with EME off.** When a page requests a DRM key system and `media.eme.enabled` is false, Gecko rejects the request and, *unless the pref is locked*, tells the browser with status `api-disabled` (`dom/media/eme/MediaKeySystemAccessManager.cpp:425-433`). The browser shows a notification bar ("You must enable DRM to play some audio or video on this page.", `browser/locales/en-US/browser/browser.ftl:1274`) with an "Enable DRM" button (`browser/actors/EncryptedMediaParent.sys.mjs:93-104`, `:142-148`). The button sets `media.eme.enabled` to true, also re-enables Widevine if it was disabled, and reloads the page (`EncryptedMediaParent.sys.mjs:16-27`). This is the behaviour Firefox already ships on Linux, where the pref's comment describes it (`StaticPrefList.yaml:12834-12840`). So "asks on the first site that needs it" needs no patch, provided:

- `media.eme.enabled` is never locked, by autoconfig or by the `EncryptedMediaExtensions` policy with `Locked`;
- the build keeps `MOZ_WIDEVINE_EME`, because `browser.eme.ui.enabled`, which gates the bar, is true only in that case (`browser/app/profile/firefox.js:242-246`, read at `EncryptedMediaParent.sys.mjs:13`).

The choice is global once made: after the user enables DRM, other sites play without asking. A per-site prompt would need a patch.

**GMP and Widevine download.** The `media.gmp-*` prefs are left at upstream defaults except OpenH264's automatic updates ([Only when needed](#background-connections-only-when-needed)): `media.gmp-manager.url` (`modules/libpref/init/all.js:3460`), `media.gmp-provider.enabled` (`firefox.js:2739`), `media.gmp-widevinecdm.visible` and `.enabled` (`firefox.js:2672-2673`, inside `#ifdef MOZ_WIDEVINE_EME`). While EME is off, the install manager treats Widevine as hidden and does not download it (`toolkit/modules/GMPUtils.sys.mjs:32-38`), and Glyph skips the startup plugin check, which would otherwise ask Google's update service about Widevine ([`privacy/gmp-download-when-needed.patch`](../patches/privacy/gmp-download-when-needed.patch)). After the user clicks "Enable DRM", the next EME request reports `cdm-not-installed`, which triggers an immediate GMP check (`EncryptedMediaParent.sys.mjs:71-72`, `toolkit/mozapps/extensions/internal/GMPProvider.sys.mjs:636-637`), and the browser shows "installing" until Widevine arrives.

## Usability: Extensions

| Setting | Glyph | Upstream | Verified at |
|---|---|---|---|
| Policy `ExtensionSettings` `{"*": {"installation_mode": "allowed"}}` | Installs allowed | Allowed | Schema `policies-schema.json:2140`; code `Policies.sys.mjs:1814`, `:1838-1841` |
| Policy `ExtensionSettings` `uBlock0@raymondhill.net` | `normal_installed`, private windows, toolbar | Not present | See [uBlock Origin](#privacy-ublock-origin-bundled-and-security-its-malware-and-phishing-lists) |
| `xpinstall.signatures.required` | `defaultPref` true | true on desktop | `browser/app/profile/firefox.js:77` (false in `all.js:3099`) |
| `extensions.update.enabled` | `defaultPref` true | true | `browser/app/profile/firefox.js:236` |
| `extensions.update.autoUpdateDefault` | `defaultPref` true | true | `browser/app/profile/firefox.js:55` |

Requiring signatures means anything signed by addons.mozilla.org installs. The policy states the default explicitly; uBlock Origin has its own entry. `install_sources` is not set, so self-hosted extensions signed by Mozilla also install; restricting to addons.mozilla.org only would be a stricter reading of the decision.

## Usability: New tab shortcuts

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `browser.topsites.useRemoteSetting` | `defaultPref` false | true | `browser/app/profile/firefox.js:1981` |
| `browser.newtabpage.activity-stream.default.sites` | `defaultPref` `https://ground.news/` | Per region (`browser/extensions/newtab/lib/DefaultSites.sys.mjs`; US: Wikipedia, YouTube, AP News, Reddit) | `browser/extensions/newtab/lib/ActivityStream.sys.mjs:670-676` |
| `browser.newtabpage.activity-stream.improvesearch.topSiteSearchShortcuts.searchEngines` | `defaultPref` empty | Per region (US: `google,amazon`) | `browser/extensions/newtab/lib/ActivityStream.sys.mjs:2380-2402` |

**Where the shortcuts come from.** The new tab fills its shortcut row with these defaults behind the sites the user visits. With `browser.topsites.useRemoteSetting` true, `_readDefaults` takes them from the Remote Settings collection `top-sites` (`browser/extensions/newtab/lib/TopSitesFeed.sys.mjs:1269-1270`, `:1418`), whose bundled copy lists Wikipedia, YouTube, AP News (US only) and Reddit (`services/settings/dumps/main/top-sites.json`). With it false, `_readDefaults` uses the `default.sites` pref instead and returns before touching Remote Settings (`TopSitesFeed.sys.mjs:1234-1239`). The other top-sites module, `browser/components/topsites/TopSites.sys.mjs`, reads the same pref when the switch is off (`:340-344`). That pref's value is normally computed per region, but Activity Stream keeps a default already set by autoconfig: `DefaultPrefs.init` skips a pref that has one (`browser/extensions/newtab/lib/ActivityStreamPrefs.sys.mjs:82-86`) and `_updateDynamicPrefs` reuses it in place of the regional value (`ActivityStream.sys.mjs:3247-3250`). **Search shortcut tiles.** With `useRemoteSetting` false, the feed pins the search engines named in `improvesearch.topSiteSearchShortcuts.searchEngines` as tiles, instead of those flagged in the remote list (`TopSitesFeed.sys.mjs:1540-1551`); that pref is `google,amazon` in the US. The feature itself is on (`browser/app/profile/firefox.js:2120`). The remote list flags only Baidu, for China (`services/settings/dumps/main/top-sites.json`), so outside China an empty engine list keeps the row as it was, and in China it drops the Baidu tile: an empty name matches no provider and is dropped. The default search engine is never pinned either way.

**Tile name and logo.** A tile's label is its host name without the domain suffix: "ground". Its logo comes from Firefox's bundled set: `TippyTopProvider` matches the tile's host, less `www.`, against `browser/components/topsites/content/tippytop/top_sites.json` and uses the image it names, with the entry's `background_color` behind it if it has one (`browser/components/topsites/TippyTopProvider.sys.mjs:51-57`); none of the set's 42 entries has one. A tile with such an icon draws it as a rich icon (`browser/extensions/newtab/content-src/components/TopSites/TopSite.jsx:256-266`) that fills the tile's 40 px icon box, `background-size: cover` (`browser/extensions/newtab/content-src/components/TopSites/_TopSites.scss:307-310`, `:447-454`), in the middle of a 64 px tile (`:296-297`; `--size-item-large` is 32 px, `toolkit/themes/shared/design-system/dist/tokens-shared.css:501`). With Nova on, as it is by default (`browser/app/profile/firefox.js:2304`), the box's corners are rounded to 8 px (`_TopSites.scss:308`, `browser/extensions/newtab/content-src/styles/nova/_TopSites.scss:105-107`, `tokens-shared.css:785`, `:801`), and in the dark theme the tile is #252428 (`_TopSites.scss:292`, `browser/extensions/newtab/content-src/styles/_theme.scss:23`, `tokens-shared.css:179`, `toolkit/themes/shared/design-system/dist/tokens-brand.css:63`, `tokens-shared.css:917`) on a #131215 page (`activity-stream.scss:30`, `_theme.scss:19`, `_variables.scss:61`, `tokens-brand.css:65`, `tokens-shared.css:920`). Firefox's set has 42 sites, YouTube and twitter.com among them, but not Ground News or x.com. Most of its images are a logo inset in an opaque square: in the 31 of its 40 PNG and JPEG images whose corner pixel is fully opaque, measured at the pinned tag, the logo's nearest edge is a median 10.9% of the width from the image's edge (YouTube 11.5%, Wikipedia 12.0%, Google 18.3%). `patches/ui/010-ground-news-tile-icon.patch` adds Ground News: its favicon, and an image made from the 192x192 PNG ground.news serves as its touch icon, the size of Firefox's other images. That icon is a dark (#262626) circle filling its canvas with a white G; drawn as served, the circle was all but the dark tile's own colour, so the G showed alone, about 28 of the icon box's 40 px tall. The patch's image is that circle unchanged apart from its size, 144 px across, on an opaque white 192 px square with 24 px (12.5%) on each side, as Firefox's are; the patch header gives the steps to make it. `browser/components/topsites/jar.mn:9` packages the whole folder. Without it the tile showed a letter until a visit stored a favicon of at least 16 pixels (`TopSite.jsx:267-269`, `TopSitesConstants.mjs:40`), and no screenshot is taken (see [Off](#background-connections-off-prefetch-and-speculative-connections)). A shortcut the user adds for a site outside the set behaves that way too.

All three are `defaultPref`, not locked, so the user can still pin, edit or remove shortcuts; a locked `default.sites` would be the enterprise-policy path at `TopSitesFeed.sys.mjs:1245-1252`, which Glyph does not need.

## Usability: Theme

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `extensions.activeThemeID` | `defaultPref` `firefox-compact-dark@mozilla.org` | unset, read as `default-theme@mozilla.org` (the System theme, which follows the operating system) | `browser/themes/BuiltInThemes.sys.mjs:41-52` |

**How it takes effect.** A theme is an add-on, and this pref names the active one. At startup `BuiltInThemes.maybeInstallActiveBuiltInTheme` installs the built-in theme the pref names (`browser/themes/BuiltInThemes.sys.mjs:41-52`); Dark is one of them (`browser/themes/BuiltInThemeConfig.sys.mjs:33`). Choosing a theme writes the pref as a user value (`toolkit/mozapps/extensions/internal/XPIDatabase.sys.mjs:2303-2306`), which outranks this default, so the default may not reach a profile made by an earlier Glyph: the one such profile checked held `default-theme@mozilla.org` as a user value, and keeps the System theme until the user picks Dark in Settings. Checked on Glyph 161.0.1 for Windows with this line added to `glyph.cfg` and a new profile: `extensions.json` listed `firefox-compact-dark@mozilla.org` active and the other three built-in themes inactive.

**Restore Defaults.** Customize's Restore Defaults enables the theme CustomizableUI holds as the default, which Firefox fixes to `default-theme@mozilla.org` (`browser/components/customizableui/CustomizableUI.sys.mjs:23`, `:330`, `:4698`). `patches/ui/020-restore-defaults-glyph-theme.patch` takes it from the default branch of this pref instead, so Restore Defaults returns to Dark, and Dark counts as the default state that leaves the button disabled (`:5159-5163`).

**Accent.** With `browser.nova.enabled` (`true` and locked, `browser/app/profile/firefox.js:2304`), Firefox draws a violet accent that ends in orange in the browser's own UI. Glyph ends it in cyan, the Nova palette's cyan at the same step as the orange it replaces. `patches/ui/050-toolbar-gradient-cyan.patch` does the toolbar background (`toolkit/themes/shared/design-system/dist/tokens-shared.css:1078`: orange-10 and orange-70 become cyan-10 `#c3eef8` and cyan-70 `#034554`). `patches/ui/060-accent-cyan.patch` does the rest: the selected tab's border, the Firefox View button when open and the app menu's accent separator all draw `--tab-border-color-accent` (`browser/themes/shared/tabbrowser/tabs.css:1099`, `:3277`, `browser/themes/shared/customizableui/panelUI-shared.css:1823`), whose right end `--tab-border-color-selected-trailing` becomes cyan-30 `#4cc4e1` instead of orange-30 `#ff9565` (`browser/themes/shared/tabbrowser/tab.tokens.css:117`); the same end in the sidebar's tabs of an inactive window, the AI chatbot's promos and the text-selection callout; the border of onboarding screens and Spotlight dialogs, a hard-coded copy of the tab accent (`browser/components/aboutwelcome/content/aboutwelcome.css:1969`); and the theme previews in about:addons and the theme picker, which hard-code the old colours. The tab border and Firefox View rules apply only under `[theme-in-app]` (`tabs.css:1097`, `:3274`), which the System theme and the in-app Light and Dark themes set (`toolkit/modules/LightweightThemeConsumer.sys.mjs:330-332`, `:416`; `browser/themes/BuiltInThemeConfig.sys.mjs:29`, `:37`); add-on themes draw their own colours. `tests/runtime/accent_check.py` checks, in the browser window, the accent token, the selected tab, the Firefox View button, the menu separator and the toolbar gradient, and scans the window for other violet-to-orange gradients; the sidebar, chatbot, callout, onboarding and preview changes are checked only by the patch applying.

**Websites.** `layout.css.prefers-color-scheme.content-override` stays at Firefox's default, 2 (`modules/libpref/init/StaticPrefList.yaml:11545`), which takes the color scheme pages see from the browser's theme (`layout/style/PreferenceSheet.cpp:216-222`). With Dark, sites that offer a dark version use it. Fingerprinting Protection does not change what pages see here: `CSSPrefersColorScheme` is not among its default targets (`toolkit/components/resistfingerprinting/RFPTargetsDefault.inc`); resistFingerprinting, which the Strict switch turns on, reports light in stock Firefox (`dom/base/Document.cpp:22088-22091`). [`fingerprinting/rfp-keep-color-scheme.patch`](../patches/fingerprinting/rfp-keep-color-scheme.patch) turns off that one spoof, leaving resistFingerprinting's other protections on, so sites keep their dark version under Strict too: the decision accepts that this makes dark-mode users stand out a little. Checked in a page by `tests/runtime/colour_scheme_check.py`.

## Usability: Bookmarks toolbar

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `browser.toolbars.bookmarks.visibility` | `defaultPref` `always` | `newtab`: shown only on the new tab page | `browser/app/profile/firefox.js:3233-3237` |

**Why.** Starring a page saves it to the bookmarks toolbar (`browser.bookmarks.defaultLocation` defaults to `toolbar`, `browser/app/profile/firefox.js:1337`), so with Firefox's default a starred page is out of sight on every page but the new tab. Hiding the toolbar (Ctrl+Shift+B, or the toolbar's context menu) writes a user value that outranks this default (`browser/base/content/browser-places.js:1536-1542`).

**Restore Defaults.** Customize's Restore Defaults sets each toolbar to its area's default visibility, and for the bookmarks toolbar writes it into this pref (`browser/components/customizableui/CustomizableUI.sys.mjs:4752-4760`, `browser/base/content/browser.js:3084-3097`). Firefox writes that default out as `newtab` (`CustomizableUI.sys.mjs:443`); `patches/ui/030-restore-defaults-bookmarks-toolbar.patch` takes it from the default branch of this pref instead, so Restore Defaults keeps the toolbar shown.

## Usability: Picture-in-Picture

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `media.videocontrols.picture-in-picture.video-toggle.enabled` | `defaultPref` `false` | `true` (`all.js` has `false`; `firefox.js` overrides it for desktop) | `browser/app/profile/firefox.js:2700`, `modules/libpref/init/all.js:231` |

**What it hides.** The Picture-in-Picture button Firefox draws over a video when the pointer is on it (owner's decision of 2026-12-16). Both the actor that handles the button and the video controls that draw it show it only while this pref and `media.videocontrols.picture-in-picture.enabled` are both true (`toolkit/actors/PictureInPictureChild.sys.mjs:371-373`, `toolkit/content/widgets/videocontrols.js:2490-2495`, `:653-654`).

**What stays.** Picture-in-Picture itself. The video's right-click menu shows "Picture-in-Picture" when `media.videocontrols.picture-in-picture.enabled` is true and the video is not fullscreen and has loaded (`browser/base/content/nsContextMenu.sys.mjs:1143-1151`); that pref is not set by Glyph and stays `true` (`firefox.js:2697`). The menu item sends `MozTogglePictureInPicture` (`browser/actors/ContextMenuChild.sys.mjs:122-134`), which the launcher actor handles without reading the button's pref (`toolkit/actors/PictureInPictureChild.sys.mjs:169-183`).

**Turning it back on.** Settings > Tabs and browsing > Media > "Use Picture-in-Picture" is bound to this pref (`browser/components/preferences/config/tabs-browsing.mjs:570-582`, `:848-863`; label at `browser/locales/en-US/browser/preferences/preferences.ftl:855-857`), shown while `media.videocontrols.picture-in-picture.enabled` is true. Checking it writes a user value, which outranks this default. The Tabs and browsing section is the one Firefox 162 shows: `browser.settings-redesign.enabled` is `true` and locked (`firefox.js:3965`), which turns on every redesigned section (`browser/components/preferences/preferences.js:157-178`, `:493-507`). The button's own "Hide Picture-in-Picture toggle" menu item writes `false` as a user value the same way (`toolkit/components/pictureinpicture/PictureInPicture.sys.mjs:1779-1782`). With Glyph's default, "Use Picture-in-Picture" in Settings is unchecked, which also greys out its nested "Keep playing videos in Picture-in-Picture when switching tabs" option (`tabs-browsing.mjs:583-592`, `:853-862`; a nested control is disabled while its parent is unchecked, `toolkit/content/widgets/lit-utils.mjs:376-388`); Picture-in-Picture itself still works from the right-click menu (a second right-click on sites such as YouTube that show their own menu first) and with Ctrl+Shift+] on Windows and Linux or Cmd+Option+Shift+] on macOS (`browser/base/content/browser-sets.inc.xhtml:263-268`, `browser/locales/en-US/browser/browserSets.ftl:146-147`), which opens it without reading this pref (`PictureInPicture.sys.mjs:603-614`, `toolkit/actors/PictureInPictureChild.sys.mjs:187-190`, `:305-313`).

## Usability: First-run screen

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `browser.aboutwelcome.transitions` | `defaultPref` `false` | `true`: not defined in `firefox.js`; about:welcome reads it with `true` as the fallback | `browser/components/aboutwelcome/modules/AboutWelcomeDefaults.sys.mjs:45-48` |
| `intl.multilingual.aboutWelcome.languageMismatchEnabled` | `defaultPref` `false` | `true` in release and beta builds, `false` otherwise | `browser/app/profile/firefox.js:3204-3215` |
| `startup.homepage_welcome_url` | `about:welcome`, in Glyph's branding (`branding/glyph/pref/firefox-branding.js`), not `glyph.cfg` | `about:welcome` in the official branding, `""` in the unofficial one | `browser/branding/official/pref/firefox-branding.js:8`, `browser/branding/unofficial/pref/firefox-branding.js:8` |

**Why.** A new profile opens about:welcome, where [`ui/120-first-run-screens.patch`](../patches/ui/120-first-run-screens.patch) shows Glyph's four screens ([design](first-run.md)). Transitions are off so the screens change without animation. The language pack offer is off because on a system whose language is not Glyph's, about:welcome would ask addons.mozilla.org for language packs to offer, and Glyph ships English only. The screens themselves are written by the patch's module to the default branch of `browser.aboutwelcome.screens` (default `""`, `browser/app/profile/firefox.js:2289`), not by `glyph.cfg`.

### Only local messages reach the first-run inputs

| Preference | Glyph | Upstream | Verified at |
|---|---|---|---|
| `browser.newtabpage.activity-stream.asrouter.providers.cfr` | `lockPref` `"null"` | `{"id":"cfr","enabled":true,"type":"remote-settings","collection":"cfr","updateCycleInMs":3600000}`: messages from the Remote Settings collection `cfr` | `browser/app/profile/firefox.js:2125` |
| `browser.newtabpage.activity-stream.asrouter.providers.messaging-experiments` | `lockPref` `"null"` | `{"id":"messaging-experiments","enabled":true,"type":"remote-experiments","updateCycleInMs":3600000}`: messages from Nimbus | `browser/app/profile/firefox.js:2126` |

**Why** (issue #80). The screens' buttons write `messaging-system-action.glyph.firstrun.*` with `SET_PREF`, which [`ui/070-first-run-choices-module.patch`](../patches/ui/070-first-run-choices-module.patch) applies to the DNS and search suggestion prefs. Any messaging-system message can write the same prefs: `SET_PREF` renames a pref that is not on its allow list to `messaging-system-action.<name>` and writes it (`toolkit/components/messaging-system/lib/SpecialMessageActions.sys.mjs:493-505`), and an infobar runs its `impression_action` when it is shown, without a click (`browser/components/asrouter/modules/InfoBar.sys.mjs:372-408`). The two providers above are the ones that load messages from Mozilla. ASRouter keeps only provider prefs that parse to an object, so `"null"` removes the provider (`browser/components/asrouter/modules/ASRouterPreferences.sys.mjs:114-130`); it loads messages only from the providers it keeps (`browser/components/asrouter/modules/ASRouter.sys.mjs:879-884`) and drops the messages of one that went away (`:926-933`). Firefox's own test profiles set the same value (`testing/profiles/common/user.js:13-15`). A remote message also cannot unlock them: `SET_PREF` would write `messaging-system-action.browser.newtabpage…`, and the Remote Settings allow list refuses that branch (`toolkit/components/messaging-system/lib/MessagingSystemBlocklists.sys.mjs:126`).

**What still works.** Glyph's first-run screens are not ASRouter messages: about:welcome reads them from `browser.aboutwelcome.screens` and hands their actions to `SpecialMessageActions` itself (`browser/components/aboutwelcome/actors/AboutWelcomeParent.sys.mjs:262-263`). Glyph shows no What's New page (`startup.homepage_override_url` is `""` in `branding/glyph/pref/firefox-branding.js`). The local `onboarding` provider (`firefox.js:2124`, `OnboardingMessageProvider`) is unchanged. In Glyph the `cfr` provider showed nothing: on 2026-12-11 the live collection held one message, `INFOBAR_DEFAULT_AND_PIN_87`, whose targeting needs `browser.newtabpage.activity-stream.asrouter.userprefs.cfr.features`, which the `DisableFirefoxStudies` policy locks false (`browser/components/enterprisepolicies/Policies.sys.mjs:1297-1309`); and Nimbus is off (see [Studies](#privacy-telemetry-studies)).

**Connections.** ASRouter reads the `cfr` collection only for this provider (`ASRouter.sys.mjs:341-346`, `:597-598`). Firefox 162 ships no copy of it in `services/settings/dumps/main/`, so the first read downloads it (`services/settings/RemoteSettingsClient.sys.mjs:488-512`); with the provider removed, ASRouter no longer reads it. Not measured on the wire.

**Not locked: `browser.newtabpage.activity-stream.asrouter.providers.message-groups`** (`firefox.js:2123`). It loads group settings, never a message (`ASRouter.sys.mjs:1030-1048`, `:1076-1078`), so it cannot run `SET_PREF`. Its groups also hide local messages: a message is shown only if every group it names that is loaded is enabled (`:974-978`), and a group with `userPreferences` is enabled only if one of those prefs is true (`:1008-1018`). The live collection's `cfr`, `eco` and `win10-eos-sync` groups name `…userprefs.cfr.features`, which Glyph's policy locks false, and local onboarding messages use them (`browser/components/asrouter/modules/OnboardingMessageProvider.sys.mjs:71`, `:479`, `:2482`, `:2881`, `:2882`). Removing the provider would drop that gating. The owner chose to leave it on (2026-12-11, `docs/DECISIONS.md`, First-run screen; issue #80). It never shows in ASRouter's provider list: ASRouter drops it once the groups are loaded (`ASRouter.sys.mjs:1071-1095`), as upstream.

Checked by `tests/runtime/remote_messages_check.py`: with a message placed in the `cfr` collection's local database, the message is not loaded and its `SET_PREF` is not delivered, about:welcome's `SET_PREF` still applies, and with the `cfr` pref unlocked and set back to Firefox's value the same message is delivered.

## Mozilla account and Sync

Sync needs a Mozilla account; `identity.fxaccounts.enabled` locked false (see [Mozilla account](#mozilla-account)) removes both.

## Needs a patch or later track

| Decision | Why preferences cannot do it | What is needed |
|---|---|---|
| Philosophy: per-site shield that lowers or raises protection | New UI | In progress ([design](shield.md)). The shield is Glyph's section in the trust panel, the panel the address bar opens in Firefox 162. Done: "Report broken site" hidden ([Report broken site](#report-broken-site-hidden)). Done: the section and its uBlock Origin row, [`ui/090-shield-section.patch`](../patches/ui/090-shield-section.patch); in private windows the per-site fingerprinting switches are hidden, with a note. Done: the "Stricter fingerprinting protection" switch, [`ui/100-shield-stricter.patch`](../patches/ui/100-shield-stricter.patch). Its module, `GlyphShield.sys.mjs`, keeps Glyph's list of sites in `glyph.shield.stricterSites` and writes two entries per site into `privacy.fingerprintingProtection.granularOverrides` (`modules/libpref/init/all.js:795`, default empty): `+AllTargets` for the site's first-party contexts, and for every context under it (`thirdPartyDomain` `*`). Entries it did not write stay; `glyph.shield.stricterWritten` records the ones it did. Firefox checks each entry against a schema and drops one that fails (`toolkit/components/resistfingerprinting/FingerprintingWebCompatService.sys.mjs:29-55`, `:209-215`); in 161 that check accepted everything, in 162 it is real. Its domain pattern (`:24-25`) accepts the `thirdPartyDomain` `*` entry and top-level parts of 2 to 63 letters or `xn--`, so both entries pass for such a site; a site outside the pattern (an underscore, for example) is refused and gets no switch ([design](shield.md), section 3.1). Pages without a base domain, such as an IP address, get no entry and no switch: Firefox finds no override for them (`nsRFPService.cpp:3042-3046`). The switch is also hidden while the site is on Firefox's allow list, while `privacy.resistFingerprinting` is on (Strict mode), while `glyph.shield.stricterSites` or `granularOverrides` is locked, while `granularOverrides` or `privacy.baselineFingerprintingProtection.granularOverrides` (`all.js:803`), which Firefox reads first, is not a JSON array, and in private windows, where nothing is written. Switching closes the panel and reloads the tab. Checked by `tests/runtime/shield_check.py`. Done: Strict mode in the shield, [`ui/110-shield-strict.patch`](../patches/ui/110-shield-strict.patch): while Strict mode is on, a "Strict mode is on" line with a Settings button that opens Strict mode's card, a line under Firefox's tracking protection switch saying it unblocks trackers but leaves resisting fingerprinting on, and the "Resist fingerprinting on this site" switch, which adds the site and its subdomains to Strict mode's exceptions or removes them (see the Strict switch row). Checked by `tests/runtime/shield_check.py`. Not planned: an address bar icon state for these exceptions (design, section 3.2); the shield icon stays as Firefox has it, by the owner's choice on 2026-12-11. |
| Philosophy: Strict switch that adds resistFingerprinting | New UI | In progress ([design](strict-switch.md)). Done: the module behind the switch, [`ui/040-strict-mode-module.patch`](../patches/ui/040-strict-mode-module.patch). `GlyphStrict.enable()` turns on Firefox's Strict tracking protection category and `privacy.resistFingerprinting` together, recording in `glyph.strict.saved` what each pref it changes was before; while Strict is on it turns on letterboxing only if `glyph.strict.letterboxing` is true (off by default) and copies `glyph.strict.exemptedDomains` into `privacy.resistFingerprinting.exemptedDomains`. Turning Strict off undoes only what Strict set: each pref still as Strict left it gets its earlier value back (Custom tracking protection comes back as it was), prefs the user changed stay, and with Strict off the module writes nothing. Picking another tracking protection level in Settings turns Strict off and keeps that level. Checked by [tests/runtime/strict.md](../tests/runtime/strict.md) and `tests/runtime/strict_check.py`, across restarts. Done: the Settings card, [`ui/080-strict-mode-settings.patch`](../patches/ui/080-strict-mode-settings.patch), after Enhanced Tracking Protection's card in Privacy & Security: the switch, its cost, the "Letterbox pages" checkbox and Firefox's reload hint. Under a policy that locks the tracking protection level, or with the category or `privacy.resistFingerprinting` locked, the switch cannot turn Strict on, says why in its description and shows a message with a "View policies" button; while Strict is on it can still turn it off unless `privacy.resistFingerprinting` is locked. Any `Cookies` policy, or an `EnableTrackingProtection` policy without a category, sets the level to Custom, which turns Strict off at the next start, as it does Firefox's own Strict level. Its strings are in Glyph's own Fluent file, `browser/glyph/strict.ftl`. Checked by `tests/runtime/strict_settings_check.py`, with a real policy, locks, accessible names and the keyboard. Done: the exception list in the same card, [`ui/085-strict-mode-exceptions.patch`](../patches/ui/085-strict-mode-exceptions.patch): the sites in `glyph.strict.exemptedDomains`, one row for a site and its subdomains (`site` and `*.site`), each with a remove button, and "Remove all". It changes only Glyph's list; while Strict is on the module copies it into Firefox's pref. It is disabled, saying why, when the card is, or when `glyph.strict.exemptedDomains` or `privacy.resistFingerprinting.exemptedDomains` is locked. Sites cannot be added there. Checked by the same test. Done: the shield, [`ui/110-shield-strict.patch`](../patches/ui/110-shield-strict.patch), where sites are added: while Strict is on, its "Resist fingerprinting on this site" switch, off, adds the page's base domain as `site` and `*.site` to `glyph.strict.exemptedDomains`, and on removes both, keeping other entries; the tab reloads. It is hidden in private windows, where nothing is written, on pages that are not http or https or have no base domain (an IP address), and while `glyph.strict.exemptedDomains` or `privacy.resistFingerprinting.exemptedDomains` is locked. Checked by `tests/runtime/shield_check.py`. Still needed: the compatibility pass with Strict on (design, section 6, PR 6). |
| Security: updates with Glyph's own key and feed | The update URL is not a preference since Firefox 70 (`browser/app/profile/firefox.js:164`); the signing key is compiled in. | Done on the build side ([Updates](#security-updates)), gated on the owner's certificates in `keys/update/`. Still to come: the `glyph-updates` feed and the release workflow that makes, signs and publishes MARs. |
| Privacy: crash reports stay local, with a button to copy one for a GitHub issue | The crash reporter client and `about:crashes` submit to the URL compiled into `application.ini` (`build/application.ini.in:50`). | Build with an empty `MOZ_CRASHREPORTER_URL` or patch out submission in the client and in `about:crashes`, then add the copy button. Note that `build/mozconfig` currently has `--disable-crashreporter`, which stops crash dumps being written at all; that would conflict with "crash reports stay local". |
| Privacy: DNS provider chosen at first run | First-run UI | In progress ([design](first-run.md)). Done: the module that applies the screens' choices, [`ui/070-first-run-choices-module.patch`](../patches/ui/070-first-run-choices-module.patch): it sets `network.trr.mode` and `network.trr.uri` from the screens' input prefs, accepting only known values. Checked by [tests/runtime/firstrun.md](../tests/runtime/firstrun.md). Done: the screens in about:welcome, [`ui/120-first-run-screens.patch`](../patches/ui/120-first-run-screens.patch), with `startup.homepage_welcome_url` set to `about:welcome` in Glyph's branding and `browser.aboutwelcome.transitions` and `intl.multilingual.aboutWelcome.languageMismatchEnabled` false in `glyph.cfg`; checked by `tests/runtime/firstrun_screens_check.py`. Done: detection of filtering networks, [`ui/140-dns-filtering-detection.patch`](../patches/ui/140-dns-filtering-detection.patch) (see Privacy: DNS), which the "Encrypted, except on networks that filter" choice describes; checked by `tests/runtime/dns_filtering_check.py`. |
| Background connections: search suggestions first-run toggle | First-run UI | Done: the same module sets `browser.search.suggest.enabled` from the screens' input pref, and the first-run screens' last screen is the toggle ([`ui/120-first-run-screens.patch`](../patches/ui/120-first-run-screens.patch)). |
| Default search: DuckDuckGo | Works as a policy. DuckDuckGo receives Firefox's partner code `ffab` from the built-in search configuration (`search-config-v2.json:757-768`). | Decide whether Glyph should send Firefox's partner code; changing it needs a search configuration patch. |

## How the files get installed (later track)

`scripts/apply.sh` does the wiring at build time (it generates `glyph/moz.build` in the Firefox source and adds the files to `browser/installer/package-manifest.in`); this section records how Firefox 161 loads them.

**Autoconfig (`glyph.cfg`).**

1. Ship a defaults file in `defaults/pref/` of the installation (Glyph's is `defaults/pref/glyph-autoconfig.js`, packed into `omni.ja`) containing:

   ```js
   pref("general.config.filename", "glyph.cfg");
   pref("general.config.obscure_value", 0);
   pref("general.config.sandbox_enabled", true);
   ```

2. Ship `glyph.cfg` in the installation directory (the GRE directory, next to the executable; on macOS, `Contents/Resources`).

Firefox reads `general.config.filename` from the default branch (`extensions/pref/autoconfig/src/nsReadConfig.cpp:158`) and clears any user value first, so a profile cannot redirect it (`nsReadConfig.cpp:131-135`, `:165-167`). It loads the file from the GRE directory (`nsReadConfig.cpp:252`). `general.config.obscure_value` defaults to 13 (`modules/libpref/init/all.js:69`), which would make Firefox subtract 13 from every byte (`nsReadConfig.cpp:297-299`), so it must be set to 0 for a plain-text file. The first line of the file is skipped (`nsReadConfig.cpp:203` passes `isEncoded` = true, used as `skipFirstLine` in `extensions/pref/autoconfig/src/nsJSConfigTriggers.cpp:96`), which is why `glyph.cfg` starts with a comment. Firefox runs the file in a sandbox that offers only the preference functions on the beta and release update channels (`nsReadConfig.cpp:152-156`); Glyph builds on the default channel until the updater gate opens (then release), so `glyph-autoconfig.js` turns the sandbox on explicitly either way. `glyph.cfg` uses only `defaultPref` and `lockPref`, which the sandbox offers.

**Policies (`policies.json`).** Ship it as `distribution/policies.json` in the installation directory (`XREAppDist`, read at `toolkit/components/enterprisepolicies/EnterprisePoliciesParent.sys.mjs:791-793`). On Linux builds with system policies enabled, `/etc/<app>/policies/policies.json` takes precedence (`EnterprisePoliciesParent.sys.mjs:772-780`).

When any policy is active, Firefox's settings page shows the "Your browser is being managed by your organization" notice (`browser/components/preferences/preferences.js:1176-1181`). Removing that notice for Glyph would need a small patch.

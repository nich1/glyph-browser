# LibreWolf audit for Glyph

Spike S4 from [PLAN.md](PLAN.md): every patch, preference and policy LibreWolf ships, sorted into **take**, **adapt** or **skip** against [DECISIONS.md](DECISIONS.md). Where the decisions don't settle a question, the row says **needs owner decision**. Nothing here changes a decision.

## 1. Summary

**Audited:** LibreWolf `161.0.1-1`, tag `161.0.1-1` of https://codeberg.org/librewolf/source, commit `20ab89daf0db65407314a4da4f3d02b92f983864` (2 Dec 2026). Its `Makefile` pins `VERSION = 161.0.1`, the same Firefox release Glyph pins, so no version gap. Settings come from the `settings/` folder of that commit, which `scripts/patch.sh` copies into the build. The separate https://codeberg.org/librewolf/settings repository is stale (last commit `590dd1c`, 18 Aug 2026) and differs in about 100 lines; it is not what 161.0.1-1 ships, so it is not audited here. Firefox defaults were read from the Firefox 161.0.1 release source (`browser/config/version.txt` = 161.0.1).

**Counts**

| | take | adapt | skip | needs owner decision | total |
|---|---|---|---|---|---|
| Patches (`assets/patches.txt`) | 10 | 19 | 31 | 2 | 62 |
| Preferences (`settings/librewolf.cfg` entries) | 200 | 39 | 146 | 40 | 425 (423 pref calls plus 2 `clearPref`; 421 distinct prefs set and 2 cleared) |
| Policies (`settings/distribution/policies.json`) | 12 | 4 | 4 | 3 | 23 |

Of the 425 pref entries, 18 are marked **BREAKS SITES**. Four prefs are gone in 161. All 62 patches apply to Firefox 161.0.1 (tested with GNU patch 2.7.6 in order; three apply with line offsets only, no fuzz). The 29 patches marked take or adapt also apply on their own, without the skipped ones.

**The 10 findings that matter most for Glyph**

1. **The breakage the owner hit comes from defaults Glyph has already decided against.** Spotify and Netflix fail because DRM is off by policy, though not locked (`EncryptedMediaExtensions: {Enabled: false}` has no `Locked` key, `Policies.sys.mjs:1736-1745`, so the user can turn it back on in Settings; `media.eme.enabled=false`, `media.gmp-widevinecdm.enabled=false`), governed by *Usability / DRM*. The rest is a stack of strict defaults:
   - `privacy.resistFingerprinting=true`: UTC time zone, spoofed window sizes and canvas prompts, and a common cause of failed bot checks such as Cloudflare Turnstile (*Privacy / Fingerprinting*).
   - Strict ETP, `browser.contentblocking.category="strict"` (*Philosophy*).
   - Clear on exit, `privacy.sanitize.sanitizeOnShutdown=true`: with Firefox's `privacy.clearOnShutdown_v2.cookiesAndStorage=true` (firefox.js:1354), you are logged out of Claude and every other site on each restart (*Privacy / Cookies*).
   - Autoplay fully blocked, `media.autoplay.default=5` (*Philosophy*).

   All of these are skipped; section 3 marks every one as **BREAKS SITES**. HTTPS-Only mode, set by policy, is a further source of friction and is owner decision 6.
2. **WebGL is click-to-play, and the prompt is hidden.** `webgl-permission.patch` blocks WebGL on every site until allowed. `lw-staticprefs.patch` defaults `librewolf.webgl.prompt=true` and `librewolf.webgl.prompt.hide=true`, so the page just fails with "WebGL is currently disabled" and a small address-bar icon. This silently breaks maps, 3D viewers, games and some web apps. Skip (*Philosophy*).
3. **uBlock Origin is not bundled. It is downloaded from addons.mozilla.org at first launch**, and its filter-list catalogue comes from LibreWolf's server (details in section 5). Glyph should ship the pinned XPI in the build and turn on the phishing list through policy, so nothing depends on a vendor server (*Privacy / Ad and tracker blocking*).
4. **Telemetry removal is a set: one patch plus two `sed` steps.** Take `disable-data-reporting-at-compile-time.patch` and `remove-pingsender.patch` together with the `patch.sh` steps that fix the `glean-core` cargo checksums and set `follows_collection_enabled: true` in every `*.yaml` metrics file. Without the checksum step the build fails. LibreWolf also builds with `--disable-crashreporter`. Glyph must not copy that, because it keeps crash reports locally (*Privacy / Telemetry*).
5. **`rs-blocker.patch` is the main control over background connections.** It allowlists Remote Settings collections: some may download, some may only load from the bundled dump. Adapt the two lists (`librewolf.services.settings.allowedCollections*`) to Glyph's Keep list (*Background connections / Keep*).
6. **DRM host verification.** `moz-official.patch` turns off the Widevine CDM host-file verification that `MOZILLA_OFFICIAL` builds do (`dom/media/gmp/ChromiumCDMAdapter.cpp`, `media/gmp-clearkey/0.1/gmp-clearkey.cpp`). Glyph's build is in the same position without VMP signing, so this matters for S2. Expect Widevine to work but possibly at reduced Netflix resolution. Also note that Firefox 161 already ships "ask before DRM" on Linux (`media.eme.enabled` is false there, and the first EME site gets a prompt). Using that on all platforms may be simpler than LibreWolf's per-site permission patches (*Usability / DRM*).
7. **What LibreWolf reaches on the network that Glyph must not copy:** BeaconDB for geolocation (`geo.provider.network.url`; Glyph uses OS location), `librewolf.dev` for uBO's list catalogue, `update.librewolf.net` (`updater.patch`), the AMO download of uBO, and at build time `https://librewolf.dev/mirror/firefox-l10n` (`patch.sh`). It also **turns off** things Glyph keeps: the captive portal check (`network.captive-portal-service.enabled=false`) and DoH (`network.trr.mode=5`). Glyph wants mode 2 with Quad9 (*Privacy / DNS*).
8. **Security weakenings to avoid.** `autoconfig-pref.patch` removes Firefox's protection that clears user-set `general.config.filename` and `autoadmin.*` before autoconfig runs, so a `user.js` could point autoconfig at a remote URL. `mozconfig.new` sets `MOZ_REQUIRE_SIGNING=` (empty), so unsigned extensions can be enabled. `extensions.webextensions.restrictedDomains=""` lets extensions run on Mozilla's own sites. Skip all three.
9. **Patches that keep the rebranded browser compatible are worth taking:** `firefox-in-UA.patch` (sites see "Firefox"), `vendor-name.patch` (extensions see Firefox/Mozilla), `windows-theming-bug.patch` (a renamed `.exe` otherwise breaks Windows titlebar styling), `limit-access.patch` (web pages can't probe `chrome://branding` to tell Glyph apart), `fpp-canvas-fix.patch` (fixes FPP canvas randomisation, which Glyph relies on).
10. **AI features are the biggest gap in DECISIONS.md.** LibreWolf blocks every AI and ML feature: the `AIControls` policy, 18 prefs, `remove-openai.patch`, `link-preview.patch` and `sidebar.main.tools`. Some of these reach the network (chatbot providers, Smart Window web search, model downloads). Glyph has no decision on them, so they are all marked **needs owner decision**.

**Needs owner decision** (each is one question; the rows in sections 2 to 4 point here):

1. **AI features:** the `AIControls` policy, `browser.ml.*`, `browser.smartwindow.*`, `browser.ai.control.*`, `remove-openai.patch`, `link-preview.patch`, `sidebar.main.tools`.
2. **Built-in password manager and form autofill:** LibreWolf turns them off (`signon.rememberSignons`, `extensions.formautofill.*`). Off makes first-run logins harder.
3. **Locales and language packs:** LibreWolf ships every locale and blocks language packs (`ExtensionSettings` "*" `allowed_types`, `intl.multilingual.downloadEnabled`). Glyph hasn't decided how it ships languages, and language packs are AMO extensions.
4. **Which Quad9 endpoint is "Quad9":** `dns.quad9.net` (blocks malware) or `dns10.quad9.net` (unfiltered, LibreWolf's choice).
5. **Query stripping:** on by default, or only in Strict (`privacy.query_stripping.*`)?
6. **HTTPS-Only mode** (policy `HttpsOnlyMode: "enabled"`): Firefox 161 already defaults to HTTPS-First (`dom.security.https_first=true`, StaticPrefList.yaml:5232). HTTPS-Only puts an interstitial in front of every HTTP-only site.
7. **Widevine source:** Firefox 161 may fetch Widevine through Google's Chromium updater (`media.gmp-widevinecdm.allow-chromium-update=true`, firefox.js:2634). LibreWolf stops that. Which sources may Glyph use?
8. **Connectivity service** (`network.connectivity-service.enabled`): it probes a Mozilla endpoint and isn't on the Keep list, but DNS fallback and network-change detection use it.
9. **Windows maintenance service** (`app.update.service.enabled`): silent updates without UAC, but it only trusts signed updater binaries, and code signing is "later".
10. **Default-browser prompt** (policy `DontCheckDefaultBrowser`): DECISIONS.md doesn't say whether Glyph asks to be the default browser.

**How to read the tables.** *Decision* names the DECISIONS.md section and item, e.g. "Privacy / Telemetry"; "none" means no decision covers it and the verdict is a recommendation. In the LibreWolf column, `locked` is `lockPref` (the user can't change it), `user` is `pref()` (rewritten into the user value on every start) and a bare value is `defaultPref`. Firefox defaults cite the file and line in the 161.0.1 source. Where a pref has no default entry, the table says where it is read.

## 2. Patches

All 62 entries of `assets/patches.txt`, in that order. "Applies to 161" was tested by applying the whole series in order to the 161.0.1 files (GNU patch 2.7.6), and then the take/adapt subset on its own. Paths are relative to `patches/`.

| Patch | What it does | Verdict | Decision | Applies to 161.0.1 |
|---|---|---|---|---|
| `about-librewolf.patch` | Adds the `about:librewolf` page (`docshell/base/nsAboutRedirector.cpp`, `toolkit/content/jar.mn`). | skip | Foundation / Name and licence | yes; its `+++` path has a typo (`dochsell/`), GNU patch uses the `---` path |
| `add-ku-language.patch` | Adds Kurdish to `browser/locales/shipped-locales`. | skip | needs owner decision 3 (locales) | yes |
| `add-mojeek.patch` | Registers the Mojeek search icon dump. | skip | Privacy / Default search | yes |
| `always-fetch-latest-toolchain-artifact.patch` | `mach artifact toolchain` fetches toolchains from the latest mozilla-central decision task instead of the pinned one. | skip | Foundation / Build (pinned, reproducible CI builds) | yes |
| `autoconfig-pref.patch` | Removes Firefox's clearing of user-set `general.config.filename` / `autoadmin.*` before autoconfig runs, to allow a `librewolf.overrides.cfg`. Security weakening. | skip | none | yes |
| `autoconfig-setEnv.patch` | Adds `setEnv()` to the autoconfig sandbox; LibreWolf uses it to set `MOZ_CRASHREPORTER_DISABLE` and `MOZ_GFX_CRASH_MOZ_CRASH`. | skip | Privacy / Telemetry (Glyph keeps local crash reports) | yes |
| `canvas-permission.patch` | Shows the canvas-extraction prompt under FPP when the `CanvasImageExtractionPrompt` target is set, without RFP. | skip | Privacy / Fingerprinting (FPP randomises canvas; prompts belong to Strict) | yes |
| `clear-alt-svc.patch` | Clears Alt-Svc mappings at shutdown when the cache is cleared on shutdown. | take | Privacy / Cookies (only active if the user turns on clearing) | yes |
| `container-tab.patch` | Ctrl+Alt+T opens a tab in the current container; settings open in the default container. | skip | none | yes |
| `custom-ubo-assets-bootstrap-location.patch` | Injects `adminSettings.assetsBootstrapLocation` from a pref into uBO's managed storage (`ext-storage.js`), so uBO loads its list catalogue from LibreWolf's server. | skip | Privacy / Ad and tracker blocking; use the `3rdparty` policy instead (section 5) | yes |
| `dbus-name.patch` | Linux D-Bus remoting names `org.mozilla.*` → `io.gitlab.*`. | adapt | Foundation / Name and licence; needed if Glyph ships a Flatpak, whose bus names must match the app ID | yes |
| `delete-cookie-permission.patch` | Profile migration that deletes old `cookie` permissions. | skip | none (LibreWolf history) | yes |
| `devtools-bypass.patch` | Prefs to force-detach the debugger and drop console API messages (anti-anti-devtools). | skip | none | yes |
| `disable-data-reporting-at-compile-time.patch` | Compiles out Health Report, Normandy, Glean upload, Telemetry recording, mach telemetry. | take | Privacy / Telemetry; needs the `glean-core` checksum and `follows_collection_enabled` seds from `scripts/patch.sh` | yes |
| `display-version.patch` | Uses the display version (`161.0.1-1`) in the Windows `.rc` file and release-notes URL; shows release notes in all locales. | adapt | Security / Updates (Glyph's versioning and update prompt) | yes |
| `eme-migrator.patch` | Profile migration that re-enables GMP updates for users who had EME on. | skip | none (LibreWolf history) | yes |
| `eme-permission.patch` | Per-site EME permission prompt (reuses the GeckoView `media-key-system-access` request); a blocked site sees "not installed". | adapt | Usability / DRM ("asks on the first site that needs it"); alternative is Firefox's own Linux behaviour on all platforms | yes |
| `extensions-setUninstallURL.patch` | `runtime.setUninstallURL` becomes a no-op (extensions can't open a page after uninstall). | take | Usability / Extensions; privacy hardening that breaks nothing | yes |
| `firefox-in-UA.patch` | `MOZ_APP_UA_NAME` defaults to "Firefox". | take | Philosophy | yes |
| `fpp-canvas-fix.patch` | Applies canvas/WebGL randomisation on every path when `EfficientRandomize` is set. In stock 161, `getImageData`, `readPixels` and `getBufferSubData` add no noise under `EfficientRandomize` (`dom/canvas/CanvasUtils.cpp:385-389`). Taking it adds pixel noise to readback in every window, since Glyph's fingerprinting protection is on everywhere: a web-compatibility change for canvas editors that needs an M2 compatibility test before release. | take | Privacy / Fingerprinting | yes |
| `include-policy-deletion.patch` | Lets the updater replace `distribution/policies.json` (`config/createprecomplete.py`). On macOS the precomplete paths are rebased to the bundle root (`createprecomplete.py:56-58`), so the patch's `!= "distribution/policies.json"` check misses `Contents/Resources/distribution/policies.json`; extend the check for macOS. | adapt | Security / Updates | yes |
| `jit-permission.patch` | Per-site JIT toggle in the identity/trust panel, default from `librewolf.jit.enabled-by-default`. | skip | Security / JIT (on everywhere for v1; revisit for the v2 hardened mode) | yes |
| `letterboxing-restore.patch` | Fixes RFP letterboxing after session restore. | take | Privacy / Fingerprinting (Strict switch) | yes |
| `limit-access.patch` | Blocks web content from loading `chrome://branding/` assets (from Tor Browser). | take | Privacy / Fingerprinting | yes |
| `link-preview.patch` | Keeps link-preview settings reachable when AI controls are blocked. | **needs owner decision** | owner decision 1 (AI) | yes (offset 1 line) |
| `lw-dir.patch` | Packages `librewolf.cfg`, `distribution/policies.json`, `defaults/pref/local-settings.js` from a `lw/` folder. | adapt | Foundation / Base (`settings/glyph.cfg`, `settings/policies.json`) | yes |
| `lw-nova-tweaks.patch` | Optional square-corner CSS. | skip | none | yes (offset 1 line) |
| `lw-permissions.patch` | Wires the canvas/EME/JIT/WebGL permissions into settings, prompts and the address bar. | adapt | Usability / DRM; keep only the EME parts | yes |
| `lw-staticprefs.patch` | Adds `librewolf.*` static prefs (JIT default on, WebGL prompt on and hidden). | skip | Philosophy (only serves skipped JIT/WebGL patches) | yes |
| `moz-configure.patch` | Vendor "LibreWolf", app basename. | adapt | Foundation / Name and licence | yes |
| `moz-official.patch` | With `MOZILLA_OFFICIAL`: keeps dev helpers behind a pref, and disables CDM host-file verification for Widevine and ClearKey. | adapt | Usability / DRM; take the CDM part, check against S2 | yes |
| `mozilla-dirs.patch` | Own system/user data and extension dirs, but keeps Mozilla's native-messaging manifest paths. | adapt | Foundation / Name and licence; keeping native-messaging paths keeps password-manager extensions working | yes |
| `msix.patch` | Microsoft Store MSIX packaging changes. | skip | none (no Store plan) | yes |
| `mullvad-dns-migration.patch` | Notification that Mullvad DoH is being discontinued. | skip | none (LibreWolf history) | yes |
| `pip-hide-ui.patch` | Picture-in-picture button for background playback. | skip | none | yes |
| `profile-directory.patch` | Sets `autoadmin.global_config_url` to an XDG `librewolf.overrides.cfg`. | skip | none (depends on `autoconfig-pref.patch`) | yes |
| `ui-patches/add-translate-page-context-menu.patch` | "Translate page" in the context menu. | skip | none | yes |
| `ui-patches/allow-disabling-updater.patch` | Settings UI to turn off the built-in updater. | skip | Security / Updates | yes |
| `ui-patches/allow-cookies-for-site.patch` | Per-site "keep data on exit" toggle in the identity/trust panel. | skip | Privacy / Cookies (clearing on exit is off by default; revisit with the M3 shield) | yes |
| `ui-patches/eme-enable.patch` | Turns on GMP updates when the user enables Widevine from the DRM prompt. | adapt | Usability / DRM; Background connections / Only when needed | yes |
| `ui-patches/hide-refresh-troubleshoot.patch` | Removes "Refresh" from the troubleshoot-mode dialog. | skip | none | yes |
| `ui-patches/identity-block.patch` | Red border on the insecure-site indicator. | skip | none | yes |
| `ui-patches/lw-logo-devtools.patch` | Replaces the Firefox logo in `about:debugging`. | adapt | Foundation / Name and licence | yes |
| `ui-patches/newtab-wordmark-css.patch` | Resizes the LibreWolf wordmark on new tab / private browsing. | skip | none (depends on Glyph's wordmark) | yes |
| `ui-patches/pref-naming.patch` | DRM "Learn more" → "Why we disable it"; "What's new" → "Visit the repositories". | skip | Usability / DRM | yes |
| `ui-patches/remove-branding.patch` | Removes Firefox mascot illustrations (about:logins, AI tab, sidebar, Firefox View). | adapt | Foundation / Name and licence | yes |
| `ui-patches/settings-redesign.patch` | 1,046 lines: removes Mozilla/Sync/support/Safe Browsing UI and adds LibreWolf toggles (RFP, WebGL, JIT, IPv6, etc.). | adapt | Usability / Sync; Security / Safe Browsing; Foundation / Name and licence; drop the LibreWolf-only toggles | yes (line offsets) |
| `ui-patches/trustpanel.patch` | CSS that hides the ETP description card in the trust panel. | skip | Philosophy (Glyph's M3 shield extends this panel) | yes |
| `ui-patches/wallpapers.patch` | New-tab wallpapers are fetched only if `librewolf.externalWallpapers.enabled`. | take | Background connections / Keep (wallpaper CDN isn't on it) | yes |
| `remote-debugging-package-name.patch` | Names IronFox in remote debugging. | skip | none | yes |
| `remove-language-packs.patch` | Uninstalls all language packs at startup. | skip | owner decision 3 (locales); conflicts with Usability / Extensions | yes |
| `remove-openai.patch` | Removes the OpenAI ML backend (with `rm` of `OpenAIPipeline.mjs` and `vendor/openai/` in `patch.sh`). | **needs owner decision** | owner decision 1 (AI) | yes |
| `remove-pingsender.patch` | Removes the `pingsender` binary from builds and installers. | take | Privacy / Telemetry | yes |
| `rs-blocker.patch` | Remote Settings allowlist: collections allowed online vs only from the bundled dump. | adapt | Background connections / Keep | yes |
| `shortcut.patch` | Windows: creates the taskbar shortcut that onboarding normally creates. | adapt | Foundation / Platforms (needed when onboarding is skipped) | yes |
| `temp-macos-fix.patch` | Drops the macOS `Assets.car` ("liquid glass") icon. | adapt | Foundation / Name and licence (until Glyph has its own `Assets.car`) | yes |
| `updater.patch` | Update URL `https://update.librewolf.net/%BUILD_TARGET%/%CHANNEL%/update.xml`. | adapt | Security / Updates (Glyph's feed; see S3) | yes |
| `vendor-name.patch` | `runtime.getBrowserInfo()` reports Firefox/Mozilla (toggle by pref); `--version` omits the vendor. Rename its `librewolf.getBrowserInfo.setToFirefoxDefaults` pref to a `glyph.*` name. | adapt | Usability / Extensions | yes |
| `webgl-permission.patch` | Per-site WebGL permission; blocks WebGL until allowed. | skip | Philosophy; **breaks sites** (finding 2) | yes |
| `windows-theming-bug.patch` | Renamed Windows app manifest so Windows doesn't treat the renamed `.exe` as legacy. It hard-codes `browser/app/librewolf.exe.manifest` with LibreWolf's names and deletes `firefox.exe.manifest`; `config/create_rc.py:316` looks for `<binary>.manifest`, so Glyph needs its own `glyph.exe.manifest` or the bug comes back. | adapt | Foundation / Platforms | yes |
| `window-round.patch` | Fixes RFP window-size rounding on GTK. | take | Privacy / Fingerprinting (Strict switch) | yes |
| `xdg-dir.patch` | Legacy-compatible XDG profile paths for LibreWolf's old `~/.librewolf`. | skip | none (Glyph starts fresh) | yes |

Dependencies to keep in mind when cherry-picking: `lw-permissions.patch` and `settings-redesign.patch` reference prefs and permissions from the skipped JIT/WebGL/canvas patches. They apply without them, but must be trimmed or they show settings for features that don't exist.

## 3. Preferences

Every entry of `settings/librewolf.cfg`, grouped by area. LibreWolf also calls `setEnv("MOZ_GFX_CRASH_MOZ_CRASH", 1)` and `setEnv("MOZ_CRASHREPORTER_DISABLE", 1)` near line 950 (skip: Glyph keeps local crash reports), and installs `defaults/pref/local-settings.js` (`general.config.filename="librewolf.cfg"`, `general.config.obscure_value=0`, `general.config.sandbox_enabled=true`; adapt for `glyph.cfg`).

**Gone in 161:** `browser.ml.onnxNativeAvailabilityReported`, `network.gio.supported-protocols`, `browser.startup.windowsLaunchOnLogin.disableLaunchOnLoginPrompt`, `extensions.ui.mlmodel.hidden`.

### Telemetry, studies, crash reports, connectivity

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `toolkit.telemetry.unified` (885) | locked `false` | `true` (modules/libpref/init/all.js:525) | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `toolkit.telemetry.enabled` (886) | locked `false` | unset; read in modules/libpref/Preferences.cpp | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `toolkit.telemetry.server` (887) | locked `"data:,"` | `"https://incoming.telemetry.mozilla.org"` (modules/libpref/init/all.js:521) | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `toolkit.telemetry.archive.enabled` (888) | locked `false` | `true` (browser/app/profile/firefox.js:2683) | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `toolkit.telemetry.newProfilePing.enabled` (889) | locked `false` | `true` (browser/app/profile/firefox.js:2693) | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `toolkit.telemetry.firstShutdownPing.enabled` (890) | locked `false` | `true` (browser/app/profile/firefox.js:2691) | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `toolkit.telemetry.shutdownPingSender.enabled` (891) | locked `false` | `true` (browser/app/profile/firefox.js:2685) | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `toolkit.telemetry.bhrPing.enabled` (892) | locked `false` | `true` (browser/app/profile/firefox.js:2695) | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `toolkit.telemetry.cachedClientID` (893) | locked `"c0ffeec0-ffee-c0ff-eec0-ffeec0ffeec0"` | unset; read in modules/libpref/Preferences.cpp | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `toolkit.telemetry.cachedProfileGroupID` (894) | locked `"6b63fbca-5f99-4a37-b55f-d4e4a2d3ca51"` | unset; read in browser/components/profiles/SelectableProfileService.sys.mjs | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `toolkit.telemetry.previousBuildID` (895) | locked `""` | unset; read in modules/libpref/Preferences.cpp | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `toolkit.telemetry.server_owner` (896) | locked `""` | `"Mozilla"` (modules/libpref/init/all.js:523) | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `datareporting.healthreport.uploadEnabled` (897) | locked `false` | `false` (modules/libpref/init/StaticPrefList.yaml:2571); `true` (modules/libpref/init/all.js:3739) [#ifdef MOZ_SERVICES_HEALTHREPORT / #if !] | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `datareporting.policy.dataSubmissionEnabled` (898) | locked `false` | `true` (modules/libpref/init/all.js:3723) [#ifdef MOZ_DATA_REPORTING] | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `app.normandy.enabled` (900) | locked `false` | `true` (browser/app/profile/firefox.js:3132) | take | Privacy / Telemetry | Studies and remote rollouts are removed. |
| `app.normandy.api_url` (901) | locked `""` | `"https://normandy.cdn.mozilla.net/api/v1"` (browser/app/profile/firefox.js:3130) | take | Privacy / Telemetry | Studies and remote rollouts are removed. |
| `app.shield.optoutstudies.enabled` (902) | locked `false` | `true` (browser/app/profile/firefox.js:3140) [#ifdef MOZ_DATA_REPORTING]; `false` (browser/app/profile/firefox.js:3142) [#ifdef MOZ_DATA_REPORTING (else)] | take | Privacy / Telemetry | Studies and remote rollouts are removed. |
| `browser.discovery.enabled` (904) | locked `false` | `true` (browser/app/profile/firefox.js:3172) | take | Privacy / Telemetry | Personalised extension recommendations based on telemetry. |
| `browser.tabs.crashReporting.sendReport` (906) | locked `false` | `true` (browser/app/profile/firefox.js:2931) | take | Privacy / Telemetry | No crash upload. Glyph still keeps crash reports locally (needs the crash reporter built, unlike LibreWolf). |
| `breakpad.reportURL` (907) | locked `""` | `"https://crash-stats.mozilla.org/report/in...` (browser/app/profile/firefox.js:1692) | take | Privacy / Telemetry | No crash upload. Glyph still keeps crash reports locally (needs the crash reporter built, unlike LibreWolf). |
| `browser.crashReports.onDemand` (908) | locked `false` | `true` (modules/libpref/init/StaticPrefList.yaml:1543) | take | Privacy / Telemetry | No crash upload. Glyph still keeps crash reports locally (needs the crash reporter built, unlike LibreWolf). |
| `browser.crashReports.requestedNeverShowAgain` (909) | locked `true` | `false` (modules/libpref/init/StaticPrefList.yaml:1549) | take | Privacy / Telemetry | No crash upload. Glyph still keeps crash reports locally (needs the crash reporter built, unlike LibreWolf). |
| `network.connectivity-service.enabled` (911) | user `false` | `true` (modules/libpref/init/all.js:3237) | **needs owner decision** | Background connections / Keep | Connectivity service probes Mozilla's detectportal endpoint for IPv4/IPv6 reachability; not on the Keep list, but DoH fallback and network-change detection use it. |
| `network.captive-portal-service.enabled` (913) | user `false` | `false` (modules/libpref/init/StaticPrefList.yaml:14995); `true` (browser/app/profile/firefox.js:1506) | skip | Background connections / Keep | Glyph keeps the captive portal check. |
| `captivedetect.canonicalURL` (914) | user `""` | `"http://firefox-portal-detection.com/gener...` (modules/libpref/init/all.js:3263) | skip | Background connections / Keep | Glyph keeps the captive portal check. |
| `datareporting.usage.uploadEnabled` (916) | locked `false` | `true` (modules/libpref/init/all.js:3740) [#ifdef MOZ_SERVICES_HEALTHREPORT / #if !] | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `identity.fxaccounts.telemetry.clientInfoPing.enabled` (918) | locked `false` | `true` (browser/app/profile/firefox.js:2619) | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `browser.newtabpage.activity-stream.telemetry.privatePing.enabled` (920) | locked `false` | `true` (browser/app/profile/firefox.js:2219) | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `toolkit.telemetry.site_categories` (921) | locked `"{}"` | `'{"facebook.com":"social","instagram.com":...` (modules/libpref/init/StaticPrefList.yaml:20341) | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `toolkit.profiles.newProfileSubmitted` (922) | locked `true` | unset; read in toolkit/profile/ProfileMetrics.sys.mjs | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `browser.newtabpage.ping.enabled` (923) | locked `false` | unset; read in browser/extensions/newtab/lib/TelemetryFeed.sys.mjs | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `browser.newtabpage.activity-stream.impressionId` (925) | locked `"{some-fake-impression-ID}"` | set in code; read in browser/extensions/newtab/lib/TelemetryFeed.sys.mjs:63 | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `telemetry.fog.enable_store_submitted_pings` (927) | locked `false` | `false` (modules/libpref/init/StaticPrefList.yaml:20141) | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `browser.engagement.search_counts.pbm` (929) | locked `false` | unset; read in browser/components/search/BrowserSearchTelemetry.sys.mjs | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `browser.fireButton.enrollmentSlug` (931) | locked `""` | unset; read in browser/components/customizableui/CustomizableWidgets.sys.mjs | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `extensions.gleanPingAddons.daily.interval` (935) | locked `2147483647` | unset; read in toolkit/mozapps/extensions/extensions.manifest | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `extensions.gleanPingAddons.updated.delay` (936) | locked `2147483647` | unset; read in toolkit/mozapps/extensions/AddonManager.sys.mjs | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `extensions.gleanPingAddons.updated.idleTimeout` (937) | locked `2147483647` | unset; read in toolkit/mozapps/extensions/AddonManager.sys.mjs | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `extensions.gleanPingAddons.updated.testing` (938) | locked `false` | unset; read in toolkit/mozapps/extensions/AddonManager.sys.mjs | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `app.update.lastUpdateTime.glean-addons-daily` (939) | cleared | timer registered in toolkit/mozapps/extensions/extensions.manifest | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `nimbus.rollouts.enabled` (941) | locked `false` | `true` (browser/app/profile/firefox.js:2314) | take | Privacy / Telemetry | Studies and remote rollouts are removed. |
| `browser.referrals.enabled` (944) | locked `false` | `false` (browser/app/profile/firefox.js:3930) | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `browser.referrals.pingSubmitted` (945) | locked `true` | `false` (browser/app/profile/firefox.js:3933) | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `browser.referrals.code` (946) | locked `""` | unset; read in browser/app/profile/firefox.js | take | Privacy / Telemetry | No telemetry. Belt and braces on top of the compile-time patch. |
| `browser.ml.onnxNativeAvailabilityReported` (948) | locked `true` | **gone in 161** | skip | Privacy / Telemetry | Gone in 161 (no reader in the tree). |

### Privacy: tracking protection, sanitizing, cache, history

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `browser.contentblocking.category` (61) **BREAKS SITES** | user `"strict"` | unset (= "standard"); read in browser/components/protections/ContentBlockingPrefs.sys.mjs:25 | skip | Philosophy / Works by default, stricter on demand | Strict ETP (cookieBehavior 5, social/cryptominer/fingerprinter lists, level-2 list, query stripping, referrer trimming, LNA; see browser.contentblocking.features.strict in browser/app/profile/firefox.js:2802). Keep Standard and turn on FPP separately; Strict belongs to the Strict switch. |
| `privacy.trackingprotection.allow_list.baseline.enabled` (62) | `true` | `true` (modules/libpref/init/StaticPrefList.yaml:18564) | skip | Philosophy / Works by default, stricter on demand | Same as Firefox default. |
| `privacy.trackingprotection.allow_list.convenience.enabled` (63) **BREAKS SITES** | `false` | `true` (modules/libpref/init/StaticPrefList.yaml:18572) | skip | Philosophy / Works by default, stricter on demand | Turns off Mozilla's convenience exceptions that unbreak sites under ETP. |
| `privacy.trackingprotection.allow_list.hasMigratedCategoryPrefs` (64) | locked `true` | `false` (modules/libpref/init/all.js:3327) | skip | none | LibreWolf profile migration workaround. |
| `network.cookie.cookieBehavior.optInPartitioning` (66) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:15039) | take | Privacy / Cookies | Lets sites opt cookies into partitioning (CHIPS) where third-party cookies are blocked; no breakage. |
| `network.cookie.cookieBehavior.optInPartitioning.pbmode` (67) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:15046) | take | Privacy / Cookies | Lets sites opt cookies into partitioning (CHIPS) where third-party cookies are blocked; no breakage. |
| `privacy.sanitize.sanitizeOnShutdown` (75) **BREAKS SITES** | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:18871) | skip | Privacy / Cookies | Clears cookies and site data on every exit: logs you out of everything. Glyph decided clearing on exit is off by default. |
| `privacy.sanitize.timeSpan` (76) | `0` | `1` (browser/app/profile/firefox.js:1395) | skip | none | Default range in the Clear History dialog; UI preference. |
| `privacy.clearOnShutdown_v2.historyFormDataAndDownloads` (77) | `false` | `true` (browser/app/profile/firefox.js:1351) | skip | Privacy / Cookies | Only meaningful together with sanitizeOnShutdown. |
| `privacy.clearOnShutdown_v2.browsingHistoryAndDownloads` (78) | `false` | `true` (browser/app/profile/firefox.js:1353) | skip | Privacy / Cookies | Only meaningful together with sanitizeOnShutdown. |
| `privacy.sanitize.clearOnShutdown.hasMigratedToNewPrefs3` (80) | `true` | `false` (browser/app/profile/firefox.js:1398) | skip | none | Migration marker. |
| `browser.cache.disk.enable` (83) | `false` | `true` (modules/libpref/init/StaticPrefList.yaml:1100) | skip | Philosophy / Works by default, stricter on demand | Memory-only cache: slower repeat page loads; not a Glyph decision. |
| `browser.privatebrowsing.forceMediaMemoryCache` (85) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:1926) | take | none | Keeps private-window media out of the disk cache; no site impact. Not covered by a decision; harmless. |
| `media.memory_cache_max_size` (86) | `65536` | `8192        # Measured in KiB` (modules/libpref/init/StaticPrefList.yaml:12617) | take | none | Keeps private-window media out of the disk cache; no site impact. Not covered by a decision; harmless. |
| `browser.shell.shortcutFavicons` (87) | `false` | `true` (browser/app/profile/firefox.js:291) | skip | none | Windows jump-list favicons; UI preference. |
| `browser.helperApps.deleteTempFileOnExit` (88) | `true` | `true` (browser/app/profile/firefox.js:972) [#ifndef XP_MACOSX]; `false` (modules/libpref/init/all.js:183) | skip | none | Already Firefox's default on Windows and Linux. |
| `privacy.history.custom` (94) | user `true` | `false` (browser/app/profile/firefox.js:1385) | skip | none | Only switches the history UI to 'custom'. |
| `browser.privatebrowsing.autostart` (95) | user `false` | `false` (modules/libpref/init/StaticPrefList.yaml:1920) | skip | none | Same as Firefox default. |
| `browser.formfill.enable` (96) | `false` | `true` (modules/libpref/init/all.js:3017) | skip | none | Turns off form history; usability cost, not a Glyph decision. |
| `browser.sessionstore.privacy_level` (97) | `2` | `0` (browser/app/profile/firefox.js:1617) | skip | none | Session restore drops form data and session cookies on all sites; usability cost. |
| `privacy.query_stripping.strip_list` (104) | `(long value, see line 104)` | `""` (modules/libpref/init/StaticPrefList.yaml:18937) | **needs owner decision** | Privacy / Ad and tracker blocking | Only active when privacy.query_stripping.enabled is on (Firefox enables it in Strict ETP only). Decide whether Glyph strips tracking parameters by default or only in Strict; uBO already has removeparam lists. |
| `privacy.query_stripping.allow_list` (108) | `"urldefense.com"` | `""` (modules/libpref/init/StaticPrefList.yaml:18949) | **needs owner decision** | Privacy / Ad and tracker blocking | Only active when privacy.query_stripping.enabled is on (Firefox enables it in Strict ETP only). Decide whether Glyph strips tracking parameters by default or only in Strict; uBO already has removeparam lists. |
| `browser.dom.window.dump.enabled` (115) | user `false` | `@IS_NOT_MOZILLA_OFFICIAL@` (modules/libpref/init/StaticPrefList.yaml:1707); `false, sticky` (modules/libpref/init/all.js:585) [#ifdef MOZILLA_OFFICIAL]; +1 more | skip | none | Firefox already sets these false when MOZILLA_OFFICIAL (all.js:585-589); only needed if Glyph builds without it. |
| `devtools.console.stdout.chrome` (116) | user `false` | `@IS_NOT_MOZILLA_OFFICIAL@` (modules/libpref/init/StaticPrefList.yaml:2618); `false, sticky` (modules/libpref/init/all.js:586) [#ifdef MOZILLA_OFFICIAL]; +1 more | skip | none | Firefox already sets these false when MOZILLA_OFFICIAL (all.js:585-589); only needed if Glyph builds without it. |

### Network: DNS and DNS over HTTPS

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `network.dns.disablePrefetch` (151) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:16119) | take | Background connections / Off | DNS prefetch is a speculative connection. |
| `network.dns.disablePrefetchFromHTTPS` (152) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:15946) | take | Background connections / Off | DNS prefetch is a speculative connection. |
| `doh-rollout.provider-list` (160) | `(long value, see line 160)` | unset; Nimbus feature variable (toolkit/components/nimbus/FeatureManifest.yaml:3332) | adapt | Privacy / DNS | Replace with Glyph's first-run DNS list, Quad9 first. |
| `network.trr.mode` (200) | `5` | `0` (modules/libpref/init/StaticPrefList.yaml:16456) | adapt | Privacy / DNS | LibreWolf sets 5 (DoH off). Glyph wants DoH with fallback to system DNS: mode 2, provider chosen at first run. |
| `network.trr.uri` (201) | `"https://dns10.quad9.net/dns-query"` | `""` (modules/libpref/init/all.js:3244) | **needs owner decision** | Privacy / DNS | LibreWolf preselects Quad9's unfiltered endpoint (dns10.quad9.net); Quad9's default (dns.quad9.net) blocks malware. Owner picks which Quad9 endpoint is 'Quad9'. |
| `doh-rollout.enabled` (202) | `false` | unset; read by browser/components/doh (DoHController) | take | Privacy / DNS | Stops Mozilla's region-based DoH rollout heuristics from overriding the user's choice. |
| `network.trr.useGET` (203) | `false` | `true` (modules/libpref/init/StaticPrefList.yaml:16594) | skip | Privacy / DNS | POST vs GET to the resolver; no reason to differ from Firefox. |
| `network.trr.default_provider_uri` (206) | `"https://doh.dns4all.eu/dns-query"` | `"https://mozilla.cloudflare-dns.com/dns-qu...` (modules/libpref/init/StaticPrefList.yaml:16462) | adapt | Privacy / DNS | Set to the Quad9 endpoint instead of dns4all / Cloudflare. |

### Network: HTTPS, referrers, proxy, prefetch, local network

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `network.auth.subresource-http-auth-allow` (123) | `1` | `2` (modules/libpref/init/StaticPrefList.yaml:14913) | take | none | Blocks cross-origin HTTP auth dialogs for subresources (phishing vector); same-origin still allowed. |
| `network.http.prompt-temp-redirect` (124) **BREAKS SITES** | `true` | `false` (modules/libpref/init/all.js:1174) | skip | Philosophy / Works by default, stricter on demand | Prompts on 307/308 redirects that would re-POST; extra prompts on payment and login flows. |
| `dom.security.https_only_mode.upgrade_local` (125) **BREAKS SITES** | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:5195) | skip | Philosophy / Works by default, stricter on demand | Upgrades local addresses (routers, NAS) to HTTPS under HTTPS-Only; breaks local devices. |
| `network.http.referer.XOriginTrimmingPolicy` (133) **BREAKS SITES** | `2` | `0` (modules/libpref/init/StaticPrefList.yaml:15330) | skip | Philosophy / Works by default, stricter on demand | Cross-origin Referer cut to origin+host only; breaks sites and payment/embed flows that check the referrer. |
| `media.peerconnection.ice.default_address_only` (139) | `false` | `false` (modules/libpref/init/all.js:308) [#ifdef MOZ_WEBRTC] | skip | none | Same as Firefox default. |
| `network.gio.supported-protocols` (142) | `""` | **gone in 161** | skip | none | Gone in 161 (no reader in the tree). |
| `network.file.disable_unc_paths` (143) | `true` | unset; read in xpcom/io/FilePreferences.cpp | skip | none | **BREAKS SITES**: blocks every `\\server\share` file path for all users (`xpcom/io/FilePreferences.cpp:87-88`, `252-274`), so opening files on Windows network shares and intranet file links stops working. The proxy-leak protection isn't worth that by default. |
| `network.proxy.socks_remote_dns` (144) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:16300) | take | none | Proxy-leak hardening; only changes behaviour for proxy users. |
| `media.peerconnection.ice.proxy_only_if_behind_proxy` (145) | `true` | `false` (modules/libpref/init/all.js:311) [#ifdef MOZ_WEBRTC] | take | none | Proxy-leak hardening; only changes behaviour for proxy users. |
| `browser.menu.share_url.allow` (148) | `true` | `false` (browser/app/profile/firefox.js:3684) [#ifdef MOZ_PROXY_BYPASS_PROTECTION] | skip | none | Only needed with --enable-proxy-bypass-protection (MOZ_PROXY_BYPASS_PROTECTION). |
| `network.prefetch-next` (214) | user `false` | `true` (modules/libpref/init/all.js:1337) | take | Background connections / Off | Link prefetch and speculative connections are off by decision. |
| `network.http.speculative-parallel-limit` (215) | user `0` | `20` (modules/libpref/init/all.js:1217) | take | Background connections / Off | Link prefetch and speculative connections are off by decision. |
| `network.early-hints.preconnect.max_connections` (216) | user `0` | `10` (modules/libpref/init/StaticPrefList.yaml:15882) | take | Background connections / Off | Link prefetch and speculative connections are off by decision. |
| `browser.places.speculativeConnect.enabled` (217) | `false` | `true` (browser/app/profile/firefox.js:1675) | take | Background connections / Off | Link prefetch and speculative connections are off by decision. |
| `browser.urlbar.speculativeConnect.enabled` (219) | `false` | `true` (browser/app/profile/firefox.js:448) | take | Background connections / Off | Link prefetch and speculative connections are off by decision. |
| `network.lna.websocket.enabled` (222) | `true` | `true` (modules/libpref/init/StaticPrefList.yaml:16225) | skip | none | Same as Firefox default. |
| `network.lna.local-network-to-localhost.skip-checks` (225) **BREAKS SITES** | `false` | `true` (modules/libpref/init/StaticPrefList.yaml:16232) | skip | Philosophy / Works by default, stricter on demand | Adds Local Network Access prompts for private-network pages reaching localhost; can break local dev tools and device setup pages. |
| `security.csp.reporting.enabled` (228) | `false` | `true` (modules/libpref/init/StaticPrefList.yaml:19071) | take | none | Stops CSP violation reports being sent; no site-visible breakage. |
| `network.dns.preferIPv6` (229) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:17451) | skip | none | LibreWolf DoH/IPv6 workaround; not needed with Glyph's DoH mode 2. |
| `general.useragent.compatMode.firefox` (230) | `true` | `false` (modules/libpref/init/all.js:67) | take | Philosophy / Works by default, stricter on demand | Always show 'Firefox' in the UA; needed with a rebranded app name for site compatibility. |

### Fingerprinting

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `privacy.resistFingerprinting` (240) **BREAKS SITES** | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:18654) | skip | Privacy / Fingerprinting | RFP in every window: UTC timezone, en-US locale spoofing prompts, light theme, rounded window sizes, canvas prompts. Major breakage source; Glyph only enables it through the Strict switch. |
| `privacy.resistFingerprinting.block_mozAddonManager` (242) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:18709) | adapt | Privacy / Fingerprinting | Only relevant under RFP: keep for the Strict switch. |
| `privacy.window.maxInnerWidth` (247) | `1600` | `1400` (modules/libpref/init/StaticPrefList.yaml:18861) | adapt | Privacy / Fingerprinting | Only relevant under RFP: keep for the Strict switch. |
| `privacy.window.maxInnerHeight` (248) | `900` | `900` (modules/libpref/init/StaticPrefList.yaml:18866) | adapt | Privacy / Fingerprinting | Only relevant under RFP: keep for the Strict switch. |
| `privacy.resistFingerprinting.letterboxing` (249) | `false` | unset (false); read in toolkit/components/resistfingerprinting/RFPHelper.sys.mjs:12 | adapt | Privacy / Fingerprinting | Only relevant under RFP: keep for the Strict switch. |
| `browser.toolbars.bookmarks.visibility` (251) | `"always"` | `"newtab"` (browser/app/profile/firefox.js:3190) | skip | none | LibreWolf shows the bookmarks bar so RFP window sizes stay stable; UI preference. |
| `privacy.globalprivacycontrol.enabled` (253) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:18607) | take | none | Sends the GPC opt-out signal; no breakage. Not covered by a decision; fits the privacy defaults. |
| `privacy.globalprivacycontrol.pbmode.enabled` (254) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:18614); `true` (browser/app/profile/firefox.js:1414) | take | none | Sends the GPC opt-out signal; no breakage. Not covered by a decision; fits the privacy defaults. |
| `webgl.disabled` (257) | user `false` | `false` (modules/libpref/init/StaticPrefList.yaml:20857) | skip | none | Same as Firefox default. |
| `dom.webgpu.enabled` (258) **BREAKS SITES** | `false` | `true [#if defined(XP_WIN) \|\| defined(XP_MA...` (modules/libpref/init/StaticPrefList.yaml:6282) | skip | Philosophy / Works by default, stricter on demand | Turns off WebGPU, which Firefox 161 ships enabled; breaks WebGPU sites. |
| `pdfjs.enableWebGPU` (259) | `false` | true (toolkit/components/pdfjs/PdfJsDefaultPrefs.js:54) | skip | Philosophy / Works by default, stricter on demand | Turns off WebGPU rendering in the PDF viewer; no privacy gain once WebGPU is kept. |
| `beacon.enabled` (262) **BREAKS SITES** | `false` | `true` (modules/libpref/init/StaticPrefList.yaml:988) | skip | Philosophy / Works by default, stricter on demand | Disables navigator.sendBeacon; some sites rely on it (logout, analytics consent saves). uBO already blocks tracking beacons. |

### Security: certificates, TLS, permissions

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `security.cert_pinning.enforcement_level` (269) **BREAKS SITES** | `2` | `1` (modules/libpref/init/StaticPrefList.yaml:19418) | skip | Philosophy / Works by default, stricter on demand | Strict pinning also against user-installed roots: breaks with antivirus HTTPS scanning and corporate TLS inspection. |
| `security.ssl.require_safe_negotiation` (274) **BREAKS SITES** | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:19767) | skip | Philosophy / Works by default, stricter on demand | Refuses servers without RFC 5746 renegotiation; breaks some old servers. |
| `security.ssl.treat_unsafe_negotiation_as_broken` (275) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:19762) | take | none | Only changes the padlock indicator. |
| `security.pki.crlite_mode` (282) | `2` | `2` (modules/libpref/init/StaticPrefList.yaml:19576) | skip | Security / Certificate revocation | Same as Firefox 161 default (CRLite enforcing). |
| `security.remote_settings.crlite_filters.enabled` (283) | `true` | `true` (modules/libpref/init/all.js:58) | skip | Security / Certificate revocation | Same as Firefox 161 default (CRLite enforcing). |
| `security.OCSP.enabled` (286) | `0` | `2 [#ifdef ANDROID] / 1 [#else]` (modules/libpref/init/StaticPrefList.yaml:19428) | needs owner decision | Security / Certificate revocation | OCSP queries leak the sites you visit to the CA. But Firefox 161 keeps OCSP on alongside CRLite mode 2 as the fallback for certificates CRLite can't decide, so turning it off drops that check. Privacy versus a revocation fallback: owner's call. |
| `security.OCSP.require` (287) | `false` | `false` (modules/libpref/init/StaticPrefList.yaml:19441) | skip | Security / Certificate revocation | Same as Firefox default. |
| `security.certerrors.mitm.auto_enable_enterprise_roots` (290) **BREAKS SITES** | `false` | `true` (browser/app/profile/firefox.js:1707) | skip | Philosophy / Works by default, stricter on demand | Ignores the OS certificate store: breaks on corporate networks and with antivirus TLS scanning. |
| `security.enterprise_roots.enabled` (291) **BREAKS SITES** | `false` | `true` (modules/libpref/init/StaticPrefList.yaml:19495) | skip | Philosophy / Works by default, stricter on demand | Ignores the OS certificate store: breaks on corporate networks and with antivirus TLS scanning. |
| `security.qwacs.enabled` (295) | `false` | `@IS_NOT_ANDROID@` (modules/libpref/init/StaticPrefList.yaml:19634) | take | none | QWACs (EU qualified certs) display; no site impact. Not covered; harmless. |
| `dom.security.https_only_mode_error_page_user_suggestions` (297) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:5225) | **needs owner decision** | Philosophy / Works by default, stricter on demand | Only useful if Glyph turns on HTTPS-Only (see HttpsOnlyMode policy). |
| `security.tls.enable_0rtt_data` (300) | user `false` | `true` (modules/libpref/init/StaticPrefList.yaml:19716) | take | none | Removes TLS 0-RTT replay risk; tiny latency cost, no breakage. |
| `network.http.http3.enable_0rtt` (301) | user `false` | `true` (modules/libpref/init/StaticPrefList.yaml:17116) | take | none | Removes TLS 0-RTT replay risk; tiny latency cost, no breakage. |
| `security.tls.version.enable-deprecated` (302) | user `false` | `false` (modules/libpref/init/StaticPrefList.yaml:19656) | skip | none | Same as Firefox default. |
| `browser.xul.error_pages.expert_bad_cert` (303) | `true` | `false` (browser/app/profile/firefox.js:1477) | take | none | Shows certificate details on error pages. |
| `security.tls.enable_mlkem1024` (304) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:19728) | skip | none | Experimental post-quantum options that Firefox 161 leaves off; enabling them early risks handshake failures. |
| `security.tls.enable_mldsa` (305) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:19734) | skip | none | Experimental post-quantum options that Firefox 161 leaves off; enabling them early risks handshake failures. |
| `security.insecure_field_warning.ignore_local_ip_address` (307) | `false` | `true` (modules/libpref/init/all.js:1727) | take | none | Warns about password fields on plain-HTTP local pages. |
| `security.ssl3.ecdhe_ecdsa_aes_256_sha` (309) | `false` | `false` (modules/libpref/init/StaticPrefList.yaml:19832) | skip | none | Same as Firefox default. |
| `permissions.manager.defaultsUrl` (312) | user `""` | `"resource://app/defaults/permissions"` (browser/app/profile/firefox.js:1076) | adapt | Usability / Extensions | Empties browser/app/permissions: uitour and remote-troubleshooting for Mozilla sites (good to drop) but also 'install' for addons.mozilla.org. Ship a Glyph permissions file that keeps only the AMO install permission. |
| `dom.webserial.enabled` (314) | `false` | `@IS_NOT_MOBILE@` (modules/libpref/init/StaticPrefList.yaml:6408) | skip | Philosophy / Works by default, stricter on demand | Firefox 161 ships Web Serial add-on-gated; LibreWolf turns it off entirely. |
| `dom.webserial.gated` (315) | `true` | `true` (modules/libpref/init/StaticPrefList.yaml:6414) | skip | none | Same as Firefox default. |
| `network.IDN_show_punycode` (340) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:15512) | skip | none | Shows punycode for every internationalised domain; hurts non-Latin-script users. Firefox already applies its IDN spoofing rules. |
| `pdfjs.enableScripting` (341) **BREAKS SITES** | `false` | true (toolkit/components/pdfjs/PdfJsDefaultPrefs.js:48) | skip | Philosophy / Works by default, stricter on demand | Turns off JavaScript in PDFs: fillable and calculating PDF forms stop working. |
| `browser.cache.disk.encryption.enabled` (342) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:1110) | skip | none | Not a Glyph decision; Firefox 161 ships it off. Revisit with performance numbers. |
| `network.ssl_tokens_cache_persistence` (343) | `false` | `false` (modules/libpref/init/StaticPrefList.yaml:16429) | skip | none | Same as Firefox default. |

### Safe Browsing

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `browser.safebrowsing.malware.enabled` (321) | `false` | `true` (modules/libpref/init/StaticPrefList.yaml:2001) | take | Security / Safe Browsing | Safe Browsing is off by decision. |
| `browser.safebrowsing.phishing.enabled` (322) | `false` | `true` (modules/libpref/init/StaticPrefList.yaml:2007) | take | Security / Safe Browsing | Safe Browsing is off by decision. |
| `browser.safebrowsing.blockedURIs.enabled` (323) | `false` | `true` (modules/libpref/init/StaticPrefList.yaml:1995) | take | Security / Safe Browsing | Safe Browsing is off by decision. |
| `browser.safebrowsing.provider.google4.gethashURL` (324) | `""` | `"https://safebrowsing.googleapis.com/v4/fu...` (modules/libpref/init/all.js:3385) [#ifndef MOZ_WIDGET_ANDROID] | take | Security / Safe Browsing | Safe Browsing is off by decision. |
| `browser.safebrowsing.provider.google4.updateURL` (325) | `""` | `"https://safebrowsing.googleapis.com/v4/th...` (modules/libpref/init/all.js:3384) [#ifndef MOZ_WIDGET_ANDROID] | take | Security / Safe Browsing | Safe Browsing is off by decision. |
| `browser.safebrowsing.provider.google.gethashURL` (326) | `""` | `"https://safebrowsing.google.com/safebrows...` (modules/libpref/init/all.js:3374) [#ifndef MOZ_WIDGET_ANDROID] | take | Security / Safe Browsing | Safe Browsing is off by decision. |
| `browser.safebrowsing.provider.google.updateURL` (327) | `""` | `"https://safebrowsing.google.com/safebrows...` (modules/libpref/init/all.js:3373) [#ifndef MOZ_WIDGET_ANDROID] | take | Security / Safe Browsing | Safe Browsing is off by decision. |
| `browser.safebrowsing.downloads.enabled` (331) | `false` | `true` (modules/libpref/init/all.js:3358) | take | Security / Safe Browsing | Safe Browsing is off by decision. |
| `browser.safebrowsing.downloads.remote.enabled` (332) | user `false` | `true` (modules/libpref/init/all.js:3359) | take | Security / Safe Browsing | Safe Browsing is off by decision. |
| `browser.safebrowsing.downloads.remote.block_potentially_unwanted` (333) | user `false` | `true` (modules/libpref/init/all.js:3364) | take | Security / Safe Browsing | Safe Browsing is off by decision. |
| `browser.safebrowsing.downloads.remote.block_uncommon` (334) | user `false` | `true` (modules/libpref/init/all.js:3365) | take | Security / Safe Browsing | Safe Browsing is off by decision. |
| `browser.safebrowsing.downloads.remote.url` (336) | user `""` | `"https://sb-ssl.google.com/safebrowsing/cl...` (modules/libpref/init/all.js:3361) | take | Security / Safe Browsing | Safe Browsing is off by decision. |
| `browser.safebrowsing.provider.google4.dataSharingURL` (337) | user `""` | `"https://safebrowsing.googleapis.com/v4/th...` (modules/libpref/init/all.js:3391) [#ifndef MOZ_WIDGET_ANDROID] | take | Security / Safe Browsing | Safe Browsing is off by decision. |

### DRM and media plugins

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `media.gmp-manager.updateEnabled` (395) | `false` | unset; code default true (toolkit/modules/GMPInstallManager.sys.mjs:290) | adapt | Background connections / Only when needed | LibreWolf disables GMP downloads until DRM is enabled. Glyph needs the GMP manager to fetch Widevine on first DRM use and OpenH264 on first need, but not eagerly at startup. |
| `media.gmp-provider.enabled` (396) | `true` | `true` (browser/app/profile/firefox.js:2698) | skip | none | Same as Firefox default. |
| `media.gmp-manager.allowLocalSources` (397) | `false` | `true` (modules/libpref/init/all.js:3457) | skip | none | Only blocks locally supplied GMP sources; not needed. |
| `media.gmp-widevinecdm.allow-chromium-update` (400) | `false` | `true` (browser/app/profile/firefox.js:2634) [#ifdef MOZ_WIDEVINE_EME] | **needs owner decision** | Usability / DRM | Firefox 161 may fetch Widevine through Google's Chromium component updater; LibreWolf stops that. Decide which Widevine source Glyph allows (Mozilla's GMP feed vs Google). |
| `media.gmp-widevinecdm.force-chromium-update` (401) | `false` | `false` (browser/app/profile/firefox.js:2635) [#ifdef MOZ_WIDEVINE_EME] | skip | Usability / DRM | Same as Firefox default. |
| `media.gmp-widevinecdm.force-chromium-beta` (402) | `false` | `false` (browser/app/profile/firefox.js:2636) [#ifdef MOZ_WIDEVINE_EME] | skip | Usability / DRM | Same as Firefox default. |
| `media.gmp-gmpopenh264.enabled` (405) | `false` | `true` (browser/app/profile/firefox.js:2654) | adapt | Background connections / Only when needed | LibreWolf disables OpenH264 entirely; Glyph downloads it when a site first needs it. |
| `media.webrtc.hw.h264.enabled` (406) | `true` | `true` (modules/libpref/init/StaticPrefList.yaml:14496) | skip | none | Same as Firefox default. |
| `media.eme.enabled` (409) | `false` | true; false on Linux (modules/libpref/init/StaticPrefList.yaml:12775) | adapt | Usability / DRM | Off plus a prompt is the right shape: Firefox 161 itself does this on Linux (StaticPrefList.yaml comment: 'the user will be prompted to enable DRM'). Use false + Firefox's EME notification on all platforms, or take eme-permission.patch for a per-site prompt. |
| `media.gmp-widevinecdm.enabled` (410) | `false` | `true` (browser/app/profile/firefox.js:2632) [#ifdef MOZ_WIDEVINE_EME] | adapt | Usability / DRM | Must become true once the user accepts DRM; ties to eme-enable.patch. |
| `media.eme.require-app-approval` (411) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:12794) | adapt | Usability / DRM | Only safe with eme-permission.patch; StaticPrefList.yaml warns that setting it outside GeckoView 'will likely break EME'. |
| `librewolf.eme.gmp-clearkey.enabled` (412) | `false` | n/a (read by a LibreWolf patch) | adapt | Usability / DRM | Prefs of eme-permission.patch; rename to glyph.* if that patch is taken. |
| `librewolf.eme.warning.infoURL` (413) | `(long value, see line 413)` | n/a (read by a LibreWolf patch) | adapt | Usability / DRM | Prefs of eme-permission.patch; rename to glyph.* if that patch is taken. |
| `permissions.default.media-key-system-access` (414) | `0` | unset (generic permissions.default.<type>; type used in dom/media/eme/MediaKeySystemAccessPermissionRequest.cpp) | adapt | Usability / DRM | 0 = always ask: matches 'asks on the first site that needs it' if eme-permission.patch is taken. |

### Search and address bar

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `browser.search.configV3.featureGate` (419) | locked `false` | `false` (modules/libpref/init/all.js:3446) | skip | none | Same as Firefox default. |
| `browser.urlbar.suggest.searches` (421) | `false` | `true` (browser/app/profile/firefox.js:500) | adapt | Background connections / On, with a first-run toggle | LibreWolf turns search suggestions off. Glyph: on by default, with the first-run toggle. |
| `browser.search.suggest.enabled` (422) | `false` | `true` (modules/libpref/init/all.js:3436) | adapt | Background connections / On, with a first-run toggle | LibreWolf turns search suggestions off. Glyph: on by default, with the first-run toggle. |
| `browser.search.update` (423) | `false` | `true` (modules/libpref/init/all.js:3435) | take | Privacy / Default search | Stops OpenSearch engine self-updates from engine-supplied URLs. |
| `browser.search.separatePrivateDefault.enabled` (424) | `true` | `false` (modules/libpref/init/all.js:3438) | skip | Privacy / Default search | Separate private-window engine; DuckDuckGo is already the default everywhere. |
| `browser.search.separatePrivateDefault.featureGate` (425) | `true` | `false` (browser/app/profile/firefox.js:994); `false` (modules/libpref/init/all.js:3439) | skip | Privacy / Default search | Separate private-window engine; DuckDuckGo is already the default everywhere. |
| `browser.search.serpEventTelemetryCategorization.enabled` (426) | `false` | `true` (browser/app/profile/firefox.js:999) | take | Privacy / Telemetry | Search results page telemetry. |
| `browser.urlbar.addons.featureGate` (428) | `false` | `false` (browser/app/profile/firefox.js:783) | take | Background connections / Removed | Firefox Suggest providers are removed. Most are already false in 161; locking keeps them off. |
| `browser.urlbar.mdn.featureGate` (429) | `false` | `false` (browser/app/profile/firefox.js:815) | take | Background connections / Removed | Firefox Suggest providers are removed. Most are already false in 161; locking keeps them off. |
| `browser.urlbar.trending.featureGate` (430) | `false` | `true` (browser/app/profile/firefox.js:533) | take | Background connections / Removed | Trending searches fetched from the engine on an empty urlbar; part of Suggest, not the decided suggestion toggle. |
| `browser.urlbar.weather.featureGate` (431) | `false` | `false` (browser/app/profile/firefox.js:541) | take | Background connections / Removed | Firefox Suggest providers are removed. Most are already false in 161; locking keeps them off. |
| `browser.urlbar.importantDates.featureGate` (432) | `false` | `false` (browser/app/profile/firefox.js:887) | take | Background connections / Removed | Firefox Suggest providers are removed. Most are already false in 161; locking keeps them off. |
| `browser.urlbar.market.featureGate` (433) | `false` | `false` (browser/app/profile/firefox.js:879) | take | Background connections / Removed | Firefox Suggest providers are removed. Most are already false in 161; locking keeps them off. |
| `browser.urlbar.yelp.featureGate` (434) | `false` | `false` (browser/app/profile/firefox.js:826) | take | Background connections / Removed | Firefox Suggest providers are removed. Most are already false in 161; locking keeps them off. |
| `browser.urlbar.yelpRealtime.featureGate` (435) | `false` | `false` (browser/app/profile/firefox.js:894) | take | Background connections / Removed | Firefox Suggest providers are removed. Most are already false in 161; locking keeps them off. |
| `browser.download.start_downloads_in_tmp_dir` (438) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:1713) | skip | none | Downloads land in a temp folder first; usability change not covered by a decision. |
| `browser.urlbar.quicksuggest.enabled` (444) | user `false` | `false` (browser/app/profile/firefox.js:620) | take | Background connections / Removed | Firefox Suggest is removed. |
| `browser.urlbar.quicksuggest.online.available` (447) | `true` | `false` (browser/app/profile/firefox.js:602) | skip | Background connections / Removed | LibreWolf makes online Suggest available (but off) so its settings show; Glyph removes Suggest, keep it unavailable. |
| `browser.urlbar.quicksuggest.online.enabled` (448) | `false` | `true, sticky` (browser/app/profile/firefox.js:617) | take | Background connections / Removed | Firefox Suggest is removed. |
| `browser.urlbar.suggest.quicksuggest.nonsponsored` (449) | `false` | `false, sticky` (browser/app/profile/firefox.js:590) | take | Background connections / Removed | Firefox Suggest is removed. |
| `browser.urlbar.suggest.quicksuggest.sponsored` (450) | `false` | `false, sticky` (browser/app/profile/firefox.js:596) | take | Background connections / Removed | Firefox Suggest is removed. |
| `browser.urlbar.suggest.quicksuggest.all` (451) | `false` | `false, sticky` (browser/app/profile/firefox.js:584) | take | Background connections / Removed | Firefox Suggest is removed. |
| `browser.urlbar.quicksuggest.mlEnabled` (452) | `false` | `false` (browser/app/profile/firefox.js:667) | take | Background connections / Removed | Firefox Suggest is removed. |
| `browser.urlbar.quicksuggest.settingsUi` (453) | `0` | `1` (browser/app/profile/firefox.js:675) | adapt | Background connections / Removed | Hide the Suggest settings entirely rather than LibreWolf's full UI. |
| `browser.urlbar.suggest.addons` (455) | `false` | `true` (browser/app/profile/firefox.js:812) | take | Background connections / Removed | Suggest/sponsored urlbar results are removed. |
| `browser.urlbar.suggest.amp` (456) | `false` | `true` (browser/app/profile/firefox.js:865) | take | Background connections / Removed | Suggest/sponsored urlbar results are removed. |
| `browser.urlbar.suggest.importantDates` (457) | `false` | `true` (browser/app/profile/firefox.js:891) | take | Background connections / Removed | Suggest/sponsored urlbar results are removed. |
| `browser.urlbar.suggest.weather` (458) | `false` | `true` (browser/app/profile/firefox.js:562) | take | Background connections / Removed | Suggest/sponsored urlbar results are removed. |
| `browser.urlbar.suggest.wikipedia` (459) | `false` | `true` (browser/app/profile/firefox.js:873) | take | Background connections / Removed | Suggest/sponsored urlbar results are removed. |
| `browser.urlbar.suggest.trending` (460) | `false` | `true` (browser/app/profile/firefox.js:566) | take | Background connections / Removed | Suggest/sponsored urlbar results are removed. |
| `browser.urlbar.suggest.mdn` (461) | `false` | `true` (browser/app/profile/firefox.js:823) | take | Background connections / Removed | Suggest/sponsored urlbar results are removed. |
| `browser.urlbar.suggest.yelp` (462) | `false` | `true` (browser/app/profile/firefox.js:845) | take | Background connections / Removed | Suggest/sponsored urlbar results are removed. |
| `browser.urlbar.yelp.mlEnabled` (463) | `false` | `false` (browser/app/profile/firefox.js:837) | take | Background connections / Removed | Suggest/sponsored urlbar results are removed. |
| `browser.urlbar.sponsoredTopSites` (464) | `false` | `false` (browser/app/profile/firefox.js:719) | take | Background connections / Removed | Suggest/sponsored urlbar results are removed. |
| `browser.urlbar.suggest.realtimeOptIn` (465) | `false` | `true` (browser/app/profile/firefox.js:876) | take | Background connections / Removed | Suggest/sponsored urlbar results are removed. |
| `browser.urlbar.suggest.sports` (466) | `false` | `true` (browser/app/profile/firefox.js:913) | take | Background connections / Removed | Suggest/sponsored urlbar results are removed. |
| `browser.urlbar.temporal.featureGate` (468) | `true` | `false` (browser/app/profile/firefox.js:569) | skip | none | LibreWolf enables the temporal (date) suggestions feature then turns it off; no reason to enable it. |
| `browser.urlbar.suggest.temporal` (469) | `false` | `true` (browser/app/profile/firefox.js:573) | skip | none | Only matter if the feature gate is on. |
| `browser.urlbar.suggest.temporal.seasonal` (470) | `false` | `true` (browser/app/profile/firefox.js:577) | skip | none | Only matter if the feature gate is on. |
| `browser.urlbar.suggest.topsites` (473) | `true` | `true` (browser/app/profile/firefox.js:501) | skip | none | Same as Firefox default. |

### Behaviour: downloads, autoplay, pop-ups

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `browser.download.useDownloadDir` (479) | `false` | `true` (browser/app/profile/firefox.js:936) | skip | none | Asks where to save every download; usability preference. |
| `browser.download.autohideButton` (480) | `false` | `true` (browser/app/profile/firefox.js:958) | skip | none | UI preferences, not decisions. |
| `browser.download.manager.addToRecentDocs` (481) | `false` | `true` (browser/app/profile/firefox.js:938) | skip | none | UI preferences, not decisions. |
| `browser.download.alwaysOpenPanel` (482) | `false` | `true` (browser/app/profile/firefox.js:962) | skip | none | UI preferences, not decisions. |
| `media.autoplay.default` (489) **BREAKS SITES** | `5` | `1` (modules/libpref/init/StaticPrefList.yaml:12546) | skip | Philosophy / Works by default, stricter on demand | 5 = block audible and inaudible autoplay. Breaks Spotify/YouTube/Netflix autoplay and muted background video; Firefox's default (1, block audible) already stops noise. |
| `dom.disable_window_move_resize` (495) | `true` | `false` (browser/app/profile/firefox.js:1332); `false` (modules/libpref/init/all.js:761) | skip | none | Minor; not a decision. |
| `browser.link.open_newwindow` (496) | `3` | `3` (browser/app/profile/firefox.js:1114) | skip | none | Same as Firefox default. |
| `browser.link.open_newwindow.restriction` (497) **BREAKS SITES** | `0` | `2` (browser/app/profile/firefox.js:1124) | skip | Philosophy / Works by default, stricter on demand | Forces even sized popups into tabs; sign-in popups (OAuth, payment) that expect a window can misbehave. |
| `browser.tabs.searchclipboardfor.middleclick` (500) | `false` | `true` (browser/app/profile/firefox.js:1254) [#ifdef UNIX_BUT_NOT_MAC]; `false` (browser/app/profile/firefox.js:1256) [#ifdef UNIX_BUT_NOT_MAC (else)] | take | none | Stops middle-click on new-tab from searching the clipboard (Linux); avoids accidental clipboard leaks. |

### AI and machine learning

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `browser.ml.enable` (504) | `false` | `true` (modules/libpref/init/all.js:3631) | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |
| `browser.ml.chat.menu` (506) | `false` | `true` (browser/app/profile/firefox.js:2399) | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |
| `browser.ml.linkPreview.supportedLocales` (507) | `"null"` | `"en"` (browser/app/profile/firefox.js:2431) | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |
| `extensions.ui.mlmodel.hidden` (508) | `true` | **gone in 161** | skip | none | Gone in 161 (only referenced in testing/mochitest/ignorePrefs.json). |
| `browser.tabs.groups.smart.enabled` (510) | `false` | `true` (browser/app/profile/firefox.js:1208) | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |
| `browser.smartwindow.autoTabGrouping.preloadModels` (512) | `false` | `true` (browser/app/profile/firefox.js:2463) | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |
| `browser.ml.linkPreview.blockListEnabled` (514) | `false` | `true` (browser/app/profile/firefox.js:2418) | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |
| `browser.smartwindow.hideTopSites` (516) | `true` | unset; read in browser/components/aiwindow/ui/components/ai-window/ai-window.mjs | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |
| `browser.smartwindow.smartformfill.enabled` (518) | `false` | `true` (browser/app/profile/firefox.js:2475) | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |
| `browser.smartwindow.searchTheWebFast` (520) | `false` | `true` (browser/app/profile/firefox.js:2516) | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |
| `browser.smartwindow.searchTheWebAnswers` (521) | `false` | `false` (browser/app/profile/firefox.js:2521) | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |
| `browser.smartwindow.aitab.enabled` (523) | `false` | `@IS_NIGHTLY_BUILD@` (modules/libpref/init/StaticPrefList.yaml:2124) | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |
| `browser.smartwindow.location.enabled` (525) | `false` | `true` (browser/app/profile/firefox.js:2525) | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |
| `extensions.formautofill.useml` (527) | `false` | `true` (modules/libpref/init/all.js:4028) [#if defined(XP_WIN) \|\| defined(XP_MACOSX]; `false` (modules/libpref/init/all.js:4030) [#if defined(XP_WIN) \|\| defined(XP_MACOSX]; +1 more | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |
| `browser.ai.control.speechRecognition` (529) | `"blocked"` | `"default"` (modules/libpref/init/all.js:3628) | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |
| `media.webspeech.recognition.enable` (530) | `false` | `@IS_NOT_ANDROID@` (modules/libpref/init/StaticPrefList.yaml:13707) [#ifdef MOZ_WEBSPEECH] | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |
| `browser.widgets.generated.enabled` (532) | `false` | `false` (browser/app/profile/firefox.js:2538) | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |
| `browser.preferences.aiControls` (535) | locked `false` | `true` (browser/app/profile/firefox.js:1543) | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |
| `browser.ai.control.default` (538) | locked `"blocked"` | `"available"` (modules/libpref/init/all.js:3621) | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |

### Enterprise data-loss prevention

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `browser.contentanalysis.enabled` (543) | locked `false` | `false` (modules/libpref/init/StaticPrefList.yaml:1310) | take | none | Enterprise DLP hooks; inert without an agent. Locking them prevents a third-party agent intercepting clipboard/uploads. Not covered; no user impact. |
| `browser.contentanalysis.interception_point.clipboard.enabled` (544) | locked `false` | `true` (modules/libpref/init/StaticPrefList.yaml:1427) | take | none | Enterprise DLP hooks; inert without an agent. Locking them prevents a third-party agent intercepting clipboard/uploads. Not covered; no user impact. |
| `browser.contentanalysis.interception_point.clipboard_copy.enabled` (545) | locked `false` | `false` (modules/libpref/init/StaticPrefList.yaml:1447) | take | none | Enterprise DLP hooks; inert without an agent. Locking them prevents a third-party agent intercepting clipboard/uploads. Not covered; no user impact. |
| `browser.contentanalysis.interception_point.download.enabled` (546) | locked `false` | `false` (modules/libpref/init/StaticPrefList.yaml:1467) | take | none | Enterprise DLP hooks; inert without an agent. Locking them prevents a third-party agent intercepting clipboard/uploads. Not covered; no user impact. |
| `browser.contentanalysis.interception_point.drag_and_drop.enabled` (547) | locked `false` | `true` (modules/libpref/init/StaticPrefList.yaml:1475) | take | none | Enterprise DLP hooks; inert without an agent. Locking them prevents a third-party agent intercepting clipboard/uploads. Not covered; no user impact. |
| `browser.contentanalysis.interception_point.file_upload.enabled` (548) | locked `false` | `true` (modules/libpref/init/StaticPrefList.yaml:1495) | take | none | Enterprise DLP hooks; inert without an agent. Locking them prevents a third-party agent intercepting clipboard/uploads. Not covered; no user impact. |
| `browser.contentanalysis.interception_point.print.enabled` (549) | locked `false` | `true` (modules/libpref/init/StaticPrefList.yaml:1503) | take | none | Enterprise DLP hooks; inert without an agent. Locking them prevents a third-party agent intercepting clipboard/uploads. Not covered; no user impact. |

### Extensions

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `extensions.webextensions.restrictedDomains` (560) | `""` | `"accounts-static.cdn.mozilla.net,accounts....` (modules/libpref/init/all.js:3109) | skip | Usability / Extensions | Lets extensions run on Mozilla's own sites (AMO, accounts); Firefox restricts this for security. Glyph has no reason to lift it. |
| `extensions.enabledScopes` (561) | `5` | unset; code default AddonManager.SCOPE_ALL = 15 (toolkit/mozapps/extensions/internal/XPIProvider.sys.mjs:142) | skip | Usability / Extensions | Firefox default is SCOPE_ALL (XPIProvider.sys.mjs:142). 5 = profile + application only: ignores system-wide installed extensions (some password managers, AV). |
| `extensions.postDownloadThirdPartyPrompt` (562) | `false` | `true` (browser/app/profile/firefox.js:36) | skip | Usability / Extensions | Turns off the extra prompt for extensions installed from third-party sites; keep Firefox's prompt. |
| `privacy.antitracking.isolateContentScriptResources` (570) | `true` | `@IS_NIGHTLY_BUILD@` (modules/libpref/init/StaticPrefList.yaml:18820) | skip | none | Nightly-only default in 161; enabling a Nightly feature on release is a compatibility risk. |
| `devtools.aboutdebugging.showHiddenAddons` (572) | `true` | `false` (browser/app/profile/firefox.js:3612) [#ifdef MOZILLA_OFFICIAL]; `true` (browser/app/profile/firefox.js:3614) [#ifdef MOZILLA_OFFICIAL (else)] | skip | none | Developer convenience. |

### Location and language

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `geo.provider.network.url` (352) | `"https://api.beacondb.net/v1/geolocate"` | `"https://www.googleapis.com/geolocation/v1...` (modules/libpref/init/all.js:3068) [#if !defined(ANDROID) && !defined(XP_WIN] | adapt | Background connections / Location | LibreWolf uses BeaconDB's network service. Glyph uses the operating system's location services, so set it empty instead: Firefox's default leaves Google network location as the fallback on macOS and Linux. |
| `geo.provider.ms-windows-location` (356) | `false` | `true` (modules/libpref/init/all.js:3082) [#ifdef XP_WIN] | skip | Background connections / Location | LibreWolf turns OS location off; Glyph's decision is to use it (Firefox default true). |
| `geo.provider.use_corelocation` (357) | `false` | `true` (modules/libpref/init/all.js:3077) [#ifdef XP_MACOSX] | skip | Background connections / Location | LibreWolf turns OS location off; Glyph's decision is to use it (Firefox default true). |
| `geo.provider.use_geoclue` (358) | `false` | `true` (modules/libpref/init/StaticPrefList.yaml:7394) [#ifdef MOZ_ENABLE_DBUS] | skip | Background connections / Location | LibreWolf turns OS location off; Glyph's decision is to use it (Firefox default true). |
| `browser.region.network.url` (368) | user `""` | `"https://location.services.mozilla.com/v1/...` (modules/libpref/init/all.js:3087) | take | Background connections / Keep | Region lookup against location.services.mozilla.com is not on the Keep list. |
| `browser.region.update.enabled` (369) | user `false` | `true` (modules/libpref/init/all.js:3092) | take | Background connections / Keep | Region lookup against location.services.mozilla.com is not on the Keep list. |
| `intl.multilingual.enabled` (375) | `true` | `true` (browser/app/profile/firefox.js:3158) [#if defined(RELEASE_OR_BETA) && !defined]; `false` (browser/app/profile/firefox.js:3164) [#if defined(RELEASE_OR_BETA) && !defined] | skip | none | Same as Firefox release default. |
| `app.update.langpack.enabled` (379) | `false` | `true` (browser/app/profile/firefox.js:183) | **needs owner decision** | Usability / Extensions | LibreWolf ships all locales and blocks language packs. Glyph has not decided how it ships locales; language packs are AMO extensions. |
| `extensions.getAddons.langpacks.url` (380) | `""` | `"https://services.addons.mozilla.org/api/v...` (browser/app/profile/firefox.js:43) | **needs owner decision** | Usability / Extensions | LibreWolf ships all locales and blocks language packs. Glyph has not decided how it ships locales; language packs are AMO extensions. |
| `intl.multilingual.downloadEnabled` (381) | `false` | `true` (browser/app/profile/firefox.js:3159) [#if defined(RELEASE_OR_BETA) && !defined]; `false` (browser/app/profile/firefox.js:3165) [#if defined(RELEASE_OR_BETA) && !defined] | **needs owner decision** | Usability / Extensions | LibreWolf ships all locales and blocks language packs. Glyph has not decided how it ships locales; language packs are AMO extensions. |
| `intl.locale.requested` (388) | `""` | unset; read in browser/components/distribution.sys.mjs | **needs owner decision** | Usability / Extensions | LibreWolf ships all locales and blocks language packs. Glyph has not decided how it ships locales; language packs are AMO extensions. |

### Updates

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `app.update.interval` (579) | `14400` | `21600` (browser/branding/official/pref/firefox-branding.js:11) | adapt | Security / Updates | 4 h checks suit 'security releases within days'; keep a short interval against Glyph's feed. |
| `app.update.promptWaitTime` (580) | `0` | `691200` (browser/branding/official/pref/firefox-branding.js:13) | adapt | Security / Updates | Prompt/badge immediately; choose Glyph's own values with the updater (S3). |
| `app.update.url.manual` (582) | `"https://librewolf.net/installation/"` | `"https://www.mozilla.org/%LOCALE%/firefox/...` (browser/branding/official/pref/firefox-branding.js:20) [#if MOZ_UPDATE_CHANNEL == beta]; `"https://www.mozilla.org/%LOCALE%/firefox/...` (browser/branding/official/pref/firefox-branding.js:25) [#if MOZ_UPDATE_CHANNEL == beta]; +1 more | adapt | Security / Updates | Point at Glyph's releases. |
| `app.update.url.details` (583) | `"https://librewolf.dev/librewolf/bsys6/releases"` | `"https://www.mozilla.org/%LOCALE%/firefox/...` (browser/branding/official/pref/firefox-branding.js:21) [#if MOZ_UPDATE_CHANNEL == beta]; `"https://www.mozilla.org/%LOCALE%/firefox/...` (browser/branding/official/pref/firefox-branding.js:26) [#if MOZ_UPDATE_CHANNEL == beta]; +1 more | adapt | Security / Updates | Point at Glyph's releases. |
| `app.releaseNotesURL` (584) | `(long value, see line 584)` | `"https://www.firefox.com/%LOCALE%/firefox/...` (browser/branding/official/pref/firefox-branding.js:22) [#if MOZ_UPDATE_CHANNEL == beta]; `"https://www.firefox.com/%LOCALE%/firefox/...` (browser/branding/official/pref/firefox-branding.js:27) [#if MOZ_UPDATE_CHANNEL == beta]; +1 more | adapt | Security / Updates | Point at Glyph's releases. |
| `app.releaseNotesURL.aboutDialog` (585) | `(long value, see line 585)` | `"https://www.firefox.com/%LOCALE%/firefox/...` (browser/branding/official/pref/firefox-branding.js:23) [#if MOZ_UPDATE_CHANNEL == beta]; `"https://www.firefox.com/%LOCALE%/firefox/...` (browser/branding/official/pref/firefox-branding.js:28) [#if MOZ_UPDATE_CHANNEL == beta]; +1 more | adapt | Security / Updates | Point at Glyph's releases. |
| `app.releaseNotesURL.prompt` (586) | `(long value, see line 586)` | `"https://www.firefox.com/%LOCALE%/firefox/...` (browser/branding/official/pref/firefox-branding.js:35) | adapt | Security / Updates | Point at Glyph's releases. |
| `app.update.checkInstallTime.days` (588) | `7` | `63` (browser/branding/official/pref/firefox-branding.js:40) | adapt | Security / Updates | Days before nagging about an old build; pick with the updater. |
| `app.update.badgeWaitTime` (589) | `0` | `345600` (browser/branding/official/pref/firefox-branding.js:44) | adapt | Security / Updates | Prompt/badge immediately; choose Glyph's own values with the updater (S3). |
| `app.update.disabledForTesting` (591) | `false` | unset; read in toolkit/mozapps/update/UpdateServiceStub.sys.mjs | skip | Security / Updates | Pref for allow-disabling-updater.patch; Glyph keeps the updater on. |

### Built-in features: account, passwords, containers, devtools

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `identity.fxaccounts.enabled` (596) | `false` | `true` (browser/app/profile/firefox.js:2565) | take | Usability / Sync | No Mozilla account, no Sync. |
| `signon.rememberSignons` (602) | `false` | `true` (modules/libpref/init/all.js:2961) | **needs owner decision** | Philosophy / Works by default, stricter on demand | LibreWolf turns off the built-in password manager and form autofill. Not decided; turning them off makes logins harder on first launch. |
| `signon.autofillForms` (603) | `false` | `true` (modules/libpref/init/all.js:2962) | **needs owner decision** | Philosophy / Works by default, stricter on demand | LibreWolf turns off the built-in password manager and form autofill. Not decided; turning them off makes logins harder on first launch. |
| `extensions.formautofill.addresses.enabled` (604) | `false` | `true` (modules/libpref/init/all.js:4082) | **needs owner decision** | Philosophy / Works by default, stricter on demand | LibreWolf turns off the built-in password manager and form autofill. Not decided; turning them off makes logins harder on first launch. |
| `extensions.formautofill.creditCards.enabled` (605) | `false` | `true` (modules/libpref/init/all.js:4153) | **needs owner decision** | Philosophy / Works by default, stricter on demand | LibreWolf turns off the built-in password manager and form autofill. Not decided; turning them off makes logins harder on first launch. |
| `extensions.formautofill.creditCards.cvv.supported` (606) | `"on"` | `"off"` (modules/libpref/init/all.js:4160) | **needs owner decision** | Philosophy / Works by default, stricter on demand | LibreWolf turns off the built-in password manager and form autofill. Not decided; turning them off makes logins harder on first launch. |
| `extensions.formautofill.creditCards.cvv.enabled` (607) | `false` | `true` (modules/libpref/init/all.js:4164) | **needs owner decision** | Philosophy / Works by default, stricter on demand | LibreWolf turns off the built-in password manager and form autofill. Not decided; turning them off makes logins harder on first launch. |
| `extensions.formautofill.passports.enabled` (608) | `false` | `false` (modules/libpref/init/all.js:4191) | **needs owner decision** | Philosophy / Works by default, stricter on demand | LibreWolf turns off the built-in password manager and form autofill. Not decided; turning them off makes logins harder on first launch. |
| `signon.firefoxRelay.feature` (611) | `"disabled"` | `"available"` (browser/app/profile/firefox.js:3040) | take | Background connections / Removed | Relay promotions are removed. |
| `signon.formlessCapture.enabled` (616) | `true` | `true` (modules/libpref/init/all.js:2967) | skip | none | Same as Firefox default. |
| `extensions.formautofill.useml` (619) | `false` | `true` (modules/libpref/init/all.js:4028) [#if defined(XP_WIN) \|\| defined(XP_MACOSX]; `false` (modules/libpref/init/all.js:4030) [#if defined(XP_WIN) \|\| defined(XP_MACOSX]; +1 more | **needs owner decision** | none | AI/ML features are not in DECISIONS.md. Some reach the network (chatbot sidebar, Smart Window web search, model downloads). Owner decides AI defaults; LibreWolf blocks them all. |
| `extensions.formautofill.addresses.supported` (622) | `"detect"` | `"on"` (modules/libpref/init/all.js:4017) [#if !defined(ANDROID) / #if MOZ_UPDATE_C]; `"detect"` (modules/libpref/init/all.js:4019) [#if !defined(ANDROID) / #if MOZ_UPDATE_C]; +1 more | **needs owner decision** | Philosophy / Works by default, stricter on demand | LibreWolf turns off the built-in password manager and form autofill. Not decided; turning them off makes logins harder on first launch. |
| `privacy.userContext.enabled` (627) | `true` | `true` (browser/app/profile/firefox.js:2873) | skip | none | Same as Firefox default. |
| `privacy.userContext.ui.enabled` (628) | `true` | `true` (browser/app/profile/firefox.js:2874) | skip | none | Same as Firefox default. |
| `privacy.containers.switchDuringNavigation.enabled` (631) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:18315) | skip | none | Container feature toggle; not a decision. |
| `devtools.debugger.remote-enabled` (636) | user `false` | `false, sticky` (modules/libpref/init/all.js:3946) [#ifdef MOZILLA_OFFICIAL]; `true, sticky` (modules/libpref/init/all.js:3950) [#ifdef MOZILLA_OFFICIAL (else)] | skip | none | Same as Firefox default for official builds. |
| `devtools.selfxss.count` (637) | `0` | `0` (browser/branding/official/pref/firefox-branding.js:48) | skip | none | Same as Firefox's own default (0), so it changes nothing; the self-XSS guard stays on. |
| `browser.shareqrcode.embed_logo` (639) | `false` | `true` (browser/app/profile/firefox.js:3690) | adapt | Foundation / Name and licence | QR codes embed the branding logo; fine once the logo is Glyph's. |

### UI, new tab and promotions

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `app.support.baseURL` (648) | `(long value, see line 648)` | `"https://support.mozilla.org/1/firefox/%VE...` (browser/app/profile/firefox.js:1699) | adapt | Foundation / Name and licence | Point at Glyph's help pages. |
| `browser.startup.homepage_override.mstone` (654) | `"ignore"` | unset; read in browser/components/BrowserContentHandler.sys.mjs | take | Background connections / Removed | No Mozilla 'What's new' page after updates. |
| `browser.uitour.enabled` (655) | locked `false` | `true` (browser/app/profile/firefox.js:249) | take | Background connections / Removed | UITour lets mozilla.org pages drive the browser UI. |
| `browser.uitour.url` (656) | locked `""` | `"https://www.mozilla.org/%LOCALE%/firefox/...` (browser/app/profile/firefox.js:251) | take | Background connections / Removed | UITour lets mozilla.org pages drive the browser UI. |
| `datareporting.policy.dataSubmissionPolicyAcceptedVersion` (657) | locked `999` | `0` (modules/libpref/init/all.js:3725) [#ifdef MOZ_DATA_REPORTING] | take | Privacy / Telemetry | Suppresses the data-submission infobar; no telemetry exists. |
| `datareporting.policy.dataSubmissionPolicyBypassNotification` (658) | locked `true` | `false` (modules/libpref/init/all.js:3730) [#ifdef MOZ_DATA_REPORTING] | take | Privacy / Telemetry | Suppresses the data-submission infobar; no telemetry exists. |
| `datareporting.policy.dataSubmissionPolicyNotifiedTime` (659) | locked `"32503679999000"` | `"0"` (modules/libpref/init/all.js:3724) [#ifdef MOZ_DATA_REPORTING] | take | Privacy / Telemetry | Suppresses the data-submission infobar; no telemetry exists. |
| `startup.homepage_override_nimbus_disable_wnp` (663) | locked `true` | `false` (browser/app/profile/firefox.js:3827) | take | Background connections / Removed | No Nimbus-driven What's New page. |
| `startup.homepage_welcome_url` (664) | `"about:blank"` | `"about:welcome"` (browser/branding/official/pref/firefox-branding.js:8) | adapt | Foundation / Name and licence | Replace with Glyph's first-run page (M3) instead of about:blank. |
| `startup.homepage_welcome_url.additional` (665) | `""` | `""` (browser/branding/official/pref/firefox-branding.js:9) | skip | none | Same as Firefox default. |
| `termsofuse.bypassNotification` (666) | locked `true` | `false` (browser/app/profile/firefox.js:1990) [#ifdef MOZILLA_OFFICIAL]; `true` (browser/app/profile/firefox.js:1992) [#ifdef MOZILLA_OFFICIAL (else)] | take | Foundation / Name and licence | Mozilla's terms of use don't apply to Glyph. |
| `browser.newtabpage.activity-stream.section.highlights.includeDownloads` (672) | `false` | `true` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1051) | skip | none | Local highlights; UI preference. |
| `browser.newtabpage.activity-stream.section.highlights.includeVisited` (676) | `false` | `true` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1035) | skip | none | Local highlights; UI preference. |
| `browser.newtabpage.activity-stream.system.showSponsored` (681) | `false` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:706) | take | Background connections / Removed | Sponsored content is removed. |
| `browser.newtabpage.activity-stream.showSponsored` (682) | `false` | `true` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:699) | take | Background connections / Removed | Sponsored content is removed. |
| `browser.newtabpage.activity-stream.showSponsoredCheckboxes` (683) | `false` | `true` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:2531) | take | Background connections / Removed | Sponsored content is removed. |
| `browser.newtabpage.activity-stream.showSponsoredTopSites` (684) | `false` | `true` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:714) | take | Background connections / Removed | Sponsored content is removed. |
| `browser.newtabpage.activity-stream.feeds.telemetry` (687) | locked `false` | set in code; read in browser/extensions/newtab/lib/Store.sys.mjs:128 | take | Privacy / Telemetry | New tab telemetry. |
| `browser.newtabpage.activity-stream.telemetry` (688) | locked `false` | `true` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1006) | take | Privacy / Telemetry | New tab telemetry. |
| `browser.newtabpage.activity-stream.default.sites` (689) | locked `""` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:676) | take | Background connections / Removed | Empties Mozilla's region partner shortcut list. |
| `browser.newtabpage.activity-stream.feeds.weatherfeed` (691) | `false` | set in code; read in browser/extensions/newtab/content-src/components/Weather/Weather.jsx:537 | take | Background connections / Keep | Weather fetches from Mozilla's Merino service; not on the Keep list. |
| `browser.newtabpage.activity-stream.widgets.system.enabled` (700) | `true` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1586) | skip | Background connections / Keep | LibreWolf makes new-tab widgets available everywhere (then off). Several (weather, stocks, horoscopes) fetch remote data; keep Firefox's gating. |
| `browser.newtabpage.activity-stream.widgets.enabled` (701) | `false` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1594) | take | Background connections / Keep | Widgets off by default; feedback goes to Mozilla. |
| `browser.newtabpage.activity-stream.widgets.feedback.enabled` (702) | `false` | `false` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:2216) | take | Background connections / Keep | Widgets off by default; feedback goes to Mozilla. |
| `browser.newtabpage.activity-stream.widgets.hideAllToast.enabled` (703) | `true` | `false` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:2223) | skip | none | UI toast. |
| `browser.newtabpage.activity-stream.widgets.marketGate.enabled` (704) | `false` | set in code; read in browser/extensions/newtab/lib/ActivityStream.sys.mjs:547 | skip | Background connections / Keep | LibreWolf makes new-tab widgets available everywhere (then off). Several (weather, stocks, horoscopes) fetch remote data; keep Firefox's gating. |
| `browser.newtabpage.activity-stream.widgets.system.clocks.enabled` (707) | `true` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1766) | skip | Background connections / Keep | Makes the widget available; see widgets.system.enabled. |
| `browser.newtabpage.activity-stream.widgets.system.crossword.enabled` (708) | `true` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1951) | skip | Background connections / Keep | Makes the widget available; see widgets.system.enabled. |
| `browser.newtabpage.activity-stream.widgets.system.focusTimer.enabled` (709) | `true` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1693) | skip | Background connections / Keep | Makes the widget available; see widgets.system.enabled. |
| `browser.newtabpage.activity-stream.widgets.system.horoscopes.enabled` (710) | `true` | `false` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1967) | skip | Background connections / Keep | Makes the widget available; see widgets.system.enabled. |
| `browser.newtabpage.activity-stream.widgets.system.lists.enabled` (711) | `true` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1624) | skip | Background connections / Keep | Makes the widget available; see widgets.system.enabled. |
| `browser.newtabpage.activity-stream.widgets.system.pictureOfTheDay.enabled` (712) | `true` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:2007) | skip | Background connections / Keep | Makes the widget available; see widgets.system.enabled. |
| `browser.newtabpage.activity-stream.widgets.system.privacy.enabled` (713) | `true` | `false` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1943) | skip | Background connections / Keep | Makes the widget available; see widgets.system.enabled. |
| `browser.newtabpage.activity-stream.widgets.system.recentSearches.enabled` (714) | `true` | `false` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1959) | skip | Background connections / Keep | Makes the widget available; see widgets.system.enabled. |
| `browser.newtabpage.activity-stream.widgets.system.solitaire.enabled` (715) | `true` | `false` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1983) | skip | Background connections / Keep | Makes the widget available; see widgets.system.enabled. |
| `browser.newtabpage.activity-stream.widgets.system.stocks.enabled` (716) | `true` | `false` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1999) | skip | Background connections / Keep | Makes the widget available; see widgets.system.enabled. |
| `browser.newtabpage.activity-stream.widgets.system.travel.enabled` (717) | `true` | `false` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1975) | skip | Background connections / Keep | Makes the widget available; see widgets.system.enabled. |
| `browser.newtabpage.activity-stream.widgets.system.weather.enabled` (718) | `true` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1730) | skip | Background connections / Keep | Makes the widget available; see widgets.system.enabled. |
| `browser.newtabpage.activity-stream.widgets.system.weatherForecast.enabled` (719) | `true` | `false` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1737) | skip | Background connections / Keep | Makes the widget available; see widgets.system.enabled. |
| `browser.newtabpage.activity-stream.widgets.system.wrexhamAFC.enabled` (720) | `false` | `false` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1991) | take | Background connections / Removed | Sponsored sports widget. |
| `browser.newtabpage.activity-stream.widgets.clocks.enabled` (723) | `false` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1759) | take | Background connections / Keep | Widget off by default (network-backed widgets are not on the Keep list; local ones harmless either way). |
| `browser.newtabpage.activity-stream.widgets.crossword.enabled` (724) | `false` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1833) | take | Background connections / Keep | Widget off by default (network-backed widgets are not on the Keep list; local ones harmless either way). |
| `browser.newtabpage.activity-stream.widgets.focusTimer.enabled` (725) | `false` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1686) | take | Background connections / Keep | Widget off by default (network-backed widgets are not on the Keep list; local ones harmless either way). |
| `browser.newtabpage.activity-stream.widgets.horoscopes.enabled` (726) | `false` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1880) | take | Background connections / Keep | Widget off by default (network-backed widgets are not on the Keep list; local ones harmless either way). |
| `browser.newtabpage.activity-stream.widgets.lists.enabled` (727) | `false` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1602) | take | Background connections / Keep | Widget off by default (network-backed widgets are not on the Keep list; local ones harmless either way). |
| `browser.newtabpage.activity-stream.widgets.pictureOfTheDay.enabled` (728) | `false` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1936) | take | Background connections / Keep | Widget off by default (network-backed widgets are not on the Keep list; local ones harmless either way). |
| `browser.newtabpage.activity-stream.widgets.privacy.enabled` (729) | `false` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1825) | take | Background connections / Keep | Widget off by default (network-backed widgets are not on the Keep list; local ones harmless either way). |
| `browser.newtabpage.activity-stream.widgets.recentSearches.enabled` (730) | `false` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1864) | take | Background connections / Keep | Widget off by default (network-backed widgets are not on the Keep list; local ones harmless either way). |
| `browser.newtabpage.activity-stream.widgets.solitaire.enabled` (731) | `false` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1904) | take | Background connections / Keep | Widget off by default (network-backed widgets are not on the Keep list; local ones harmless either way). |
| `browser.newtabpage.activity-stream.widgets.stocks.enabled` (732) | `false` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1848) | take | Background connections / Keep | Widget off by default (network-backed widgets are not on the Keep list; local ones harmless either way). |
| `browser.newtabpage.activity-stream.widgets.travel.enabled` (733) | `false` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1896) | take | Background connections / Keep | Widget off by default (network-backed widgets are not on the Keep list; local ones harmless either way). |
| `browser.newtabpage.activity-stream.widgets.weather.enabled` (734) | `false` | `true` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1723) | take | Background connections / Keep | Widget off by default (network-backed widgets are not on the Keep list; local ones harmless either way). |
| `browser.newtabpage.activity-stream.widgets.weatherForecast.enabled` (735) | `false` | `true` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1716) | take | Background connections / Keep | Widget off by default (network-backed widgets are not on the Keep list; local ones harmless either way). |
| `browser.newtabpage.activity-stream.widgets.wrexhamAFC.enabled` (736) | `false` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1928) | take | Background connections / Removed | Sponsored sports widget. |
| `browser.newtabpage.activity-stream.widgets.privacy.showVpnMessages` (739) | `false` | `false` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:2047) | take | Background connections / Removed | VPN promotions are removed. |
| `browser.newtabpage.activity-stream.discoverystream.carousel.enabled` (742) | `false` | `false` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1289) | take | Background connections / Removed | Pocket/stories are removed. |
| `browser.newtabpage.activity-stream.discoverystream.shortcuts.personalization.enabled` (745) | `false` | `true` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1332) | take | Background connections / Removed | Shortcut personalisation for stories/ads. |
| `browser.newtabpage.activity-stream.discoverystream.attribution.enabled` (748) | `false` | `false` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1347) | take | Background connections / Removed | Pocket/stories are removed. |
| `browser.newtabpage.activity-stream.feeds.topsites` (751) | `false` | `PREF_DEFAULT_VALUE_TOPSITES_ENABLED` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:685) | skip | none | Turns off local top-site shortcuts on new tab; history-based, not sponsored. Keep them (sponsored ones are removed separately). |
| `browser.newtabpage.activity-stream.feeds.system.topstories` (754) | `false` | set in code; read in browser/extensions/newtab/lib/AdsFeed.sys.mjs:51 | take | Background connections / Removed | Pocket/stories are removed. |
| `browser.newtabpage.activity-stream.feeds.section.topstories` (755) | `false` | `PREF_DEFAULT_VALUE_TOPSTORIES_ENABLED` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1066) | take | Background connections / Removed | Pocket/stories are removed. |
| `browser.newtabpage.activity-stream.showWebNotifications` (763) | `false` | `true` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:729) | take | Background connections / Removed | Mozilla messaging on new tab. |
| `browser.newtabpage.activity-stream.discoverystream.sections.contextualAds.region-config` (766) | locked `""` | `"US"` (browser/app/profile/firefox.js:2200) | take | Background connections / Removed | New tab ads and their endpoints are removed. |
| `browser.newtabpage.activity-stream.discoverystream.sections.contextualAds.locale-config` (767) | locked `""` | `"en-US,en-GB,en-CA"` (browser/app/profile/firefox.js:2202) | take | Background connections / Removed | New tab ads and their endpoints are removed. |
| `browser.newtabpage.activity-stream.discoverystream.reportAds.enabled` (769) | locked `false` | `true` (browser/app/profile/firefox.js:2165) | take | Background connections / Removed | New tab ads and their endpoints are removed. |
| `browser.newtabpage.activity-stream.discoverystream.sections.contextualAds.enabled` (770) | locked `false` | `(computed by getValue)` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1267) | take | Background connections / Removed | New tab ads and their endpoints are removed. |
| `browser.newtabpage.activity-stream.discoverystream.sections.adAllowedRanks` (771) | locked `""` | `""` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:1325) | take | Background connections / Removed | New tab ads and their endpoints are removed. |
| `browser.newtabpage.activity-stream.feeds.adsfeed` (772) | locked `false` | feed "adsfeed" registered in browser/extensions/newtab/lib/ActivityStream.sys.mjs:2772 | take | Background connections / Removed | New tab ads and their endpoints are removed. |
| `browser.newtabpage.activity-stream.unifiedAds.adsClient.enabled` (773) | locked `false` | `false` (browser/extensions/newtab/lib/ActivityStream.sys.mjs:790) | take | Background connections / Removed | New tab ads and their endpoints are removed. |
| `browser.newtabpage.activity-stream.unifiedAds.tiles.enabled` (777) | locked `false` | `true` (browser/app/profile/firefox.js:2010) | take | Background connections / Removed | New tab ads and their endpoints are removed. |
| `browser.newtabpage.activity-stream.unifiedAds.spocs.enabled` (778) | locked `false` | `true` (browser/app/profile/firefox.js:2011) | take | Background connections / Removed | New tab ads and their endpoints are removed. |
| `browser.newtabpage.activity-stream.unifiedAds.endpoint` (779) | locked `""` | `"https://ads.mozilla.org/"` (browser/app/profile/firefox.js:2012) | take | Background connections / Removed | New tab ads and their endpoints are removed. |
| `browser.newtabpage.activity-stream.unifiedAds.adsFeed.enabled` (780) | locked `false` | `false` (browser/app/profile/firefox.js:2013) | take | Background connections / Removed | New tab ads and their endpoints are removed. |
| `browser.newtabpage.activity-stream.unifiedAds.ohttp.enabled` (781) | locked `true` | `true` (browser/app/profile/firefox.js:2014) | take | Background connections / Removed | New tab ads and their endpoints are removed. |
| `browser.newtabpage.activity-stream.discoverystream.merino-feed-experiment` (782) | locked `false` | `false` (browser/app/profile/firefox.js:2217) | take | Background connections / Removed | New tab ads and their endpoints are removed. |
| `browser.newtabpage.activity-stream.telemetry.privatePing.dwellTime.enabled` (784) | locked `false` | `false` (browser/app/profile/firefox.js:2231) | take | Privacy / Telemetry |  |
| `browser.sessionstore.newTabOnRestore.showSetting` (787) | `true` | `false` (browser/app/profile/firefox.js:1580) | skip | none | UI setting. |
| `browser.contentblocking.report.lockwise.enabled` (792) | `false` | `true` (browser/app/profile/firefox.js:2805) | skip | none | Password section on about:protections; tied to the password-manager question. |
| `browser.contentblocking.report.hide_vpn_banner` (793) | locked `true` | `false` (browser/app/profile/firefox.js:2837) | take | Background connections / Removed | VPN promotions are removed. |
| `browser.contentblocking.report.show_mobile_app` (794) | locked `false` | `true` (browser/app/profile/firefox.js:2815) | take | Background connections / Removed | Firefox mobile app promo. |
| `browser.vpn_promo.enabled` (795) | locked `false` | `true` (browser/app/profile/firefox.js:2825) | take | Background connections / Removed | VPN promotions are removed. |
| `browser.ipProtection.upgradeNotAvailable` (796) | locked `true` | `false` (browser/app/profile/firefox.js:3886) | take | Background connections / Removed | VPN promotions are removed. |
| `extensions.htmlaboutaddons.recommendations.enabled` (798) | `false` | `true` (modules/libpref/init/all.js:3129) | take | Background connections / Removed | Mozilla's curated recommendations in about:addons (fetched from AMO's discovery API). Search and install from AMO still work. |
| `extensions.getAddons.showPane` (799) | `false` | unset; code default true (browser/base/content/browser-addons.js:2511) | take | Background connections / Removed | Mozilla's curated recommendations in about:addons (fetched from AMO's discovery API). Search and install from AMO still work. |
| `browser.topsites.useRemoteSetting` (801) | `false` | `true` (browser/app/profile/firefox.js:1963) | take | Background connections / Removed | Sponsored shortcuts (Contile) are removed. |
| `browser.topsites.contile.enabled` (802) | `false` | `true` (browser/app/profile/firefox.js:1965) | take | Background connections / Removed | Sponsored shortcuts (Contile) are removed. |
| `browser.aboutConfig.showWarning` (804) | `false` | `true` (browser/app/profile/firefox.js:3182) | skip | none | UI preference. |
| `browser.shell.displayKitImageBehindSetDefaultBrowserButton` (807) | `"off"` | `"off"` (browser/app/profile/firefox.js:324) [#if defined(XP_WIN)] | skip | none | Same as Firefox default. |
| `browser.netError.illustration.enabled` (808) | `false` | `true` (browser/app/profile/firefox.js:1481) | take | Foundation / Name and licence | Error pages show Firefox's mascot art. |
| `identity.fxaccounts.toolbar.appMenuSignInPromo.dismissed` (809) | `true` | `false` (browser/app/profile/firefox.js:3237) | take | Background connections / Removed | Mozilla account promotion is removed. |
| `browser.privatebrowsing.introAnimationShown` (810) | `true` | `false` (browser/app/profile/firefox.js:1068) | skip | none | First-use hints; UI preference. |
| `browser.tabs.firefox-view.importHistory.dismissed` (811) | `true` | unset; read in browser/components/firefoxview/HistoryController.sys.mjs | skip | none | First-use hints; UI preference. |
| `sidebar.verticalTabs.dragToPinPromo.dismissed` (812) | `true` | `false` (browser/app/profile/firefox.js:2352) | skip | none | First-use hints; UI preference. |
| `browser.newtabpage.activity-stream.asrouter.providers.cfr` (820) | locked `"null"` | `"{\"id\":\"cfr\",\"enabled\":true,\"type\"...` (browser/app/profile/firefox.js:2110) | take | Background connections / Removed | Remote Mozilla messaging/recommendations (CFR) and Nimbus messaging experiments. |
| `browser.newtabpage.activity-stream.asrouter.providers.message-groups` (821) | locked `"null"` | `"{\"id\":\"message-groups\",\"enabled\":tr...` (browser/app/profile/firefox.js:2108) | take | Background connections / Removed | Remote Mozilla messaging/recommendations (CFR) and Nimbus messaging experiments. |
| `browser.newtabpage.activity-stream.asrouter.providers.messaging-experiments` (822) | locked `"null"` | `"{\"id\":\"messaging-experiments\",\"enabl...` (browser/app/profile/firefox.js:2111) | take | Background connections / Removed | Remote Mozilla messaging/recommendations (CFR) and Nimbus messaging experiments. |
| `browser.newtabpage.activity-stream.asrouter.providers.onboarding` (823) | locked `"null"` | `"{\"id\":\"onboarding\",\"type\":\"local\"...` (browser/app/profile/firefox.js:2109) | adapt | Foundation / Name and licence | Local onboarding is Firefox-branded; disable it, then Glyph's first-run screen (M3) replaces it. Requires shortcut.patch on Windows (see patches). |
| `identity.fxaccounts.toolbar.pxiToolbarEnabled` (829) | locked `false` | `true` (browser/app/profile/firefox.js:3225) | take | Background connections / Removed | Mozilla account promotion is removed. |
| `sidebar.main.tools` (831) | `"history"` | `""` (browser/app/profile/firefox.js:2349) | **needs owner decision** | none | LibreWolf leaves only History in the sidebar, removing the AI chatbot and Synced Tabs. Synced Tabs goes with 'Sync: none'; the chatbot depends on the AI decision. |
| `browser.preferences.experimental.hidden` (834) | `true` | `false` (browser/app/profile/firefox.js:1539) | take | Background connections / Removed | Firefox Labs is Nimbus-driven (studies are removed). |
| `browser.urlbar.trustPanel.breachAlerts` (837) | `false` | `true` (browser/app/profile/firefox.js:520) | take | Background connections / Removed | Firefox Monitor breach alerts; Mozilla service promotion. |
| `browser.urlbar.trackerCount.enabled` (840) | `false` | `true` (browser/app/profile/firefox.js:516) | skip | none | Tracker counter in the address bar; Glyph's shield (M3) decides this UI. |
| `browser.urlbar.trackerCountShown` (841) | `true` | false (browser/components/urlbar/UrlbarPrefs.sys.mjs:685) | skip | none | Tracker counter in the address bar; Glyph's shield (M3) decides this UI. |
| `browser.promo.syncPromo.bookmarks.signin.dismissed` (844) | `true` | unset; built at runtime in browser/components/customizableui/content/sync-promo.mjs:88 | take | Usability / Sync | Sync promos; prefs are built at runtime from browser.promo.syncPromo.<type>. (sync-promo.mjs:88). |
| `browser.promo.syncPromo.bookmarks.turnonsync.dismissed` (845) | `true` | unset; built at runtime in browser/components/customizableui/content/sync-promo.mjs:88 | take | Usability / Sync | Sync promos; prefs are built at runtime from browser.promo.syncPromo.<type>. (sync-promo.mjs:88). |
| `browser.promo.syncPromo.bookmarks.connectdevice.dismissed` (846) | `true` | unset; built at runtime in browser/components/customizableui/content/sync-promo.mjs:88 | take | Usability / Sync | Sync promos; prefs are built at runtime from browser.promo.syncPromo.<type>. (sync-promo.mjs:88). |
| `browser.promo.syncPromo.history.connectdevice.dismissed` (847) | `true` | unset; built at runtime in browser/components/customizableui/content/sync-promo.mjs:88 | take | Usability / Sync | Sync promos; prefs are built at runtime from browser.promo.syncPromo.<type>. (sync-promo.mjs:88). |
| `browser.promo.syncPromo.history.signin.dismissed` (848) | `true` | unset; built at runtime in browser/components/customizableui/content/sync-promo.mjs:88 | take | Usability / Sync | Sync promos; prefs are built at runtime from browser.promo.syncPromo.<type>. (sync-promo.mjs:88). |
| `browser.promo.syncPromo.history.turnonsync.dismissed` (849) | `true` | unset; built at runtime in browser/components/customizableui/content/sync-promo.mjs:88 | take | Usability / Sync | Sync promos; prefs are built at runtime from browser.promo.syncPromo.<type>. (sync-promo.mjs:88). |
| `browser.vpn_promo.enabled` (852) | `false` | `true` (browser/app/profile/firefox.js:2825) | take | Background connections / Removed | VPN promotions are removed. |
| `browser.promo.pin.enabled` (853) | `false` | `true` (browser/app/profile/firefox.js:2832) | skip | none | Pin-to-taskbar promo; not a Mozilla service. |
| `browser.promo.relay.enabled` (854) | `false` | `true` (browser/app/profile/firefox.js:2835) | take | Background connections / Removed | Relay promotion is removed. |
| `browser.netError.searchCTA.enabled` (858) | `false` | `true` (browser/app/profile/firefox.js:1486) [#ifdef NIGHTLY_BUILD]; `false` (browser/app/profile/firefox.js:1488) [#ifdef NIGHTLY_BUILD (else)] | skip | none | Same as Firefox release default. |
| `browser.urlbar.share-button.enabled` (861) | `false` | `false` (browser/app/profile/firefox.js:3203) | skip | none | Same as Firefox default. |
| `gecko.handlerService.defaultHandlersVersion` (865) | locked `999` | unset; read in uriloader/exthandler/ExtHandlerService.sys.mjs | take | Background connections / Removed | Stops Firefox adding region partner web handlers (ExtHandlerService.sys.mjs). |
| `browser.uiCustomization.state` (868) | `(long value, see line 868)` | `""` (browser/app/profile/firefox.js:2561) | adapt | Privacy / Ad and tracker blocking | Default toolbar with the uBO button pinned. Rebuild for Glyph: drop fxa-toolbar-menu-button (no account) and decide on ai-window-toggle with the AI question. |
| `browser.toolbarbuttons.introduced.sidebar-button` (869) | `true` | unset; read in browser/components/customizableui/CustomizableUI.sys.mjs | skip | none | UI. |
| `layout.forms.reveal-password-button.enabled` (872) | `true` | `false` (modules/libpref/init/StaticPrefList.yaml:11914) | skip | none | UI features, not decisions. |
| `browser.fireButton.enabled` (874) | `true` | `false` (browser/app/profile/firefox.js:3765) | skip | none | UI features, not decisions. |
| `browser.highlightToSearch.featureGate` (877) | `true` | `false` (browser/app/profile/firefox.js:1020) | skip | none | LibreWolf enables the feature then turns it off; leave Firefox's gating. |
| `browser.highlightToSearch.enabled` (878) | `false` | `true` (browser/app/profile/firefox.js:1023) | skip | none | LibreWolf enables the feature then turns it off; leave Firefox's gating. |
| `browser.highlightToSearch.callout.seen` (879) | `true` | `false` (browser/app/profile/firefox.js:1041) | skip | none | LibreWolf enables the feature then turns it off; leave Firefox's gating. |

### Windows and macOS

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `app.update.service.enabled` (963) | locked `false` | `true` (browser/app/profile/firefox.js:174) [#ifdef MOZ_MAINTENANCE_SERVICE] | **needs owner decision** | Security / Updates | Maintenance service gives silent Windows updates without UAC but trusts only signed updater binaries; code signing is 'later'. Decide whether v1 installs the service. |
| `default-browser-agent.enabled` (966) | locked `false` | `true` (browser/app/profile/firefox.js:3659) [#ifdef XP_WIN] | take | Privacy / Telemetry | Windows default-browser agent reports telemetry. |
| `browser.startup.windowsLaunchOnLogin.defaultEnabled` (967) | `false` | `false` (browser/app/profile/firefox.js:370) [#ifndef XP_LINUX] | skip | none | Same as Firefox default. |
| `toolkit.winRegisterApplicationRestart` (968) | cleared | `true` (browser/app/profile/firefox.js:2328) [#if defined(XP_WIN)] | skip | none | LibreWolf clears a value it set in the past. |
| `browser.startup.windowsLaunchOnLogin.disableLaunchOnLoginPrompt` (969) | `true` | **gone in 161** | skip | none | Gone in 161 (only in a test file). |
| `librewolf.browser.createdShortcut` (973) | `false` | n/a (read by a LibreWolf patch) | adapt | none | Pref of shortcut.patch; rename if taken. |
| `browser.shell.customIcon.enabled` (977) | locked `false` | `true` (browser/app/profile/firefox.js:326) [#if defined(XP_WIN)] | adapt | Foundation / Name and licence | Alternative app icons are Firefox art; off until Glyph ships its own. |
| `app.backgroundNotifications.helper.available` (980) | `true` | `false` (browser/app/profile/firefox.js:3670) [#ifdef XP_WIN] | skip | none | Windows background notification helper; not decided, Firefox keeps it unavailable. |
| `app.backgroundNotifications.helper.enabled` (981) | `false` | `false` (browser/app/profile/firefox.js:3671) [#ifdef XP_WIN] | skip | none | Windows background notification helper; not decided, Firefox keeps it unavailable. |
| `browser.macAppMenu.setAsDefaultShown` (989) | `false` | `false` (browser/app/profile/firefox.js:3942) [#ifdef XP_MACOSX] | skip | none | Same as Firefox default. |

### LibreWolf-specific prefs (read by its patches)

| Pref (librewolf.cfg line) | LibreWolf | Firefox 161 default | Verdict | Decision | Why |
|---|---|---|---|---|---|
| `librewolf.cfg.version` (10) | locked `"8.6"` | n/a (read by a LibreWolf patch) | skip | none | LibreWolf's own settings version marker. |
| `librewolf.uBO.assetsBootstrapLocation` (996) | `(long value, see line 996)` | n/a (read by a LibreWolf patch) | skip | Privacy / Ad and tracker blocking | Makes uBO fetch its whole filter-list catalogue from librewolf.dev. Glyph can enable the phishing list through the 3rdparty policy (managed storage) instead, with no vendor server; see the uBO section. |
| `librewolf.aboutMenu.checkVersion` (1000) | `false` | n/a (read by a LibreWolf patch) | skip | none | Read by about:librewolf only. |
| `librewolf.debugger.force_detach` (1001) | `false` | n/a (read by a LibreWolf patch) | skip | none | Prefs of devtools-bypass.patch. |
| `librewolf.console.logging_disabled` (1002) | `false` | n/a (read by a LibreWolf patch) | skip | none | Prefs of devtools-bypass.patch. |
| `librewolf.services.settings.allowedCollections` (1003) | `(long value, see line 1003)` | n/a (read by a LibreWolf patch) | adapt | Background connections / Keep | Prefs of rs-blocker.patch. Rebuild the allowlist from the Keep list (security-state/*, blocklists/*, CRLite, webcompat-interventions, tracking-protection lists...). |
| `librewolf.services.settings.allowedCollectionsFromDump` (1007) | `(long value, see line 1007)` | n/a (read by a LibreWolf patch) | adapt | Background connections / Keep | Prefs of rs-blocker.patch. Rebuild the allowlist from the Keep list (security-state/*, blocklists/*, CRLite, webcompat-interventions, tracking-protection lists...). |
| `librewolf.getBrowserInfo.setToFirefoxDefaults` (1012) | `true` | n/a (read by a LibreWolf patch) | adapt | Usability / Extensions | Pref of vendor-name.patch; rename to a `glyph.*` pref with the patch. |
| `librewolf.devHelpers` (1015) | `false` | n/a (read by a LibreWolf patch) | skip | none | Pref of moz-official.patch dev helpers. |
| `librewolf.externalWallpapers.enabled` (1018) | `false` | n/a (read by a LibreWolf patch) | take | Background connections / Keep | Pref of wallpapers.patch (rename to glyph.*). |
| `librewolf.migration.show_doh_notification` (1021) | `false` | n/a (read by a LibreWolf patch) | skip | none | LibreWolf migration. |
| `librewolf.nova.tweaks` (1024) | `false` | n/a (read by a LibreWolf patch) | skip | none | LibreWolf CSS tweaks. |
## 4. Policies

All 23 top-level entries of `settings/distribution/policies.json`. Each policy name exists in Firefox 161's `browser/components/enterprisepolicies/Policies.sys.mjs`.

| Policy | LibreWolf value | Verdict | Decision | Why |
|---|---|---|---|---|
| `AIControls` | Translations available; PDFAltText, SmartTabGroups, LinkPreviewKeyPoints, SidebarChatbot, SmartWindow, SpeechRecognition blocked | **needs owner decision** | owner decision 1 (AI) | Translations run locally; the blocked features include network-backed ones. |
| `AppUpdateURL` | `https://localhost` | adapt | Security / Updates | Points the updater at a dead URL. Glyph points it at its own feed, or leaves the URL to `updater.patch`. |
| `ContentAnalysis` | disabled, all interception points off | take | none | Enterprise DLP; no effect without an agent. Keeps a third-party agent out of clipboard and uploads. |
| `DisableAppUpdate` | `true` | skip | Security / Updates | Glyph has a built-in auto-updater. |
| `DisableDefaultBrowserAgent` | `true` | take | Privacy / Telemetry | The Windows agent reports telemetry. |
| `DisableFeedbackCommands` | `true` | take | Background connections / Removed | Removes "Submit feedback" menus that go to Mozilla. |
| `DisableFirefoxStudies` | `true` | take | Privacy / Telemetry | No studies. |
| `DisableRemoteImprovements` | `true` | take | Privacy / Telemetry | Disallows Nimbus rollouts (`Policies.sys.mjs:1398`). |
| `DisableSetDesktopBackground` | `false` | skip | none | Firefox's default; a no-op. |
| `DisableTelemetry` | `true` | take | Privacy / Telemetry | |
| `DontCheckDefaultBrowser` | `true` | **needs owner decision** | owner decision 10 | Whether Glyph asks to be the default browser isn't decided. |
| `WebsiteFilter` | blocks and excepts `https://localhost/*` | skip | none | Blocks and excepts the same URL, so it is effectively a no-op. |
| `EncryptedMediaExtensions` | `Enabled: false` | skip | Usability / DRM | **Breaks Netflix and Spotify.** Glyph asks on the first site that needs DRM. |
| `ExtensionSettings` | `"*"`: allowed, types dictionary/extension/sitepermission/theme (no language packs); uBO: `normal_installed` from `https://addons.mozilla.org/firefox/downloads/latest/uBlock0@raymondhill.net/latest.xpi`, `private_browsing: true` | adapt | Privacy / Ad and tracker blocking; Usability / Extensions | Keep uBO non-removable and allowed in private windows, but install the pinned bundled XPI (section 5). Blocking language packs depends on owner decision 3. |
| `FirefoxHome` | Weather, TopSites, SponsoredTopSites, Highlights, Stories, SponsoredStories all false | adapt | Background connections / Removed | Take Stories, SponsoredStories, SponsoredTopSites and Weather (network-backed) off. Keep the local TopSites and Highlights. |
| `FirefoxSuggest` | WebSuggestions, SponsoredSuggestions, ImproveSuggest false | take | Background connections / Removed | |
| `HttpsOnlyMode` | `"enabled"` (default on, user can change) | **needs owner decision** | owner decision 6 | Sets `dom.security.https_only_mode=true`; HTTP-only sites get an interstitial. Firefox 161 already has HTTPS-First. |
| `LocalNetworkAccess` | Enabled, BlockTrackers, EnablePrompting | take | none | Firefox 161 already defaults `network.lna.enabled` and `network.lna.blocking` to true (StaticPrefList.yaml:16191, 16197). This adds `network.lna.block_trackers=true`, which only blocks trackers reaching local addresses. |
| `NoDefaultBookmarks` | `true` | take | Foundation / Name and licence | Default bookmarks are Mozilla/Firefox pages. |
| `OverridePostUpdatePage` | `""` | take | Background connections / Removed | No Mozilla "What's new" page. |
| `SkipTermsOfUse` | `true` | take | Foundation / Name and licence | Mozilla's terms don't apply to Glyph. |
| `SupportMenu` | "LibreWolf Issue Tracker" → `https://librewolf.dev/librewolf/issues` | adapt | Privacy / Telemetry (crash reports are copied into GitHub issues) | Point at Glyph's GitHub issues. |
| `UserMessaging` | UrlbarInterventions, MoreFromMozilla, FirefoxLabs false; SkipOnboarding true | take | Background connections / Removed | No Mozilla messaging or Labs. SkipOnboarding needs `shortcut.patch` on Windows; Glyph's own first-run screen (M3) replaces onboarding. |

## 5. Other changes

### uBlock Origin: exactly how LibreWolf does it

1. **It is not in the build.** `policies.json` → `ExtensionSettings` → `uBlock0@raymondhill.net` sets `installation_mode: "normal_installed"`, `install_url: https://addons.mozilla.org/firefox/downloads/latest/uBlock0@raymondhill.net/latest.xpi` and `private_browsing: true`. On startup Firefox calls `installAddonFromURL` (`browser/components/enterprisepolicies/Policies.sys.mjs:1885`), so the first launch downloads the latest AMO release, unpinned. `normal_installed` adds `disallowFeature("uninstall-extension:…")` (line ~1905): uBO can be disabled but not removed.
2. **Its list catalogue is redirected.** `custom-ubo-assets-bootstrap-location.patch` makes `storage.managed.get()` for uBO return `adminSettings.assetsBootstrapLocation` = `librewolf.uBO.assetsBootstrapLocation` (`librewolf.cfg:996`, `https://librewolf.dev/librewolf/source/raw/branch/main/assets/uBOAssets.json`). That file (`assets/uBOAssets.json`) is uBO's upstream `assets.json`, regenerated by `scripts/update-ubo-assets.sh`. The script turns on `curben-phishing` and `adguard-spyware-url`, adds DandelionSprout's "Actually Legitimate URL Shortener Tool", and points the file's own `contentURL` back at librewolf.dev (refreshed every 13 days). The lists on by default are: ublock-filters, ublock-badware, ublock-privacy, ublock-unbreak, ublock-quick-fixes, easylist, adguard-spyware-url, easyprivacy, urlhaus-1, curben-phishing, plowe-0, LegitimateURLShortener.
3. **Toolbar.** `browser.uiCustomization.state` (`librewolf.cfg:868`) pins `ublock0_raymondhill_net-browser-action` to the nav bar.

**For Glyph** (*Privacy / Ad and tracker blocking*; PLAN.md `extensions/`):
- Ship the pinned, checksummed, AMO-signed XPI as `distribution/extensions/uBlock0@raymondhill.net.xpi`. Firefox installs distribution add-ons into new profiles (`installDistributionAddons`, `toolkit/mozapps/extensions/internal/XPIProvider.sys.mjs:3371`, pref `extensions.installDistroAddons`, default true). Because the XPI stays AMO-signed, normal AMO updates continue, as the Keep list allows.
- Keep the `ExtensionSettings` entry without `install_url`, to keep uBO non-removable (`normal_installed`) and on in private windows. Check in M1 that `normal_installed` without `install_url` doesn't trigger `installAddonFromRepository` before the distribution copy is installed (`Policies.sys.mjs:1893-1903`).
- Turn on the phishing list through the `3rdparty` policy: `policies.json` → `"3rdparty": {"Extensions": {"uBlock0@raymondhill.net": {...}}}`, which Firefox serves as uBO's managed storage (`toolkit/components/extensions/parent/ext-storage.js:83-86`, `Policies.sys.mjs:152`). Don't use uBO's `toOverwrite.filterLists` naively: it replaces the whole list selection, not adds to it, and uBO reapplies it on every launch (uBO `storage.js` `restoreAdminSettings`, `start.js:301`). Listing only `curben-phishing` would turn off every other list, including the user's own filters; and even a complete list resets any list the user adds on the next launch, which clashes with "stricter on demand". The bundling track must pick between writing out the full default set and accepting the reset, or another mechanism (for example uBO's own default list selection in a pinned build). `ublock-badware` and `urlhaus-1` are already on by default. No patch is needed and nothing is fetched from a vendor server. Verify the exact managed-storage keys against the pinned uBO version.
- Pin the uBO toolbar button the same way, in Glyph's `browser.uiCustomization.state`.

### Build configuration (`assets/mozconfig.new`, copied to `mozconfig` by `patch.sh`)

| Item | Verdict | Decision / note |
|---|---|---|
| `--disable-crashreporter`, `MOZ_CRASHREPORTER=0` | skip | Privacy / Telemetry: crash reports stay local, so the crash reporter must be built; upload is removed by prefs and the telemetry patch. |
| `--disable-updater` | skip | Security / Updates: Glyph needs the updater. (LibreWolf still carries `updater.patch`, MAR keys and `app.update.*` prefs, which only matter in builds that turn it back on.) |
| `--disable-default-browser-agent` | take | Privacy / Telemetry |
| `MOZ_TELEMETRY_REPORTING=`, `MOZ_DATA_REPORTING=0`, `MOZ_SERVICES_HEALTHREPORT=0` | take | Privacy / Telemetry |
| `MOZILLA_OFFICIAL=1` | take | Needed for release behaviour; interacts with `moz-official.patch` (CDM verification) and official-only pref defaults. |
| `MOZ_REQUIRE_SIGNING=` (empty) | skip | Usability / Extensions: keep extension signing required, so only signed (AMO) extensions run. |
| `--enable-proxy-bypass-protection` | skip | none; it also disables share-URL menus unless `browser.menu.share_url.allow` is set. |
| `--enable-hardening`, `--enable-stl-hardening`, `-ftrivial-auto-var-init=zero -fwrapv`, `--enable-replace-malloc` | take | none; security hardening with no user-visible effect. Check the build-time cost in S1. |
| `--with-app-name=librewolf`, `--with-distribution-id='net.librewolf'`, `--with-branding=browser/branding/librewolf`, `MOZ_APP_REMOTINGNAME=LibreWolf` | adapt | Foundation / Name and licence |
| `--with-l10n-base=$PWD/lw/l10n` | needs owner decision | owner decision 3 (locales). |

### `scripts/patch.sh` steps besides the patches

| Step | Verdict | Note |
|---|---|---|
| `sed` two checksums in `third_party/rust/glean-core/.cargo-checksum.json` | take | Required by `disable-data-reporting-at-compile-time.patch`, which edits vendored glean-core. |
| `sed follows_collection_enabled: false → true` in every `*.yaml` | take | Privacy / Telemetry: all Glean pings obey the data-collection switch. |
| `rm` of `OpenAIPipeline.mjs` and `toolkit/components/ml/vendor/openai/` | needs owner decision | owner decision 1 (goes with `remove-openai.patch`). |
| Copy `themes/browser/` (branding) and `assets/icons/{jit,webgl,webgl-blocked}.svg` | adapt / skip | Branding: adapt with Glyph art. Icons: skip (JIT/WebGL patches skipped). |
| Replace `services/settings/dumps/main/search-config-v2.json` and `search-config-icons.json` | adapt | Privacy / Default search. LibreWolf's config has only DuckDuckGo (global default, also in private windows), Startpage, Mojeek and Wikipedia. Glyph needs DuckDuckGo as default; whether to keep Firefox's other engines isn't decided, so that is the open part. With `rs-blocker.patch`, `main/search-config-v2` is dump-only, so the bundled file is final. |
| Copy Mojeek icon dump | skip | Goes with `add-mojeek.patch`. |
| Copy `marsigner.der` / `marsigner2.der` over `toolkit/mozapps/update/updater/release_{primary,secondary}.der` | adapt | Security / Updates: Glyph's own signing key (S3). |
| Copy `about:librewolf` page files | skip | Goes with `about-librewolf.patch`. |
| Copy `librewolf.cfg`, `policies.json`, `local-settings.js` to `lw/` | adapt | Goes with `lw-dir.patch`. |
| Write `browser/config/version.txt` and `version_display.txt` (`161.0.1-1`) | adapt | Glyph's own version scheme. |
| Clone `https://librewolf.dev/mirror/firefox-l10n` at build time and overlay LibreWolf strings | needs owner decision | owner decision 3; a build-time network fetch from a third party. |
| `sed Firefox → LibreWolf` in every `appstrings.properties` | adapt | Foundation / Name and licence. |

### Branding (`themes/browser/branding/librewolf/`)

A full branding folder: icons in all sizes, `.icns`/`.ico`, installer bitmaps (`wizHeader.bmp`, `bgstub*.jpg`, `branding.nsi`), MSIX assets, `configure.sh` (`MOZ_APP_NAME=librewolf`, `MOZ_APP_BASENAME=LibreWolf`, `MOZ_APP_DISPLAYNAME=LibreWolf`, `MOZ_APP_REMOTINGNAME=librewolf`), `locales/` and an empty `pref/firefox-branding.js`. Verdict **adapt** (*Foundation / Name and licence*): copy the folder's structure for `branding/glyph/`, not its art. With an empty `firefox-branding.js`, LibreWolf moves update-related prefs into `librewolf.cfg`. Glyph should put `app.update.*` timing and URLs in its branding prefs or `glyph.cfg`, not both.

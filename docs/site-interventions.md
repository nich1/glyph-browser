# Site interventions: fixing specific broken sites

Research for the third part of M2 (`docs/PLAN.md`): "a mechanism for fixing
specific broken sites, building on Firefox's own site interventions". It
describes how Firefox 161.0.1 fixes individual sites, what Glyph can add on
top without breaking the patch-set model or the Background connections list
in `docs/DECISIONS.md`, and recommends a first step. Nothing here changes a
decision; two questions for the owner are marked.

All paths are in the Firefox 161.0.1 release source (`version`;
`browser/config/version.txt` = 161.0.1) unless they start with `settings/`,
`patches/`, `tests/` or `docs/`, which are this repository.

## 1. Summary and recommendation

- Firefox already carries hundreds of site fixes in a built-in add-on,
  **WebCompat Interventions** (`webcompat@mozilla.org`, version 161.1.0).
  Glyph builds it unchanged and does not turn it off, so every Glyph build
  already gets Mozilla's fixes, and Mozilla's updates to them through Remote
  Settings, the same service and poll as CRLite and the blocklists.
- **Do not patch Mozilla's add-on to add Glyph's fixes.** Any update Mozilla
  publishes replaces the add-on's whole intervention list, so Glyph's entries
  would silently disappear (section 2.6), and the patch would touch files
  Mozilla edits in every release.
- **Recommended mechanism, in two layers:**
  1. **Preferences first.** Most of what Glyph changes on top of Firefox is
     Fingerprinting Protection in all windows. Firefox has a per-site
     preference for exactly that,
     `privacy.fingerprintingProtection.granularOverrides`, which Glyph can set
     in `settings/glyph.cfg` with no patch (section 3.3). DNS over HTTPS has a
     per-domain exclusion preference too.
  2. **A small Glyph built-in add-on, only when a fix needs CSS, a script or a
     user-agent change.** Firefox registers every add-on found under the
     built-in add-ons folder automatically; built-in add-ons need no signing
     (section 3.2). Its fixes ship with Glyph releases through Glyph's own
     update feed, which is already on the Keep list.
- **Smallest first step:** make the smoke test prove that Mozilla's
  interventions are live in Glyph builds (the add-on is active, its
  interventions switch is on, and how many interventions it has loaded),
  and record `privacy.fingerprintingProtection.granularOverrides` next to
  the other prefs it reads. That is a change to `tests/compat/run.py` only,
  and it guards the layer that does most of the work. The first
  `granularOverrides` entry follows when the manual checklist
  (`tests/compat/MANUAL.md`) confirms a breakage caused by Fingerprinting
  Protection. The built-in add-on waits for a breakage that preferences
  cannot fix.
- **Owner decisions** (section 4.3, 2026-12-05): the two Mozilla Remote
  Settings collections for site fixes count as "blocklists from Mozilla" and
  stay on; Firefox's system add-on update check is turned off (#27).

## 2. How Firefox 161's WebCompat add-on works

### 2.1 Packaging and loading

- **Source:** `browser/extensions/webcompat/`, built through
  `browser/extensions/moz.build:5-12` (`"webcompat"` in `DIRS`).
- **Identity:** `manifest.json:2-11`: name "Web Compatibility
  Interventions", version `161.1.0`, id `webcompat@mozilla.org`. It is a
  Manifest V2 WebExtension with privileged permissions (`mozillaAddons`,
  `webRequestBlocking`, `<all_urls>`, `manifest.json:82-91`) and eight
  experiment APIs (`manifest.json:13-78`) for reading prefs, Remote
  Settings, tracking protection and the `about:compat` page.
- **Packed into `omni.ja`:** `jar.mn:9-16` copies it to
  `browser.jar` under `builtin-addons/webcompat/`. At build time
  `toolkit/mozapps/extensions/gen_built_in_addons.py:88-105` lists every
  `builtin-addons/*/manifest.json` (flag set in
  `toolkit/mozapps/extensions/moz.build:25-38`) into
  `chrome://browser/content/built_in_addons.json`
  (`XPIProvider.sys.mjs:86`), with its id, version and
  `resource://builtin-addons/<folder>/` URL.
- **Registered at startup** by the `app-builtin-addons` location,
  `SystemBuiltInLocation` (`toolkit/mozapps/extensions/internal/XPIProvider.sys.mjs:1036-1078`),
  which reads that JSON. Built-in add-ons need no signature
  (`toolkit/mozapps/extensions/internal/XPIDatabase.sys.mjs:456-460`).
- **`about:compat`:** the add-on registers this page
  (`components.conf:8-15`, `about-compat/`). It lists active interventions
  and SmartBlock fixes and lets the user turn each off
  (`lib/about_compat_broker.js`; labels in
  `toolkit/locales/en-US/toolkit/about/aboutCompat.ftl:7`, `:21`).

### 2.2 Interventions

- **Data:** one JSON file per site in `data/interventions/` (407 files in
  161.0.1), validated against `intervention_schema.json` and compiled at
  build time by `codegen.py` (`generate_run_js_and_files`, `:509`; it reads
  every `*.json` in the folder, `:546`) into `run.js`, whose
  `AVAILABLE_INTERVENTIONS` (`run.js:13-14`) is filled in during the build
  (`generate_files.mozbuild:6-22`, `moz.build:11-23`).
- **What one intervention can do** (`intervention_schema.json:242-337`):
  inject CSS (`css`), inject scripts (`content_scripts`, files in
  `injections/js/`, 65 in 161.0.1), change the user agent (`ua_string`),
  alter request or response headers, hide alerts or messages, change the
  meta viewport, run a script before a request, or replace a string in a
  request.
- **When it applies:** `platforms` or `not_platforms` (one is required,
  `intervention_schema.json:333-336`), `min_version`/`max_version`,
  `only_channels`/`not_channels`, `skip_if`, and `pref_check`, which may only
  test six allowlisted global prefs
  (`experiment-apis/aboutConfigPrefs.js:10-21`). The channel is derived from
  the version string, not the update channel
  (`experiment-apis/appConstants.js:39-48`): "161.0.1" counts as `stable`,
  so Glyph's build channel does not hide any intervention.
- **Example:** `data/interventions/1836872-docs.google.com.json` fixes
  Google Docs menus with CSS, but only when
  `layout.css.fake-webkit-scrollbar.enabled` is false (it defaults to true
  on 161, so the entry is inactive); `1280834-bankofamerica.com.json` gives Bank of
  America a Chrome user agent on macOS and Linux.

### 2.3 User-agent overrides

- Interventions with `ua_string` change the `User-Agent` request header in a
  blocking `webRequest.onBeforeSendHeaders` listener
  (`lib/interventions.js:322-327`, `:1036`) and `navigator.userAgent`
  through content scripts. 230 of the 407 files use `ua_string`.
- The helpers rewrite the real UA and look for the `Firefox/<version>` token
  (`lib/ua_helpers.js:44-45`, `:168-188`). This is one more reason Glyph's
  `patches/branding/020-ua-name-firefox.patch` (UA says Firefox, not Glyph)
  matters: without it these overrides would fall back to a fake version 58.
- **There is no per-site UA preference in Firefox 161.** Only the global
  `general.useragent.override` exists (`netwerk/protocol/http/nsHttpHandler.cpp:996-998`,
  `dom/base/Navigator.cpp:2175`); per-site UA changes go through this add-on.

### 2.4 Shims (SmartBlock)

- `data/shims.js` (65 shims) and `lib/shims.js`. When Enhanced Tracking
  Protection blocks a tracking script that a page depends on, the add-on
  serves a harmless stand-in from `shims/` instead, so the page keeps
  working. Most shims act only when Firefox's own tracking protection did the
  blocking (`onlyIfBlockedByETP: true`, `lib/shims.js:38`, `:1213-1224`); they
  do not react to uBlock Origin's blocking, which has its own stand-ins.
- Some shims carry sign-in fixes (`shims/microsoftLogin.js`,
  `shims/microsoftOfficeAuth.js`, `shims/messengerLogin.js`) and
  storage-access helpers (`lib/requestStorageAccess_helper.js`) for sites
  that break under Total Cookie Protection.
- SmartBlock embeds show a placeholder for blocked social embeds
  (`lib/smartblock_embeds_helper.js`).

### 2.5 Switches (all at their defaults in Glyph)

| Pref | Default | Where | Effect |
|---|---|---|---|
| `extensions.webcompat.enable_interventions` | true | `modules/libpref/init/all.js:4220` | All interventions on or off (`lib/interventions.js:9`, `:443-458`) |
| `extensions.webcompat.enable_shims` | true | `all.js:4222` | All shims (`lib/shims.js:509`) |
| `extensions.webcompat.smartblockEmbeds.enabled` | true | `all.js:4224`, `browser/app/profile/firefox.js:2911` | Embed placeholders |
| `extensions.webcompat.disabled_interventions.<id>` | unset | `lib/interventions.js:683-685` | Turns off one intervention (the add-on prefixes its pref names with `extensions.webcompat.`, `experiment-apis/aboutConfigPrefs.js:26-33`) |
| `extensions.webcompat.disabled_shims.<id>` | unset | `lib/shims.js:63` | Turns off one shim |

### 2.6 How it is updated

1. **With each Firefox release.** The add-on is part of the build, so a
   Glyph release on a new Firefox version carries Mozilla's latest
   interventions.
2. **Through Remote Settings, between releases.** The add-on listens to the
   collection `webcompat-interventions`
   (`experiment-apis/remoteSettings.js:16-17`, `:104-131`). Details that
   matter for Glyph:
   - An update is only data. It may enable interventions or shims whose
     files are already in the add-on; entries that need a missing file are
     marked and skipped (`remoteSettings.js:24-102`).
   - It is applied only if its version is newer than the add-on's own
     manifest version (`lib/remote_settings_update_check.js:9-53`).
   - It **replaces the whole intervention list**
     (`lib/interventions.js:367-385`, `onRemoteSettingsUpdate` calls
     `replaceAllInterventions`).
   - Firefox ships no local copy of this collection
     (`services/settings/dumps/main/` has none), so a fresh profile runs on
     the built-in list until the first sync.
   - Remote Settings fetches from `https://firefox.settings.services.mozilla.com/v2`
     (`toolkit/modules/AppConstants.sys.mjs:215-220`) on one poll every 24
     hours (`services.settings.poll_interval`, `all.js:1730`) that covers all
     collections with a client, CRLite and the blocklists included
     (`services/settings/remote-settings.sys.mjs:188-215`, `:465`, `:532-536`).
3. **As a system add-on update, from Mozilla's update server.** Firefox's
   daily add-on update check also asks
   `extensions.systemAddon.update.url` (`aus5.mozilla.org`,
   `browser/app/profile/firefox.js:58-59`, run from
   `toolkit/mozapps/extensions/AddonManager.sys.mjs:1351-1358`, `:1435-1440`)
   for newer system add-ons. These must be signed with Mozilla's system
   add-on key (`XPIDatabase.sys.mjs:452-454`; the "Mozilla Components"
   certificate, `XPIInstall.sys.mjs:876-877`) and, once installed, take
   precedence over the built-in copy (location order, highest first,
   `XPIProvider.sys.mjs:2545-2583`).

### 2.7 The related Fingerprinting Protection overrides

Fingerprinting Protection has its own per-site exceptions, outside the
add-on (`toolkit/components/resistfingerprinting/FingerprintingWebCompatService.sys.mjs`):

- From Remote Settings, collection `fingerprinting-protection-overrides`
  (`:48`), on by default (`privacy.fingerprintingProtection.remoteOverrides.enabled`,
  `modules/libpref/init/StaticPrefList.yaml:18684-18687`). No local copy is
  shipped either.
- From a local preference, `privacy.fingerprintingProtection.granularOverrides`
  (`all.js:800`), a JSON array of
  `{"firstPartyDomain": ..., "thirdPartyDomain": ..., "overrides": "-Target,+Target"}`
  (schema at `FingerprintingWebCompatService.sys.mjs:21-46`; target names in
  `toolkit/components/resistfingerprinting/RFPTargets.inc`, for example
  `CanvasRandomization` at `:20`). Changes take effect without a restart
  (the service observes the pref, `FingerprintingWebCompatService.sys.mjs:134-136`).

`docs/DEFAULTS.md` ("Privacy: Fingerprinting") already relies on Mozilla's
remote overrides staying on, because Glyph turns Fingerprinting Protection on
in all windows where Firefox turns it on only in private ones.

## 3. Can Glyph ship its own interventions?

### 3.1 Option A: add Glyph's files to Mozilla's add-on (a patch)

Add JSON files to `data/interventions/` (and scripts to `injections/js/`,
`preprocessed_intervention_files.mozbuild` and `manifest.json` if needed).
The schema, `about:compat` and the per-intervention switches come for free.

Against it:

- The first Remote Settings update newer than 161.1.0 replaces the whole
  list, Glyph's entries included (section 2.6, point 2). Keeping them would
  need a second patch to the update handler to merge Glyph's entries back.
- A Mozilla-signed system add-on update would replace the built-in copy
  entirely (section 2.6, point 3).
- The patch touches files Mozilla changes in nearly every release (the
  intervention list, `manifest.json`), so it conflicts often. `AGENTS.md`
  prefers small patches that re-apply cleanly.

Verdict: no.

### 3.2 Option B: a separate Glyph built-in add-on

A small WebExtension, for example `glyph-compat@<glyph's domain>`, packed
the same way: a folder with `manifest.json` and a `jar.mn` putting it under
`builtin-addons/glyph-compat/` in `browser.jar`, plus one line in
`browser/extensions/moz.build`. `gen_built_in_addons.py` picks it up with no
further change (section 2.1), it needs no signature, and Mozilla's updates
never touch it.

- **Where it would live in this repository:** under the existing top-level
  `extensions/` folder (for example `extensions/glyph-compat/`), copied into
  the Firefox source by `scripts/apply.sh` the way it already copies
  `branding/glyph/`, with the one `moz.build` line as a patch in
  `patches/`. That needs a `docs/map.md` row when it is built; nothing is
  added now.
- **What it can do with ordinary WebExtension APIs:** CSS and script
  content scripts per site, and per-site `User-Agent` headers through
  blocking `webRequest`, which is all the interventions in section 2.2 need
  except a few that call Mozilla's experiment APIs. Built-in add-ons are
  privileged, so experiment APIs are possible, but a first version should not
  need them.
- **Costs:** a second set of code to maintain; no `about:compat` entries
  (the user turns it off as a whole in `about:addons`, or Glyph adds a pref
  switch like `extensions.webcompat.enable_interventions`); and it must not
  fight Mozilla's intervention for the same site, so each Glyph fix should
  say which Mozilla intervention it complements.

Verdict: the right home for fixes that need CSS, a script or a UA change.
Not worth building before the first such breakage.

### 3.3 Option C: preferences in `settings/glyph.cfg`

No patch, no new code, reviewed like any other default. Checked against the
161.0.1 source:

| Need | Pref | Where | Use |
|---|---|---|---|
| A site breaks under Fingerprinting Protection | `privacy.fingerprintingProtection.granularOverrides` | `all.js:800` | `defaultPref` a JSON list such as `[{"firstPartyDomain":"example.com","overrides":"-CanvasRandomization"}]` (illustrative): only that protection, only on that site |
| A site breaks under resistFingerprinting (the future Strict switch) | `privacy.resistFingerprinting.exemptedDomains` | `all.js:792` | Comma-separated domains exempt from RFP |
| A domain must not use DNS over HTTPS (intranets, split DNS) | `network.trr.excluded-domains` | `all.js:3252` | Comma-separated domains resolved by the system |
| A site needs a different user agent | none per site | section 2.3 | Needs option B |
| Turn off one of Mozilla's interventions that hurts | `extensions.webcompat.disabled_interventions.<id>` | `lib/interventions.js:683-685` | `defaultPref` true |

One caveat: these are single string prefs. A user who edits one in
`about:config` replaces Glyph's whole list for that pref, and Glyph's later
additions stop reaching them. Acceptable for a handful of entries; the
built-in add-on avoids it if the lists grow.

### 3.4 Option D: an ordinary signed extension, updated by add-on update checks

The same add-on as option B, but signed by addons.mozilla.org and bundled
like uBlock Origin (`extensions/extensions.json`), would update between
Glyph releases through the extension update checks already on the Keep list.
It would be visible and removable in `about:addons`, could not use
privileged APIs, and every update waits for review. Worth it only if fixes
between releases turn out to matter; not a first step.

### 3.5 uBlock Origin

uBlock Origin causes its own breakage, and it has its own fixes: Glyph
already enables its `ublock-unbreak` and `ublock-quick-fixes` lists
(`settings/policies.json:12-13`). Its managed settings (version 1.77.4,
`managed_storage.json` in the pinned XPI) also offer `toAdd.trustedSiteDirectives`
(turn uBlock Origin off on named sites) and `toOverwrite.filters` (the
user's own filters, replaced at every launch). The first is too blunt and the
second would overwrite what the user writes, so neither is recommended;
uBlock Origin breakage goes upstream to its filter lists.

## 4. Updates without new network connections

### 4.1 Glyph's own fixes

Fixes in `glyph.cfg` (option C) or in a built-in add-on (option B) ship
inside Glyph and reach users with the next Glyph update: "update checks to
Glyph's feed" is on the Keep list. DECISIONS.md commits to tracking Firefox's
rapid releases and shipping security releases within days, so a fix waits at
most until the next release, and a severe one can ride a point release.

Not usable for Glyph's own fixes without a new connection:

- A Glyph Remote Settings server: Remote Settings has one server for all
  collections (`services.settings.server`, `services/settings/Utils.sys.mjs:84-89`),
  so pointing it elsewhere would also move CRLite and the blocklists, and its
  content signatures are Mozilla's.
- System add-on updates: they need Mozilla's system signing key (section
  2.6, point 3).

### 4.2 Mozilla's fixes

They arrive with each Firefox release (Glyph rebuilds on each one), and
between releases through the `webcompat-interventions` and
`fingerprinting-protection-overrides` Remote Settings collections, on the
same server and poll as CRLite and the blocklists. Nothing in
`settings/glyph.cfg` or `settings/policies.json` turns either off, so this
already happens in Glyph today.

### 4.3 Questions for the owner

Both answered on 2026-12-05: the site-fix collections count as blocklists
from Mozilla and stay on (`docs/DECISIONS.md`, Keep), and system add-on
updates are turned off (#27).

1. **Do Mozilla's site-fix collections count under "CRLite and blocklists
   from Mozilla"?** They add no new host or poll, `docs/DEFAULTS.md` already
   assumes the Fingerprinting Protection overrides stay on, and the audit
   lists `webcompat-interventions` among the collections to allow if Glyph
   takes LibreWolf's Remote Settings allowlist (`docs/librewolf-audit.md`,
   section 3, rows `librewolf.services.settings.allowedCollections*`).
   Recommendation: yes, say so in the Keep line. If no, Glyph loses
   Mozilla's fixes between releases and the Fingerprinting Protection
   overrides entirely (no local copy ships), and would need a patch to stop
   them.
2. **System add-on update checks.** Glyph leaves
   `extensions.systemAddon.update.enabled` on (`firefox.js:59`), so the daily
   add-on check also asks `aus5.mozilla.org` for system add-on updates.
   This connection is not on the Background connections list. Keeping it lets
   Mozilla hot-fix built-in add-ons (WebCompat among them) for 161; turning
   it off is one policy, `DisableSystemAddonUpdate`
   (`browser/components/enterprisepolicies/Policies.sys.mjs:1448-1451`).
   This document does not change it; it is a `settings/` question for the
   owner.

## 5. Glyph's settings that can break sites, and whether an intervention helps

### 5.1 The audit's BREAKS SITES rows

`docs/librewolf-audit.md` marks 18 preference entries **BREAKS SITES**. Glyph
sets **none** of them to LibreWolf's value; it pins two at Firefox's default
so a later Firefox change shows up (`privacy.sanitize.sanitizeOnShutdown`
false, `settings/glyph.cfg:86`; `privacy.resistFingerprinting` false,
`:77`). They matter again only when the Strict switch (M3) turns some of them
on. For that future:

| Audit row (section 3) | Could a per-site fix soften it? |
|---|---|
| `browser.contentblocking.category` strict | Partly: Mozilla's SmartBlock shims and ETP exceptions exist for this (section 2.4); the per-site shield (M3) is the real answer |
| `privacy.trackingprotection.allow_list.convenience.enabled` false | It is itself Mozilla's unbreak list; keep it on |
| `privacy.sanitize.sanitizeOnShutdown` true | Per-site cookie exceptions (a site permission), not an intervention |
| `network.http.prompt-temp-redirect` true | No |
| `dom.security.https_only_mode.upgrade_local` true | No |
| `network.http.referer.XOriginTrimmingPolicy` 2 | No per-site pref; a built-in add-on could rewrite `Referer` per site, but this is better left at Firefox's 0 |
| `network.file.disable_unc_paths` true | No |
| `network.lna.local-network-to-localhost.skip-checks` false | No |
| `privacy.resistFingerprinting` true | Yes: `privacy.resistFingerprinting.exemptedDomains` (section 3.3) |
| `dom.webgpu.enabled` false | No |
| `beacon.enabled` false | No |
| `security.cert_pinning.enforcement_level` 2 | No |
| `security.ssl.require_safe_negotiation` true | No |
| `security.certerrors.mitm.auto_enable_enterprise_roots` false | No |
| `security.enterprise_roots.enabled` false | No |
| `pdfjs.enableScripting` false | No |
| `media.autoplay.default` 5 | Per-site autoplay permission, not an intervention |
| `browser.link.open_newwindow.restriction` 0 | No |

For most of them no intervention helps; the answer is the one Glyph already
took, not setting them by default.

### 5.2 What Glyph does set that can affect sites

| Glyph setting | Where | Audit | Site risk | Intervention can soften it? |
|---|---|---|---|---|
| DRM off until asked | `settings/glyph.cfg:168` | section 3 `media.eme.enabled` (adapt), section 1 finding 1 | Spotify, Netflix, paid YouTube need one click on the prompt | No, and it should not: asking is the decision (Usability / DRM). The checklist verifies the prompt appears |
| Fingerprinting Protection in all windows | `settings/glyph.cfg:75-76` | Not an audit row (LibreWolf uses RFP instead); see `docs/DEFAULTS.md` | Canvas randomization can upset captchas and bot checks | **Yes**: Mozilla's remote overrides already apply, and `granularOverrides` per site (section 3.3) |
| DNS over HTTPS to Quad9, filtering endpoint | `settings/glyph.cfg:93-96` | section 3 `network.trr.uri` (owner decision 4) | A false positive in Quad9's malware filter makes a site not resolve; intranet names may need the system resolver | **Yes**, per domain: `network.trr.excluded-domains` (mode 2 also falls back to system DNS on failure) |
| uBlock Origin with Glyph's list set | `settings/policies.json:3-23`, `:53-57` | section 5 "uBlock Origin" | The largest everyday source of breakage in any blocker | Not through Firefox's interventions; through uBlock Origin's own unbreak lists, already on (section 3.5) |
| Link prefetch and speculative connections off | `settings/glyph.cfg:109-116` | section 3 rows `network.prefetch-next`, `network.http.speculative-parallel-limit` and others (take) | Slower first loads, no breakage | Not needed |
| Network location off (OS location only) | `settings/glyph.cfg:125` | section 3 `geo.provider.network.url` (adapt) | Location lookups fail when the OS has no location service | No; sites fall back to asking for a postcode |
| Safe Browsing off | `settings/glyph.cfg:53-59` | section 3 Safe Browsing (take) | None for site function | Not needed |
| Mozilla account off | `settings/glyph.cfg:140` | section 3 accounts (take) | None for third-party sites | Not needed |
| Total Cookie Protection | `settings/glyph.cfg:84-85` | Firefox's default, pinned | Cross-site sign-in frames | Mozilla's shims and storage-access helpers already cover the big ones (section 2.4) |
| UA says Firefox | `patches/branding/020-ua-name-firefox.patch` | section 2 `firefox-in-UA.patch` (take) | Reduces breakage, and Mozilla's UA overrides depend on it (section 2.3) | It is itself a compatibility fix |

## 6. Smallest first step, then the order of work

1. **Prove Mozilla's fixes are live (first step).** Extend
   `tests/compat/run.py` to read, once per run, whether the add-on
   `webcompat@mozilla.org` is active (through the Add-on Manager, in the
   chrome context `run.py` already uses for prefs) and its version, and to
   record `extensions.webcompat.enable_interventions`,
   `privacy.fingerprintingProtection.granularOverrides` and
   `privacy.fingerprintingProtection.remoteOverrides.enabled` with the other
   prefs. Pass: the add-on is active and the switch is on. Counting the
   active interventions, as `about:compat` shows them, would be a useful
   extra if it can be read without a private API. It changes no
   default, and it catches the one failure that would quietly undo hundreds of
   fixes at once. Step 5 of the manual checklist does the same by hand until
   then.
2. **First Glyph fix as a preference.** When a check in
   `tests/compat/MANUAL.md` fails in Glyph, passes in stock Firefox, and
   passes with Fingerprinting Protection off, add a
   `privacy.fingerprintingProtection.granularOverrides` entry to
   `settings/glyph.cfg` for that site, turning off only the one target that
   breaks it, with a comment naming the issue, and a matching row in
   `docs/DEFAULTS.md`.
3. **Only when needed, the built-in add-on (option B)**, for the first
   breakage that needs CSS, a script or a UA change and that Mozilla has not
   fixed.
4. **Owner answers** to the two questions in section 4.3 (given
   2026-12-05); if Glyph ever adopts a Remote Settings allowlist, it must include
   `webcompat-interventions` and `fingerprinting-protection-overrides`.

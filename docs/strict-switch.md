# Strict switch: design

The design for M3's third item (`docs/PLAN.md`): "a Strict switch:
resistFingerprinting plus stricter blocking, for people who want
LibreWolf-level protection". It follows two lines of `docs/DECISIONS.md`:
"Works by default, stricter on demand … a Strict switch adds
resistFingerprinting" and "resistFingerprinting only through the Strict
switch". It covers what Strict turns on, how it is applied and reverted,
where its controls live, per-site exceptions, four questions for the owner
and a plan of small pull requests. Design only: nothing here changes a
decision, a setting or a patch.

All paths are in the Firefox 161.0.1 release source (`version`;
`browser/config/version.txt` = 161.0.1) unless they start with `settings/`,
`patches/`, `scripts/`, `tests/` or `docs/`, which are this repository.
The files cited most were compared byte for byte with
hg.mozilla.org/releases/mozilla-release at tag `FIREFOX_161_0_1_RELEASE`.
"LibreWolf" means LibreWolf 161.0.1-1 (commit
`20ab89daf0db65407314a4da4f3d02b92f983864`, the one
`docs/librewolf-audit.md` audited), and `librewolf.cfg:N` is a line of its
`settings/librewolf.cfg`.

## Summary

- **Strict = Firefox's ETP Strict category + resistFingerprinting.** The
  blocking half reuses Firefox's own category machinery
  (`browser.contentblocking.category`), which already applies and reverts a
  fixed pref set. resistFingerprinting is outside that machinery, so a small
  Glyph module sets and clears it together with the category.
- **uBlock Origin does not change under Strict.** Its lists come from a static
  policy that it reapplies at every launch; varying them by Strict would need
  a patch and a restart, for two extra lists.
- **No new background connection.** The extra tracking lists come from the
  source Firefox already uses for Standard.
- **The UI lives in Settings, next to Enhanced Tracking Protection**, and the
  shield panel shows Strict's state and the per-site exception. The first-run
  screen does not ask.
- **Per-site exceptions use `privacy.resistFingerprinting.exemptedDomains`.**
  The shield's existing tracking-protection switch does not lift
  resistFingerprinting, and the granular overrides do not apply while it is on.
  An excepted site loses all fingerprinting protection, including what it
  has in Standard: decision 3.

## 1. What Strict turns on

### 1.1 resistFingerprinting

| Preference | Firefox 161 default | Glyph default | Under Strict | LibreWolf | Notes |
|---|---|---|---|---|---|
| `privacy.resistFingerprinting` | false (`modules/libpref/init/StaticPrefList.yaml:18654`) | false (`settings/glyph.cfg`) | **true** (user value) | true (`librewolf.cfg:240`) | Covers normal and private windows (comment at `StaticPrefList.yaml:18660-18661`) |
| `privacy.resistFingerprinting.pbmode` | false (`StaticPrefList.yaml:18662`) | false (`settings/glyph.cfg`) | unchanged | not set | Not needed once the main pref is on (`toolkit/components/resistfingerprinting/nsRFPService.cpp:259-262`) |
| `privacy.resistFingerprinting.letterboxing` | no default; read as false (`toolkit/components/resistfingerprinting/RFPHelper.sys.mjs:295`) | not set | **decision 1** (recommended: off, with a checkbox) | false (`librewolf.cfg:249`) | See letterboxing below |
| `privacy.resistFingerprinting.exemptedDomains` | `"*.example.invalid"` (`modules/libpref/init/all.js:792`) | not set | Glyph's Strict exceptions, written only while Strict is on | not set | Section 4 |
| `privacy.window.maxInnerWidth` | 1400 (`StaticPrefList.yaml:18861`) | not set | 1600, as a `defaultPref` in `glyph.cfg` | 1600 (`librewolf.cfg:247`) | Read only by `nsContentUtils::CalcRoundedWindowSizeForResistingFingerprinting` (`dom/base/nsContentUtils.cpp:3215`, `:3226`), so it does nothing until Strict is on |
| `privacy.window.maxInnerHeight` | 900 (`StaticPrefList.yaml:18866`) | not set | unchanged (900) | 900 (`librewolf.cfg:248`) | Same reader (`nsContentUtils.cpp:3234-3237`) |
| `privacy.spoof_english` | 0, "will prompt" (`StaticPrefList.yaml:18585-18589`) | not set | unchanged | not set (commented out, `librewolf.cfg:364`) | Users whose browser language is not English get Firefox's prompt about requesting English pages (`RFPHelper.sys.mjs:194-199`) |

**Which protection wins.** Fingerprinting protection is a ladder: with
resistFingerprinting on, Firefox uses it instead of Fingerprinting Protection
(FPP), which Glyph has on in all windows
(`nsRFPService::GetFingerprintingProtectionType`, `nsRFPService.cpp:279-292`).
Under resistFingerprinting every protection target is on
(`nsRFPService.cpp:326-327`, `:351-353`), so FPP's target list and Glyph's
canvas noise patches (`patches/fingerprinting/canvas-randomize-readback.patch`,
`canvas-randomize-webgl-todataurl.patch`)
no longer decide what a page sees. Canvas reads become all or nothing: blocked
until the user allows the site, then exact, because the noise paths apply
only to sites without the canvas permission (`dom/canvas/CanvasUtils.cpp:381-397`;
see "Canvas" below).

**When it takes effect.** A page's time zone, `Math` and locale behaviour is
fixed when its JavaScript global is created
(`dom/base/nsGlobalWindowOuter.cpp:2089-2095`), so tabs already open keep
their old behaviour until reloaded. Settings already has a "reload your tabs"
hint for ETP changes (`PrivacySettingHelpers.maybeNotifyUserToReload`,
`browser/components/preferences/config/privacy.mjs:175-191`); Strict reuses
it. No restart is needed.

**What users will notice (known breakage).**

- **Time zone UTC.** Pages run with UTC as the time zone
  (`RFPTarget::JSDateTimeUTC`, used for the global at
  `nsGlobalWindowOuter.cpp:2091`, for workers at
  `dom/workers/WorkerPrivate.cpp:3004-3010` and for `document.lastModified`
  at `dom/base/Document.cpp:4681`). Calendars, booking sites and anything
  showing local times show them in UTC unless the site has its own time
  zone setting.
- **Websites see light.** With resistFingerprinting on, every page is told
  the user prefers a light colour scheme (`Document.cpp:22016-22019`), even
  though Glyph's browser theme is dark (`docs/DECISIONS.md`, Theme;
  `docs/DEFAULTS.md` already notes this). Decision 2.
- **Canvas reads are blocked until allowed.** All three canvas guards are on
  (`CanvasUtils.cpp:313-320`). A third-party frame can never read a canvas
  (`:241-249`). A first-party read is blocked until the user allows canvas for
  that site, and the permission is remembered (`:262-270`). The prompt opens
  only when the read follows a click or key press; otherwise only an
  address-bar icon appears (`:290-302`). A blocked read returns placeholder
  data instead of the picture (`:381-383`). Canvas image editors, QR readers,
  image upload croppers and some captchas fail until the user allows them.
- **Coarse timers.** Firefox normally rounds timers to
  `privacy.resistFingerprinting.reduceTimerPrecision.microseconds`, 1000 µs
  (`StaticPrefList.yaml:18729-18732`), and to 20 µs for cross-origin isolated
  pages (`nsRFPService.cpp:121`, `:894-897`). resistFingerprinting raises it
  to at least 16.667 ms (`nsRFPService.cpp:533`, `:548-555`). Games,
  benchmarks, audio and animation code that measures time gets
  frame-sized steps.
- **Rounded window sizes.** A new browser window is resized to a rounded size
  no larger than `privacy.window.maxInnerWidth` × `maxInnerHeight` once it has
  content, and its saved size and maximised state are ignored
  (`xpfe/appshell/AppWindow.cpp:2387-2400`; sizes from
  `nsContentUtils.cpp:3215-3237`; the GTK fix is
  `patches/fingerprinting/window-round-gtk.patch`). The rounding happens when
  the window opens; after the user resizes it, only letterboxing keeps the
  page size rounded.
- **Letterboxing** (only if decision 1 turns it on) adds grey margins so the
  page area snaps to standard sizes. It has its own pref and runs whether or
  not resistFingerprinting is on (`RFPHelper.sys.mjs:294-308`); it skips only
  privileged pages, `about:` pages, view-source, PDF viewer and extension pages
  (`_noLetterBoxingFor`, `RFPHelper.sys.mjs:356-372`), **not** exempted
  domains. Glyph already carries LibreWolf's fix for letterboxing after a
  session restore (`patches/fingerprinting/letterboxing-restore.patch`).

These are the cases the M2 smoke test and manual checklist should run with
Strict on, alongside Netflix and Spotify, before Strict ships (PR 6 below).

### 1.2 Stricter blocking: Firefox's ETP Strict category

Selecting "strict" for `browser.contentblocking.category` makes Firefox set
every pref in the list `browser.contentblocking.features.strict`
(`browser/app/profile/firefox.js:2802`; meaning of each token at
`:2729-2801`; mapping in `ContentBlockingPrefs.applyCategoryPref`,
`browser/components/protections/ContentBlockingPrefs.sys.mjs:42-270`).
Glyph does not change that list. Under Strict:

| Preference | Firefox 161 default | Glyph default | Under Strict | LibreWolf |
|---|---|---|---|---|
| `browser.contentblocking.category` | not set; Firefox writes "standard" (`ContentBlockingPrefs.sys.mjs:391-392`) | not set (Standard, `docs/DEFAULTS.md`) | **"strict"** (user value) | "strict" (`librewolf.cfg:61`) |
| `privacy.trackingprotection.enabled` | false (`StaticPrefList.yaml:18345`) | same | **true** (`tp`) | strict |
| `privacy.trackingprotection.pbmode.enabled` | true (`StaticPrefList.yaml:18351`) | same | true | strict |
| `privacy.trackingprotection.socialtracking.enabled` | false (`StaticPrefList.yaml:18381`) | same | **true** (`stp`) | strict |
| `privacy.trackingprotection.fingerprinting.enabled` | true (`firefox.js:2710`) | same | true | strict |
| `privacy.trackingprotection.cryptomining.enabled` | true (`firefox.js:2713`) | same | true | strict |
| `privacy.trackingprotection.emailtracking.enabled` | false (`StaticPrefList.yaml:18393`) | same | **true** (`emailTP`) | strict |
| `privacy.trackingprotection.emailtracking.pbmode.enabled` | true (`StaticPrefList.yaml:18399`) | same | true | strict |
| `privacy.trackingprotection.consentmanager.skip.enabled` | false (`StaticPrefList.yaml:18423`) | same | false | strict |
| `privacy.trackingprotection.consentmanager.skip.pbmode.enabled` | true (`StaticPrefList.yaml:18429`) | same | **false** | strict |
| `privacy.annotate_channels.strict_list.enabled` | false (`StaticPrefList.yaml:18294`) | same | **true** (`lvl2`, the stricter tracker list) | strict |
| `network.http.referer.disallowCrossSiteRelaxingDefault` | true (`StaticPrefList.yaml:15367`) | same | true | strict |
| `network.http.referer.disallowCrossSiteRelaxingDefault.top_navigation` | false (`StaticPrefList.yaml:15373`) | same | **true** (`rpTop`) | strict |
| `privacy.query_stripping.enabled` | false (`StaticPrefList.yaml:18923`) | same | **true** (`qps`) | strict |
| `privacy.query_stripping.enabled.pbmode` | false (`StaticPrefList.yaml:18930`) | same | **true** | strict |
| `network.cookie.cookieBehavior` (and `.pbmode`) | 5 (`firefox.js:2701`, `:2704`) | 5 | 5 | strict |
| `privacy.fingerprintingProtection` | false (`StaticPrefList.yaml:18670`) | **true** (`settings/glyph.cfg`) | true | strict |
| `privacy.fingerprintingProtection.pbmode` | true (`StaticPrefList.yaml:18676`) | true | true | strict |
| `privacy.bounceTrackingProtection.mode` | 3, dry run, on release builds (`StaticPrefList.yaml:18957-18962`; values in `toolkit/components/antitracking/bouncetrackingprotection/nsIBounceTrackingProtection.idl:36-39`) | same | **1**, enabled (`btp`) | strict |
| `network.lna.blocking` | true (`StaticPrefList.yaml:16197`) | same | true (`lna`, applied only while `network.lna.etp.enabled` is true, `ContentBlockingPrefs.sys.mjs:254-260`; it is, `all.js:3257`) | strict |
| `privacy.trackingprotection.allow_list.convenience.enabled` | true (`StaticPrefList.yaml:18572`) | same | **false** (`ContentBlockingPrefs.sys.mjs:303`, written when the category changes, `:510-511`) | false (`librewolf.cfg:63`) |
| `privacy.trackingprotection.allow_list.baseline.enabled` | true (`StaticPrefList.yaml:18564`) | same | true | true (`librewolf.cfg:62`) |
| `network.cookie.cookieBehavior.optInPartitioning` | false (`StaticPrefList.yaml:15039`) | same | false (no `3pcd` token) | **true** (`librewolf.cfg:66`) |

The rows marked "strict" in the LibreWolf column are set by LibreWolf the
same way, through the category.

**Convenience exceptions.** Strict turns off Mozilla's "convenience"
exceptions, which let some blocked resources load to fix minor breakage.
Firefox's Settings show a checkbox for them under Strict
(`config/privacy.mjs:1263-1281`), and a user can tick it again without
leaving Strict (`ContentBlockingPrefs.sys.mjs:356-362`). Glyph keeps Firefox's
behaviour here, which is also LibreWolf's.

**Query stripping.** `docs/librewolf-audit.md` asks whether query stripping is
on by default or only in Strict. This design answers "only in Strict", via
the category. Glyph does not add LibreWolf's longer strip list
(`librewolf.cfg:104-107`); Firefox's own list comes from the Remote Settings
collection `query-stripping`
(`toolkit/components/antitracking/URLQueryStrippingListService.sys.mjs:13`),
on the Remote Settings sync Glyph already keeps.

**Background connections.** Tracking lists are fetched per enabled feature
(for example `SafeBrowsing.sys.mjs:127-145`, in
`toolkit/components/url-classifier/`), so Strict may fetch more of them, but
all come from the same provider Standard already uses: its list set
(`all.js:3411`) already names the strict list, `content-track-digest256`, and
its update URL is Remote Settings (`all.js:3412`). Strict adds no host. This
fits "Keep: … blocklists from Mozilla" in `docs/DECISIONS.md`.

### 1.3 uBlock Origin: unchanged

Strict leaves uBlock Origin's settings alone. Reasons:

- Glyph sets uBlock Origin's lists through the `3rdparty` policy in
  `settings/policies.json`, which Firefox serves as the extension's managed
  storage (`browser/components/enterprisepolicies/Policies.sys.mjs:152-155`,
  `toolkit/components/extensions/parent/ext-storage.js:82-88`). That file is
  static. Varying it by Strict needs a patch to `lookupManagedStorage`, like
  LibreWolf's `custom-ubo-assets-bootstrap-location.patch` (skipped in
  `docs/librewolf-audit.md`).
- uBlock Origin applies `toOverwrite.filterLists` at launch
  (`docs/DEFAULTS.md`, uBlock Origin section), so a change would only take
  effect after a restart.
- The gain is small. Glyph's selection is uBlock Origin's defaults plus the
  phishing list. LibreWolf adds only `adguard-spyware-url` and DandelionSprout's
  URL shortener list (`docs/librewolf-audit.md`, section 5), and the second
  overlaps with query stripping, which Strict turns on.

If the owner later wants stricter lists, that belongs with the open uBlock
Origin decision in `docs/DEFAULTS.md` (the policy overwrites the user's list
choices at every launch), not with Strict.

### 1.4 Strict and LibreWolf

| | Strict | LibreWolf | Why Strict differs |
|---|---|---|---|
| resistFingerprinting | on | on | |
| ETP category | Strict | Strict | |
| Letterboxing | decision 1 | off | |
| RFP window size | 1600 × 900 | 1600 × 900 | |
| `network.cookie.cookieBehavior.optInPartitioning` | off | on | Not part of Firefox's Strict; not a Glyph decision |
| Query strip list | Firefox's (Remote Settings) | Brave's, in a pref | Firefox's list is maintained; no new decision needed |
| `privacy.resistFingerprinting.block_mozAddonManager` | off | on (`librewolf.cfg:242`) | It is not tied to resistFingerprinting: it hides addons.mozilla.org's install API in every mode (`toolkit/mozapps/extensions/AddonManagerWebAPI.cpp:33-39`). Test installs from addons.mozilla.org under Strict (PR 6) before deciding otherwise |
| Global Privacy Control | off | on (`librewolf.cfg:253-254`) | Not part of this M3 item; could be a separate decision |
| WebGPU, `beacon.enabled` | Firefox defaults | off | Marked "breaks sites" in the audit |
| uBlock Origin lists | Glyph's set | adds two lists | Section 1.3 |

## 2. How Strict is applied and reverted

### 2.1 What Firefox already provides

`ContentBlockingPrefs` (started at `browser-first-window-ready`,
`browser/components/BrowserComponents.manifest:186`) watches
`browser.contentblocking.category` and the prefs it governs
(`ContentBlockingPrefs.sys.mjs:535-544`):

- When the category becomes "strict", it writes the values from
  `browser.contentblocking.features.strict` (`:510-511`, `:413-426`,
  `setPrefsToCategory` at `:436-478`).
- When it becomes "standard", it **clears the user value** of every pref it
  governs (`:449-450`). Each one falls back to its default, and for Glyph that
  default is `glyph.cfg`'s. Turning Strict off therefore returns to Glyph's
  Standard, including Fingerprinting Protection in all windows, with nothing
  for Glyph to remember.
- It skips locked prefs (`:448`).
- At startup, and whenever a governed pref changes, it re-derives the category
  (`matchCBCategory`, `:384-411`). "standard" means none of the governed prefs
  has a user value (`:363-366`). This is why Glyph's own defaults still count as
  Standard (`docs/DEFAULTS.md`, Philosophy). Libpref drops a user value equal
  to the default (`modules/libpref/Preferences.cpp:937-946`), so Strict writing
  `privacy.fingerprintingProtection` = true on top of Glyph's default true
  leaves no user value behind.
- The category must be a user value: it works as a default only if it is
  locked (comment at `Policies.sys.mjs:1621-1622`; `updateCBCategory` returns
  early without a user value, `ContentBlockingPrefs.sys.mjs:414-418`).
  Firefox's own Settings radio writes it that way
  (`config/privacy.mjs:3859-3891`).

resistFingerprinting is **not** part of this. It is not in the strict list,
not in `PREFS_CHANGING_CATEGORY` (`:5-14`) and not among the observed prefixes
(`:535-544`). Firefox's Settings have no control for it, only a warning shown
while it is on (`rfpWarning`, `config/privacy.mjs:1313-1317`, `:4011-4017`;
text at `browser/locales/en-US/browser/preferences/preferences.ftl:2770-2771`).

### 2.2 Glyph's part: a small module

A new module (working name `GlyphStrict.sys.mjs`, next to
`ContentBlockingPrefs.sys.mjs` in `browser/components/protections/`) owns the
switch. It adds code, not settings, so it is one new file plus two
registration lines in a patch:

- **On:** record, in a Glyph pref (`glyph.strict.saved`), the user value of
  the category, of every pref Firefox's Strict category governs
  (`ContentBlockingPrefs.CATEGORY_PREFS.strict`,
  `ContentBlockingPrefs.sys.mjs:279-304`) and of the three
  resistFingerprinting prefs below; then write `browser.contentblocking.category`
  = "strict" (Firefox does the blocking half), set `privacy.resistFingerprinting`
  = true, letterboxing if decision 1 says so, and copy Glyph's Strict
  exception list into `privacy.resistFingerprinting.exemptedDomains`
  (section 4). For each tracking protection pref that changed, the record
  keeps the value before and the value Strict gave it.
- **Off: undo only what Strict set** (`docs/DECISIONS.md`, 2026-12-07). Each
  tracking protection pref that still has the value Strict gave it gets its
  earlier user value back, the category included, so Custom → Strict on →
  off gives the Custom setup back; a pref the user changed while Strict was
  on keeps the user's value. While it writes them, the module sets
  `ContentBlockingPrefs.switchingCategory`, as Firefox does for its own
  category switches, so Firefox neither re-derives nor re-applies a category
  for each pref (`matchCBCategory` and `updateCBCategory` return early while
  it is set, `:384-387`, `:413-418`). The three resistFingerprinting prefs
  get their earlier values back. Then the record is dropped.
- **State:** Strict is on when the record exists, the category is "strict"
  and `privacy.resistFingerprinting` is true. A profile where only some of
  this holds (for example ETP Strict picked in Settings, or
  resistFingerprinting set by hand) shows Strict as off, and turning it on
  records it as it is.
- **One switch, one meaning:** the module observes the category and
  resistFingerprinting. If either stops holding while the record exists (the
  user picked another ETP level in Settings, cleared resistFingerprinting, or
  either changed while the browser was closed), Strict turns off at once or
  at the next start. When the category is no longer the one Strict wrote, the
  level is the user's choice: only the resistFingerprinting prefs are put
  back. Any `EnableTrackingProtection` policy without a `Category`, and any
  `Cookies` policy, locked or not, makes Firefox pick Custom whenever it
  matches the category (`matchCBCategory`, `ContentBlockingPrefs.sys.mjs:402-410`),
  so it turns Strict off the same way. Policies are applied at startup, so
  with an unlocked `Cookies` policy Strict turns itself off at the next
  start, as Firefox's own Strict radio does under the same policy.
- **Without a record, the module writes nothing:** prefs the user sets by
  hand while Strict is off (letterboxing in `about:config`, say) stay as they
  are, across restarts.
- **Exceptions:** the list lives in a Glyph-owned pref
  (`glyph.strict.exemptedDomains`; Glyph's own, not a Firefox pref) and is
  copied into Firefox's pref only while Strict is on. It has to be, because
  Firefox's exemption also switches off FPP (section 4): left in place after
  Strict is turned off, an excepted site would have weaker protection than in
  Standard.
- **Locks:** `GlyphStrict.available` is false while the category or
  resistFingerprinting is locked, and `enable()` then refuses. Once on,
  Strict can be turned off unless resistFingerprinting is locked
  (`canTurnOff`). libpref has no call that reads a locked pref's user value
  (a locked pref reads its default, `Preferences.cpp:1290-1295`), so the
  module unlocks the pref, reads it and locks it again, with
  ContentBlockingPrefs and its own observer told to ignore the change. A
  locked pref's hidden user value is compared and put back like any other,
  so a category locked to "standard" while Strict is on still has Strict's
  "strict" removed, and nothing Strict set is left for when the lock goes.

What "clean" means here: after Strict is turned off, every pref Strict
changed has the user value it had before, or none, as it had before. One
thing is not undone: canvas permissions the user granted while Strict was on
(stored per site, `CanvasUtils.cpp:262-270`), which are harmless under
Standard. A profile that turned Strict on from the Browser Console with the
first version of the module (#56, before any UI) has no record, so it reads
as off; turning it on and off again leaves the prefs as they were.

**Alternatives considered.**

- *A pref set written only by `glyph.cfg`:* autoconfig runs at startup and has
  no switch; it cannot turn Strict on and off at runtime.
- *Adding resistFingerprinting to Firefox's strict list:* the list is a fixed
  token grammar (`applyCategoryPref`, unknown tokens are logged as errors at
  `ContentBlockingPrefs.sys.mjs:267-268`). Adding a token means patching
  `ContentBlockingPrefs.sys.mjs`, a file Mozilla changes often, and it would
  change the meaning of Firefox's own "Strict" radio. The module keeps the
  patch to new files and two registration lines.

### 2.3 Locked prefs and policies

- `settings/glyph.cfg` locks only prefs for features `docs/DECISIONS.md`
  removes (telemetry, crash upload, accounts, promotions, Suggest, system
  add-on updates). None of them is in the Strict set, so nothing blocks the
  switch today.
- A locked pref ignores its user value
  (`modules/libpref/Preferences.cpp:1290-1295`), and `setPrefsToCategory`
  skips locked prefs. A future `lockPref` on any Strict pref would make
  Strict silently incomplete. PR 1 adds a `scripts/check.sh` guard: fail if
  `glyph.cfg` locks a pref in the Strict set.
- `glyph.cfg` sets these as defaults, which is what keeps Standard
  Standard. They must stay `defaultPref`, never `pref` or `lockPref`.
- A `policies.json` with `EnableTrackingProtection` set to `Category` or
  `Locked`, or with `Cookies` locked, disables Firefox's category controls
  (`config/privacy.mjs:302-309`). Glyph's `policies.json` uses none of them
  (`docs/DEFAULTS.md`, Philosophy). If an administrator does, the Strict
  switch cannot turn Strict on, through the same helper; while Strict is on
  it can still turn it off unless resistFingerprinting is locked, and its
  description says which.
- Separately from the controls, any `EnableTrackingProtection` policy without
  a `Category`, or any `Cookies` policy, locked or not, sets the category to
  Custom (`ContentBlockingPrefs.sys.mjs:402-410`), which turns Strict off.
  With an unlocked policy the switch stays usable but Strict does not
  survive the next start, the same as Firefox's own Strict radio.

## 3. Where the UI lives

| Option | For | Against |
|---|---|---|
| **A. Settings > Privacy & Security, next to Enhanced Tracking Protection.** The privacy pane lists its groups at `browser/components/preferences/preferences.js:444-458` (ETP status card `etpStatus`); the ETP sub-page holds the Standard/Strict/Custom radio (`etp`, `preferences.js:324-329`; group `etpAdvanced`, `config/privacy.mjs:1246-1335`) | Where users look for a global, persistent setting. Room to explain the cost in one sentence (UTC, light sites, canvas prompts) and to hold the letterboxing checkbox and the exception list. Settings are built from config objects since the locked settings redesign (`firefox.js:3912`), so a new group is a small, self-contained addition. Reuses the reload-tabs hint and the policy-lock helper | A Settings visit away when a site breaks. Two things called "Strict" on the same pages (Glyph's switch and ETP's radio), so wording matters (below) |
| **B. The shield panel** (M3's other item; Firefox's protections panel, `browser/components/controlcenter/content/protectionsPanel.inc.xhtml`, `browser/base/content/browser-siteProtections.js`) | One click from any page; exactly where users go when a site breaks | It is a per-site panel. A global switch there is easy to flip without noticing that it affects every site, and it competes with the per-site switch already there (`browser-siteProtections.js:1469-1473`). Its layout is being changed by the M3 shield track, so both changes land in the same files |
| **C. First-run screen** (M3's other new screen) | Users who want LibreWolf-level protection get it from the start | Contradicts "works by default": a first-run question invites people to break Claude, Spotify or Netflix before they know the cost. Adds a third question to a screen planned for two |

**Recommendation: A, plus the read-only part of B.** The switch lives in
Settings as its own card right after the ETP status card: "Strict mode: also
resist fingerprinting. Some sites will break: times show in UTC, websites
show their light version, canvas needs your permission." When Strict is on,
the shield panel shows "Strict mode is on", a per-site control (section 4)
and a link to the Settings card; it does not toggle Strict itself. Not on the
first-run screen. Naming: call Glyph's switch "Strict mode" and leave Firefox's
ETP radio label ("Strict") as is. When Strict mode is on, the ETP radio shows
Strict, which is true; picking another level there turns Strict mode off
(section 2.2).

## 4. Per-site exceptions while Strict is on

**What exists in 161.** Both prefs exist:
`privacy.fingerprintingProtection.granularOverrides` (`all.js:800`, read by
`toolkit/components/resistfingerprinting/FingerprintingWebCompatService.sys.mjs:50`,
together with Mozilla's remote overrides) and
`privacy.resistFingerprinting.exemptedDomains` (`all.js:792`, read by
`nsRFPService::GetExemptedDomainsLowercase`, `nsRFPService.cpp:3181-3207`,
which follows changes live).

**Which applies under resistFingerprinting.**

- **Granular overrides do not.** `nsRFPService::IsRFPEnabledFor` returns true
  for every target in resistFingerprinting mode before it looks at the
  overrides (`nsRFPService.cpp:351-357`). They only shape FPP (Standard).
- **The shield's tracking-protection switch does not.** It adds the site to the
  ETP allow list (`browser-siteProtections.js:2503`, `:2511`), which lifts
  FPP but is ignored under resistFingerprinting ("In RFP, never use the ETP
  toggle to exempt", `dom/base/nsContentUtils.cpp:2775-2790`). Under Strict
  it still unblocks trackers for that site.
- **`exemptedDomains` does.** A comma-separated list; an entry starting with
  `*.` matches subdomains (`nsContentUtils::IsURIInList`,
  `nsContentUtils.cpp:13479-13529`). Only http and https pages match. A match
  makes `ShouldResistFingerprinting` false for that page
  (`nsContentUtils.cpp:3084-3134`, `:3137-3209`).

**Two catches.**

1. **An excepted site loses its fingerprinting protection**, not just
   Strict's. The exemption makes `ShouldResistFingerprinting` false, and the
   same check gates FPP, so the site also loses the canvas noise and the
   other FPP protections it would have in Standard. Two things stay: window
   rounding, which uses the global check (`AppWindow.cpp:2389`), and
   letterboxing. The site also gets its dark colour scheme back, since the
   light override sits behind the same check (`Document.cpp:22016`).
   Firefox has a second, canvas-only per-site exception, the canvas
   permission (`CanvasUtils.cpp:262-265`). Decision 3.
2. **Frames need their own entry.** A third-party frame is exempt only if
   both its own site and the top-level site are listed
   (`PartionKeyIsAlsoExempted`, `nsContentUtils.cpp:2862-2898`, applied at
   `:3130` and `:3206`). Breakage from an embedded captcha, payment or login
   frame needs that frame's site added too. The shield can offer that in a
   later step. Letterboxing ignores the list entirely (section 1.1).

**Design.** Under Strict, the shield panel shows a per-site switch:
"Resist fingerprinting on this site". Turning it off adds `site` and
`*.site` (the base domain) to `glyph.strict.exemptedDomains` and offers a
reload. The Settings card lists the exceptions with remove buttons. The
module copies the list into Firefox's pref only while Strict is on (section
2.2). Firefox's default entry `*.example.invalid` is kept in the copied value.

## 5. Decisions for the owner

**Decided by the owner on 2026-12-06** (recorded in `docs/DECISIONS.md`):
1 (c), letterboxing off with an opt-in checkbox; 2 (b), a patch that keeps
`prefers-color-scheme` under Strict, accepting that dark-mode users stand
out; 3 (a), Firefox's `exemptedDomains` for now, with (b) as a later issue;
4 (a), Settings, with the shield showing state and the per-site exception.
The options as they were put:

1. **Letterboxing under Strict.** (a) Off, as LibreWolf; (b) on, as Tor
   Browser; (c) off, with a "Letterbox pages" checkbox under the Strict
   switch. **Recommendation: (c).** Grey margins on every site are the most
   visible cost, and letterboxing cannot be excepted per site. Glyph already
   carries the letterboxing fix, so the checkbox costs only one more pref in
   the module.
2. **Websites' colour scheme under Strict.** resistFingerprinting tells every
   site the user prefers light, against the dark-websites line of the Theme
   decision. (a) Accept it: Strict sites show their light version, as in
   LibreWolf and Tor Browser, and the switch's description says so; (b) a
   patch that leaves `prefers-color-scheme` alone under Strict, which makes
   dark-mode users stand out. **Recommendation: (a).** Strict means "look like
   everyone else", and (b) costs a patch to an RFP code path.
3. **What a per-site exception means.** (a) Use Firefox's
   `exemptedDomains`: the site loses all fingerprinting protection, including
   Standard's; (b) a patch so an excepted site falls back to Standard's
   Fingerprinting Protection. It touches how documents and workers pick their
   protection mode (`Document.cpp:18812`, `nsRFPService.cpp:279-357`), so it
   is not small; (c) no per-site exceptions: turn Strict off instead.
   **Recommendation: (a) for v0.2**, labelled honestly in the shield ("no
   fingerprinting protection on this site"), and (b) as a later issue if
   exceptions turn out to be common.
4. **Where the switch lives.** (a) Settings, with the shield showing state and
   the per-site exception; (b) Settings only; (c) Settings, shield and a
   first-run question. **Recommendation: (a)** (section 3).

## 6. Implementation plan

Each pull request is small, passes `scripts/check.sh` and is reviewable on its
own. PRs 2 to 5 are patches against Firefox 161.0.1 in `patches/ui/`, numbered
after the existing ones.

| PR | What | Files |
|---|---|---|
| 1. `feat: RFP window size and the Strict lock guard` | `defaultPref("privacy.window.maxInnerWidth", 1600)` (no effect until Strict); a `scripts/check.sh` check that `glyph.cfg` locks no pref in the Strict set; the Strict rows in `docs/DEFAULTS.md` | `settings/glyph.cfg`, `scripts/check.sh`, `docs/DEFAULTS.md` |
| 2. `feat: Strict mode module` | The module from section 2.2: on, off, derived state, the category observer, the exception copy, startup reconciliation; no UI. Manual check: turn on and off from the Browser Console; `about:config` shows no user values after off | New patch in `patches/ui/` creating `browser/components/protections/GlyphStrict.sys.mjs`, adding it to `browser/components/protections/moz.build` (`MOZ_SRC_FILES`) and to `browser/components/BrowserComponents.manifest` (next to line 186); `tests/runtime/strict.md` |
| 3. `feat: Strict mode in Settings` | The card after `etpStatus`: switch, one-line cost, letterboxing checkbox (decision 1), reload hint, disabled under a locking policy | Done: `patches/ui/080-strict-mode-settings.patch`: `browser/components/preferences/config/privacy.mjs` (group and settings), `browser/components/preferences/preferences.js` (group id in the privacy pane list, `:444-458`), and Glyph's own Fluent file `browser/locales/en-US/browser/glyph/strict.ftl`, linked from `browser/components/preferences/preferences.xhtml`, rather than `preferences.ftl`. The module's `available` getter (in `040`) disables the card when a Strict pref is locked; `tests/runtime/strict_settings_check.py` |
| 4. `feat: Strict mode exceptions in Settings` | The exception list with remove buttons | Done: `patches/ui/085-strict-mode-exceptions.patch`, over `080`: `config/privacy.mjs` (a list under the switch, one row per site for `site` and `*.site`, "Remove all", disabled with the card or when `glyph.strict.exemptedDomains` or `privacy.resistFingerprinting.exemptedDomains` is locked) and `strict.ftl`; `preferences.js` needed no change. No add field: sites are to be added from the shield (PR 5). `tests/runtime/strict_settings_check.py` |
| 5. `feat: Strict mode in the shield panel` | State line, "Resist fingerprinting on this site" switch, link to Settings. After the M3 shield pull request, which changes the same files | Done, in the trust panel the address bar opens in Firefox 161 (`docs/DECISIONS.md`, Shield, 2026-12-09) rather than the protections panel: `patches/ui/110-shield-strict.patch` (row 4 of `docs/shield.md` section 9): `trustPanel.inc.xhtml`, `browser-trustPanel.js`, Glyph's `shield.ftl`, the exception helpers in `GlyphStrict.sys.mjs`, and the card's `subcategory` in `config/privacy.mjs`. `tests/runtime/shield_check.py` |
| 6. `test: Strict mode compatibility pass` | Run the M2 top-sites smoke test and the manual checklist with Strict on: time zones, canvas apps, captchas, Netflix, Spotify, installs from addons.mozilla.org; record the results before Strict ships | `tests/compat/` and `tests/MANUAL.md`, coordinated with their owner |

`docs/DEFAULTS.md`'s "Needs a patch" row for the Strict switch is updated in
PR 2, and the map's M3 status when PR 5 lands.

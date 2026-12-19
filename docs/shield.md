# Shield panel: design

The design for M3's first item (`docs/PLAN.md`): "per-site shield panel in
the address bar, extending Firefox's existing tracking-protection panel
rather than replacing it". It follows `docs/DECISIONS.md`: "Works by default,
stricter on demand … A per-site shield lowers or raises protection", and the
Strict switch lines ("the shield shows whether it is on and offers the
per-site exception"; "A per-site exception removes that site's
fingerprinting protection, and the shield says so"). It covers what Firefox's
panel already does per site, how uBlock Origin fits in, what lowering and
raising mean, how they meet Strict mode, a mockup, strings and accessibility,
five questions for the owner and a plan of small pull requests. Design only:
nothing here changes a decision, a setting or a patch.

All paths are in the Firefox 161.0.1 release source (`version`;
`browser/config/version.txt` = 161.0.1) unless they start with `settings/`,
`patches/`, `scripts/`, `tests/`, `branding/` or `docs/`, which are this
repository. Firefox files were read from hg.mozilla.org/releases/mozilla-release
at tag `FIREFOX_161_0_1_RELEASE`; searchfox (Firefox 162) was used only to find
callers, and every caller cited was then read at the tag. "uBlock Origin"
means version 1.77.4, the one `extensions/extensions.json` pins; its files were
read from the pinned XPI (SHA-256 `5ffd52b8…b74a`, matching that file), and
`src/js/messaging.js` and `platform/common/vapi-background.js` at tag 1.77.4
of gorhill/uBlock are byte-identical to the XPI's copies (`js/messaging.js`,
`js/vapi-background.js`). "PR #56" is the open pull request that adds
`patches/ui/040-strict-mode-module.patch` (`GlyphStrict.sys.mjs`); it is not
merged, so this design depends on it as proposed.

## Summary

- **Keep Firefox's panel and its switch.** The trust panel, which the
  address bar opens in Firefox 161
  (`browser/components/controlcenter/content/trustPanel.inc.xhtml`), and its
  per-site Enhanced Tracking Protection switch stay. Glyph adds one section
  to the main view and changes no Firefox behaviour (`docs/DECISIONS.md`,
  Shield, chosen 2026-12-09).
- **Lowering protection is Firefox's switch.** It writes the
  `trackingprotection` permission for the site, which unblocks trackers,
  tracking cookies, query stripping and the referrer tightening, and in
  Standard also lifts Fingerprinting Protection for the site.
- **Raising protection is new.** Firefox's panel has no "stricter" direction.
  The proposal: a per-site switch that turns on every fingerprinting
  protection target for that site through Firefox's own override pref
  (`privacy.fingerprintingProtection.granularOverrides`). Decision 1.
- **uBlock Origin keeps its own popup.** It accepts privileged commands only
  from its own pages, and has no API for other extensions or the browser. The
  shield shows a row that opens uBlock Origin's popup; it does not read or
  change uBlock Origin's state. Decision 2.
- **Under Strict mode** the shield shows that Strict is on and a second
  switch, "Resist fingerprinting on this site", backed by PR #56's
  `glyph.strict.exemptedDomains`. Firefox's switch does not lift
  resistFingerprinting, so both are needed. Decision 3.
- **"Report broken site" in the panel goes to webcompat.com** in a Glyph
  build, not to Glyph. Decision 4.
- **Private windows:** Firefox's switch is session-scoped there, but Glyph's
  per-site lists are prefs written to disk. Whether to offer them in private
  windows is decision 5.

## 1. What Firefox 161's panel does per site

### 1.1 The panel and its icon

Firefox 161 has two per-site panels, and the address bar opens the newer
one, the **trust panel**. `browser.urlbar.trustPanel.featureGate` is true
(`browser/app/profile/firefox.js:518`, under no `#ifdef`), Glyph does not
change it, and with it on:

- the older protections panel's icon, `#tracking-protection-icon-container`,
  is not displayed
  (`browser/themes/shared/identity-block/identity-block.css:346-356`), and
  `gProtectionsHandler.showProtectionsPopup` returns at once
  (`browser/base/content/browser-siteProtections.js:2683-2685`), so the
  protections panel (`protectionsPanel.inc.xhtml`) never opens;
- the icon is `#trust-icon-container`
  (`browser/base/content/navigator-toolbox.inc.xhtml:179-200`), a
  `role="button"` box; click, Enter or Space opens the trust panel
  (`navigator-toolbox.js:289-291`, `gTrustPanelHandler.handleProtectionsButtonEvent`,
  `browser/base/content/browser-trustPanel.js:302-317`). With the feature
  gate on, the identity icon opens it too (`navigator-toolbox.js:297-301`).

The panel is `#trustpanel-popup`, a `panelmultiview`
(`trustPanel.inc.xhtml:5-143`), filled in each time it opens by
`#updateMainView` (`browser-trustPanel.js:777-889`, from `showPopup`,
`:406-459`). The main view has, top to bottom:

| Part | Element | Lines |
|---|---|---|
| Header: the site's icon and host, and the connection button (opens the security sub-view) | `#trustpanel-popup-host`, `#trustpanel-popup-connection` | `trustPanel.inc.xhtml:21-31` |
| Breach alert, or the graphic with the blocked-tracker count and "See all" (opens the blocker sub-view) | `#trustpanel-breach-alert-section`, `#trustpanel-graphic-section` | `:34-63` |
| The per-site switch, its label and description | `#trustpanel-toggle-section`, `moz-toggle#trustpanel-toggle` | `:65-71` |
| Clear cookies and site data (hidden in private windows, `browser-trustPanel.js:859-864`) | `#trustpanel-clear-cookies-footer` | `:73-76` |
| Privacy settings link | `#trustpanel-privacy-link` | `:78-79` |

It has no "Report broken site" button (section 4).

### 1.2 The switch and what it changes

The switch's accessible name includes the host: "Enhanced Tracking
Protection: On for {host}" or "Off for {host}"
(`browser/locales/en-US/browser/browser.ftl:1708-1715`, set in
`#updateMainView`, `browser-trustPanel.js:816-824`, with `#displayHost`,
the base domain, `:1486-1494`). It is disabled on pages the allow list cannot
handle (`about:`, `file:` and other non-content principals; `:878-882`, using
`ContentBlockingAllowList.canHandle`,
`toolkit/components/antitracking/ContentBlockingAllowList.sys.mjs:68-70`).

Clicking it (`#toggleTrackingProtection`, `browser-trustPanel.js:1339-1351`)
calls `ContentBlockingAllowList.add` (or `remove`), records a Glean event,
which goes nowhere in Glyph (`patches/privacy/telemetry-glean-upload-off.patch`),
closes the panel and reloads the tab. The trust icon then has the class
`inactive` (`#updateUrlbarIcon`, `:677-687`, from `#trackingProtectionEnabled`,
`:1233-1238`).

`ContentBlockingAllowList.add`
(`ContentBlockingAllowList.sys.mjs:75-88`) writes a **permission**, not
a pref:

- type `trackingprotection` in normal windows, `trackingprotection-pb` in
  private ones (`:51-55`);
- in normal windows it never expires; in private windows it expires with the
  session (`:57-61`), and all `trackingprotection-pb` permissions are removed
  when the last private window closes (`:29-33`);
- it is stored against the page's content-blocking allow-list principal
  (`:40-49`), and loads are checked against the top-level page's allow-list
  principal (`toolkit/components/antitracking/ContentBlockingAllowList.cpp:110-155`).

What a site on the allow list gets, in the code paths read for this design
(callers of `ContentBlockingAllowList::Check` found on searchfox, each read at
the 161.0.1 tag):

| Protection | Effect of the exception | Where |
|---|---|---|
| Tracker blocking (tracking, social, fingerprinting, cryptomining and email-tracking lists) | Not blocked: each feature returns "continue" for an allow-listed channel | `netwerk/url-classifier/ChannelClassifierUtils.cpp:422-470`; `UrlClassifierFeatureTrackingProtection.cpp:151-154`, `…SocialTrackingProtection.cpp:141-144`, `…FingerprintingProtection.cpp:145-148`, `…CryptominingProtection.cpp:137-140`, `…EmailTrackingProtection.cpp:143-146` (all in `netwerk/url-classifier/`) |
| Cookie and storage blocking for trackers | Storage access is allowed for the window before the cookie-behaviour checks | `toolkit/components/antitracking/StorageAccess.cpp:520-522` |
| Fingerprinting Protection (FPP, Glyph's Standard) | Lifted for the site | `nsContentUtils::ETPSaysShouldNotResistFingerprinting`, `dom/base/nsContentUtils.cpp:2775-2790` |
| resistFingerprinting (Strict) | **Not** lifted: "In RFP, never use the ETP toggle to exempt" | same function, `:2781-2788` |
| Query stripping (on under Strict) | The stripped parameters are put back | `netwerk/protocol/http/nsHttpChannel.cpp:918-926` |
| Referrer tightening | Less restrictive referrer policies are no longer ignored | `dom/security/ReferrerInfo.cpp:760-765` |

This list covers the callers read; it is not a proof that nothing else reads
the permission.

### 1.3 What the panel does not do

- It has **no "stricter" direction**. The switch only removes protection; the
  global level (Standard, Strict, Custom) is changed in Settings (the
  privacy link opens `about:preferences#privacy`,
  `browser-trustPanel.js:371-377`).
- It knows nothing about **uBlock Origin**, which blocks through its own
  `webRequest` listeners, outside Firefox's URL classifier.
- It knows nothing about **resistFingerprinting exceptions**
  (`privacy.resistFingerprinting.exemptedDomains`, `docs/strict-switch.md`
  section 4).

## 2. uBlock Origin

### 2.1 How its popup talks to it

uBlock Origin's toolbar popup is `popup-fenix.html` (the manifest's
`browser_action.default_popup`). Its per-site controls are:

- the large power switch, which marks the site (or, with Ctrl, the page)
  "trusted", so uBlock Origin stops filtering it: the popup sends
  `toggleTrustedStatus` (`src/js/popup-fenix.js:871-882`), handled at
  `src/js/messaging.js:612-619`, which calls the page store's
  `toggleTrustedStatus` (`js/pagestore.js:578-582`); that calls
  `µb.toggleTrustedStatus`, which saves the trusted-site list
  (`src/js/ublock.js:55-61`);
- five per-site switches: no pop-ups, no large media, no cosmetic filtering,
  no remote fonts, no JavaScript (`popup-fenix.html:47-51`; switch names in
  `js/hnswitches.js:36-42`), sent as `toggleHostnameSwitch`
  (`messaging.js:602-605`).

These requests are accepted on the `popupPanel` channel, which is
**privileged** (`messaging.js:627-631`). uBlock Origin talks to its pages only
through ports opened with `runtime.connect` (`vapi-background.js:918-929`,
`:987-989`), and a port is privileged only if the sender's origin is uBlock
Origin's own `moz-extension://` origin (`vapi-background.js:935`,
`:965-967`). The 1.77.4 XPI has no `runtime.onMessageExternal`,
`runtime.onConnectExternal` or `externally_connectable` anywhere in it
(`grep -rl` over the unpacked XPI found none), so no other extension can send
it commands, privileged or not.

### 2.2 Can a Glyph UI talk to it safely?

| Route | What it takes | Verdict |
|---|---|---|
| **Open uBlock Origin's own popup** from the shield | The browser action's `triggerAction(window)` (`browser/components/extensions/parent/ext-browserAction.js:551-567`), reached from browser chrome as Firefox's own extensions panel does: `gUnifiedExtensions.browserActionFor(WebExtensionPolicy.getByID(id))` (`browser/base/content/browser-addons.js:2937-2943`). It opens the popup on uBlock Origin's toolbar button, or in the extensions panel if the button was moved there (`ext-browserAction.js:518-523`) | **Safe.** It is the same action as clicking uBlock Origin's button; uBlock Origin's own UI and checks do the rest. Works with any uBlock Origin version |
| Read its state for display (blocked count, on/off) | Its toolbar title is "uBlock Origin ({badge})" or "uBlock Origin (off)" per tab (`vapi-background.js:748`, `:878-883`), readable from chrome through the action's `getProperty(tab, "title")` (`toolkit/components/extensions/ExtensionActions.sys.mjs:130-132`) | Works, but parses another product's display text. A change in uBlock Origin's wording, or a user hiding the badge, would make the shield show nothing or the wrong state. uBlock Origin updates from addons.mozilla.org between Glyph releases (`settings/glyph.cfg`, `extensions.update.enabled`), so Glyph cannot pin the format |
| Send `toggleTrustedStatus` from a Glyph UI | A privileged port, which only uBlock Origin's own pages can open. Getting one means running code inside uBlock Origin's extension context from browser chrome | **Not safe.** It bypasses uBlock Origin's privilege model and depends on its internals, which can change in any update |
| Ship a policy with trusted sites | The `3rdparty` policy's `toAdd.trustedSiteDirectives` / `toOverwrite.trustedSiteDirectives` (`managed_storage.json:37-41`, `:65`; applied at launch: `toOverwrite` in `src/js/storage.js:1456-1467`, `toAdd` in `src/js/start.js:162-163`) | A static list in `settings/policies.json`; useful for shipped site fixes, not for a per-site button |
| Modify uBlock Origin | — | Ruled out: `docs/PLAN.md` (Risks) ships it unmodified |

**Design:** a "uBlock Origin" row in the shield that opens uBlock Origin's
popup (route 1). The row says what uBlock Origin is for and that its own
switches decide what it blocks on this site. No state is shown or changed
by Glyph. Decision 2 asks whether to add route 2.

## 3. What "lowers or raises protection" means per site

Glyph has three blockers and two fingerprinting modes, and each has a
different per-site mechanism:

| Layer | Lower for this site | Raise for this site | Where the setting lives |
|---|---|---|---|
| Firefox tracking protection (lists, cookies, query stripping, referrer) | Firefox's switch: `trackingprotection` permission | No per-site mechanism; the global level is Standard, Strict or Custom | Permission manager |
| Fingerprinting Protection (Standard) | Firefox's switch lifts it too (section 1.2) | **Proposed:** `+AllTargets` for the site in `privacy.fingerprintingProtection.granularOverrides` | Pref |
| resistFingerprinting (Strict mode) | **PR #56:** `glyph.strict.exemptedDomains`, copied into `privacy.resistFingerprinting.exemptedDomains` while Strict is on | Already at maximum | Pref |
| uBlock Origin | Its power switch (trusted site) | Its five per-site switches (for example no JavaScript) | uBlock Origin's storage |

### 3.1 Raising fingerprinting protection for one site (Standard)

`privacy.fingerprintingProtection.granularOverrides` exists in 161 (default
`""`, `modules/libpref/init/all.js:800`). It holds a JSON array of
`{firstPartyDomain, thirdPartyDomain?, overrides}` entries (schema at
`toolkit/components/resistfingerprinting/FingerprintingWebCompatService.sys.mjs:20-46`),
is re-read when it changes (`:161-210`, `:268-290`) and is applied after
Mozilla's remote overrides (`:255-266`). Each entry's `overrides` text is
applied to the default FPP target set (`nsRFPService.cpp:2761-2766`);
`+AllTargets` adds every target (`toolkit/components/resistfingerprinting/RFPTargets.inc:129-139`).
Under FPP, a site with an override uses that set instead of the default
(`nsRFPService::IsRFPEnabledFor`, `nsRFPService.cpp:335-358`).

So a per-site "Stricter" switch can write two entries for the site's base
domain:

- `{"firstPartyDomain": "<base domain>", "overrides": "+AllTargets"}`, which
  covers only first-party contexts of that domain, and
- `{"firstPartyDomain": "<base domain>", "thirdPartyDomain": "*", "overrides": "+AllTargets"}`,
  which covers every context under it, third-party frames included.

Firefox looks up these scopes separately, and a more specific scope takes
over from a more general one (`GetOverriddenFingerprintingSettingsForURI`,
`nsRFPService.cpp:2975-3080`). Effects and limits:

- The site gets every fingerprinting protection target, the set
  resistFingerprinting uses (UTC time zone, coarse timers, canvas prompts and
  the rest; `docs/strict-switch.md` section 1.1 lists what users notice), from
  the next page load.
- It is **not** full resistFingerprinting: window rounding and letterboxing
  are window-wide, not per document (`docs/strict-switch.md`, section 4).
- Overrides are keyed by their scope and the later entry wins
  (`mFingerprintingOverrides.InsertOrUpdate`, `nsRFPService.cpp:2769`), so a
  Glyph entry replaces only a Mozilla site fix with the same key (same
  first-party and third-party domain); Mozilla fixes for other scopes, such
  as one third-party domain under the site, still apply. Replacing a fix is
  the intent ("stricter"), and the shield's description says that the site
  may break.
- **Firefox 161 accepted every entry; Firefox 162 checks them.** Firefox
  calls a schema validator on each entry and skips one that fails, with
  only a debug log (`FingerprintingWebCompatService.sys.mjs:196-204` in 161,
  `:209-215` in 162). In 161 nothing failed: `SCHEMA` (`:21-46`) was a
  string, passed as is to `JsonSchema.Validator` (`:158`), and the vendored
  validator reads keywords only from a schema object
  (`third_party/js/cfworker/json-schema.js:351`; `dereference` skips
  anything else, `:131-132`), so it found none. Its pattern allowed only
  domains whose top-level part is 2 to 6 letters, with no `*` as a
  third-party domain, so the `"thirdPartyDomain": "*"` entry and sites under
  longer or non-Latin top-level domains (`.digital`, `.xn--…`) worked only
  because nothing was checked. **Firefox 162 fixed the validator:** `SCHEMA`
  is an object (`:29-55` in 162), and its new domain pattern (`DOMAIN_PATTERN`,
  `:24-25`) accepts `*` and host names of letters, digits and hyphens whose
  top-level part is 2 to 63 letters or an `xn--` label. Both of Glyph's
  entries pass for such a site; the runtime check
  (`tests/runtime/shield_check.py`) still tests a third-party frame and a
  site under `.example`. A base domain outside the pattern, one with an
  underscore for example, would have its entries dropped, so since 162 the
  module refuses it (`GlyphShield.isValidSite`) and the shield hides the
  switch there.
- **Sites with no base domain get no switch.** Firefox looks a page's
  overrides up by its base domain and finds none when it cannot compute one,
  for an IP address for example (`GetBaseDomain`,
  `nsRFPService.cpp:3016-3020`). The module accepts only a domain that
  `Services.eTLD` gives back as its own base domain, and the shield hides the
  switch on pages without one.
- **The switch is hidden while Glyph cannot apply it.** A locked pref reads
  its default (`modules/libpref/Preferences.cpp:1290`), so while
  `glyph.shield.stricterSites` or `granularOverrides` is locked, what the
  module writes would not take effect. Firefox reads
  `privacy.baselineFingerprintingProtection.granularOverrides`
  (`all.js:808`) and then `granularOverrides`. Firefox 161 stopped at the
  first that was not a JSON array, importing nothing after it
  (`FingerprintingWebCompatService.sys.mjs:168-189`), so while either held
  something else, Glyph's entries were ignored; Firefox 162 skips only the
  pref that is not an array (`:181-200` in 162). In each case the module
  writes nothing and the shield hides the switch; for a malformed baseline
  pref under 162 that is more cautious than needed.
- It has no effect while the site is on Firefox's allow list (FPP is lifted,
  section 1.2), nor under Strict mode (resistFingerprinting already covers
  every target, `nsRFPService.cpp:351-353`). The shield hides it in both
  cases.
- A user's own entries in the pref must survive. As in PR #56, Glyph keeps
  its own list (working name `glyph.shield.stricterSites`) and a small module
  merges it into the Firefox pref, keeping entries it did not write.

### 3.2 How the switches combine

| Global mode | Shield shows | Lower | Raise |
|---|---|---|---|
| Standard | Firefox's switch; "Stricter fingerprinting protection" (decision 1); uBlock Origin row | Firefox's switch | Stricter switch; uBlock Origin's switches |
| Strict mode on (PR #56) | "Strict mode is on" with a link to Settings; Firefox's switch; "Resist fingerprinting on this site"; uBlock Origin row | Firefox's switch (trackers); the RFP switch (fingerprinting) | Already at maximum; uBlock Origin's switches |
| Strict mode on, site on Firefox's allow list | As above | Both independent | — |

**Strict and Firefox's switch.** Under Strict, Firefox's switch still
unblocks trackers but leaves resistFingerprinting on
(`nsContentUtils.cpp:2781-2788`). Most Strict breakage comes from
resistFingerprinting (time zone, canvas; `docs/strict-switch.md` section 1.1),
so a user who flips only Firefox's switch would see the site still broken.
The design puts the two switches next to each other with one-line
descriptions (decision 3).

**The RFP switch** follows `docs/strict-switch.md` section 4: off adds the
base domain and `*.<base domain>` to `glyph.strict.exemptedDomains`, which
PR #56's `_reconcile` copies into Firefox's pref while Strict is on, after
Firefox's default `*.example.invalid`. Its description says what the decision
requires: "No fingerprinting protection on this site". The shield offers a
reload, as Firefox's switch does. Turning Strict off keeps the list, so the
exception returns when Strict is turned on again; it is listed in the
Settings card (strict-switch PR 4).

**One site, one answer.** Not planned: this design had the shield's icon
reflect the strongest lowering, with Glyph attributes and icons for the RFP
exception and for "Stricter". The owner chose on 2026-12-11 to leave the
shield icon as it is, so it shows only Firefox's own states, such as
`inactive` when Firefox's switch is off (section 1.2).

### 3.3 Private windows

Firefox's switch writes a session-only permission in private windows
(section 1.2). Glyph's two lists are prefs, saved in `prefs.js`, and apply to
every window (`exemptedDomains` is read without regard to private browsing,
`nsRFPService.cpp:3181-3207`). Writing them from a private window would leave
a record of a privately visited site on disk. Decision 5 asks what the
shield does there. The recommended answer: in private windows the shield
shows Firefox's switch, Strict's state and the uBlock Origin row, and hides
the Stricter and RFP switches with a line: "Per-site fingerprinting
settings are not saved from private windows."

## 4. Report broken site

The protections panel's "Report broken site" button and Help > Report
broken site run `cmd_reportBrokenSite` (`protectionsPanel.inc.xhtml:51-57`). Firefox sends a report in its own panel
only when `datareporting.healthreport.uploadEnabled` is true
(`ReportBrokenSite.enabled`,
`browser/components/reportbrokensite/ReportBrokenSite.sys.mjs:420-426`).
Glyph locks that pref to false (`settings/glyph.cfg`, Telemetry), so the
button instead opens a tab on `https://webcompat.com/issues/new` (`:7`) and
passes the page's address and compatibility details to it
(`#onReportBrokenSiteHandler`, `:720-741`; `#openWebCompatTab`,
`:1120-1165`). The trust panel the address bar opens in 161 has no such
button (section 1.1); the command stays in the Help menu and the app menu's
Help view. webcompat.com is Mozilla's site-compatibility tracker; a
report there goes to Mozilla, about a browser that is not Firefox, and Glyph
never sees it. The button and the menu items are hidden when the
`DisableFeedbackCommands` policy disallows `feedbackCommands`
(`browser/components/enterprisepolicies/Policies.sys.mjs:1260-1266`;
`ReportBrokenSite.sys.mjs:681-682`). Decision 4.

## 5. Mockup

Main view of the trust panel in Standard, normal window, on `example.com`.
Firefox's parts are unchanged; Glyph's section sits between the switch and
"Clear cookies and site data".

```
+------------------------------------------------------+
| [icon] example.com                Connection secure > |
|------------------------------------------------------|
|  (graphic) N trackers blocked            [See all]   |
|------------------------------------------------------|
| Enhanced Tracking Protection is on            [ON ]  |
| If something looks broken on this site, try turning  |
| off protections.                                     |
|------------------------------------------------------|
| Stricter fingerprinting protection            [OFF]  |  <- Glyph (PR 3)
| Hides more about your device from this site.         |
| It may break features like maps or video calls.      |
|                                                      |
| uBlock Origin                                     >  |  <- Glyph (PR 2)
| Blocks ads and trackers. Opens uBlock Origin, whose  |
| own switches decide what it blocks on this site.     |
|------------------------------------------------------|
| Clear cookies and site data                       >  |
|------------------------------------------------------|
| Privacy settings                                     |
+------------------------------------------------------+
```

With Strict mode on, the Glyph section becomes:

```
|------------------------------------------------------|
| Strict mode is on                       Settings  >  |  <- Glyph (PR 4)
|                                                      |
| Resist fingerprinting on this site            [ON ]  |
| Off: no fingerprinting protection on this site.      |
| While on, times show in UTC and canvas needs your    |
| permission.                                          |
|                                                      |
| uBlock Origin                                     >  |
|------------------------------------------------------|
```

In a private window the fingerprinting switches are hidden and the section
shows "Per-site fingerprinting settings are not saved from private windows."
below the uBlock Origin row (decision 5).

The Glyph section is one `vbox` (`#glyph-shield-section`) inserted after
`#trustpanel-toggle-section` (`trustPanel.inc.xhtml:65-71`), starting with
a `toolbarseparator` as the clear-cookies footer does (`:73-76`), built from
`subviewbutton` and `moz-toggle` elements the panel already uses, so it
inherits Firefox's styles and dark theme. Its labels use the panel's own
`.trustpanel-section` padding (`browser/themes/shared/controlcenter/panel.css`).
It is updated at the end of `#updateMainView`, so it is current each time
the panel opens.

## 6. Localisation

- Glyph's strings go in a **new file**,
  `browser/locales/en-US/browser/glyph/shield.ftl`, not in Firefox's
  `protectionsPanel.ftl`. `browser/locales/jar.mn:16` packages every
  `browser/**/*.ftl` under the `browser` locale, so the new file needs no
  `jar.mn` change; it is linked from `browser/base/content/browser.xhtml`
  next to `browser/protectionsPanel.ftl` (`:80`); the trust panel is part of
  that document (`browser/base/content/main-popupset.inc.xhtml:1000`). A new
  file never conflicts
  with Mozilla's string changes.
- Ids are prefixed `glyph-shield-`. Every switch has `.label`, `.description`
  and an `.aria-label` that names the host, as Firefox's does
  (`browser.ftl:1708-1715`).
- Glyph ships en-US only today (no locale packaging in `build/mozconfig`).
  Firefox's own strings in the panel stay localised by Mozilla; Glyph's
  strings fall back to en-US in other locales until translated.

Draft strings:

```
glyph-shield-stricter-toggle =
  .label = Stricter fingerprinting protection
  .description = Hides more about your device from this site. It may break features like maps or video calls.
  .aria-label = Stricter fingerprinting protection for { $host }
glyph-shield-strict-on = Strict mode is on
glyph-shield-strict-settings = Settings
glyph-shield-rfp-toggle =
  .label = Resist fingerprinting on this site
  .description = Off: no fingerprinting protection on this site. While on, times show in UTC and canvas needs your permission.
  .aria-label = Resist fingerprinting on { $host }
glyph-shield-ublock =
  .label = uBlock Origin
  .description = Blocks ads and trackers. Its own switches decide what it blocks on this site.
glyph-shield-private-note = Per-site fingerprinting settings are not saved from private windows.
glyph-shield-icon-rfp-exempt = Fingerprinting protection is off for this site.
glyph-shield-icon-stricter = Stricter fingerprinting protection is on for this site.
```

The two `glyph-shield-icon-*` strings are not planned (section 3.2): the
owner chose on 2026-12-11 to leave the shield icon as it is.

## 7. Accessibility

- **Keyboard.** The trust panel opens with Enter or Space on the trust icon
  (`browser-trustPanel.js:302-317`). Glyph's controls are the same element
  types as the panel's own (`moz-toggle`, `toolbarbutton`), so
  `PanelMultiView`'s keyboard navigation reaches them: Tab and the arrow
  keys move between them, and Enter or Space activates a button
  (`browser/components/customizableui/PanelMultiView.sys.mjs:1979-2160`).
  The order follows the visual order (Firefox's switch, Glyph's switches,
  uBlock Origin, clear cookies). `tests/runtime/shield_check.py` reaches the
  uBlock Origin row with Tab and opens it with Enter.
- **Names and state.** Each `moz-toggle` gets its name and description from
  Fluent and exposes its pressed state; the `.aria-label` includes the host,
  so a screen reader user hears which site the switch affects.
- **Announcements.** Switching reloads the page, as Firefox's switch does
  (`browser-trustPanel.js:1339-1351`); the trust panel has no post-reload
  toast.
- **Icon state.** Not planned: Glyph states for the icon, each with its own
  shape and tooltip. The owner chose on 2026-12-11 to leave the shield icon
  as it is; it keeps Firefox's own states and tooltips (`#tooltipText`,
  `browser-trustPanel.js:1667-1703`).
- **The uBlock Origin row** is a `subviewbutton-nav` with an arrow; its
  accessible name names the site ("uBlock Origin on {host}") and its
  accessible description (`aria-describedby`, the line under it) says it
  opens uBlock Origin, so users know focus will move to another popup.
- **Contrast and motion.** Glyph uses Firefox's panel tokens, no new colours,
  and no animation beyond Firefox's `moz-toggle`.
- **Test.** `tests/runtime/shield_check.py` reads, through
  `nsIAccessibilityService`, the uBlock Origin row's accessible name and
  description and the private-window note's accessible name; PRs 3 and 4
  extend it to their switches. The manual checklist adds one pass with a
  screen reader (NVDA on Windows).

## 8. Decisions for the owner

All five were decided on 2026-12-07 as recommended (`docs/DECISIONS.md`,
Shield), and on 2026-12-09 the owner chose to build the shield into the trust
panel (section 1.1), which this design first placed in the protections panel.

1. **What "raise protection" means for one site.** (a) A "Stricter
   fingerprinting protection" switch, using Firefox's per-site override pref
   (section 3.1), shown in Standard only; (b) no Glyph raise: the shield
   points to uBlock Origin's per-site switches (no JavaScript, no remote
   fonts and so on) as the way to raise protection; (c) both.
   **Recommendation: (c).** (a) is the only fingerprinting raise Firefox
   supports per site. It writes a Firefox pref, but still needs a patch: the
   new `GlyphShield.sys.mjs` module and the panel edits (PRs 2 and 3); (b)
   costs nothing because the uBlock Origin row is there anyway.
2. **How the shield shows uBlock Origin.** (a) A row that opens uBlock
   Origin's own popup, with no state shown; (b) the same row plus its
   blocked count and on/off state, read from its toolbar title; (c) a Glyph
   switch that trusts or untrusts the site in uBlock Origin by running code
   inside the extension. **Recommendation: (a).** (b) shows the wrong state
   the day uBlock Origin changes its title format, and uBlock Origin's own
   badge already shows the count next to the address bar. (c) bypasses
   uBlock Origin's privilege checks and breaks with its updates.
3. **Lowering protection under Strict mode.** (a) Two switches, Firefox's
   (trackers) and "Resist fingerprinting on this site", each with one line
   saying what it does; (b) one Glyph switch, "Protection for this site",
   that sets both; (c) the RFP switch only, with Firefox's switch moved out of
   the main view. **Recommendation: (a).** It keeps Firefox's switch as it
   is, and the two exceptions have different costs: lifting trackers on a
   site is common and mild; lifting fingerprinting protection is what the
   decision says the shield must spell out.
4. **"Report broken site".** In Glyph it hands the report to Mozilla's
   webcompat.com (section 4). (a) Hide it with the `DisableFeedbackCommands`
   policy; (b) a patch that sends it to Glyph's GitHub issue form instead;
   (c) leave it. **Recommendation: (a) for v0.2, (b) as a later issue** once
   M2's site-fix process can take reports. Before (a) lands, PR 1 lists every
   other control the policy hides.
5. **Per-site fingerprinting switches in private windows** (the Stricter
   switch and Strict's "Resist fingerprinting on this site"). (a) Hide them
   in private windows, with a one-line note; (b) offer them, and accept that
   the site's domain is saved in `prefs.js`; (c) offer them with a
   session-only list that the module clears when the last private window
   closes. **Recommendation: (a).** Both lists are global prefs that apply to
   every window (section 3.3), so (b) leaves a lasting record of a privately
   visited site on disk, which is what private windows exist to avoid. (c)
   avoids the record but not the reach: while the session lasts, the
   exception also applies to that site in normal windows, because Firefox's
   prefs have no private-only form, and the module has to keep the
   session list and the saved list apart in both prefs. Firefox's own switch
   still works in private windows, and Strict breakage there can be handled by
   that switch or by a normal window.

## 9. Implementation plan

Each pull request is small, passes `scripts/check.sh` and is reviewable on its
own. Patches go in `patches/ui/` with the next free numbers; PR 2's is
`090-shield-section.patch`. PRs 3 and 4 need PR #56 merged first.

| PR | What | Files |
|---|---|---|
| 1. `feat: hide Report broken site` (decision 4 (a)) | `"DisableFeedbackCommands": true`; the description lists each Firefox reader of `feedbackCommands` found at the pinned version and what it hides; a `docs/DEFAULTS.md` row. Done: `docs/DEFAULTS.md`, [Report broken site](DEFAULTS.md#report-broken-site-hidden); checked in the built browser by `scripts/checks/10-settings.py` | `settings/policies.json`, `docs/DEFAULTS.md` |
| 2. `feat: shield section and uBlock Origin row` | The `#glyph-shield-section` box after the switch section; the uBlock Origin row calling `triggerAction` through `gUnifiedExtensions.browserActionFor`; hidden when uBlock Origin is disabled or missing; the new FTL file; the private-window rule (decision 5) | Done: `patches/ui/090-shield-section.patch`: `browser/components/controlcenter/content/trustPanel.inc.xhtml`, `browser/base/content/browser-trustPanel.js`, `browser/base/content/browser.xhtml` (FTL link), new `browser/locales/en-US/browser/glyph/shield.ftl`; `tests/runtime/shield_check.py` |
| 3. `feat: per-site stricter fingerprinting protection` (decision 1) | `GlyphShield.sys.mjs`: keeps `glyph.shield.stricterSites`, merges it into `privacy.fingerprintingProtection.granularOverrides` as two entries per site (first party, and `thirdPartyDomain` `*`) without touching the user's own entries; hides the switch for pages without a base domain and while it cannot apply (section 3.1); the Stricter switch, shown in Standard and normal windows only; icon state. Done: `patches/ui/100-shield-stricter.patch`, checked by `tests/runtime/shield_check.py`. The icon state is not planned: the owner chose on 2026-12-11 to leave the shield icon as it is (section 3.2) | New patch: new `browser/components/protections/GlyphShield.sys.mjs`, `browser/components/protections/moz.build`, `browser/components/BrowserComponents.manifest`, plus `trustPanel.inc.xhtml` and `browser-trustPanel.js`, `shield.ftl`, and the trust icon's styles (`browser/themes/shared/identity-block/identity-block.css`) |
| 4. `feat: Strict mode in the shield` | The Strict line with its Settings link, the "Resist fingerprinting on this site" switch writing `glyph.strict.exemptedDomains`, the icon attribute. This is PR 5 of `docs/strict-switch.md`, built on this layout. Done: `patches/ui/110-shield-strict.patch`, checked by `tests/runtime/shield_check.py`. The icon attribute is not planned: the owner chose on 2026-12-11 to leave the shield icon as it is (section 3.2). Under Strict, Firefox's switch also gets a line saying what it does (decision 3). The switch is hidden in private windows, on pages that are not http or https, on pages without a base domain, and while either exception pref is locked | `trustPanel.inc.xhtml`, `browser-trustPanel.js` and `shield.ftl`, in their own patch; also `GlyphStrict.sys.mjs` (`canSetExempted`, `isExempted`, `setExempted`) and the Strict card's `subcategory` in `browser/components/preferences/config/privacy.mjs`, the Settings link's target |
| 5. `test: shield runtime checks` | Extends `tests/runtime/shield_check.py` (PR 2), which already checks the section, the uBlock Origin row's accessible name with the host, uBlock Origin disabled and the private-window rule: each switch writes the expected permission or pref and clears it again; nothing is written from a private window; the switches' accessible names include the host; stock Firefox 162.0.1 fails it (no Glyph section). Done: the Stricter switch, Strict's "Resist fingerprinting on this site" and Firefox's tracker switch under Strict each write and clear their pref or permission; a private window leaves the judged prefs and the test hosts' permissions as it found them; every switch's accessible name includes the host; the check starts without Marionette's recommended prefs and fails if the profile sets a pref it judges; `.github/workflows/stock-firefox.yml` runs it on official Firefox 162.0.1 and requires the missing-section failure ([tests/runtime/shield.md](../tests/runtime/shield.md)). Any address-bar icon state or attribute is not planned: the owner chose on 2026-12-11 to leave the shield icon as it is (section 3.2) | `tests/runtime/shield.md`, `tests/runtime/shield_check.py`, `.github/workflows/stock-firefox.yml`, `scripts/bench/fetch-firefox.sh` (a Linux download) |

`docs/DEFAULTS.md`'s "Needs a patch" row for the shield is updated in PR 3,
and the map's M3 status when PR 4 lands.

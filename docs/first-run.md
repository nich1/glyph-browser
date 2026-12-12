# First-run screen: design

The design for M3's second item (`docs/PLAN.md`): "First-run screen: search
suggestions on or off, and the DNS provider (Quad9 preselected)". It follows
the owner's decisions in `docs/DECISIONS.md`, the last of them taken on
2026-12-07:

- **DNS:** "DNS over HTTPS to a provider chosen at first run (Quad9
  preselected), falling back to system DNS. The first-run screen offers Quad9,
  Mullvad, Cloudflare and a custom provider." Encrypted DNS is on from the
  first launch, "except on networks that signal they filter DNS (schools,
  workplaces, parental controls), where Glyph uses the network's DNS, as
  Firefox's own rollout does. The welcome screen says so, and Settings can
  override it."
- **First-run screen:** "Glyph's pages inside Firefox's own welcome screen.
  Profiles made before the screen existed see it once." Its first question
  is where Glyph will mostly be used (a personal device, school or work, or a
  shared or family computer); each answer presets settings; the next screen
  shows every preset setting with a line on why it is recommended for that
  use; detection of filtering networks stays on for anyone who skips; and the
  screen says, next to the question, that the answer is used only to suggest
  settings, stays on the device and is never sent anywhere.
- **Background connections:** "On, with a first-run toggle: search
  suggestions to DuckDuckGo."

It covers where the screen lives, how the choices reach prefs, how Glyph
detects filtering networks (section 3, new), what a returning profile sees,
a mockup, how the use answer stays on the device (section 6, new), strings,
accessibility, the answered decisions and the new questions they raise, and a
plan of small pull requests. Design only: nothing here changes a decision, a
setting or a patch.

All paths are in the Firefox 161.0.1 release source (`version`;
`browser/config/version.txt` = 161.0.1) unless they start with `settings/`,
`patches/`, `scripts/`, `tests/`, `branding/` or `docs/`, which are this
repository. Firefox files were read from hg.mozilla.org/releases/mozilla-release
at tag `FIREFOX_161_0_1_RELEASE`; searchfox was used only to find files and
callers, and every line cited was read at the tag. Firefox 161 keeps the DoH
rollout in `toolkit/components/doh/`; `browser/components/doh/` does not
exist at the tag.

## Summary

- **Before PR 3 Glyph showed no first-run page.** Glyph's branding set
  `startup.homepage_welcome_url` to `""`, so a new profile opened the new
  tab page. PR 3 sets it to `about:welcome`
  (`branding/glyph/pref/firefox-branding.js`). Without an answer, DNS is
  Quad9, encrypted except on networks that filter (PR 2,
  `patches/ui/140-dns-filtering-detection.patch`), and suggestions are on,
  from `settings/glyph.cfg`.
- **Home: Firefox's about:welcome with Glyph's screens** (decided). Its
  content is a JSON pref, `browser.aboutwelcome.screens`; it does not need
  Nimbus. Four short screens: where Glyph will be used, the recommended DNS
  behaviour for that use, the provider, search suggestions.
- **about:welcome is not connection-free as Firefox ships it.** Opening it
  loads a Remote Settings collection (`ms-action-allowlists`) and, on a
  system whose language differs from Glyph's, asks addons.mozilla.org for
  language packs. The second is turned off by one pref; the first is listed
  with decision 8 (section 6, Network).
- **Firefox's DoH rollout cannot be reused as it runs today, but its
  heuristics can.** Firefox's `DoHController` never runs its checks in Glyph:
  Glyph's own `policies.json` makes it stop at "enterprise policy present"
  (`toolkit/components/doh/DoHController.sys.mjs:222-249`), and the rollout's
  result, `doh-rollout.mode`, is ignored whenever `network.trr.mode` is not 0
  (`netwerk/dns/TRRServiceBase.cpp:129-145`). The checks themselves are one
  exported function, `Heuristics.run()`
  (`toolkit/components/doh/DoHHeuristics.sys.mjs:41-72`), which a Glyph
  module can call.
- **Proposed mechanism: Glyph moves to Firefox's own "Default" DoH mode.**
  `network.trr.mode` goes back to Firefox's default, 0, and Glyph sets
  `doh-rollout.mode` on the default branch: 2 (DoH, system DNS fallback)
  normally, 0 (the network's DNS) while a filtering signal is seen. Firefox's
  Settings radio (Default, Custom, Off) then holds the three presets: Default
  is "encrypted except on filtering networks", Custom with Glyph's provider
  is "encrypted always", Off is "the network's DNS". Firefox's description
  under Default ("Use secure DNS in regions where it's available") does not
  describe Glyph's behaviour; a Glyph wording is a follow-up (section 3.4).
- **What detection catches.** A network whose resolver answers the canary
  domain `use-application-dns.net` with NXDOMAIN or a local address; one that
  forces Google or YouTube SafeSearch through DNS; Zscaler Shift; operating
  system parental controls (Windows and macOS only); and, on Windows only, VPN
  adapters, DNS proxies and NRPT rules. It misses a filtering network that
  sends none of these signals; the "School or work" answer is for those.
- **What it costs.** Each check sends 14 plain DNS queries to the network's
  own resolver, at startup and after each network change, and opens no other
  connection. `docs/DECISIONS.md` does not yet list these: decision 5.
- **The use answer is kept only briefly, on this device.** It lives in one
  namespaced pref for the length of one screen and is then cleared (session
  restore may keep the page's radio state locally, section 6); about:welcome's
  telemetry, which
  would carry it, returns early in Glyph because
  `browser.newtabpage.activity-stream.telemetry` is locked false
  (`settings/glyph.cfg:32`), and Glean neither records nor uploads
  (`patches/privacy/telemetry-glean-upload-off.patch`). Section 6.
- **Existing profiles** see the screen once (decided), and pick up filtering
  detection automatically with the new defaults.

## 1. Where it lives

Decided: Firefox's about:welcome with Glyph's screens (decision 1, section 9).
This section records how that page works in 161.

### 1.1 How Firefox 161 shows a first-run page

At startup `nsBrowserContentHandler` compares the saved
`browser.startup.homepage_override.mstone` with the running Gecko version
(`needHomepageOverride`, `browser/components/BrowserContentHandler.sys.mjs:157-198`).
With no saved value it is a new profile (`OVERRIDE_NEW_PROFILE`, `:198`), and
the first page is `startup.homepage_welcome_url` (`:865-875`). On a new
profile the home page is skipped
(`browser.startup.firstrunSkipsHomepage`, true at
`browser/app/profile/firefox.js:346`; used at
`BrowserContentHandler.sys.mjs:1126-1128`).

Firefox's official branding sets that URL to `about:welcome`
(`browser/branding/official/pref/firefox-branding.js:8`); the unofficial
branding leaves it empty (`browser/branding/unofficial/pref/firefox-branding.js:8`),
and so does Glyph's (`branding/glyph/pref/firefox-branding.js:9`). The first
step is to set it.

### 1.2 How about:welcome is configured in 161

about:welcome is a React page (`browser/components/aboutwelcome/content/aboutwelcome.html`,
`aboutwelcome.bundle.js`) with a parent actor that answers its questions
(`browser/components/aboutwelcome/actors/AboutWelcomeParent.sys.mjs`).

**Content.** The child actor asks the parent for the `aboutwelcome` Nimbus
feature's variables and merges them over Firefox's built-in defaults; the
feature's `screens` replace the default screens when present
(`AboutWelcomeChild.sys.mjs:224-262`; parent side at
`AboutWelcomeParent.sys.mjs:416-424`). The feature's variables fall back to
prefs: `screens` to `browser.aboutwelcome.screens`, parsed as JSON
(`toolkit/components/nimbus/FeatureManifest.yaml:1018-1021`; default `""` at
`firefox.js:2275`; `enabled` to `browser.aboutwelcome.enabled`, true at
`firefox.js:2273`). `getAllVariables` returns the pref values when no
experiment or rollout is enrolled, and catches errors from the experiment
store (`toolkit/components/nimbus/ExperimentAPI.sys.mjs:868-900`; pref getters
built at `:819-836`, JSON parsed by `parseJSON`, `:52-61`, which returns
`null` for an empty or invalid value, so Firefox's defaults are used).

**Nimbus.** Glyph's policies turn studies, rollouts and Firefox Labs off
(`docs/DEFAULTS.md`, Telemetry (studies)), so `ExperimentAPI.enabled` is false
(`ExperimentAPI.sys.mjs:503-505`). about:welcome's "wait for Nimbus" splash
is gated on `browser.aboutwelcome.experimentsGate.enabled` (true,
`firefox.js:2280`) **and** on `ExperimentAPI.enabled`: with Nimbus off the
gate returns "skipped" without waiting (`shouldGateNimbusForAboutWelcome`,
`AboutWelcomeParent.sys.mjs:72-91`, Nimbus check at `:77-79`; used at
`:97-100`). So Glyph's screen does not wait the 8-second maximum
(`firefox.js:2287`).

**Remote Settings.** The screen's content does not come from it, but opening
the page loads one collection. The `SET_PREF` allow list can be extended
from the Remote Settings collection `ms-action-allowlists`
(`toolkit/components/messaging-system/lib/MessagingSystemAllowlists.sys.mjs:40`;
merged at `SpecialMessageActions.sys.mjs:486-492`), and
`AboutWelcomeParent`'s constructor warms that cache with `ensureInit()`
(`AboutWelcomeParent.sys.mjs:200-209`), which calls `get()` on the collection
(`MessagingSystemAllowlists.sys.mjs:120-126`). ASRouter's own init does the
same (`browser/components/asrouter/modules/ASRouter.sys.mjs:1276`). The
collection has no dump in the 161 source, and `get()` on an empty local
database pulls from the server (`services/settings/RemoteSettingsClient.sys.mjs:476-500`).
The design does not depend on the collection's content, but the fetch is a
connection `docs/DECISIONS.md` (Keep) does not list: section 3.6 and
decision 8. (The DoH configuration uses Remote Settings too: section 3.6.)

**Language packs.** about:welcome offers a language pack when the system's
language differs from the browser's. The `languageMismatchEnabled` feature
variable falls back to `intl.multilingual.aboutWelcome.languageMismatchEnabled`
(`FeatureManifest.yaml:1022-1024`), which is true in release builds
(`firefox.js:3157-3162`). The child then asks for the app and system locale
(`AboutWelcomeChild.sys.mjs:241-245`), and on a "language-mismatch" the page
calls `AWNegotiateLangPackForLanguageMismatch`
(`aboutwelcome.bundle.js:4215-4227`), which fetches the list of language
packs from addons.mozilla.org (`intl/locale/LangPackMatcher.sys.mjs:28-45`,
`AddonRepository.getAvailableLangpacks` at `:160-162`). Glyph ships en-US
only, so every non-English system would make that request on first run.
PR 3 sets `defaultPref("intl.multilingual.aboutWelcome.languageMismatchEnabled", false)`.

**Actions.** Buttons run "special message actions" in the parent
(`AWPage:SPECIAL_ACTION`, `AboutWelcomeParent.sys.mjs:262-263`, into
`toolkit/components/messaging-system/lib/SpecialMessageActions.sys.mjs`).
A screen's `multiselect` tile can hold checkboxes or radios
(`MultiSelect`, `aboutwelcome.bundle.js:6220`); it is a `radiogroup` when it
holds grouped radios and a `group` otherwise, labelled by a heading with the
fixed id `multi-stage-multi-select-label` (`:6322-6332`). An item with
`defaultValue` true starts selected (`:6303-6318`). Each item has a
`checkedAction` and an `uncheckedAction`, which run before the button's own
action (`:968-1000`). `SET_PREF` writes a bool, int
or string pref, and clears it when the value is missing
(`SpecialMessageActions.sys.mjs:499-526`), **but only** for
names on its allow list (`:412-456`) or already starting with
`messaging-system-action.`; any other name is rewritten to
`messaging-system-action.<name>` (`:493-498`). Neither
`browser.search.suggest.enabled` nor any `network.trr.*` pref is on that list.

**Targeting.** Each time the screen index changes, the page asks the parent
to evaluate the `targeting` of the screens still to come and drops those that
fail (`aboutwelcome.bundle.js:224-234`, effect re-run on `[index]` at `:288`;
parent `evaluateTargetingAndRemoveScreens`,
`browser/components/asrouter/modules/ASRouterScreenUtils.sys.mjs:76-94`).
The same pass filters single items of a `multiselect` tile by their own
`targeting` (`filterTileTargeting`, `:124-160`, item check at `:142-143`).
Targeting is a JEXL expression evaluated by `FilterExpressions`
(`toolkit/components/messaging-system/targeting/Targeting.sys.mjs:221-226`),
which can read any pref with the `preferenceValue` transform
(`toolkit/components/utils/FilterExpressions.sys.mjs:37`, `getPrefValue` at
`:12-29`). This is how the second screen shows the preset that matches the
first answer without a second page or a patch (section 2.2). Two limits:

- Only whole screens and the items of a tile can be targeted
  (`ASRouterScreenUtils.sys.mjs:76-91`, `:124-148`); a screen's title or
  subtitle cannot. So screen 2 has one fixed heading. Item targeting turned
  out not to work for screen 2 either: the page renders the next screen
  before it evaluates targeting again, and a multiselect keeps the items it
  first rendered (section 2.2). PR 3 uses whole-screen variants instead.
- A button's action is awaited before the page moves on only when the action
  has `needsAwait: true` (`aboutwelcome.bundle.js:887-891`); the page
  navigates after that point (`:925-926`); otherwise the next screen's targeting can run
  before the `SET_PREF` has landed. Screens 1 and 2 set `needsAwait` on their
  button actions.

**Text fields.** about:welcome has a `textarea` tile, but what the user types
is only sent with telemetry (`TEXT_INPUT`); the tile's own action is fixed
and does not receive the text (`aboutwelcome.bundle.js:1037-1050`). So a
screen cannot write a typed DoH URL into a pref without a patch: decision 6.

**Seen flag.** The page sets `trailhead.firstrun.didSeeAboutWelcome` when it
is shown (`AboutWelcomeParent.sys.mjs:254-260`; name at `:45`).

## 2. How the choices reach prefs

### 2.1 The screens write namespaced prefs; a Glyph module applies them

The screens write namespaced prefs with `SET_PREF`; a new module,
`GlyphFirstRun.sys.mjs`, watches them, accepts only known values, writes the
real prefs and clears its inputs. It is new code in a new file plus one
registration line, like `GlyphStrict.sys.mjs`
(`patches/ui/040-strict-mode-module.patch`).

| Screen writes (via `SET_PREF`) | Values accepted | Module writes |
|---|---|---|
| `messaging-system-action.glyph.firstrun.use` (screen 1) | `personal`, `work`, `shared`; anything else is treated as no answer | Nothing. The value is read only by screen 2's targeting, then cleared (section 6) |
| `messaging-system-action.glyph.firstrun.dnsMode` (screen 2) | `always`, `auto`, `network` | `always`: `network.trr.mode` = 2 (user value). `auto`: clears the user value of `network.trr.mode` (Glyph's default, 0, applies: filtering detection on). `network`: `network.trr.mode` = 5 (user value) |
| `messaging-system-action.glyph.firstrun.dns` (screen 3) | one of the provider ids Glyph ships, or `custom` (decision 6) | `network.trr.uri` to that provider's URL; for Quad9, clears its user value so `glyph.cfg`'s default applies. `network.trr.custom_uri` is not written, so Settings lists the provider by name (decision of 2026-12-11) |
| `messaging-system-action.glyph.firstrun.suggest` (screen 4) | `true` or `false` | `false`: `browser.search.suggest.enabled` = false (user value). `true`: clears the user value (default true) |

After applying each one, the module clears it.

Why these prefs:

- **DNS mode.** These are the values Firefox's own Settings write. In 161
  the redesigned Settings page is locked on (`browser.settings-redesign.enabled`,
  `browser/app/profile/firefox.js:3912`), and its DNS over HTTPS group is a
  radio group with three values, `default`, `custom` and `off`
  (`config/privacy.mjs:1148-1180`): `default` stores mode 0, `custom` stores
  2, or 3 when "Always warn me if secure DNS isn't available" is ticked, and
  `off` stores 5 (`dohRadioGroup`, `get` and `set` at `:3635-3660`). Their labels are "Default"
  ("Use secure DNS in regions where it's available"), "Custom" ("Always use
  secure DNS with control over your provider and fallback behavior") and
  "Off" ("Use your default DNS resolver")
  (`browser/locales/en-US/browser/preferences/preferences.ftl:2439-2449`).
  So after the screen, Settings shows the choice, and changing it there is
  the override the DNS decision asks for: "Personal device" shows as
  **Custom** with the warning box unticked, "School or work" as **Off**, and
  the default as **Default**. Default's description is Firefox's and does not
  describe Glyph's behaviour (Glyph uses secure DNS everywhere except on
  networks that filter); rewording it is a follow-up, PR 7. Section 3.4
  explains why mode 0 means "encrypted except on filtering networks" in
  Glyph.
- **Provider.** Firefox's own Settings write the same two prefs when the user
  picks a provider (`dohURL` is `network.trr.uri`, `config/privacy.mjs:3458`;
  `dohCustomProvider` is `network.trr.custom_uri`, `:3739-3757`). A non-empty
  `network.trr.uri` wins over the rollout's URI and the default provider
  (`netwerk/dns/TRRServiceBase.cpp:98-111`), in every mode. Settings' provider
  menu lists only the providers in Firefox's own DoH configuration, and its
  `get` returns "Custom" whenever `network.trr.uri` equals
  `network.trr.custom_uri` or is not in that list (`dohProviderSelect`,
  `config/privacy.mjs:3804-3815`), so after picking Cloudflare, for example,
  Settings shows "Custom" with Cloudflare's URL, as it already does for Quad9.
  Superseded on 2026-12-11: Settings' menu now lists Quad9, Mullvad and
  Cloudflare from `doh-rollout.provider-list` (`settings/glyph.cfg`), and the
  module writes only `network.trr.uri`, so Settings shows the provider by
  name (`docs/DEFAULTS.md`, Privacy: DNS).
- **Suggestions.** `browser.search.suggest.enabled` is the switch that stops
  the remote request: the suggestion controller fetches from the engine only
  while it is true (`toolkit/components/search/SearchSuggestionController.sys.mjs:23`,
  `:337-343`), and the address bar asks for suggestions only while it is true
  (`browser/components/urlbar/UrlbarProviderSearchSuggestions.sys.mjs:160-177`).
  It is the pref behind Settings' "Show search suggestions"
  (`config/search.mjs:268-270`). `browser.urlbar.suggest.searches` is left
  alone: it only hides suggestions in the address bar, and a restriction
  token bypasses it (`UrlbarProviderSearchSuggestions.sys.mjs:164-166`).

**Why not widen `SET_PREF`'s allow list instead.** It is one array in a
Mozilla file that changes often, so a patch there would conflict often; and
the list serves every message the messaging system shows, including ones
delivered remotely, so adding resolver prefs to it would let any such message
change Glyph's DNS resolver. The namespaced route keeps the decision in
Glyph's module, which accepts only the values above. A message from elsewhere
can still write a namespaced pref, but can only pick one of Glyph's own
values. Locking the remote message providers, as `docs/librewolf-audit.md`
proposes (rows for `browser.newtabpage.activity-stream.asrouter.providers.*`),
closes that too; it is outside this design.

### 2.2 The presets

The use question presets one setting, the DNS behaviour (the DNS decision
lists no other). Screen 2 shows it as a three-way choice with the preset
preselected and a line on why; screen 3 asks for the provider unless the
answer is the network's DNS.

| Answer on screen 1 | Screen 2 preselects | Prefs written if the user keeps it | Provider screen |
|---|---|---|---|
| Personal device | Always use encrypted DNS | `network.trr.mode` = 2 (user value) | Shown, Quad9 preselected |
| School or work | Use the network's DNS | `network.trr.mode` = 5 (user value) | Not shown (screen targeting `'network.trr.mode'\|preferenceValue != 5`) |
| Shared or family computer | Encrypted, except on networks that filter | none (Glyph's defaults) | Shown, Quad9 preselected |
| Skipped, or no answer | Encrypted, except on networks that filter | none (Glyph's defaults) | Shown, Quad9 preselected |
| Tab closed before screen 2 | nothing is shown | none: filtering detection stays on, as decided | not shown |

How screen 2 varies without storing the answer: it has **one** fixed id,
`GLYPH_FIRSTRUN_PRESETS`, in four variants (one per answer, and one for no
answer), each with screen `targeting` on
`'messaging-system-action.glyph.firstrun.use'|preferenceValue`. Item
targeting on a single screen, planned first, does not work in 161: the page
renders the next screen before it evaluates targeting again
(`aboutwelcome.bundle.js:224-234`), and a multiselect keeps the items and
preselection it first rendered (`:6243-6258`, `:6303-6315`), so it would
show the items for no answer. PR 3 therefore lists screen 1 twice: the copy
has screen 1's id, so at index 1 the page shows a screen identical to the
one just left; the next targeting pass drops it, because a visited id is not
evaluated again (`:224-225`), and puts in the variant for the answer. The
provider screen is preceded by a copy of screen 2 the same way.
`GlyphFirstRunScreens.sys.mjs` (PR 3's patch) explains this in full. Screen
2's heading is the same for every answer ("Recommended settings").
Screen 2's button runs the chosen item's `SET_PREF` for `dnsMode`, then a
`SET_PREF` with no value for `…glyph.firstrun.use`, which clears it
(`SpecialMessageActions.sys.mjs:510-512`), all with `needsAwait: true`.

Screen 3 cannot be targeted on `…glyph.firstrun.dnsMode`: the module reads
and clears that input as soon as it is written, before the page's next
targeting pass (`aboutwelcome.bundle.js:224-234`) runs. It is targeted on
the result instead, `'network.trr.mode'|preferenceValue != 5`, which the
module has written by the time the awaited action returns.

Two limits of mapping onto Firefox's Settings, to check in PR 3:

- "Always encrypted" still falls back to the network's DNS when the provider
  cannot be reached: mode 2 is "TRR first", which the DNS decision asks for
  ("falling back to system DNS"). Mode 3 (Custom with "Always warn me" ticked)
  has no fallback and is not offered on the screen.
- Picking "Default" in Settings clears the user value of
  `network.trr.uri` (`config/privacy.mjs:3662-3667`), so a user who chose
  Mullvad on the screen and later re-picks "Default" in Settings is back on
  Quad9. Firefox's provider menu is an item of "Custom" only
  (`config/privacy.mjs:1158-1176`); a Glyph provider menu under Default is a
  later change, not in this plan.

## 3. Detecting filtering networks

### 3.1 How Firefox 161's DoH rollout works

`DoHController.init` runs once the first window is ready
(`browser/components/BrowserComponents.manifest:183`). It runs the
heuristics only if the DoH configuration says the rollout is enabled for the
user's region (`DoHController.sys.mjs:155-161`; `enabled` defaults to false,
`toolkit/components/doh/DoHConfig.sys.mjs:121-127`, and is set from the
Remote Settings collection `doh-config`, `:351-357`). It then stops, before
any check, in three cases (`maybeEnableHeuristics`, `:217-260`):

1. `doh-rollout.disable-heuristics` is true (`:218-220`), which it sets
   whenever the user changes `network.trr.mode` or `network.trr.uri`
   (`:665-673`);
2. **any enterprise policy is active** (`:222-249`): `checkEnterprisePolicy`
   returns `policy_without_doh` when the active policies do not include
   `DNSOverHTTPS` (`DoHHeuristics.sys.mjs:299-305`), and the controller then
   records `policyDisabled` and returns;
3. `network.trr.mode` or `network.trr.uri` has a user value (`:253-260`).

Otherwise it runs the heuristics at startup and after each network change,
debounced by 1 second and throttled to one run per 15 seconds
(`:34-65`, `:287-350`, `:675-740`), discards a run during which the network
changed or a captive portal was locked (`:361-376`), and writes its result to
`doh-rollout.mode`: 2 when every check passed, 0 when any check said
"disable" (`:378-380`, `setState`, `:471-491`).

`doh-rollout.mode` only counts when `network.trr.mode` is 0:
`ModeFromPrefs` returns `network.trr.mode` whenever it is not 0
(`TRRServiceBase.cpp:129-138`) and reads `doh-rollout.mode` only otherwise
(`:140-145`).

### 3.2 Why Glyph cannot use it as it runs today

- **Glyph ships enterprise policies.** `settings/policies.json` sets
  `DisableTelemetry`, `DisableFirefoxStudies` and others, but not
  `DNSOverHTTPS`, so case 2 above always applies: in Glyph the controller
  never runs a check, whatever the region.
- **Glyph sets `network.trr.mode` to 2** (`settings/glyph.cfg:125`), so even
  a rollout result would be ignored (`TRRServiceBase.cpp:136-138`), as
  `docs/DEFAULTS.md` (DNS) already says.
- **The rollout picks its own provider** through `doh-rollout.uri`
  (`DoHController.sys.mjs:262-279`). That part does not matter for Glyph:
  a non-empty `network.trr.uri` always wins (`TRRServiceBase.cpp:98-102`).

Removing Glyph's policies to let the controller run is not an option (they
carry the telemetry and studies decisions), and patching the controller's
policy check would change a Mozilla file that every Firefox release can
touch. The controller also records Glean metrics at every step (`:227-244`,
`:355-358`, `:418-426`, `:468`), which Glyph's Glean patch discards but which
Glyph's own module has no need for.

### 3.3 What Glyph reuses: the heuristics

`Heuristics.run()` is exported (`DoHHeuristics.sys.mjs:36-72`) and has no
telemetry of its own. It runs these checks and returns `disable_doh` or
`enable_doh` for each:

| Check | Code | Catches | Does not catch | Network traffic |
|---|---|---|---|---|
| Canary domain (`canary`) | `globalCanary`, `DoHHeuristics.sys.mjs:238-284` | A resolver that answers `use-application-dns.net` with NXDOMAIN, no address, or only loopback or local addresses (`:275-281`, `isLocal` at `:264-273`). This is the signal a network operator configures on purpose to say "this network filters DNS" | Filtering resolvers that do not answer the canary; filtering done by a proxy or firewall rather than DNS. If `firefox.com` or `mozilla.org` does not resolve before or after, the result is "enable" (`:251-262`), so a broken resolver is not mistaken for a filtering one. Anyone who controls the network's resolver can set the canary, which is the point of it, but it also lets a hostile network turn encrypted DNS off; "Always encrypted" ignores it | 3 DNS queries: `firefox.com`, `use-application-dns.net`, `mozilla.org` |
| Google and YouTube SafeSearch (`google`, `youtube`) | `safeSearch`, `:320-371` | A resolver that answers Google's or YouTube's names with the addresses of their forced-SafeSearch hosts (`:348-352`), which is how DNS-based school and family filters usually force SafeSearch | Filters that do not force SafeSearch, or force it by HTTP proxy instead of DNS | 10 DNS queries: `www.google.com`, `google.com`, `forcesafesearch.google.com`, `www.youtube.com`, `m.youtube.com`, `youtubei.googleapis.com`, `youtube.googleapis.com`, `www.youtube-nocookie.com`, `restrict.youtube.com`, `restrictmoderate.youtube.com` (`:321-337`) |
| Zscaler Shift (`zscalerCanary`) | `zscalerCanary`, `:373-388` | Networks using Zscaler Shift, recognised by three fixed addresses for `sitereview.zscaler.com` (`:379`) | Other Zscaler products, other security gateways, or Zscaler changing those addresses | 1 DNS query: `sitereview.zscaler.com` |
| OS parental controls (`browserParent`) | `parentalControls`, `:286-292`, via `nsIParentalControlsService` | **Windows:** the per-user registry value `Filter On` under `HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Parental Controls\Users\<SID>\Web` (`toolkit/components/parentalcontrols/nsParentalControlsServiceWin.cpp:60-91`). **macOS:** the managed setting `restrictWeb` in `com.apple.familycontrols.contentfilter` (`nsParentalControlsServiceCocoa.mm:13-16`) | **Linux:** always false (`nsParentalControlsServiceDefault.cpp:16-20`, chosen for every toolkit other than Windows, Cocoa and Android, `toolkit/components/parentalcontrols/moz.build:14-30`). Whether today's Microsoft Family Safety or macOS Screen Time set these values was **not checked**; the code reads only these two | None (registry or system setting) |
| Enterprise DoH policy (`policy`) | `enterprisePolicy`, `:294-318` | Only a policy with `DNSOverHTTPS.Enabled` false (`:307-313`). That policy already sets `network.trr.mode` itself (`browser/components/enterprisepolicies/Policies.sys.mjs:1561-1572`), so the check adds nothing in Glyph | Everything else: with Glyph's own policies it returns `policy_without_doh`, which `run()` does not count as "disable" (`:65`) | None |
| VPN (`vpn`) | `platform`, `:390-424`; Windows in `netwerk/system/win32/nsNotifyAddrListener.cpp:505-511` | **Windows only:** an active adapter of type PPP or "proprietary virtual", or with "VPN" in its name or description | macOS and Linux: not implemented, so never (`netwerk/system/mac/nsNetworkLinkService.mm:136-139`, `netwerk/system/linux/nsNetworkLinkService.cpp:92-95`). VPNs whose adapter matches none of those tests. A VPN is not a filtering signal; Firefox switches off DoH there so the VPN's own DNS (and its internal names) are used | None (adapter list) |
| DNS proxy (`proxy`) | `platform`; `nsNotifyAddrListener.cpp:641-648` | **Windows only:** entries under `Dnscache\Parameters\DnsConnections` or `DnsConnectionsProxies`, gated by `network.notify.checkForProxies` (true, `modules/libpref/init/StaticPrefList.yaml:16805-16808`) | macOS and Linux, as above | None (registry) |
| NRPT rules (`nrpt`) | `platform`; `nsNotifyAddrListener.cpp:650-657` | **Windows only:** Name Resolution Policy Table rules (`DnsPolicyConfig`, set locally or by group policy), which workplaces use to send company domains to company DNS; gated by `network.notify.checkForNRPT` (true, `StaticPrefList.yaml:16812-16815`) | macOS and Linux, as above | None (registry) |
| Android Private DNS (`privateDns`) | `platform`, `:418-421` | Not on desktop: none of the three desktop link services reads it (they return the Windows flags above or "not implemented") | — | None |
| Provider steering (`steeredProvider`) | `providerSteering`, `:429-458` | Not a filtering check: an ISP's own DoH server, advertised through `doh.test` | Off in Glyph: it runs only when `providerSteering.enabled` (`:430-432`), which reads `doh-rollout.provider-steering.enabled` before Remote Settings (`DoHConfig.sys.mjs:55-62`, `:97-107`); PR 2 does not call `providerSteering` at all (it runs the other checks without `Heuristics.run()`), so it sets no pref for it | None (otherwise 1 DNS query, `doh.test`) |

Every DNS query above is made with `RESOLVE_TRR_DISABLED_MODE`,
`RESOLVE_BYPASS_CACHE` and IPv4 only (`DoHHeuristics.sys.mjs:189-193`), so it
goes, unencrypted, to the network's own resolver; that resolver then asks the
domains' authoritative servers in the usual way. No HTTP or other connection
is opened to any of those hosts. **These 14 queries per check are not yet
listed in `docs/DECISIONS.md`**; the DNS decision says Glyph detects these
networks "as Firefox's own rollout does", which is these checks, but
Background connections does not mention them. Decision 5.

Two protections apply whatever Glyph's mode, without any check:

- **OS parental controls are enforced below the resolver.** When the parental
  controls service reports "on", lookups skip DoH even in mode 3
  (`netwerk/dns/nsHostResolver.cpp:1154-1158`, `:1176-1180`). The one
  exception is a lookup sent to an explicit TRR server, which is decided
  before the parental check (`:1165-1168`); excluded domains, checked just
  before it (`:1170-1174`), skip DoH anyway. Settings
  says DoH is not active because of parental controls
  (`config/privacy.mjs:3532-3545`). So "Always encrypted" cannot override them.
  The value the resolver uses is copied when the DNS service starts
  (`netwerk/dns/TRRService.cpp:198`) from `nsHttpHandler`, which starts from
  the cached pref `network.parental_controls_cached_state` (false by default,
  `StaticPrefList.yaml:17789-17792`) and refreshes it in an idle task
  (`netwerk/protocol/http/nsHttpHandler.cpp:546`, `:573-584`). So on a
  profile's first launch the resolver may not yet know; the heuristic check
  above does not have that delay.
- **Local names stay local.** Domains in the system's DNS suffix list skip
  DoH in modes 2 and 3 (`TRRService.cpp:1116-1145`; list read at `:200-205`),
  and `localhost` and `local` always do
  (`network.trr.builtin-excluded-domains`, `modules/libpref/init/all.js:3253`).

### 3.4 How Glyph acts on the result

A new module (in `GlyphFirstRun.sys.mjs` or its own file, decided in review
of PR 2) does what `DoHController` would, but writes to the **default
branch** of `doh-rollout.mode`:

| Pref | Today | Proposed | Why |
|---|---|---|---|
| `network.trr.mode` | `defaultPref` 2 (`glyph.cfg:125`) | not set (Firefox's default 0, `StaticPrefList.yaml:16456-16459`) | Lets `doh-rollout.mode` decide (`TRRServiceBase.cpp:140-145`); a user value (from the screen or Settings) still wins (`:136-138`) |
| `doh-rollout.mode` | not set anywhere in Firefox (only `doh-rollout.clearModeOnShutdown`, `firefox.js:3124`) | `defaultPref` 2 in `glyph.cfg`; the module sets the default-branch value to 0 while a check says "disable" and back to 2 when one passes | Encrypted from the first launch, as decided. Name from `netwerk/dns/TRRServiceBase.h:25`; the resolver re-reads it on change (`TRRService.cpp:186-187`, `:373-377`) |
| `doh-rollout.provider-steering.enabled` | not set | `defaultPref` false | Keeps `Heuristics.run()` from querying `doh.test` (section 3.3) |
| `network.trr.uri`, `network.trr.default_provider_uri` | `defaultPref` Quad9 (`network.trr.custom_uri` too until 2026-12-11) | unchanged | The provider; wins in every mode (`TRRServiceBase.cpp:98-111`) |

Why the default branch: `DoHController` only ever sets or clears **user**
values of `doh-rollout.mode` (`DoHController.sys.mjs:473-505`). In Glyph it
reaches `setState` by four paths, none of which sets a value, because the
heuristics never run (section 3.2):

- `policyDisabled`, at init when the rollout is enabled for the region
  (`:222-249`), clears the user value (`:492-500`);
- `rollback`, at init when it is not and a previous init ran (`:162-163`,
  `:557-559`), clears the user value (`:497-500`);
- `manuallyDisabled`, whenever `network.trr.mode` or `network.trr.uri`
  changes, which the screen and Settings do (`onPrefChanged`, `:665-671`),
  clears the user value (`:492-500`);
- `shutdown`, from the shutdown blocker (`:166-173`), clears the user value
  only when `doh-rollout.clearModeOnShutdown` is true (`:501-505`), which it
  is not (`firefox.js:3124`).

A default-branch value survives all four, is never written to disk, and never
hides a user's own choice. The resolver reads
the effective value (user, else default) with `Preferences::GetUint`
(`TRRServiceBase.cpp:130`, `:140`), which is how Glyph's `defaultPref` of
`network.trr.mode` works today. That a default-branch change reaches the
resolver's observer without a restart is checked by PR 2's runtime test, not
assumed.

The module:

- runs only while the effective `network.trr.mode` is 0, so "Always
  encrypted" and "Network's DNS" users send none of the 14 queries;
- runs `Heuristics.run()` at startup and after `network:link-status-changed`
  and `network:captive-portal-connectivity-changed`, with Firefox's 1-second
  debounce and 15-second throttle, and discards a run during which the link
  went down or a captive portal was locked, as `DoHController` does
  (`:361-376`, `:675-740`);
- treats a result as filtering when any check in the set chosen by decision 5
  returns `disable_doh`, and ignores `steeredProvider`;
- sets nothing else and records nothing.

Settings then reads as follows. With the default (0) the radio shows
"Default" (`config/privacy.mjs:3636-3638`), described by Firefox as "Use
secure DNS in regions where it's available" (`preferences.ftl:2439-2441`).
That description is wrong for Glyph, which uses secure DNS in every region
except on networks that filter; PR 7 rewords it. The status line is "off"
while the network's DNS is used (`config/privacy.mjs:3548-3552`), without a
reason; a Glyph reason there is part of PR 7 too.

**This also fixes a gap in today's build.** Today a Glyph user who picks
"Default" in Settings gets mode 0 with no rollout mode at all, which
`ModeFromPrefs` turns into plain system DNS (`TRRServiceBase.cpp:140-145`;
no default for `doh-rollout.mode` exists, see the table). With the proposal,
"Default" means encrypted DNS except on networks that filter.

### 3.5 Before the first check

On every launch, lookups made before the first check finishes use the
`glyph.cfg` default (encrypted), because the default branch is not saved.
On a filtering network that is a few seconds of lookups sent to the
provider. Firefox avoids this by keeping the last rollout result across
restarts (`doh-rollout.clearModeOnShutdown` false, `firefox.js:3124`; read at
`DoHController.sys.mjs:501-505`). Glyph can do the same with one stored bool:
decision 7.

### 3.6 Connections found that this design does not add

Reading this code turned up Remote Settings uses that Glyph already has and
`docs/DECISIONS.md` (Keep) does not list.

**`doh-config` and `doh-providers`.** `DoHConfig.sys.mjs` starts as soon
as it is imported (`:430`), which `DoHController` does at every launch, and
which Glyph's own module would do too: `Heuristics.run()` calls
`providerSteering()` once the other checks pass (`DoHHeuristics.sys.mjs:69-70`),
and its first line reads `lazy.DoHConfigController`
(`:430`), a lazy import of `DoHConfig.sys.mjs` (`:28-30`), even when steering
is off. So the module does not add this fetch, but it would not avoid it
either. It
waits for the user's region (`loadRegion`, `:183-227`), then reads the Remote
Settings collections `doh-providers` and `doh-config` (`:52-53`, `:320-322`).
`get()` with an empty local database imports the packaged dump, or pulls
from the server when there is none
(`services/settings/RemoteSettingsClient.sys.mjs:476-500`). This section first
said neither has a dump; both do, in `services/settings/static-dumps/main/`
(packaged by its `moz.build:8-11`), not in `services/settings/dumps/main/`.
Removed by `patches/privacy/doh-no-remote-settings.patch` (#111).

**`ms-action-allowlists`.** Opening about:welcome loads this collection
through `AboutWelcomeParent`'s constructor (section 1.2), and ASRouter loads it
at its own init. No dump, so the first `get()` pulls from the server
(`RemoteSettingsClient.sys.mjs:476-500`). ASRouter's init loads it too
(`ASRouter.sys.mjs:1276`); whether ASRouter starts in Glyph's build without
the welcome page was not checked, so the screens may make this fetch happen
where it did not before.

Both are outside this design's choices: decision 8.

## 4. What a returning profile sees

| Profile | What happens |
|---|---|
| New profile, first launch | about:welcome opens (section 1.1). Filtering detection is already running, with the defaults |
| New profile, user closes the tab without choosing | Nothing is written; the defaults stay: encrypted DNS through Quad9 except on filtering networks, suggestions on. The page was shown, so `trailhead.firstrun.didSeeAboutWelcome` is set and the screen does not come back |
| Any later launch | No first-run screen. DNS is in Settings > Privacy & Security > DNS over HTTPS; suggestions in Settings > Search |
| Profile made before this ships (Glyph 0.1), first launch after the update | Firefox treats it as an upgrade, not a new profile (`OVERRIDE_NEW_MSTONE`, `BrowserContentHandler.sys.mjs:176-198`, or `OVERRIDE_NEW_BUILD_ID`, `:200-207`), so the module opens about:welcome once, when `trailhead.firstrun.didSeeAboutWelcome` is unset (decided). With no user value for `network.trr.mode`, the profile picks up the new defaults: filtering detection is on from this launch, as for anyone who skips |
| Older profile whose user changed DoH in Settings | Its user value of `network.trr.mode` wins (`TRRServiceBase.cpp:136-138`); screen 2 preselects what Settings shows (below) |
| User opens about:welcome by hand | The same screens. Screen 1 has nothing preselected (the answer is not kept); screens 2 to 4 preselect from the current prefs, so pressing through changes nothing |

Preselecting from the current prefs: the screens JSON is written at startup
by `GlyphFirstRunScreens.sys.mjs` (PR 3's patch) to the **default** branch of
`browser.aboutwelcome.screens`, so no user value is created and a new Glyph
version's screens take effect. It is fixed; the preselection is done by
targeting when the page opens. Each preselectable item comes in two copies
with the same id, one with `defaultValue` true and one false, each targeted
on the current pref: screen 2 (with no use answer) on `network.trr.mode`
(the network's DNS for a user value of 5, always for a user value of 2,
Glyph's default otherwise), screen 3 on `network.trr.uri` (Quad9 when it is
Quad9's address or empty, otherwise the provider whose address it is) and
screen 4 on `browser.search.suggest.enabled`.

## 5. Mockup

Four short screens, one question each. A screen's selection list has one
fixed heading id (section 1.2), so one list per screen avoids duplicate ids.
No illustration from Firefox's defaults (they are Firefox-branded). Every
screen has a secondary "Skip" link that moves to the next screen without
writing anything for that screen.

```
Screen 1 of 4
+--------------------------------------------------------------+
|                        Welcome to Glyph                      |
|                                                              |
|  Where will you mostly use Glyph?                            |
|  Your answer is only used to suggest settings. It stays on   |
|  this device and is never sent anywhere.                     |
|                                                              |
|   ( ) Personal device                                        |
|   ( ) School or work                                         |
|   ( ) Shared or family computer                              |
|                                                              |
|                                       Skip     [ Next ]      |
+--------------------------------------------------------------+

Screen 2 of 4 (shown after "School or work")
+--------------------------------------------------------------+
|  Recommended settings                                        |
|  You can change this here or later in Settings.              |
|                                                              |
|  DNS (how Glyph looks up websites)                           |
|   ( ) Always use encrypted DNS                               |
|   ( ) Encrypted, except on networks that filter              |
|   (o) Use the network's DNS                                  |
|       Recommended: school and work networks often need their |
|       own DNS for filters and internal sites.                |
|                                                              |
|                                       Skip     [ Next ]      |
+--------------------------------------------------------------+

Screen 3 of 4 (not shown when "Use the network's DNS" is chosen)
+--------------------------------------------------------------+
|  Encrypted DNS provider                                      |
|  Glyph sends your lookups, encrypted, to this service. If    |
|  it cannot be reached, your network's DNS is used.           |
|                                                              |
|   (o) Quad9                                                  |
|   ( ) Mullvad                                                |
|   ( ) Cloudflare                                             |
|   ( ) Custom…                                                |
|                                                              |
|                                       Skip     [ Next ]      |
+--------------------------------------------------------------+

Screen 4 of 4
+--------------------------------------------------------------+
|  Search suggestions                                          |
|                                                              |
|  [x] Show suggestions from DuckDuckGo as you type            |
|      What you type in the address bar is sent to DuckDuckGo. |
|                                                              |
|                                       [ Start browsing ]     |
+--------------------------------------------------------------+
```

Screen 2's three rows for each answer (the preselected row carries the
"Recommended" line; the others carry their plain description):

| Answer | Preselected | Its line |
|---|---|---|
| Personal device | Always use encrypted DNS | Recommended: your lookups stay private on every network you join. |
| School or work | Use the network's DNS | Recommended: school and work networks often need their own DNS for filters and internal sites. |
| Shared or family computer | Encrypted, except on networks that filter | Recommended: private lookups, while family filters on your network keep working. |
| Skipped | Encrypted, except on networks that filter | Glyph's default: private lookups, except on networks that ask browsers to use their DNS. |

Each screen's button applies that screen's choice (its `SET_PREF` actions run
when the button is pressed), so closing the tab after screen 2 keeps the DNS
choice. "Custom…" depends on decision 6. Each provider's URL is checked
against its own documentation in PR 1.

## 6. The use answer stays on the device

The decision requires that the answer "is used only to suggest settings: it
stays on the device and is never sent anywhere". The design keeps it only
briefly, on this device, and sends it nowhere; PR 5 checks both.

**Where it is stored, and for how long.** Only in the user value of
`messaging-system-action.glyph.firstrun.use`, from the moment screen 1's
button is pressed until screen 2's button is pressed; screen 2's button
clears it (section 2.2). It does not need storing after that: what matters is
the DNS behaviour, which is stored in Firefox's own prefs, and screen 1 shows
no preselection when reopened. As a backstop the module clears the pref at
every startup, in case the tab was closed on screen 2. While it exists,
Firefox may write it to the profile's `prefs.js` on disk; it is never read by
anything but screen 2's targeting.

**Session restore may keep the page's state longer.** Session restore saves
closed tabs for "undo close tab": it skips only a single-entry `about:blank`,
`about:home`, `about:newtab` or `about:privatebrowsing`
(`browser/components/sessionstore/SessionStore.sys.mjs:7859-7874`), so a
closed about:welcome tab is kept (`#onTabClose`, `:3135-3146`). Each radio's
`id` and `value` are the item's id from the screen JSON
(`aboutwelcome.bundle.js:6352-6357`). Whether session restore's form data
includes about:welcome's checked radio was **not checked**; if it does, the
answer could sit in the profile's session file, locally, until the closed tab
ages out. Screen 1's item ids are neutral (`glyph-use-a`, `-b`, `-c`), which
does not hide the answer from someone who reads the screen JSON but keeps it
out of plain words in the session file. PR 5 checks the session file for the
open tab and for the closed tab; if the state is there, the module removes
about:welcome's closed-tab entry when the flow ends.

**What about:welcome itself does with selections, and why none of it leaves
the device in Glyph:**

| Path | What it would record | Why nothing is recorded or sent in Glyph |
|---|---|---|
| about:welcome telemetry | The ids of the selected items on each button press (`SELECT_CHECKBOX`, `aboutwelcome.bundle.js:1001-1004`), screen impressions (`:257-268`), the session end (`AboutWelcomeParent.sys.mjs:234-241`); typed text (`:1047-1049`). The selected item id would reveal the answer | All of these go through `AWSendEventTelemetry` (`AboutWelcomeChild.sys.mjs:281-290`) to the parent (`AboutWelcomeParent.sys.mjs:266-267`) and into `AboutWelcomeTelemetry.sendTelemetry`, which returns at once unless `browser.newtabpage.activity-stream.telemetry` is true (`browser/components/aboutwelcome/modules/AboutWelcomeTelemetry.sys.mjs:47-52`, `:101-104`). Glyph locks that pref false (`settings/glyph.cfg:32`). `parseAndSubmitPing`, the only place this module hands data to Glean, is called only from there (`:107`) |
| Glean | Any Glean metric or ping | `patches/privacy/telemetry-glean-upload-off.patch` makes glean-core report upload as disabled, so it neither records nor uploads; Glyph also locks `datareporting.healthreport.uploadEnabled` false (`settings/glyph.cfg:17`) and sets `DisableTelemetry` (`settings/policies.json`) |
| Messaging system impressions | Each shown screen's **id** and time, kept in the profile by ASRouter for frequency capping (`window.AWAddScreenImpression`, `aboutwelcome.bundle.js:276`; stored at `browser/components/asrouter/modules/ASRouter.sys.mjs:1813-1824`) | Local only. Glyph's screen ids are fixed and do not depend on the answer (screen 2's four variants share one id, `GLYPH_FIRSTRUN_PRESETS`, section 2.2), so the stored ids never reveal it. Screen 3 is skipped for "Use the network's DNS", which `network.trr.mode` = 5 records anyway |
| Targeting | Errors and timeouts of targeting getters go to a Glean event, with the getter's name only (`Targeting.sys.mjs:90-97`, `:107-113`) | Glean records nothing (above); and Glyph's expressions read a pref, which has no getter timeout |
| Nimbus | Enrollment and exposure for the `aboutwelcome` feature | Nimbus is off in Glyph (section 1.2, `ExperimentAPI.sys.mjs:503-505`), so there is no enrollment; neither about:welcome actor nor the page bundle records an exposure (no `exposure` in `AboutWelcomeParent.sys.mjs`, `AboutWelcomeChild.sys.mjs` or `aboutwelcome.bundle.js`) |
| `SET_PREF` | Writes the pref (`SpecialMessageActions.sys.mjs:499-526`) | No telemetry in that path; the only Glean ping in `SpecialMessageActions.sys.mjs` is the onboarding opt-out ping of a different action (`submitOnboardingOptOutPing`, `:831-853`), which Glyph's screens do not use |
| Session restore | Open and closed tabs, possibly with form state, saved in the profile | Local only; see "Session restore may keep the page's state longer" above. **Not checked**; PR 5 checks it |

**Network.** The screens' own content is local files, but the page as
Firefox ships it can reach the network three ways:

- **Remote Settings `ms-action-allowlists`**, loaded when the page's parent
  actor is created (section 1.2). Not turned off by this design: decision 8.
- **addons.mozilla.org**, for language packs on a system whose language is
  not English (section 1.2). PR 3 turns it off with
  `intl.multilingual.aboutWelcome.languageMismatchEnabled` false.
- **The Mozilla account metrics flow**, below, already off in Glyph.

about:welcome normally
fetches a Mozilla account metrics-flow URL when it mounts (`fetchFxAFlowUri`,
`aboutwelcome.bundle.js:7428-7437`; the fetch at `:97-113`). It skips that
when `skipFxA` is set, which `AboutWelcomeDefaults` does whenever
`identity.fxaccounts.enabled` is false (`AboutWelcomeDefaults.sys.mjs:972-979`),
and `glyph.cfg` locks that pref false (`settings/glyph.cfg:196`). PR 5
watches the parent process's requests, not only the page's (the Remote
Settings and AMO fetches come from the parent), while all four screens are
shown and used, under an English and a non-English system locale, and fails
on any request other than the `ms-action-allowlists` one, until decision 8
settles that.

## 7. Localisation

- Each text in the screen JSON is a Fluent id (`{"string_id": "…"}`), not raw
  text (the bundle supports both: `aboutwelcome.bundle.js:1163-1234`).
- Glyph's strings go in a **new file**,
  `browser/locales/en-US/browser/glyph/firstrun.ftl`, packaged by the
  existing `browser/**/*.ftl` rule (`browser/locales/jar.mn:16`) and linked
  from `aboutwelcome.html` next to its other Fluent files (`:25-32`). This is
  the one edit to a Mozilla file the screen needs.
- Provider names are not translated; their descriptions are.
- Glyph ships en-US only today; other locales fall back to en-US strings.

Draft strings (the privacy note, `glyph-firstrun-use-note`, is the exact
wording to ship):

```
glyph-firstrun-title = Welcome to { -brand-short-name }
glyph-firstrun-use-heading = Where will you mostly use { -brand-short-name }?
glyph-firstrun-use-note = Your answer is only used to suggest settings. It stays on this device and is never sent anywhere.
glyph-firstrun-use-personal = Personal device
glyph-firstrun-use-work = School or work
glyph-firstrun-use-shared = Shared or family computer
glyph-firstrun-skip = Skip
glyph-firstrun-next = Next

glyph-firstrun-presets-heading = Recommended settings
glyph-firstrun-presets-subtitle = You can change this here or later in Settings.
glyph-firstrun-dnsmode-label = DNS (how { -brand-short-name } looks up websites)
glyph-firstrun-dnsmode-always = Always use encrypted DNS
glyph-firstrun-dnsmode-always-description = Your lookups are encrypted on every network. Some school, work or family filters may not work.
glyph-firstrun-dnsmode-auto = Encrypted, except on networks that filter
glyph-firstrun-dnsmode-auto-description = On networks that ask browsers to use their DNS, such as schools, workplaces or parental controls, { -brand-short-name } uses the network’s DNS.
glyph-firstrun-dnsmode-network = Use the network’s DNS
glyph-firstrun-dnsmode-network-description = Lookups go to your network’s DNS service, unencrypted.
glyph-firstrun-reason-personal = Recommended: your lookups stay private on every network you join.
glyph-firstrun-reason-work = Recommended: school and work networks often need their own DNS for filters and internal sites.
glyph-firstrun-reason-shared = Recommended: private lookups, while family filters on your network keep working.
glyph-firstrun-reason-default = { -brand-short-name }’s default: private lookups, except on networks that ask browsers to use their DNS.

glyph-firstrun-dns-heading = Encrypted DNS provider
glyph-firstrun-dns-description = { -brand-short-name } sends your lookups, encrypted, to this service. If it cannot be reached, your network’s DNS is used.
glyph-firstrun-dns-custom = Custom…

glyph-firstrun-suggest-heading = Search suggestions
glyph-firstrun-suggest-label = Show suggestions from DuckDuckGo as you type
glyph-firstrun-suggest-description = What you type in the address bar is sent to DuckDuckGo.
glyph-firstrun-start = Start browsing
```

The `auto` description is what the DNS decision means by "the welcome screen
says so". Screen 2's heading is the same for every answer, because a heading
cannot be targeted (section 1.2); the use shows only in the reason line of
the preselected item.

## 8. Accessibility

- **Structure.** Each screen has one question with a visible heading. Each
  choice is a radio group: the bundle gives grouped radios
  `role="radiogroup"`, labelled by the tile's heading
  (`aboutwelcome.bundle.js:6322-6332`). Each option is a native
  `<input type="radio">` with a `<label>`, and its description is linked with
  `aria-describedby` (`:6352-6379`). Suggestions is one native checkbox with
  its description, on its own screen.
- **The privacy note.** It sits directly under the question and before the
  options, so it is read with the question in reading order. PR 3 checks
  that it is in the accessible tree between the heading and the radio group,
  and, if the bundle allows, links it to the group with
  `aria-describedby`.
- **Keyboard.** The inputs are native radio and checkbox elements with
  `tabIndex` 0 (`:6352-6365`), so Tab, the arrow keys within a radio group
  and Space work as on any web form; the buttons and "Skip" are buttons.
  Nothing needs a pointer. PR 5 runs all four screens by keyboard alone.
- **Focus.** PR 3 checks where focus lands when each screen opens; the
  requirement is the screen's heading, so a screen reader reads the question
  first.
- **Plain language.** Each choice says what it sends and to whom, in one
  sentence, so the choice is informed without a "learn more" link.
- **Contrast and motion.** Glyph's screens use about:welcome's own styles and
  no transitions between screens. `transitions` cannot be set in the screen
  JSON: it is a feature variable with no fallback pref
  (`FeatureManifest.yaml:1028-1030`). Firefox's default content reads it from
  `browser.aboutwelcome.transitions` (`AboutWelcomeDefaults.sys.mjs:45-48`),
  so PR 3 adds `defaultPref("browser.aboutwelcome.transitions", false)` to
  `glyph.cfg`.
- **Test.** PR 5 checks the accessible tree (radiogroups, names, checked
  states, the note) and runs the screens by keyboard alone.

## 9. Decisions

### Answered by the owner (2026-12-07)

1. **Where the screen lives:** (a) Firefox's about:welcome with Glyph's
   screens and a small module that applies the choices.
2. **Which DNS providers to offer:** Quad9 (preselected), Mullvad, Cloudflare
   and a custom provider. How the custom one is entered is decision 6.
3. **Profiles from before the screen existed:** (b) they see the screen once,
   on the first launch after the update.
4. **DNS before the choice:** encrypted DNS from the first launch, except on
   networks that signal they filter DNS, where Glyph uses the network's DNS,
   as Firefox's own rollout does; the screen says so and Settings can
   override it. Designed in section 3.

Also decided: the use question, its presets, the screen of preset settings,
detection for anyone who skips, and the privacy note (sections 2.2, 5 and 6).

### New questions

5. **Which checks count as "a network that filters", and may Glyph send their
   DNS queries?** Each option's queries go only to the network's own
   resolver, unencrypted, at startup and after each network change, and only
   while the user is on "Encrypted, except on networks that filter".
   (a) All of Firefox's checks except provider steering (section 3.3):
   canary, SafeSearch, Zscaler, parental controls, policy, VPN, DNS proxy,
   NRPT; 14 queries per check. (b) Filtering signals only: (a) without VPN
   and DNS proxy, which say "this computer routes DNS elsewhere", not "this
   network filters"; same 14 queries, because those two checks are local.
   (c) Only the canary and the local checks (parental controls, policy,
   NRPT): 3 queries, but SafeSearch-forcing school and family filters that
   do not answer the canary would no longer be caught. **Recommendation: (a),**
   and a line under Background connections in `docs/DECISIONS.md` that lists
   the 14 names. It is what "as Firefox's own rollout does" describes, it
   uses Mozilla's maintained code unchanged, and a VPN user would otherwise
   have company names sent to the DoH provider first. PR 2's test lists the
   names queried, so a Firefox update that adds a check fails it instead of
   adding queries silently.
6. **How the custom provider is entered.** about:welcome cannot put typed
   text into a pref (section 1.2). (a) "Custom…" on screen 3 opens Settings at
   the DNS over HTTPS section in a new tab, where Firefox's own URL field and
   its checks already exist (`OPEN_PREFERENCES_PAGE`,
   `SpecialMessageActions.sys.mjs:963`); (b) a patch to about:welcome so a
   text field writes a namespaced pref, plus validation and an error state in
   Glyph's module; (c) a Glyph page for that one step. **Recommendation: (a).**
   It needs no patch to Mozilla's page code and reuses a field that already
   works; it matches the decision's wording ("offers … a custom provider").
   (b) puts the field on the screen itself, at the cost of a patch to a
   generated 7,500-line bundle that changes every release.
7. **The seconds before the first check on each launch** (section 3.5).
   (a) Remember the last result in one bool, `glyph.dns.filteringNetwork`
   (user value, in the profile), and apply it before the first window, as
   Firefox keeps its last rollout result; (b) always start encrypted until the
   check finishes; (c) always start on the network's DNS until the check
   passes. **Recommendation: (a).** A laptop that was last on the school
   network starts there on the school's DNS, and one that moved home starts
   encrypted and is corrected within seconds either way. (b) sends the first
   lookups on a filtering network to the provider every launch; (c) sends
   the first lookups on every other network unencrypted every launch. The
   bool says only "the last network filtered", never which one, and never
   leaves the device.
8. **The Remote Settings uses found in section 3.6**, none on Keep in
   `docs/DECISIONS.md`: `doh-config` and `doh-providers` (fetched, before #113
   removed them for #111, by `DoHController`'s import of `DoHConfig.sys.mjs`;
   Glyph's detection module never loads them, #110), and `ms-action-allowlists`
   (fetched when about:welcome opens, and by ASRouter's init). (a) Record them
   in `docs/DECISIONS.md` (Keep): `doh-providers` feeds Settings' DoH provider
   list (`config/privacy.mjs:3514-3520`), `ms-action-allowlists` lets Mozilla
   widen what messages may set; (b) stop them with small patches: Glyph's
   rollout never runs, its provider list does not include Quad9, and Glyph's
   screens do not need a wider allow list; (c) open an issue to measure them on
   the wire first. **Recommendation: (c), then (b)** for each request the
   runtime check sees: a connection should be confirmed on the wire before it
   is removed or allowed. Until then PR 5 fails on any request except
   `ms-action-allowlists`.
9. **Should the use answer preset anything besides DNS?** (a) DNS only, as
   decided; (b) also suggestions off for "Shared or family computer"; (c) also
   Strict for "Personal device". **Recommendation: (a).** The DNS decision is
   the only one with a reason that differs by use; suggestions and Strict
   already have their own controls and decisions.

## 10. Implementation plan

Each pull request is small, passes `scripts/check.sh` and is reviewable on its
own. Patches go in `patches/ui/` with the next free numbers (060 is taken by
PR #65, so 070 onwards).

| PR | What | Files |
|---|---|---|
| 1. `feat: first-run choices module` | `GlyphFirstRun.sys.mjs`: watches the four `messaging-system-action.glyph.firstrun.*` prefs, accepts only known values, writes the real prefs (section 2), clears its inputs, clears `…firstrun.use` at startup; the provider table (ids, names, URLs checked against each provider's documentation). No UI. Manual check from the Browser Console, as `tests/runtime/strict.md` does | New patch: new `browser/components/protections/GlyphFirstRun.sys.mjs` (or a new `browser/components/glyph/` folder, decided in review), `moz.build`, `browser/components/BrowserComponents.manifest`; `tests/runtime/firstrun.md` |
| 2. `feat: encrypted DNS except on filtering networks` (decisions 4, 5, 7) | `glyph.cfg`: drop `defaultPref("network.trr.mode", 2)`, add `defaultPref("doh-rollout.mode", 2)` and `defaultPref("doh-rollout.provider-steering.enabled", false)`; the detection module (section 3.4), with the remembered result if decision 7 is (a); `docs/DEFAULTS.md` DNS rows. Runtime test: a local resolver that answers the canary with NXDOMAIN makes the effective mode 0 without a restart and back to 2 when it stops; a user value of `network.trr.mode` stops the checks; `doh-rollout.mode` never gets a user value; the list of names queried equals section 3.3's; stock Firefox 161.0.1 with Glyph's current `glyph.cfg` fails (mode stays 2) **Done:** `patches/ui/140-dns-filtering-detection.patch` and `tests/runtime/dns_filtering_check.py`. It differs from this row in three ways: it does not call `Heuristics.run()` (whose provider-steering step loads `DoHConfig.sys.mjs` and its Remote Settings collections) but the exported check functions, so it sets no `doh-rollout.provider-steering.enabled`; the test mocks the checks' result instead of a local resolver; and `GlyphFirstRun` records the DNS choice in `glyph.dns.firstRunChoice` (issue #99) | New patch for the module (or PR 1's module), `settings/glyph.cfg`, `docs/DEFAULTS.md`, `tests/runtime/dns_filtering_check.py`, the CI workflows that run runtime checks |
| 3. `feat: first-run screens in about:welcome` | `browser.aboutwelcome.screens` (four screens, sections 2.2 and 5, with screen targeting on screens 2 and 3; screen 2 is four variants of one id, section 2.2) and `defaultPref("browser.aboutwelcome.transitions", false)` and `defaultPref("intl.multilingual.aboutWelcome.languageMismatchEnabled", false)` in `glyph.cfg`; `needsAwait: true` on screens 1 and 2's actions; neutral item ids on screen 1; `startup.homepage_welcome_url` = `about:welcome`; the Fluent file and its link; preselection from current prefs (section 4) by item targeting in the screens JSON, written by a new module, `GlyphFirstRunScreens.sys.mjs`; "Custom…" as decision 6 says | `settings/glyph.cfg`, `branding/glyph/pref/firefox-branding.js`, new patch: `browser/components/aboutwelcome/content/aboutwelcome.html` (one `<link>`), new `browser/locales/en-US/browser/glyph/firstrun.ftl` |
| 4. `feat: first-run screen for existing profiles` (decision 3 (b)) | The module opens about:welcome once, on a launch that is not a new profile and where `trailhead.firstrun.didSeeAboutWelcome` is unset | The PR 1 module, in its own patch |
| 5. `test: first-run runtime check` | Marionette: a new profile opens about:welcome with Glyph's screens (not Firefox's defaults); each answer preselects the row in section 5 and writes the prefs in section 2.2; "School or work" skips screen 3; choosing the defaults leaves no user values; `…firstrun.use` is gone after screen 2 and after a restart; ASRouter's `screenImpressions` holds only Glyph's fixed screen ids; the session file holds no radio state for about:welcome, with the tab open and after it is closed (section 6); the parent process and the page make no network request except `ms-action-allowlists` while all four screens are shown and used, under an English and a non-English system locale; the accessible tree has the radiogroups and the note; stock Firefox 161.0.1 with the unofficial branding fails (no welcome page) | `tests/runtime/firstrun_check.py`, the CI workflows that run runtime checks |
| 6. `docs: first-run rows` | `docs/DEFAULTS.md`'s search and "Needs a patch" rows; the map's M3 status | `docs/DEFAULTS.md`, `docs/map.md` |
| 7. `feat: Glyph's wording for Settings' DNS over HTTPS "Default"` (follow-up) | Firefox's description under Default, "Use secure DNS in regions where it's available" (`preferences.ftl:2439-2441`), does not describe Glyph; Glyph's says it uses secure DNS except on networks that filter, and the status line says why DoH is off when a filtering network is detected (section 3.4) | New patch: `browser/locales/en-US/browser/preferences/preferences.ftl` or a Glyph Fluent override, `config/privacy.mjs` for the status reason |

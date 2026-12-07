# First-run screen: design

The design for M3's second item (`docs/PLAN.md`): "First-run screen: search
suggestions on or off, and the DNS provider (Quad9 preselected)". It follows
two lines of `docs/DECISIONS.md`: "DNS over HTTPS to a provider chosen at
first run (Quad9 preselected), falling back to system DNS" and "On, with a
first-run toggle: search suggestions to DuckDuckGo". It covers where the
screen lives, how Firefox 161's onboarding is configured and what it needs
from Nimbus and Remote Settings, how the choices reach prefs, what an
existing profile sees, a mockup, strings and accessibility, four questions
for the owner and a plan of small pull requests. Design only: nothing here
changes a decision, a setting or a patch.

All paths are in the Firefox 161.0.1 release source (`version`;
`browser/config/version.txt` = 161.0.1) unless they start with `settings/`,
`patches/`, `scripts/`, `tests/`, `branding/` or `docs/`, which are this
repository. Firefox files were read from hg.mozilla.org/releases/mozilla-release
at tag `FIREFOX_161_0_1_RELEASE`; searchfox (Firefox 162) was used only to find
files, and every line cited was read at the tag.

## Summary

- **Today Glyph shows no first-run page.** Glyph's branding sets
  `startup.homepage_welcome_url` to `""`
  (`branding/glyph/pref/firefox-branding.js:9`), so a new profile opens the
  new tab page. DNS is Quad9 and suggestions are on, from `glyph.cfg`.
- **Recommended home: Firefox's about:welcome, with Glyph's own screens.**
  Its content is a JSON pref, `browser.aboutwelcome.screens`, which it reads
  with Nimbus turned off; it already has accessible, localisable radio and
  checkbox lists. It does **not** need Nimbus or Remote Settings: with
  Glyph's policies the Nimbus wait is skipped and the pref is used as is.
- **It cannot write Glyph's prefs directly.** about:welcome's `SET_PREF`
  action only writes prefs on a fixed allow list (which Mozilla can extend
  through Remote Settings); any other name is rewritten to
  `messaging-system-action.<name>`. So the screen writes two namespaced
  prefs, and a small Glyph module checks their values and applies them to
  the real prefs.
- **Choices are written as user values only when they differ from Glyph's
  defaults.** Quad9 and suggestions on leave no user value.
- **Existing profiles** (made before this ships) do not get Firefox's
  new-profile page. Decision 3 asks whether they see the screen once.

## 1. Where it lives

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
step of any option below is to set it.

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

**Remote Settings.** Nothing in this path needs it. It appears only in the
`SET_PREF` allow list, which Mozilla can extend from the Remote Settings
collection `ms-action-allowlists`
(`toolkit/components/messaging-system/lib/MessagingSystemAllowlists.sys.mjs:40`;
merged at `SpecialMessageActions.sys.mjs:486-492`). `docs/DECISIONS.md`
(Keep) keeps specific Remote Settings uses (CRLite, blocklists and the two
site-fix lists), not Remote Settings in general; `ms-action-allowlists` is
fetched from the same host as those. The design does not depend on that
collection.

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
or string pref (`SpecialMessageActions.sys.mjs:499-526`), **but only** for
names on its allow list (`:412-456`) or already starting with
`messaging-system-action.`; any other name is rewritten to
`messaging-system-action.<name>` (`:493-498`). Neither
`browser.search.suggest.enabled` nor any `network.trr.*` pref is on that list.

**Seen flag.** The page sets `trailhead.firstrun.didSeeAboutWelcome` when it
is shown (`AboutWelcomeParent.sys.mjs:254-260`).

### 1.3 Options

| Option | For | Against |
|---|---|---|
| **A. about:welcome with Glyph's screens** (`browser.aboutwelcome.screens` in `glyph.cfg`) | No change to Mozilla's page code. Firefox's radio and checkbox lists, focus handling, Fluent strings and dark theme come with it. The screens are data, so a wording change is a `glyph.cfg` change | The screen JSON format is internal to Mozilla and can change in a release; a runtime test has to catch that (PR 4). `SET_PREF` cannot write Glyph's prefs, so a module is needed (section 2) |
| **B. A Glyph page** (`about:glyph-welcome`: new HTML, script, CSS and Fluent file, registered in `browser/components/about/AboutRedirector.cpp` and the about module list) | Full control; the page runs privileged and writes prefs itself; independent of Mozilla's onboarding changes | The most new code: Glyph builds and maintains its own accessible radio group, focus handling, theme and layout. Adds entries to two Mozilla files that list every about: page |
| **C. A Settings page** (open Settings at a Glyph group holding the existing DoH and suggestions controls; `browser/components/preferences/config/privacy.mjs:1110-1170`, `config/search.mjs:268-270`) | Reuses Firefox's controls and strings, which already write the same prefs | Looks like Settings, not a welcome. Firefox's DoH control shows Quad9 as "Custom" with a URL field (`docs/DEFAULTS.md`, DNS), not a simple choice |

**Recommendation: A** (decision 1).

## 2. How the choices reach prefs (option A)

The screen writes two namespaced prefs with `SET_PREF`; a new module,
`GlyphFirstRun.sys.mjs`, watches them and applies them. The module is new
code in a new file, plus one registration line, like PR #56's
`GlyphStrict.sys.mjs`.

| Screen writes (via `SET_PREF`) | Values accepted | Module writes |
|---|---|---|
| `messaging-system-action.glyph.firstrun.dns` | one of the provider ids Glyph ships (decision 2); anything else is ignored | `network.trr.uri` and `network.trr.custom_uri` to that provider's URL; for Quad9, clears both user values so `glyph.cfg`'s defaults apply. `network.trr.mode` is not touched (2, DoH with system DNS fallback, from `glyph.cfg`) |
| `messaging-system-action.glyph.firstrun.suggest` | `true` or `false` | `false`: `browser.search.suggest.enabled` = false (user value). `true`: clears the user value (default true in `glyph.cfg`) |

After applying, the module clears the two namespaced prefs.

Why these prefs:

- **DNS.** Firefox's own Settings write the same two prefs when the user picks
  a provider (`dohURL` is `network.trr.uri`, `config/privacy.mjs:3458`;
  `dohCustomProvider` is `network.trr.custom_uri`, `:3739-3757`). A
  non-empty `network.trr.uri` wins over the rollout and default provider
  (`docs/DEFAULTS.md`, DNS). Writing both keeps Settings showing the choice.
  Settings' provider menu lists only the providers in Firefox's own DoH
  configuration, and its `get` returns "Custom" whenever `network.trr.uri`
  equals `network.trr.custom_uri` or is not in that list (`dohProviderSelect`,
  `config/privacy.mjs:3804-3815`). The module writes both prefs, so after
  picking Cloudflare, for example, Settings shows "Custom" with
  Cloudflare's URL in the field, as it already does for Quad9.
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
Glyph's module, which accepts only the provider ids Glyph ships. A message
from elsewhere can still write the namespaced pref, but can only pick one of
Glyph's own providers. Locking the remote message providers, as
`docs/librewolf-audit.md` proposes (rows for
`browser.newtabpage.activity-stream.asrouter.providers.*`), closes that too;
it is outside this design.

**Network.** The screen loads only local files (Glyph's screens use bundled
images or none). about:welcome normally fetches a Mozilla account
metrics-flow URL when it mounts (`fetchFxAFlowUri`,
`aboutwelcome.bundle.js:7428-7437`; the fetch at `:97-113`). It skips that
when `skipFxA` is set, which `AboutWelcomeDefaults` does whenever
`identity.fxaccounts.enabled` is false (`AboutWelcomeDefaults.sys.mjs:972-979`),
and `glyph.cfg` locks that pref false (Mozilla account). So the screen adds
no connection that was read in this code; PR 4 checks that about:welcome
makes no network requests at all. Picking a provider changes which DoH
server Glyph uses, as the DNS decision allows. Before the user picks, Glyph
already resolves through Quad9, because the defaults apply from the first
launch (decision 4).

## 3. What a returning profile sees

| Profile | What happens |
|---|---|
| New profile, first launch | about:welcome opens (section 1.1); the screen preselects Quad9 and suggestions on |
| New profile, user closes the tab without choosing | Nothing is written; Glyph's defaults (Quad9, suggestions on) stay. The page was shown, so `trailhead.firstrun.didSeeAboutWelcome` is set and the screen does not come back (Firefox opens the welcome URL only for a new profile, and decision 3 (b) checks that pref) |
| Any later launch | No first-run screen. DNS is in Settings > Privacy & Security > DNS over HTTPS; suggestions in Settings > Search |
| Profile made before this ships (Glyph 0.1), first launch after the update | Firefox treats it as an upgrade: `OVERRIDE_NEW_MSTONE` after a new Firefox version (`BrowserContentHandler.sys.mjs:176-198`), `OVERRIDE_NEW_BUILD_ID` after a new build of the same version (`:200-207`), or none, not a new profile, so about:welcome does not open. Decision 3 |
| User opens about:welcome by hand | The same screens. Each choice is preselected from the current prefs, not from the defaults, so opening it changes nothing unless the user changes something |

Preselecting from the current prefs: the screens JSON comes from
`glyph.cfg` as a default value. At startup the module parses it, sets each
item's `defaultValue` from the current prefs (the provider matching
`network.trr.uri`, Quad9 if none matches; the checkbox from
`browser.search.suggest.enabled`) and writes the result back to the
**default** branch, so no user value is created and a later `glyph.cfg`
change still takes effect.

## 4. Mockup

Two short screens, one question each. A screen's selection list has one
fixed heading id (section 1.2), so two lists on one screen would give two
elements the same id and put a checkbox inside a radio group; one question
per screen avoids both. No illustration from Firefox's defaults (they are
Firefox-branded).

```
Screen 1 of 2
+--------------------------------------------------------------+
|                        Welcome to Glyph                      |
|        Two choices before you start. You can change          |
|        both later in Settings.                               |
|                                                              |
|  Private DNS                                                 |
|  Glyph looks up websites through an encrypted DNS service.   |
|  If it cannot be reached, your network's DNS is used.        |
|                                                              |
|   (o) Quad9                                                  |
|   ( ) Mullvad                                                |
|   ( ) Cloudflare                                             |
|                                                              |
|                                              [ Next ]        |
+--------------------------------------------------------------+

Screen 2 of 2
+--------------------------------------------------------------+
|  Search suggestions                                          |
|                                                              |
|  [x] Show suggestions from DuckDuckGo as you type            |
|      What you type in the address bar is sent to DuckDuckGo. |
|                                                              |
|                                       [ Start browsing ]     |
+--------------------------------------------------------------+
```

Each screen's button applies that screen's choice (its `SET_PREF` actions run
when the button is pressed), so closing the tab after screen 1 keeps the DNS
choice.

The provider list depends on decision 2; each provider's URL is checked
against its own documentation in PR 1.

## 5. Localisation

- With option A, each text in the screen JSON is a Fluent id
  (`{"string_id": "…"}`), not raw text (the bundle supports both:
  `aboutwelcome.bundle.js:1163-1234`).
- Glyph's strings go in a **new file**,
  `browser/locales/en-US/browser/glyph/firstrun.ftl`, packaged by the
  existing `browser/**/*.ftl` rule (`browser/locales/jar.mn:16`) and linked
  from `aboutwelcome.html` next to its other Fluent files (`:25-32`). This is
  the one edit to a Mozilla file the screen needs.
- Provider names are not translated; their descriptions are.
- Glyph ships en-US only today; other locales fall back to en-US strings.

Draft strings:

```
glyph-firstrun-title = Welcome to { -brand-short-name }
glyph-firstrun-subtitle = Two choices before you start. You can change both later in Settings.
glyph-firstrun-dns-heading = Private DNS
glyph-firstrun-dns-description = { -brand-short-name } looks up websites through an encrypted DNS service. If it cannot be reached, your network’s DNS is used.
glyph-firstrun-suggest-label = Show suggestions from DuckDuckGo as you type
glyph-firstrun-suggest-description = What you type in the address bar is sent to DuckDuckGo.
glyph-firstrun-start = Start browsing
```

## 6. Accessibility

- **Structure.** Each screen has one question with a visible heading. The
  DNS choice is a radio group: the bundle gives grouped radios
  `role="radiogroup"`, labelled by the tile's heading
  (`aboutwelcome.bundle.js:6322-6332`). Each option is a native
  `<input type="radio">` with a `<label>`, and its description is linked with
  `aria-describedby` (`:6352-6379`). Suggestions is one native checkbox with
  its description, on its own screen.
- **Keyboard.** The inputs are native radio and checkbox elements with
  `tabIndex` 0 (`:6352-6365`), so Tab, the arrow keys within the radio group
  and Space work as on any web form; the buttons are buttons. Nothing needs a
  pointer. PR 4 runs both screens by keyboard alone.
- **Focus.** PR 2 checks where focus lands when each screen opens; the
  requirement is the screen's heading, so a screen reader reads the question
  first.
- **Plain language.** Each choice says what it sends and to whom, in one
  sentence, so the choice is informed without a "learn more" link.
- **Contrast and motion.** Glyph's screen uses about:welcome's own styles and
  no transitions between screens. `transitions` cannot be set in the screen
  JSON: it is a feature variable with no fallback pref
  (`FeatureManifest.yaml:1028-1030`). Firefox's default content reads it from
  `browser.aboutwelcome.transitions` (`AboutWelcomeDefaults.sys.mjs:45-48`),
  so PR 2 adds `defaultPref("browser.aboutwelcome.transitions", false)` to
  `glyph.cfg`.
- **Test.** PR 4 checks the accessible tree (radiogroup, names, checked
  states) and runs the screen by keyboard alone.

## 7. Decisions for the owner

1. **Where the screen lives.** (a) Firefox's about:welcome with Glyph's
   screens and a small module that applies the choices; (b) a Glyph page,
   `about:glyph-welcome`; (c) a Settings page with Firefox's existing DNS and
   suggestions controls. **Recommendation: (a).** It reuses Mozilla's
   accessible, localisable onboarding UI and needs no Nimbus or Remote
   Settings; Glyph's own code is one small module. (b) is the fallback if
   Mozilla's screen format churns.
2. **Which DNS providers to offer.** (a) Quad9, Mullvad and Cloudflare;
   (b) Quad9 plus a "Custom" field for any DoH URL; (c) (a) plus "Custom".
   All keep Quad9 preselected and system DNS as fallback; none offers "DoH
   off", which stays in Settings. **Recommendation: (a).** Three named
   choices cover most users and keep the screen short; "Custom" adds a text
   field that needs validation and an error state, and Settings already has
   one.
3. **Profiles from before the screen existed.** (a) Nothing: they keep
   Quad9 and suggestions on, as now, changeable in Settings; (b) show the
   screen once, on the first launch after the update, when
   `trailhead.firstrun.didSeeAboutWelcome` is unset; (c) a one-time notification bar linking
   to the screen. **Recommendation: (b).** The decision says the provider is
   chosen at first run, and 0.1 users never chose; the module can open the
   tab once. Glyph is in beta, so this affects few profiles.
4. **DNS before the choice.** (a) Quad9 from the first launch, as now; the
   screen confirms or changes it; (b) system DNS until the user presses
   "Start browsing", then the chosen provider. **Recommendation: (a).** Quad9
   is the preselected default, so (a) matches what the screen shows; (b)
   sends the first-launch lookups unencrypted to the network's resolver, and
   a user who closes the tab without choosing would stay on system DNS.

## 8. Implementation plan

Each pull request is small, passes `scripts/check.sh` and is reviewable on its
own. Patches go in `patches/ui/` with the next free numbers (040 and 050 are
taken by PRs #56 and #59). PR #57 also edits
`branding/glyph/pref/firefox-branding.js`; whichever merges second rebases.

| PR | What | Files |
|---|---|---|
| 1. `feat: first-run choices module` | `GlyphFirstRun.sys.mjs`: watches the two `messaging-system-action.glyph.firstrun.*` prefs, accepts only known values, writes the real prefs (section 2), clears its inputs; the provider table (ids, names, URLs checked against each provider's documentation). No UI. Manual check from the Browser Console, as `tests/runtime/strict.md` does | New patch: new `browser/components/protections/GlyphFirstRun.sys.mjs` (or a new `browser/components/glyph/` folder, decided in review), `moz.build`, `browser/components/BrowserComponents.manifest`; `tests/runtime/firstrun.md` |
| 2. `feat: first-run screen in about:welcome` | `browser.aboutwelcome.screens` and `defaultPref("browser.aboutwelcome.transitions", false)` in `glyph.cfg` (two screens, section 4); `startup.homepage_welcome_url` = `about:welcome`; the Fluent file and its link; preselection from current prefs (section 3) in the module | `settings/glyph.cfg`, `branding/glyph/pref/firefox-branding.js`, new patch: `browser/components/aboutwelcome/content/aboutwelcome.html` (one `<link>`), new `browser/locales/en-US/browser/glyph/firstrun.ftl` |
| 3. `feat: first-run screen for existing profiles` (decision 3 (b)) | The module opens about:welcome once, on a launch that is not a new profile and where `trailhead.firstrun.didSeeAboutWelcome` is unset | The PR 1 module, in its own patch |
| 4. `test: first-run runtime check` | Marionette: a new profile opens about:welcome with Glyph's screen (not Firefox's defaults); choosing Mullvad and suggestions off writes the four prefs; choosing the defaults leaves no user values; the accessible tree has the radiogroup; about:welcome makes no network requests while both screens are shown and used; stock Firefox 161.0.1 with the unofficial branding fails (no welcome page) | `tests/runtime/firstrun_check.py`, the CI workflows that run runtime checks |
| 5. `docs: first-run rows` | `docs/DEFAULTS.md`'s DNS, search and "Needs a patch" rows; the map's M3 status | `docs/DEFAULTS.md`, `docs/map.md` |

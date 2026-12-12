# Runtime check: first-run choices module

How to verify by hand, in a built Glyph, the module that applies the
first-run screen's choices,
[`patches/ui/070-first-run-choices-module.patch`](../../patches/ui/070-first-run-choices-module.patch)
([design](../../docs/first-run.md), section 2). The steps write the input
prefs from the Browser Console, as the first-run screens' `SET_PREF` actions
do ([`firstrun_screens_check.py`](firstrun_screens_check.py) checks the
screens themselves). Stock Firefox 161.0.1 has no such module: the import in
step 1 fails with "Failed to load".

`firstrun_screens_check.py`'s network assertion fails only requests
attributed to the welcome page: its loading or triggering principal, or the
page in its tab. A fetch the page causes in the parent process, such as
`ms-action-allowlists` from `AboutWelcomeParent`, has the system principal
and is only printed, not judged. Capturing those on the wire is first-run
PR 5's scope ([design](../../docs/first-run.md), section 10).

[`firstrun_check.py`](firstrun_check.py) runs the same steps, and more, over
Marionette: `python3 tests/runtime/firstrun_check.py --browser <path to glyph>`.
CI runs it after the Strict mode check, in the Linux build (`build-linux.yml`)
and in the Windows runtime test (`test-windows.yml`).

Use a fresh profile. Open the Browser Console (Ctrl+Shift+J; menu Tools >
Browser Tools > Browser Console). It accepts input when
`devtools.chrome.enabled` is true, which is the default in builds without
`MOZILLA_OFFICIAL` such as Glyph's (`modules/libpref/init/all.js:3943-3951`);
if the console has no input line, set it to true in `about:config`.

## 1. Load the module

```js
var { GlyphFirstRun } = ChromeUtils.importESModule(
  "moz-src:///browser/components/protections/GlyphFirstRun.sys.mjs");
var IN = "messaging-system-action.glyph.firstrun.";
var show = () => Object.fromEntries([
  IN + "use", IN + "dnsMode", IN + "dns", IN + "suggest",
  "network.trr.mode", "network.trr.uri", "network.trr.custom_uri",
  "browser.search.suggest.enabled",
].map(n => [n, Services.prefs.prefHasUserValue(n)
  ? { [Services.prefs.PREF_BOOL]: Services.prefs.getBoolPref,
      [Services.prefs.PREF_INT]: Services.prefs.getIntPref,
      [Services.prefs.PREF_STRING]: Services.prefs.getStringPref,
    }[Services.prefs.getPrefType(n)](n)
  : "(no user value)"]));
[GlyphFirstRun._initialized, show()];
```

Expect `true` (the module started before the first window) and no user value
for any of the eight prefs.

## 2. The use answer

```js
Services.prefs.setStringPref(IN + "use", "work");
show()[IN + "use"];
```

Expect `"work"`: a known answer is kept for the screens. Then
`Services.prefs.setStringPref(IN + "use", "home"); show()[IN + "use"];`
gives `"(no user value)"`: anything else is cleared at once.

Set it to `"work"` again and restart Glyph (menu > Quit, then start it). In
the Browser Console, after step 1's lines, `show()[IN + "use"]` is
`"(no user value)"`: the answer does not survive a restart.

## 3. DNS behaviour

```js
Services.prefs.setStringPref(IN + "use", "work");
Services.prefs.setStringPref(IN + "dnsMode", "network");
show();
```

Expect `network.trr.mode` 5 and no user value for either input: the module
applied the choice, cleared it, and cleared the use answer with it. Settings >
Privacy & Security > DNS over HTTPS now shows **Off**.

`"always"` gives mode 2 (a user value: Glyph's default is 0) and Settings
shows **Custom**; it is also recorded in `glyph.dns.firstRunChoice`. `"auto"` clears the user value. Any other value
(`"Always"`, `"3"`, a number) changes nothing and is cleared.

## 4. Provider

```js
Services.prefs.setStringPref(IN + "dns", "mullvad");
show();
```

Expect `network.trr.uri` `"https://dns.mullvad.net/dns-query"`, no user
value for `network.trr.custom_uri` and none for the input. Settings > Privacy
& Security > DNS over HTTPS shows Mullvad in the provider menu, not Custom.
`"cloudflare"` gives `"https://cloudflare-dns.com/dns-query"`; `"quad9"`
clears `network.trr.uri`, so Glyph's default (Quad9) applies; `"custom"` and
anything else change nothing.

## 5. Search suggestions

```js
Services.prefs.setBoolPref(IN + "suggest", false);
show()["browser.search.suggest.enabled"];
```

Expect `false`, and Settings > Search shows "Show search suggestions"
unticked. `Services.prefs.setBoolPref(IN + "suggest", true)` clears it again;
a string or number changes nothing.

Finish with `Services.prefs.clearUserPref("network.trr.mode")` and the same
for `network.trr.uri`, `network.trr.custom_uri` and
`browser.search.suggest.enabled`, or discard the profile.

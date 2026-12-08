# Runtime check: Strict mode module

How to verify by hand, in a built Glyph, the module behind the Strict switch,
[`patches/ui/040-strict-mode-module.patch`](../../patches/ui/040-strict-mode-module.patch)
([design](../../docs/strict-switch.md), section 2.2). The steps below turn
Strict on and off from the Browser Console, to test the module apart from its
Settings card ([`080-strict-mode-settings.patch`](../../patches/ui/080-strict-mode-settings.patch),
checked by [`strict_settings_check.py`](strict_settings_check.py)). Stock Firefox 161.0.1
has no such module: the import in step 1 fails with "Failed to load".

[`strict_check.py`](strict_check.py) runs the same steps, and more, over
Marionette: `python3 tests/runtime/strict_check.py --browser <path to glyph>`.
CI runs it after the Linux build's smoke test (`build-linux.yml`) and in the
Windows runtime test (`test-windows.yml`).

Use a fresh profile. Open the Browser Console (Ctrl+Shift+J; menu Tools >
Browser Tools > Browser Console). It accepts input when
`devtools.chrome.enabled` is true, which is the default in builds without
`MOZILLA_OFFICIAL` such as Glyph's (`modules/libpref/init/all.js:3943-3951`);
if the console has no input line, set it to true in `about:config`.

## 1. Load the module

```js
var { GlyphStrict } = ChromeUtils.importESModule(
  "moz-src:///browser/components/protections/GlyphStrict.sys.mjs");
var show = () => Object.fromEntries([
  "browser.contentblocking.category",
  "privacy.resistFingerprinting",
  "privacy.resistFingerprinting.letterboxing",
  "privacy.resistFingerprinting.exemptedDomains",
  "privacy.trackingprotection.enabled",
].map(n => [n, Services.prefs.prefHasUserValue(n)
  ? Services.prefs.getPrefType(n) == Services.prefs.PREF_BOOL
    ? Services.prefs.getBoolPref(n) : Services.prefs.getStringPref(n)
  : "(no user value)"]));
GlyphStrict.enabled;
```

Expect `false`. `show()` lists the category as `"standard"` (Firefox writes
that for every profile) and no user value for the other four.

## 2. Turn Strict on

```js
Services.prefs.setStringPref("glyph.strict.exemptedDomains", "example.com,*.example.com");
GlyphStrict.enable();
[GlyphStrict.enabled, show()];
```

Expect `true`, the category `"strict"`, `privacy.resistFingerprinting` true,
`privacy.trackingprotection.enabled` true (Firefox's strict list),
`exemptedDomains` `"*.example.invalid,example.com,*.example.com"` and no user
value for letterboxing (off by default).

Open a new tab on any website and run `new Date().getTimezoneOffset()` in its
Web Console: `0` (UTC) shows resistFingerprinting is in effect (on a machine
whose own time zone is not UTC).

## 3. Letterboxing opt-in

```js
Services.prefs.setBoolPref("glyph.strict.letterboxing", true);
show()["privacy.resistFingerprinting.letterboxing"];
```

Expect `true`; a website's content area now has grey margins when the window
is resized. Turn it back off with
`Services.prefs.clearUserPref("glyph.strict.letterboxing")`.

## 4. Another level in Settings turns Strict off

Open Settings > Privacy & Security and pick **Standard** under Enhanced
Tracking Protection. Then in the Browser Console:

```js
[GlyphStrict.enabled, show()];
```

Expect `false`, the category `"standard"` and no user value for the other
four: resistFingerprinting went off with the tracking protection level.

## 5. Turn Strict off

```js
GlyphStrict.enable();
GlyphStrict.disable();
[GlyphStrict.enabled, show()];
```

Expect `false`, the category `"standard"` and no user value for the other
four. In `about:config`, search for `resistFingerprinting`: none of
`privacy.resistFingerprinting`, `.letterboxing` and `.exemptedDomains` is
bold (bold marks a user value), and `glyph.strict.saved` has no value.

Clean up with `Services.prefs.clearUserPref("glyph.strict.exemptedDomains")`.

## 6. Off undoes only what Strict set

Pick **Custom** in Settings and change the cookie setting, or in the console:

```js
Services.prefs.setIntPref("network.cookie.cookieBehavior", 4);
Services.prefs.getStringPref("browser.contentblocking.category");
```

Expect `"custom"`. Turn Strict on and off (step 5): the category is
`"custom"` again and `network.cookie.cookieBehavior` is 4. Clear it and pick
Standard again.

With Strict off, set `privacy.resistFingerprinting.letterboxing` to true in
`about:config`: it stays true, also after a restart. Strict writes nothing
while it is off. Reset it afterwards.

## 7. Startup

Turn Strict on (step 2), restart, and check that `GlyphStrict.enabled` is
still `true` and `show()` unchanged. Turn it off: the prefs read as before
step 2.

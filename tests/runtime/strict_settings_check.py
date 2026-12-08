#!/usr/bin/env python3
"""Runtime check of the Strict mode card in Settings, in a built browser.

    tests/runtime/strict_settings_check.py --browser PATH [--out DIR]

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile, driven over Marionette by
tests/compat/run.py's Browser. A script in the browser window's chrome
context opens about:preferences#privacy in a tab, clicks the card's controls
(patches/ui/070-strict-mode-settings.patch) as a user would, and reads back
GlyphStrict's state (patches/ui/040-strict-mode-module.patch) and the prefs:

- the card is there, after Enhanced Tracking Protection's card, with the
  switch off and the letterboxing checkbox disabled;
- the switch turns Strict on (the category "strict", resistFingerprinting on,
  Firefox's strict list applied) and shows the reload hint;
- the checkbox sets letterboxing while Strict is on, and unticking it leaves
  no user value;
- the switch turns Strict off again, leaving no user value in the prefs
  Strict owns;
- with resistFingerprinting locked, the card is disabled with its message,
  and GlyphStrict.enable() refuses.

Stock Firefox 161.0.1, or a Glyph build without patch 070, fails the first
check: the privacy pane has no element #glyphStrictEnabled.

With --out, a screenshot of the window with the card and Strict on is saved
there as strict-settings.png; the script prints whether the switch was on.

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import base64
import importlib.util
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent


def _load_run():
    # Reuse the compatibility test's browser driver rather than a copy of it.
    spec = importlib.util.spec_from_file_location("compat_run", ROOT / "tests" / "compat" / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Firefox's ContentBlockingPrefs.init gives the category a user value
# ("standard" in a fresh profile) when it starts, at browser-first-window-ready
# (browser/components/protections/ContentBlockingPrefs.sys.mjs:384-411), as in
# strict_check.py.
CATEGORY_READY = """
return Services.prefs.prefHasUserValue("browser.contentblocking.category");
"""

# Opens Settings on the privacy pane in a new tab. about:preferences runs in
# the parent process, so its document is reachable from the window's chrome
# context through the tab's browser.
OPEN_SETTINGS = """
const tab = gBrowser.addTrustedTab("about:preferences#privacy");
gBrowser.selectedTab = tab;
"""

# Whether the pane has finished rendering the card (or shows the ETP card
# and no Strict card, on a build without patch 070).
PANE_STATE = """
const doc = gBrowser.selectedBrowser.contentDocument;
if (!doc || doc.readyState != "complete") {
  return "loading";
}
if (doc.getElementById("glyphStrictEnabled")) {
  return "card";
}
return doc.getElementById("etpStatusItem") ? "no-card" : "loading";
"""

# The checks. Pref names are Firefox 161.0.1's, cited in
# patches/ui/040-strict-mode-module.patch and 070-strict-mode-settings.patch,
# except glyph.strict.*, Glyph's own.
SETTINGS_CHECKS = """
const results = [];
function check(name, ok, detail = "") {
  results.push([name, !!ok, String(detail)]);
}
const { GlyphStrict } = ChromeUtils.importESModule(
  "moz-src:///browser/components/protections/GlyphStrict.sys.mjs");
const P = Services.prefs;
const CAT = "browser.contentblocking.category";
const RFP = "privacy.resistFingerprinting";
const LB = "privacy.resistFingerprinting.letterboxing";
const EX = "privacy.resistFingerprinting.exemptedDomains";
const GLB = "glyph.strict.letterboxing";
// One of the prefs Firefox's strict list sets ("tp").
const TP = "privacy.trackingprotection.enabled";
const OWNED = [RFP, LB, EX, GLB];
const str = n => P.getStringPref(n, "");
const withUserValue = names => names.filter(n => P.prefHasUserValue(n));
const tick = () => new Promise(r => setTimeout(r, 100));
async function until(fn, ms = 5000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (fn()) {
      return true;
    }
    await tick();
  }
  return !!fn();
}

let doc = gBrowser.selectedBrowser.contentDocument;
let toggle = doc.getElementById("glyphStrictEnabled");
let box = doc.getElementById("glyphStrictLetterboxing");
const group = () => toggle.closest("setting-group");
const inGroup = id => group().querySelector("#" + id);
async function settle() {
  await toggle.updateComplete;
  await box.updateComplete;
  await tick();
}
await settle();

// Where the card is: the group right after Enhanced Tracking Protection's.
const groups = [...doc.querySelectorAll("setting-group")];
const etp = doc.getElementById("etpStatusItem")?.closest("setting-group");
check("the card follows the Enhanced Tracking Protection card",
      etp && groups.indexOf(group()) == groups.indexOf(etp) + 1,
      `ETP group ${groups.indexOf(etp)}, Strict group ${groups.indexOf(group())}`);
check("the switch has a label from Glyph's Fluent file", toggle.label, toggle.label);
check("the switch has a one-line cost", toggle.description, toggle.description);
check("the checkbox has a label", box.label, box.label);

check("starts off: switch not pressed", !toggle.pressed);
check("starts off: GlyphStrict.enabled false", !GlyphStrict.enabled, str(CAT));
check("starts off: switch enabled", !toggle.disabled);
check("starts off: letterboxing checkbox disabled", box.isDisabled);
check("starts off: no locked message", inGroup("glyphStrictLocked")?.hidden !== false);
check("starts off: no user value in the prefs Strict owns",
      !withUserValue(OWNED).length, withUserValue(OWNED));

toggle.click();
await until(() => GlyphStrict.enabled);
await settle();
check("switch on: GlyphStrict.enabled", GlyphStrict.enabled);
check("switch on: category strict", str(CAT) == "strict", str(CAT));
check("switch on: resistFingerprinting on", P.getBoolPref(RFP, false));
check("switch on: Firefox applied its strict list", P.getBoolPref(TP, false));
check("switch on: switch pressed", toggle.pressed);
check("switch on: letterboxing checkbox enabled", !box.isDisabled);
check("switch on: letterboxing off by default",
      !box.checked && !P.prefHasUserValue(LB));
check("switch on: reload hint shown", inGroup("reloadTabsHint")?.hidden === false);

box.click();
await until(() => P.getBoolPref(LB, false));
await settle();
check("checkbox ticked: glyph.strict.letterboxing true", P.getBoolPref(GLB, false));
check("checkbox ticked: letterboxing on", P.getBoolPref(LB, false));

box.click();
await until(() => !P.prefHasUserValue(LB));
await settle();
check("checkbox unticked: no user value for glyph.strict.letterboxing",
      !P.prefHasUserValue(GLB));
check("checkbox unticked: letterboxing off", !P.prefHasUserValue(LB));

toggle.click();
await until(() => !GlyphStrict.enabled);
await settle();
check("switch off: GlyphStrict.enabled false", !GlyphStrict.enabled);
check("switch off: category standard", str(CAT) == "standard", str(CAT));
check("switch off: switch not pressed", !toggle.pressed);
check("switch off: letterboxing checkbox disabled", box.isDisabled);
check("switch off: no user value in the prefs Strict owns",
      !withUserValue(OWNED).length, withUserValue(OWNED));
check("switch off: Firefox cleared its strict list", !P.prefHasUserValue(TP));

// What an administrator's locked pref looks like. The card reads the lock when
// it renders, so the pane is opened again.
P.lockPref(RFP);
try {
  gBrowser.selectedBrowser.reload();
  await until(() => {
    let d = gBrowser.selectedBrowser.contentDocument;
    return d && d != doc && d.readyState == "complete" &&
      d.getElementById("glyphStrictEnabled");
  }, 30000);
  doc = gBrowser.selectedBrowser.contentDocument;
  toggle = doc.getElementById("glyphStrictEnabled");
  box = doc.getElementById("glyphStrictLetterboxing");
  await settle();
  check("locked: GlyphStrict.available false", !GlyphStrict.available);
  check("locked: switch disabled", toggle.disabled);
  check("locked: letterboxing checkbox disabled", box.isDisabled);
  check("locked: message shown", inGroup("glyphStrictLocked")?.hidden === false);
  check("locked: enable() refuses", GlyphStrict.enable() === false);
  check("locked: category left alone", str(CAT) == "standard", str(CAT));
} finally {
  P.unlockPref(RFP);
}
return results;
"""

# Turns Strict on through the card again, for the screenshot. The pane is
# reloaded first: it was last rendered with resistFingerprinting locked, and
# the card reads the lock only when it renders.
SCREENSHOT_STATE = """
const before = gBrowser.selectedBrowser.contentDocument;
gBrowser.selectedBrowser.reload();
const end = Date.now() + 30000;
let doc;
while (Date.now() < end) {
  doc = gBrowser.selectedBrowser.contentDocument;
  if (doc && doc != before && doc.readyState == "complete" &&
      doc.getElementById("glyphStrictEnabled")) {
    break;
  }
  await new Promise(r => setTimeout(r, 100));
}
const toggle = doc.getElementById("glyphStrictEnabled");
await toggle.updateComplete;
toggle.closest("setting-group").scrollIntoView({ block: "center" });
if (!toggle.disabled && !toggle.pressed) {
  toggle.click();
}
await toggle.updateComplete;
await new Promise(r => setTimeout(r, 500));
return toggle.pressed;
"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="browser executable")
    ap.add_argument("--out", help="directory for strict-settings.png")
    args = ap.parse_args(argv)

    run = _load_run()
    results = []
    with tempfile.TemporaryDirectory(prefix="glyph-strict-settings-") as work:
        browser = run.Browser(args.browser, work)
        try:
            browser.start()
        except run.BrowserDied as e:
            print(f"The browser did not start: {e}", file=sys.stderr)
            print(browser.log_tail(), file=sys.stderr)
            browser.stop()
            return 2
        try:
            deadline = time.time() + 60
            while not browser.script("chrome", CATEGORY_READY):
                if time.time() > deadline:
                    print("FAIL: Firefox's ContentBlockingPrefs did not start within 60 seconds.")
                    return 1
                time.sleep(0.5)
            browser.script("chrome", OPEN_SETTINGS)
            deadline = time.time() + 60
            state = browser.script("chrome", PANE_STATE)
            while state == "loading" and time.time() < deadline:
                time.sleep(0.5)
                state = browser.script("chrome", PANE_STATE)
            results.append(["the privacy pane has the Strict mode card", state == "card", state])
            if state == "card":
                # ExecuteScript waits for the promise an async body returns.
                results += browser.script("chrome", "return (async () => {" + SETTINGS_CHECKS + "})();")
                if args.out:
                    out = Path(args.out)
                    out.mkdir(parents=True, exist_ok=True)
                    try:
                        on = browser.script("chrome", "return (async () => {" + SCREENSHOT_STATE + "})();")
                        print(f"Screenshot taken with the switch {'on' if on else 'OFF'}.")
                        png = browser.send("WebDriver:TakeScreenshot", {"full": False})["value"]
                        (out / "strict-settings.png").write_bytes(base64.b64decode(png))
                        print(f"Screenshot: {out / 'strict-settings.png'}")
                    except RuntimeError as e:
                        # Evidence only: the behaviour is checked above.
                        print(f"No screenshot: {e}")
        finally:
            browser.stop()

    failed = 0
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}: {name}" + (f" ({detail})" if detail else ""))
        failed += not ok
    print(f"{len(results) - failed} of {len(results)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Runtime check of the Strict mode card in Settings, in a built browser.

    tests/runtime/strict_settings_check.py --browser PATH [--out DIR]

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile, driven over Marionette by
tests/compat/run.py's Browser. A script in the browser window's chrome
context opens about:preferences#privacy in a tab, clicks the card's controls
(patches/ui/080-strict-mode-settings.patch) as a user would, and reads back
GlyphStrict's state (patches/ui/040-strict-mode-module.patch) and the prefs:

- the card is there, after Enhanced Tracking Protection's card; the switch
  and the checkbox have the accessible names and descriptions assistive
  technology reads (nsIAccessibilityService);
- Tab reaches the switch and Space turns Strict on and off;
- the switch turns Strict on (the category "strict", resistFingerprinting on,
  Firefox's strict list applied) and shows the reload hint;
- the checkbox sets letterboxing while Strict is on, and unticking it leaves
  no user value; with Firefox's letterboxing pref locked it is disabled;
- the switch turns Strict off again, leaving no user value in the prefs
  Strict owns;
- with resistFingerprinting locked, the switch cannot turn Strict on, its
  description gives the reason, a focusable button sits by the message, and
  GlyphStrict.enable() refuses;
- with the category locked after Strict was turned on, the switch's
  description says it can turn Strict off, and it can, then not turn it on
  again;
- the exception list (patches/ui/085-strict-mode-exceptions.patch) shows the
  sites in glyph.strict.exemptedDomains, one row for "site" and "*.site";
  with Strict off, removing a site changes only Glyph's pref; with Strict
  on, removing one (by the keyboard: Tab, then Space) and "Remove all"
  update Glyph's pref and Firefox's privacy.resistFingerprinting.
  exemptedDomains; each remove button's accessible name names its site;
  with either pref locked, the buttons are disabled, say why in their
  accessible description, ignore clicks, and the policy message shows;
- with a policy that locks tracking protection, written to the build's
  distribution/policies.json for the run and put back afterwards, Strict
  turns off and the card, the exception list included, is disabled with its
  reason.

Stock Firefox 161.0.1, or a Glyph build without patch 080, fails the first
check: the privacy pane has no element #glyphStrictEnabled. A build without
patch 085 fails the exception checks: the card has no #glyphStrictExceptions.

With --out, a screenshot of the window with the card and Strict on is saved
there as strict-settings.png; the script prints whether the switch was on.

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import base64
import importlib.util
import json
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
# and no Strict card, on a build without patch 080).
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

# Helpers shared by the check scripts. Pref names are Firefox 161.0.1's, cited
# in patches/ui/040-strict-mode-module.patch and 080-strict-mode-settings.patch,
# except glyph.strict.*, Glyph's own.
HEAD = """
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
const SAVED = "glyph.strict.saved";
const GEX = "glyph.strict.exemptedDomains";
// One of the prefs Firefox's strict list sets ("tp").
const TP = "privacy.trackingprotection.enabled";
const OWNED = [RFP, LB, EX, GLB, SAVED];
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

let doc, toggle, box;
const group = () => toggle.closest("setting-group");
const inGroup = id => group().querySelector("#" + id);
async function settle() {
  await toggle.updateComplete;
  await box.updateComplete;
  await tick();
}
function find() {
  doc = gBrowser.selectedBrowser.contentDocument;
  toggle = doc.getElementById("glyphStrictEnabled");
  box = doc.getElementById("glyphStrictLetterboxing");
}
// The card reads locks and policies when it renders: reload the pane.
async function reloadPane() {
  const before = gBrowser.selectedBrowser.contentDocument;
  gBrowser.selectedBrowser.reload();
  await until(() => {
    const d = gBrowser.selectedBrowser.contentDocument;
    return d && d != before && d.readyState == "complete" &&
      d.getElementById("glyphStrictEnabled");
  }, 30000);
  find();
  await settle();
}

// Accessible name and description, as assistive technology gets them
// (nsIAccessibilityService; the tree is built on demand).
const a11y = Cc["@mozilla.org/accessibilityService;1"].getService(
  Ci.nsIAccessibilityService);
async function accessible(el) {
  let acc = null;
  await until(() => (acc = a11y.getAccessibleFor(el)));
  return acc ? { name: acc.name, description: acc.description } : {};
}

// The exception list (patch 085): the moz-box-group, its site rows' labels,
// a site's remove button and "Remove all".
const list = () => doc.getElementById("glyphStrictExceptions");
const listRows = () => [...(list()?.querySelectorAll("moz-box-item") ?? [])]
  .filter(i => i.getAttribute("slot") != "header" && i.id != "glyphStrictExceptionsNone");
const sitesShown = () => listRows().map(i => i.label).join(",");
const removeButton = site =>
  list()?.querySelector(`moz-button[action="remove"][value="${site}"]`);
const removeAll = () => doc.getElementById("glyphStrictExceptionsRemoveAll");

find();
await settle();
"""

SETTINGS_CHECKS = HEAD + """
// Where the card is: the group right after Enhanced Tracking Protection's.
const groups = [...doc.querySelectorAll("setting-group")];
const etp = doc.getElementById("etpStatusItem")?.closest("setting-group");
check("the card follows the Enhanced Tracking Protection card",
      etp && groups.indexOf(group()) == groups.indexOf(etp) + 1,
      `ETP group ${groups.indexOf(etp)}, Strict group ${groups.indexOf(group())}`);

const sw = await accessible(toggle.buttonEl);
check("the switch's accessible name", sw.name == "Use Strict mode", sw.name);
check("the switch's accessible description is the cost",
      /UTC/.test(sw.description || ""), sw.description);
const cb = await accessible(box.inputEl);
check("the checkbox's accessible name", cb.name == "Letterbox pages", cb.name);

check("starts off: switch not pressed", !toggle.pressed);
check("starts off: GlyphStrict.enabled false", !GlyphStrict.enabled, str(CAT));
check("starts off: switch enabled", !toggle.disabled);
check("starts off: letterboxing checkbox disabled", box.isDisabled);
check("starts off: no locked message", inGroup("glyphStrictLocked")?.hidden !== false);
check("starts off: no user value in the prefs Strict owns",
      !withUserValue(OWNED).length, withUserValue(OWNED));

// Keyboard: Tab reaches the switch, Space toggles it. Keys go through
// nsITextInputProcessor, so they are handled as real key presses.
const win = gBrowser.selectedBrowser.contentWindow;
const tip = Cc["@mozilla.org/text-input-processor;1"].createInstance(
  Ci.nsITextInputProcessor);
tip.beginInputTransactionForTests(win);
function press(key, code, keyCode) {
  const ev = new win.KeyboardEvent("", { key, code, keyCode });
  tip.keydown(ev);
  tip.keyup(ev);
}
const switchFocused = () => toggle.shadowRoot.activeElement == toggle.buttonEl;
win.focus();
doc.getElementById("protectionsDashboardLink").focus();
let tabs = 0;
while (!switchFocused() && tabs < 10) {
  press("Tab", "Tab", win.KeyboardEvent.DOM_VK_TAB);
  tabs++;
  await tick();
}
check("keyboard: Tab reaches the switch", switchFocused(), `${tabs} presses`);
press(" ", "Space", win.KeyboardEvent.DOM_VK_SPACE);
await until(() => GlyphStrict.enabled);
await settle();
check("keyboard: Space turns Strict on", GlyphStrict.enabled && toggle.pressed);
press(" ", "Space", win.KeyboardEvent.DOM_VK_SPACE);
await until(() => !GlyphStrict.enabled);
await settle();
check("keyboard: Space again turns it off", !GlyphStrict.enabled && !toggle.pressed);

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

// Firefox's letterboxing pref locked: the checkbox is disabled, the switch
// is not. The pref has no default value (RFPHelper.sys.mjs:295 reads it with
// a fallback); a lock needs one.
P.getDefaultBranch("").setBoolPref(LB, false);
P.lockPref(LB);
try {
  await reloadPane();
  check("letterboxing locked: checkbox disabled", box.isDisabled);
  check("letterboxing locked: switch still usable", !toggle.disabled && toggle.pressed);
} finally {
  P.unlockPref(LB);
}
await reloadPane();

toggle.click();
await until(() => !GlyphStrict.enabled);
await settle();
check("switch off: GlyphStrict.enabled false", !GlyphStrict.enabled);
check("switch off: category standard", str(CAT) == "standard", str(CAT));
check("switch off: switch not pressed", !toggle.pressed);
check("switch off: letterboxing checkbox disabled", box.isDisabled);
check("switch off: no user value in the prefs Strict owns",
      !withUserValue(OWNED).length, withUserValue(OWNED));
check("switch off: Firefox's strict list is gone", !P.prefHasUserValue(TP));

// What an administrator's locked pref looks like.
P.lockPref(RFP);
try {
  await reloadPane();
  check("resistFingerprinting locked: GlyphStrict.available false", !GlyphStrict.available);
  check("resistFingerprinting locked: switch disabled", toggle.disabled);
  check("resistFingerprinting locked: letterboxing checkbox disabled", box.isDisabled);
  check("resistFingerprinting locked: message shown",
        inGroup("glyphStrictLocked")?.hidden === false);
  const locked = await accessible(toggle.buttonEl);
  check("resistFingerprinting locked: the switch's description gives the reason",
        /organization/.test(locked.description || ""), locked.description);
  const policies = inGroup("glyphStrictPoliciesButton");
  check("resistFingerprinting locked: a focusable button by the reason",
        policies && !policies.disabled && policies.offsetParent !== null);
  check("resistFingerprinting locked: enable() refuses", GlyphStrict.enable() === false);
  check("resistFingerprinting locked: category left alone", str(CAT) == "standard", str(CAT));
} finally {
  P.unlockPref(RFP);
}
await reloadPane();

// Strict on, then the category locked (as a policy that sets the level
// does): the switch can still turn Strict off, and then not on again.
toggle.click();
await until(() => GlyphStrict.enabled);
const D = P.getDefaultBranch("");
D.setStringPref(CAT, "strict");
P.lockPref(CAT);
try {
  await reloadPane();
  check("category locked while on: Strict still on", GlyphStrict.enabled && toggle.pressed);
  check("category locked while on: message shown",
        inGroup("glyphStrictLocked")?.hidden === false);
  check("category locked while on: the switch can turn Strict off", !toggle.disabled);
  const onDesc = await accessible(toggle.buttonEl);
  check("category locked while on: the description says it can be turned off",
        /turn it off/.test(onDesc.description || ""), onDesc.description);
  toggle.click();
  await until(() => !GlyphStrict.enabled);
  await settle();
  check("category locked: the switch turned Strict off",
        !GlyphStrict.enabled && !toggle.pressed && !P.prefHasUserValue(RFP));
  check("category locked, Strict off: the switch is disabled", toggle.disabled);
} finally {
  P.unlockPref(CAT);
  // The category has no default in Firefox; an empty one stands in for it.
  D.setStringPref(CAT, "");
}
check("category unlocked: the category Strict set is put back",
      str(CAT) == "standard", str(CAT));
await reloadPane();
return results;
"""

# The exception list, from a clean profile with Strict off (as SETTINGS_CHECKS
# leaves it). GlyphStrict copies glyph.strict.exemptedDomains into
# privacy.resistFingerprinting.exemptedDomains after Firefox's default entry
# while Strict is on (patches/ui/040-strict-mode-module.patch).
EXCEPTION_CHECKS = HEAD + """
const D = P.getDefaultBranch("");
const firefoxDefault = D.getStringPref(EX, "");
check("the card has the exception list", !!list(), "no #glyphStrictExceptions");
if (!list()) {
  return results;
}
check("empty: the list says no site is excepted",
      !!doc.getElementById("glyphStrictExceptionsNone") && sitesShown() == "",
      sitesShown());
check("empty: Remove all is disabled", removeAll()?.disabled === true);

// What the shield adds for a site is "site" and "*.site"; the others are
// entries written by hand, in another case and with spaces.
P.setStringPref(GEX, "example.com,*.example.com, Other.TEST ,*.third.test");
await until(() => sitesShown() == "example.com,other.test,third.test");
check("the list shows the sites the pref holds, one row per site",
      sitesShown() == "example.com,other.test,third.test", sitesShown());
check("the list has no empty-state row", !doc.getElementById("glyphStrictExceptionsNone"));
check("Remove all is enabled", removeAll()?.disabled === false);
await until(() => removeButton("example.com")?.buttonEl);
const rm = await accessible(removeButton("example.com").buttonEl);
check("a remove button's accessible name names its site",
      rm.name == "Remove example.com", rm.name);

// Strict off: removing a site changes Glyph's list only.
check("Strict off: the list is enabled", removeButton("other.test")?.disabled === false);
removeButton("other.test").click();
await until(() => !sitesShown().includes("other.test"));
check("Strict off: remove takes the site out of Glyph's list",
      str(GEX) == "example.com,*.example.com,*.third.test", str(GEX));
check("Strict off: the row is gone", sitesShown() == "example.com,third.test", sitesShown());
check("Strict off: Firefox's exempted domains are left alone",
      !P.prefHasUserValue(EX), str(EX));

// Strict on: GlyphStrict copies the list.
toggle.click();
await until(() => GlyphStrict.enabled);
await settle();
check("Strict on: Firefox's pref holds the list after its own entry",
      str(EX) == `${firefoxDefault},example.com,*.example.com,*.third.test`, str(EX));

// Keyboard: Tab from the switch reaches example.com's remove button, Space
// removes the site, both of its entries.
const win = gBrowser.selectedBrowser.contentWindow;
const tip = Cc["@mozilla.org/text-input-processor;1"].createInstance(
  Ci.nsITextInputProcessor);
tip.beginInputTransactionForTests(win);
function press(key, code, keyCode) {
  const ev = new win.KeyboardEvent("", { key, code, keyCode });
  tip.keydown(ev);
  tip.keyup(ev);
}
const target = removeButton("example.com");
win.focus();
toggle.buttonEl.focus();
let tabs = 0;
while (doc.activeElement != target && tabs < 20) {
  press("Tab", "Tab", win.KeyboardEvent.DOM_VK_TAB);
  tabs++;
  await tick();
}
check("keyboard: Tab reaches a site's remove button", doc.activeElement == target,
      `${tabs} presses, at ${doc.activeElement?.localName}#${doc.activeElement?.id}`);
press(" ", "Space", win.KeyboardEvent.DOM_VK_SPACE);
await until(() => !str(GEX).includes("example.com"));
await settle();
check("keyboard: Space removes the site and its subdomains from Glyph's list",
      str(GEX) == "*.third.test", str(GEX));
check("Strict on: remove updates Firefox's pref",
      str(EX) == `${firefoxDefault},*.third.test`, str(EX));
check("Strict on: the row is gone", sitesShown() == "third.test", sitesShown());

// Remove all.
P.setStringPref(GEX, "a.test,*.a.test,*.third.test");
await until(() => sitesShown() == "a.test,third.test");
removeAll().click();
await until(() => !P.prefHasUserValue(GEX));
await settle();
check("Remove all: Glyph's list has no user value", !P.prefHasUserValue(GEX), str(GEX));
check("Remove all: Firefox's pref is back to its default", !P.prefHasUserValue(EX), str(EX));
check("Remove all: the list says no site is excepted",
      !!doc.getElementById("glyphStrictExceptionsNone") && sitesShown() == "");

// A hand change to Firefox's pref while Strict is on is put back by Strict
// (docs/DECISIONS.md, 2026-12-08).
P.setStringPref(EX, "hand.test");
await until(() => !P.prefHasUserValue(EX));
check("Strict on: a hand change to Firefox's pref is put back", !P.prefHasUserValue(EX), str(EX));

// Locks. Glyph's pref has no default, and a lock needs one: a locked pref
// reads its default (modules/libpref/Preferences.cpp:1290).
async function lockedChecks(label, site) {
  await until(() => removeButton(site)?.buttonEl);
  const btn = removeButton(site);
  check(`${label}: the list shows the site`, sitesShown() == site, sitesShown());
  check(`${label}: the remove button is disabled`, btn?.disabled === true);
  check(`${label}: Remove all is disabled`, removeAll()?.disabled === true);
  const d = btn ? await accessible(btn.buttonEl) : {};
  check(`${label}: the button's name still names the site`, d.name == `Remove ${site}`, d.name);
  check(`${label}: the button's description gives the reason`,
        /organization/.test(d.description || ""), d.description);
  check(`${label}: the policy message shows`, inGroup("glyphStrictLocked")?.hidden === false);
  check(`${label}: the switch is still usable`, !toggle.disabled && toggle.pressed);
  const before = str(GEX);
  btn?.click();
  removeAll()?.click();
  await tick();
  check(`${label}: clicks change nothing`, str(GEX) == before, str(GEX));
}
D.setStringPref(GEX, "locked.test");
P.lockPref(GEX);
try {
  await reloadPane();
  await lockedChecks("Glyph's list locked", "locked.test");
} finally {
  P.unlockPref(GEX);
  // libpref cannot delete a default; an empty one reads as no exceptions.
  D.setStringPref(GEX, "");
}
P.setStringPref(GEX, "free.test");
P.lockPref(EX);
try {
  await reloadPane();
  await lockedChecks("Firefox's exempted domains locked", "free.test");
} finally {
  P.unlockPref(EX);
}
await reloadPane();
await until(() => removeButton("free.test"));
check("unlocked: the remove button is enabled again",
      removeButton("free.test")?.disabled === false);
check("unlocked: the policy message is hidden", inGroup("glyphStrictLocked")?.hidden !== false);
removeButton("free.test").click();
await until(() => !P.prefHasUserValue(GEX));

toggle.click();
await until(() => !GlyphStrict.enabled);
await settle();
check("Strict off again: no user value left in the prefs Strict owns or the list",
      !withUserValue([...OWNED, GEX]).length, withUserValue([...OWNED, GEX]));
return results;
"""

# Where Firefox reads policies.json (XREAppDist,
# toolkit/components/enterprisepolicies/EnterprisePoliciesParent.sys.mjs:797).
POLICY_DIR = """
return Services.dirsvc.get("XREAppDist", Ci.nsIFile).path;
"""

# With policies.json now locking tracking protection (EnableTrackingProtection
# with Locked, browser/components/enterprisepolicies/Policies.sys.mjs:1651-1680),
# Firefox's own test hook re-reads it (EnterprisePolicies:Restart,
# EnterprisePoliciesParent.sys.mjs:371-401, :427-428). Strict is turned on
# first: under the policy, the switch can still turn it off, then not on.
POLICY_CHECKS = HEAD + """
toggle.click();
await until(() => GlyphStrict.enabled);
check("before the policy: Strict on", GlyphStrict.enabled);
const applied = new Promise(r => Services.obs.addObserver(function obs() {
  Services.obs.removeObserver(obs, "EnterprisePolicies:AllPoliciesApplied");
  r();
}, "EnterprisePolicies:AllPoliciesApplied"));
Services.obs.notifyObservers(null, "EnterprisePolicies:Restart");
await applied;
check("the policy is active",
      Services.policies.getActivePolicies()?.EnableTrackingProtection?.Locked);
// Firefox moves to Custom under such a policy (matchCBCategory), so Strict
// turns off as when the user picks another level.
await until(() => !GlyphStrict.enabled);
check("policy: Firefox's Custom level turns Strict off",
      !GlyphStrict.enabled && str(CAT) == "custom", str(CAT));
check("policy: resistFingerprinting put back", !P.prefHasUserValue(RFP));
P.setStringPref(GEX, "policy.test");
await reloadPane();
await until(() => removeButton("policy.test")?.buttonEl);
const policyRemove = removeButton("policy.test");
check("policy: the exception list shows the site", sitesShown() == "policy.test", sitesShown());
check("policy: the remove button is disabled", policyRemove?.disabled === true);
check("policy: Remove all is disabled", removeAll()?.disabled === true);
const policyDesc = policyRemove ? await accessible(policyRemove.buttonEl) : {};
check("policy: the remove button's description gives the reason",
      /organization/.test(policyDesc.description || ""), policyDesc.description);
policyRemove?.click();
await tick();
check("policy: a click on the remove button changes nothing", str(GEX) == "policy.test", str(GEX));
P.clearUserPref(GEX);
check("policy: Strict's own prefs are not locked, so the policy alone disables the card",
      GlyphStrict.available);
check("policy: switch disabled", toggle.disabled && !toggle.pressed);
check("policy: letterboxing checkbox disabled", box.isDisabled);
check("policy: message shown", inGroup("glyphStrictLocked")?.hidden === false);
const managed = await accessible(toggle.buttonEl);
check("policy: the switch's description gives the reason",
      /organization/.test(managed.description || ""), managed.description);
return results;
"""

# Turns Strict on through the card again, for the screenshot.
SCREENSHOT_STATE = HEAD + """
group().scrollIntoView({ block: "center" });
if (!toggle.disabled && !toggle.pressed) {
  toggle.click();
}
await until(() => GlyphStrict.enabled);
await settle();
await new Promise(r => setTimeout(r, 500));
return toggle.pressed;
"""

SCREENSHOT_OFF = HEAD + """
if (toggle.pressed) {
  toggle.click();
}
await until(() => !GlyphStrict.enabled);
return !GlyphStrict.enabled;
"""


def _async(body):
    # ExecuteScript waits for the promise an async body returns.
    return "return (async () => {" + body + "})();"


def _policy_checks(browser):
    """Adds a policy locking tracking protection to the build's policies.json,
    runs POLICY_CHECKS and puts the file back as it was."""
    dist = Path(browser.script("chrome", POLICY_DIR))
    path = dist / "policies.json"
    original = path.read_bytes() if path.exists() else None
    data = json.loads(original) if original else {"policies": {}}
    data.setdefault("policies", {})["EnableTrackingProtection"] = {"Value": True, "Locked": True}
    dist.mkdir(parents=True, exist_ok=True)
    try:
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return browser.script("chrome", _async(POLICY_CHECKS))
    finally:
        if original is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(original)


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
                results += browser.script("chrome", _async(SETTINGS_CHECKS))
                results += browser.script("chrome", _async(EXCEPTION_CHECKS))
                if args.out:
                    out = Path(args.out)
                    out.mkdir(parents=True, exist_ok=True)
                    try:
                        on = browser.script("chrome", _async(SCREENSHOT_STATE))
                        print(f"Screenshot taken with the switch {'on' if on else 'OFF'}.")
                        png = browser.send("WebDriver:TakeScreenshot", {"full": False})["value"]
                        (out / "strict-settings.png").write_bytes(base64.b64decode(png))
                        print(f"Screenshot: {out / 'strict-settings.png'}")
                    except RuntimeError as e:
                        # Evidence only: the behaviour is checked above.
                        print(f"No screenshot: {e}")
                    browser.script("chrome", _async(SCREENSHOT_OFF))
                results += _policy_checks(browser)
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


#!/usr/bin/env python3
"""Runtime check of Glyph's Strict mode module, in a built browser.

    tests/runtime/strict_check.py --browser PATH [--module FILE]

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile, driven over Marionette by
tests/compat/run.py's Browser, and a script in its chrome context turns Strict
on and off through GlyphStrict
(patches/ui/040-strict-mode-module.patch) and reads the prefs back: the
steps of tests/runtime/strict.md, automated. The browser is then restarted
twice on the same profile, to check that Strict and a hand-set pref survive
a restart.

--module FILE loads that copy of GlyphStrict.sys.mjs instead of the one built
into the browser, to try a change to the module without a build.

Exit codes: 0 every check passed; 1 a check failed or the module is missing;
2 the browser did not start.
"""

import argparse
import importlib.util
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
MODULE_URL = "moz-src:///browser/components/protections/GlyphStrict.sys.mjs"


def _load_run():
    # Reuse the compatibility test's browser driver rather than a copy of it.
    spec = importlib.util.spec_from_file_location("compat_run", ROOT / "tests" / "compat" / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Firefox's ContentBlockingPrefs.init gives the category a user value
# ("standard" in a fresh profile) when it starts, at browser-first-window-ready
# (browser/components/protections/ContentBlockingPrefs.sys.mjs:384-411).
# Strict needs it running, so the check waits for that first.
CATEGORY_READY = """
return Services.prefs.prefHasUserValue("browser.contentblocking.category");
"""

# A copy of the module given with --module: chrome code loads system modules
# only from trusted schemes, so its folder is mapped to resource://glyph-strict-test/.
MAP_MODULE_DIR = """
const [dirUri] = arguments;
Services.io.getProtocolHandler("resource")
  .QueryInterface(Ci.nsIResProtocolHandler)
  .setSubstitution("glyph-strict-test", Services.io.newURI(dirUri));
"""

# Whether the built-in module started by itself at browser-first-window-ready
# (its BrowserComponents.manifest line). Only asked of the built-in module: a
# copy given with --module is started by STRICT_CHECKS.
STARTED = """
const [url] = arguments;
try {
  return ChromeUtils.importESModule(url).GlyphStrict._initialized === true;
} catch (e) {
  return false;
}
"""

# Shared head of the check scripts. Every pref name is Firefox 161.0.1's,
# cited in patches/ui/040-strict-mode-module.patch, except glyph.strict.*,
# Glyph's own. network.cookie.cookieBehavior (firefox.js:2701, default 5) is
# one of the prefs Firefox's strict list governs
# (ContentBlockingPrefs.sys.mjs:280); 4 is a Custom value.
HEAD = """
const [url] = arguments;
const results = [];
function check(name, ok, detail = "") {
  results.push([name, !!ok, String(detail)]);
}
let GlyphStrict;
try {
  ({ GlyphStrict } = ChromeUtils.importESModule(url));
} catch (e) {
  check(`import ${url}`, false, e);
  return results;
}
const P = Services.prefs;
const CAT = "browser.contentblocking.category";
const RFP = "privacy.resistFingerprinting";
const LB = "privacy.resistFingerprinting.letterboxing";
const EX = "privacy.resistFingerprinting.exemptedDomains";
const SAVED = "glyph.strict.saved";
const COOKIES = "network.cookie.cookieBehavior";
// One of the prefs Firefox's strict list sets ("tp").
const TP = "privacy.trackingprotection.enabled";
const OWNED = [RFP, LB, EX];
const str = n => P.getStringPref(n, "");
const withUserValue = names => names.filter(n => P.prefHasUserValue(n));
const D = P.getDefaultBranch("");
// The built-in module starts at browser-first-window-ready; init() is
// idempotent, and starts a copy loaded with --module.
GlyphStrict.init();
"""

STRICT_CHECKS = HEAD + """
check("starts off", !GlyphStrict.enabled, `category ${str(CAT)}`);
check("no user value in the prefs Strict owns at start",
      !withUserValue([...OWNED, SAVED]).length, withUserValue([...OWNED, SAVED]));

// Turning Strict off undoes only what Strict set: with Strict off, prefs set
// by hand stay.
P.setBoolPref(LB, true);
P.setBoolPref(RFP, true);
check("Strict off: a hand-set letterboxing value stays", P.getBoolPref(LB, false));
check("Strict off: a hand-set resistFingerprinting value stays", P.getBoolPref(RFP, false));
check("Strict off: hand-set resistFingerprinting is not Strict", !GlyphStrict.enabled);
P.clearUserPref(LB);
P.clearUserPref(RFP);

P.setStringPref("glyph.strict.exemptedDomains", "Example.com, *.example.com");
check("exceptions are not copied while Strict is off",
      !P.prefHasUserValue(EX), str(EX));

check("enable() from Standard returns true", GlyphStrict.enable() === true);
check("enable(): Strict is on", GlyphStrict.enabled);
check("enable(): category strict", str(CAT) == "strict", str(CAT));
check("enable(): resistFingerprinting on", P.getBoolPref(RFP));
check("enable(): Firefox applied its strict list", P.getBoolPref(TP));
check("enable(): what Strict changed is recorded", P.prefHasUserValue(SAVED));
check("enable(): exceptions copied after Firefox's default entry",
      str(EX) == "*.example.invalid,example.com,*.example.com", str(EX));
check("enable(): letterboxing off by default", !P.getBoolPref(LB, false));

P.setBoolPref("glyph.strict.letterboxing", true);
check("letterboxing opt-in applies while on", P.getBoolPref(LB, false));
P.setBoolPref(LB, false);
check("a direct change to an owned pref is put back", P.getBoolPref(LB, false));

// What Settings' Standard radio writes.
P.setStringPref(CAT, "standard");
check("another tracking protection level turns Strict off", !GlyphStrict.enabled);
check("... and puts back the prefs Strict owns",
      !withUserValue([...OWNED, SAVED]).length, withUserValue([...OWNED, SAVED]));
P.clearUserPref("glyph.strict.letterboxing");

// The Custom round trip: Custom, Strict on, Strict off gives Custom back.
P.setIntPref(COOKIES, 4);
check("Custom: a changed cookie setting makes the category custom",
      str(CAT) == "custom", str(CAT));
GlyphStrict.enable();
check("Custom, then on: category strict", str(CAT) == "strict", str(CAT));
check("Custom, then on: Firefox's strict cookie setting", P.getIntPref(COOKIES) == 5,
      P.getIntPref(COOKIES));
check("Custom, then on and off: disable() returns true", GlyphStrict.disable() === true);
check("Custom round trip: category custom again", str(CAT) == "custom", str(CAT));
check("Custom round trip: the user's cookie setting is back",
      P.prefHasUserValue(COOKIES) && P.getIntPref(COOKIES) == 4, P.getIntPref(COOKIES));
check("Custom round trip: no user value in the prefs Strict owns",
      !withUserValue([...OWNED, SAVED]).length, withUserValue([...OWNED, SAVED]));
P.clearUserPref(COOKIES);
P.setStringPref(CAT, "standard");

// A level picked in Settings while Strict is on is the user's choice.
GlyphStrict.enable();
P.setStringPref(CAT, "custom");
check("Custom picked while on: Strict off", !GlyphStrict.enabled);
check("Custom picked while on: resistFingerprinting put back", !P.prefHasUserValue(RFP));
check("Custom picked while on: the category stays custom", str(CAT) == "custom", str(CAT));
check("Custom picked while on: the level's prefs stay as the user left them",
      P.getBoolPref(TP), P.getBoolPref(TP));
P.setStringPref(CAT, "standard");

// ETP Strict picked in Settings, then Strict on and off: the category stays
// strict, because Strict did not set it.
P.setStringPref(CAT, "strict");
check("ETP Strict alone reads as off", !GlyphStrict.enabled);
P.setBoolPref(RFP, true);
check("ETP Strict and resistFingerprinting set by hand read as off: Strict set neither",
      !GlyphStrict.enabled);
P.clearUserPref(RFP);
GlyphStrict.enable();
check("ETP Strict, then on: Strict is on", GlyphStrict.enabled);
GlyphStrict.disable();
check("ETP Strict, then on and off: category still strict", str(CAT) == "strict", str(CAT));
check("ETP Strict, then on and off: resistFingerprinting put back", !P.prefHasUserValue(RFP));
P.setStringPref(CAT, "standard");

// resistFingerprinting cleared by hand while on turns Strict off as a whole.
GlyphStrict.enable();
P.clearUserPref(RFP);
check("resistFingerprinting cleared while on: Strict off", !GlyphStrict.enabled);
check("... and the category Strict set is put back", str(CAT) == "standard", str(CAT));
check("... and Firefox's strict list is gone", !P.prefHasUserValue(TP));

GlyphStrict.enable();
check("disable(): returns true", GlyphStrict.disable() === true);
check("disable(): category standard", str(CAT) == "standard", str(CAT));
check("disable(): no user value in the prefs Strict owns",
      !withUserValue([...OWNED, SAVED]).length, withUserValue([...OWNED, SAVED]));
check("disable(): Firefox's strict list is gone", !P.prefHasUserValue(TP));
check("disable() with Strict off changes nothing", GlyphStrict.disable() === true &&
      str(CAT) == "standard");

P.clearUserPref("glyph.strict.exemptedDomains");

// Ready for the restart: Custom, then Strict on.
P.setIntPref(COOKIES, 4);
GlyphStrict.enable();
check("before the restart: Strict on from Custom", GlyphStrict.enabled);
return results;
"""

# After a restart in the middle: Strict is still on, and turning it off
# gives the Custom setting back. Then a hand-set letterboxing value, for the
# next restart.
AFTER_RESTART = HEAD + """
check("after a restart: Strict still on", GlyphStrict.enabled, str(CAT));
check("after a restart: resistFingerprinting on", P.getBoolPref(RFP, false));
GlyphStrict.disable();
check("after a restart, off: category custom", str(CAT) == "custom", str(CAT));
check("after a restart, off: the user's cookie setting is back",
      P.prefHasUserValue(COOKIES) && P.getIntPref(COOKIES) == 4);
check("after a restart, off: no user value in the prefs Strict owns",
      !withUserValue([...OWNED, SAVED]).length, withUserValue([...OWNED, SAVED]));
P.clearUserPref(COOKIES);
P.setStringPref(CAT, "standard");
P.setBoolPref(LB, true);
return results;
"""

AFTER_SECOND_RESTART = HEAD + """
check("Strict off across a restart: a hand-set letterboxing value stays",
      P.getBoolPref(LB, false));
check("... and Strict stays off", !GlyphStrict.enabled);
P.clearUserPref(LB);

// Last, because a locked category needs a default value, which stays for the
// rest of this run.
// A locked pref (an administrator's policy): Strict refuses rather than
// turning on half (issue #60). The category has no default value; a policy
// that locks it gives it one (Policies.sys.mjs:1623-1627), and so does this
// test, since ContentBlockingPrefs cannot read a locked pref without one.
D.setStringPref(CAT, "standard");
check("available with nothing locked", GlyphStrict.available);
for (const locked of [CAT, RFP]) {
  P.lockPref(locked);
  try {
    check(`${locked} locked: not available`, !GlyphStrict.available);
    // Not even for a moment: a refused enable() changes no pref, so neither
    // Firefox's strict list nor resistFingerprinting reaches pages half on.
    const changed = [];
    const watcher = { observe(s, t, name) { changed.push(name); } };
    P.addObserver("", watcher);
    let returned;
    try {
      returned = GlyphStrict.enable();
    } finally {
      P.removeObserver("", watcher);
    }
    check(`${locked} locked: enable() returns false`, returned === false);
    check(`${locked} locked: no pref changed, even for a moment`,
          changed.length == 0, changed.join(", "));
    check(`${locked} locked: nothing written`,
          !P.prefHasUserValue(RFP) && !P.prefHasUserValue(TP) && !P.prefHasUserValue(SAVED));
  } finally {
    P.unlockPref(locked);
  }
}
GlyphStrict.enable();
D.setStringPref(CAT, "strict");
P.lockPref(CAT);
try {
  check("category locked after Strict was on: can still turn off", GlyphStrict.canTurnOff);
  check("... and disable() turns it off", GlyphStrict.disable() === true);
} finally {
  P.unlockPref(CAT);
}
P.setStringPref(CAT, "standard");
// Locked to its default (false) while on: Strict is off at once, and nothing
// it set is left behind the lock.
GlyphStrict.enable();
P.lockPref(RFP);
try {
  check("resistFingerprinting locked off while on: Strict off", !GlyphStrict.enabled);
} finally {
  P.unlockPref(RFP);
}
check("... and no user value is left for when the lock goes",
      !P.prefHasUserValue(RFP) && !P.prefHasUserValue(SAVED) && str(CAT) == "standard",
      str(CAT));
// Locked on (a default of true) while on: Strict cannot be turned off.
GlyphStrict.enable();
D.setBoolPref(RFP, true);
P.lockPref(RFP);
try {
  check("resistFingerprinting locked on while on: cannot turn off",
        GlyphStrict.enabled && !GlyphStrict.canTurnOff);
} finally {
  P.unlockPref(RFP);
  D.setBoolPref(RFP, false);
  GlyphStrict.disable();
}
check("... and off once unlocked", !GlyphStrict.enabled && !P.prefHasUserValue(RFP));
// The category locked to "standard" while Strict is on, as a policy
// EnableTrackingProtection {Category: "standard", Locked: true} does
// (Policies.sys.mjs:1620-1638): Strict turns off, and the user value
// "strict" that Strict wrote behind the lock is put back too, so the user
// is not back in ETP Strict once the policy goes.
P.setStringPref(CAT, "standard");
D.setStringPref(CAT, "standard");
GlyphStrict.enable();
check("before the category lock: Strict on", GlyphStrict.enabled);
P.lockPref(CAT);
try {
  check("category locked to standard while on: Strict off", !GlyphStrict.enabled);
  check("... and nothing Strict owns is left",
        !P.prefHasUserValue(RFP) && !P.prefHasUserValue(SAVED));
} finally {
  P.unlockPref(CAT);
}
check("... and once the lock goes, the category is not Strict's 'strict'",
      str(CAT) == "standard", str(CAT));
return results;
"""


def _ready(browser, url, module):
    """Waits for ContentBlockingPrefs and the module to start. Returns
    whether the built-in module started (None with --module), or raises
    TimeoutError."""
    deadline = time.time() + 60
    while not browser.script("chrome", CATEGORY_READY):
        if time.time() > deadline:
            raise TimeoutError("Firefox's ContentBlockingPrefs did not start within 60 seconds.")
        time.sleep(0.5)
    if module:
        browser.script("chrome", MAP_MODULE_DIR, [module.parent.as_uri() + "/"])
        return None
    deadline = time.time() + 30
    started = browser.script("chrome", STARTED, [url])
    while not started and time.time() < deadline:
        time.sleep(0.5)
        started = browser.script("chrome", STARTED, [url])
    return started


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="browser executable")
    ap.add_argument("--module", help="a GlyphStrict.sys.mjs to load instead of the built-in one")
    args = ap.parse_args(argv)

    url = MODULE_URL
    module = None
    if args.module:
        module = Path(args.module).resolve()
        url = f"resource://glyph-strict-test/{module.name}"
    run = _load_run()
    results = []
    with tempfile.TemporaryDirectory(prefix="glyph-strict-") as work:
        browser = run.Browser(args.browser, work)
        profile = None
        # Three runs of one profile: the checks, then two restarts.
        for n, script in enumerate([STRICT_CHECKS, AFTER_RESTART, AFTER_SECOND_RESTART]):
            try:
                browser.start(profile=profile)
            except run.BrowserDied as e:
                print(f"The browser did not start: {e}", file=sys.stderr)
                print(browser.log_tail(), file=sys.stderr)
                browser.stop()
                return 2
            profile = browser.profile
            try:
                started = _ready(browser, url, module)
                if started is not None:
                    results.append([f"start {n + 1}: the built-in module started", bool(started), ""])
                results += browser.script("chrome", script, [url])
            except TimeoutError as e:
                print(f"FAIL: {e}")
                return 1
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




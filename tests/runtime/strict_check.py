#!/usr/bin/env python3
"""Runtime check of Glyph's Strict mode module, in a built browser.

    tests/runtime/strict_check.py --browser PATH [--module FILE]

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile, driven over Marionette by
tests/compat/run.py's Browser, and a script in its chrome context turns Strict
on and off through GlyphStrict
(patches/ui/040-strict-mode-module.patch) and reads the prefs back: the
steps of tests/runtime/strict.md, automated.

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

# The checks. Every pref name is Firefox 161.0.1's, cited in
# patches/ui/040-strict-mode-module.patch, except glyph.strict.*, Glyph's own.
STRICT_CHECKS = """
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
// One of the prefs Firefox's strict list sets ("tp").
const TP = "privacy.trackingprotection.enabled";
const OWNED = [RFP, LB, EX];
const str = n => P.getStringPref(n, "");
const withUserValue = names => names.filter(n => P.prefHasUserValue(n));

// The built-in module starts at browser-first-window-ready; init() is
// idempotent, and starts a copy loaded with --module.
GlyphStrict.init();

check("starts off", !GlyphStrict.enabled, `category ${str(CAT)}`);
check("no user value in the prefs Strict owns at start",
      !withUserValue(OWNED).length, withUserValue(OWNED));

P.setStringPref("glyph.strict.exemptedDomains", "Example.com, *.example.com");
check("exceptions are not copied while Strict is off",
      !P.prefHasUserValue(EX), str(EX));

GlyphStrict.enable();
check("enable(): Strict is on", GlyphStrict.enabled);
check("enable(): category strict", str(CAT) == "strict", str(CAT));
check("enable(): resistFingerprinting on", P.getBoolPref(RFP));
check("enable(): Firefox applied its strict list", P.getBoolPref(TP));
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
check("... and clears the prefs Strict owns",
      !withUserValue(OWNED).length, withUserValue(OWNED));

GlyphStrict.enable();
P.setStringPref(CAT, "custom");
check("Custom turns resistFingerprinting off", !P.prefHasUserValue(RFP));
GlyphStrict.disable();
check("disable() keeps a Custom category", str(CAT) == "custom", str(CAT));

// What Settings' Strict radio writes: half of Strict.
P.setStringPref(CAT, "strict");
check("ETP Strict alone reads as off", !GlyphStrict.enabled);
check("ETP Strict alone leaves resistFingerprinting off", !P.prefHasUserValue(RFP));

GlyphStrict.enable();
GlyphStrict.disable();
check("disable(): Strict is off", !GlyphStrict.enabled);
check("disable(): category standard", str(CAT) == "standard", str(CAT));
check("disable(): no user value in the prefs Strict owns",
      !withUserValue(OWNED).length, withUserValue(OWNED));
check("disable(): Firefox cleared its strict list", !P.prefHasUserValue(TP));

P.setBoolPref(RFP, true);
check("resistFingerprinting outside Strict is cleared", !P.prefHasUserValue(RFP));

// A locked pref (an administrator's policy): Strict refuses rather than
// turning on half (issue #60).
check("available with nothing locked", GlyphStrict.available);
for (const locked of [CAT, RFP]) {
  P.lockPref(locked);
  try {
    check(`${locked} locked: not available`, !GlyphStrict.available);
    check(`${locked} locked: enable() returns false`, GlyphStrict.enable() === false);
    check(`${locked} locked: nothing written`,
          !P.prefHasUserValue(RFP) && !P.prefHasUserValue(TP));
  } finally {
    P.unlockPref(locked);
  }
}
check("enable() returns true when it turns Strict on", GlyphStrict.enable() === true);
GlyphStrict.disable();

P.clearUserPref("glyph.strict.exemptedDomains");
P.clearUserPref("glyph.strict.letterboxing");
return results;
"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="browser executable")
    ap.add_argument("--module", help="a GlyphStrict.sys.mjs to load instead of the built-in one")
    args = ap.parse_args(argv)

    url = MODULE_URL
    if args.module:
        module = Path(args.module).resolve()
        url = f"resource://glyph-strict-test/{module.name}"
    run = _load_run()
    with tempfile.TemporaryDirectory(prefix="glyph-strict-") as work:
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
            started = None
            if args.module:
                browser.script("chrome", MAP_MODULE_DIR, [module.parent.as_uri() + "/"])
            else:
                deadline = time.time() + 30
                started = browser.script("chrome", STARTED, [url])
                while not started and time.time() < deadline:
                    time.sleep(0.5)
                    started = browser.script("chrome", STARTED, [url])
            results = browser.script("chrome", STRICT_CHECKS, [url])
            if started is not None:
                results.insert(0, ["the built-in module started at browser startup", bool(started), ""])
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

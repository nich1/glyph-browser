#!/usr/bin/env python3
"""Runtime check of Glyph's first-run choices module, in a built browser.

    tests/runtime/firstrun_check.py --browser PATH [--module FILE]

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile, driven over Marionette by
tests/compat/run.py's Browser, and a script in its chrome context writes the
first-run screens' input prefs, as about:welcome's SET_PREF action would, and
reads Firefox's prefs back: the steps of tests/runtime/firstrun.md, automated.
The module is GlyphFirstRun (patches/ui/070-first-run-choices-module.patch).

The profile starts with an answer left in each input pref, as if the browser
had quit part way through the screens. The built-in module runs at
browser-before-ui-startup, so by the time the check runs it has cleared the
use answer and applied the other three.

--module FILE loads that copy of GlyphFirstRun.sys.mjs instead of the one
built into the browser, to try a change to the module without a build. Its
init() is then called by the check, and does the same startup work.

Exit codes: 0 every check passed; 1 a check failed or the module is missing;
2 the browser did not start.
"""

import argparse
import importlib.util
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
MODULE_URL = "moz-src:///browser/components/protections/GlyphFirstRun.sys.mjs"
INPUT = "messaging-system-action.glyph.firstrun."

# The profile's prefs at start: one answer left in each input pref, and no
# DoH confirmation query, so that changing the provider below sends nothing
# to it (netwerk/dns/TRRService.cpp:851-853 in Firefox 162.0.1).
START_PREFS = {
    INPUT + "use": "work",
    INPUT + "dnsMode": "network",
    INPUT + "dns": "mullvad",
    INPUT + "suggest": False,
    "network.trr.confirmationNS": "skip",
}


def _load_run():
    # Reuse the compatibility test's browser driver rather than a copy of it.
    spec = importlib.util.spec_from_file_location("compat_run", ROOT / "tests" / "compat" / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# A copy of the module given with --module: chrome code loads system modules
# only from trusted schemes, so its folder is mapped to resource://glyph-firstrun-test/.
MAP_MODULE_DIR = """
const [dirUri] = arguments;
Services.io.getProtocolHandler("resource")
  .QueryInterface(Ci.nsIResProtocolHandler)
  .setSubstitution("glyph-firstrun-test", Services.io.newURI(dirUri));
"""

# The checks. Every Firefox pref name is cited in
# patches/ui/070-first-run-choices-module.patch; the
# messaging-system-action.glyph.firstrun.* inputs are Glyph's own.
CHECKS = """
const [url, builtIn] = arguments;
// Marionette waits for a returned promise; the SET_PREF step is awaited.
return (async () => {
const results = [];
function check(name, ok, detail = "") {
  results.push([name, !!ok, String(detail)]);
}
let mod;
try {
  mod = ChromeUtils.importESModule(url);
} catch (e) {
  check(`import ${url}`, false, e);
  return results;
}
const { GlyphFirstRun, PROVIDERS } = mod;
const P = Services.prefs;
const IN = "messaging-system-action.glyph.firstrun.";
const USE = IN + "use", MODE = IN + "dnsMode", DNS = IN + "dns", SUGGEST = IN + "suggest";
const INPUTS = [USE, MODE, DNS, SUGGEST];
const TRR_MODE = "network.trr.mode", URI = "network.trr.uri";
const CUSTOM_URI = "network.trr.custom_uri", SUG = "browser.search.suggest.enabled";
const OUTPUTS = [TRR_MODE, URI, CUSTOM_URI, SUG];
const user = n => P.prefHasUserValue(n);
const withUserValue = names => names.filter(user);
const resetOutputs = () => OUTPUTS.forEach(n => P.clearUserPref(n));

if (builtIn) {
  check("the built-in module started before the first window", GlyphFirstRun._initialized);
} else {
  GlyphFirstRun.init();
}

// Startup: the profile started with an answer in every input pref.
check("startup clears the use answer", !user(USE));
check("startup applies a dnsMode left from an earlier session",
      user(TRR_MODE) && P.getIntPref(TRR_MODE) == 5, P.getIntPref(TRR_MODE, -1));
check("startup applies a provider left from an earlier session",
      P.getStringPref(URI, "") == "https://dns.mullvad.net/dns-query", P.getStringPref(URI, ""));
check("startup applies suggestions left from an earlier session",
      user(SUG) && !P.getBoolPref(SUG));
check("startup leaves no input pref", !withUserValue(INPUTS).length, withUserValue(INPUTS));
resetOutputs();
// The same startup with only a use answer left, so that applying a dnsMode
// (which also clears it) cannot hide a missing startup clear.
GlyphFirstRun.uninit();
P.setStringPref(USE, "work");
GlyphFirstRun.init();
check("startup clears a use answer left on its own", !user(USE));

// The use answer: kept while it is a known value, cleared otherwise.
for (const use of ["personal", "work", "shared"]) {
  P.setStringPref(USE, use);
  check(`use "${use}" is kept for the screens' targeting`, P.getStringPref(USE, "") == use);
}
check("use writes no Firefox pref", !withUserValue(OUTPUTS).length, withUserValue(OUTPUTS));
P.setStringPref(USE, "home");
check("an unknown use is cleared", !user(USE));
P.setIntPref(USE, 1);
check("a use of the wrong type is cleared", !user(USE));

// DNS behaviour.
P.setStringPref(USE, "personal");
// Start from "network", so "always" has to change the mode.
P.setIntPref(TRR_MODE, 5);
P.setStringPref(MODE, "always");
// libpref keeps no user value equal to the default (modules/libpref/
// Preferences.cpp:937-947), so while glyph.cfg's default mode is 2 the user
// value is absent; with any other default it must be there.
const defaultMode = P.getDefaultBranch("").getIntPref(TRR_MODE, 0);
check("dnsMode always: network.trr.mode 2, a user value unless 2 is the default",
      P.getIntPref(TRR_MODE) == 2 && (defaultMode == 2 || user(TRR_MODE)),
      `mode ${P.getIntPref(TRR_MODE, -1)}, default ${defaultMode}`);
check("dnsMode is cleared once applied", !user(MODE));
check("applying dnsMode clears the use answer", !user(USE));
P.setStringPref(MODE, "network");
check("dnsMode network: network.trr.mode 5 (user value)",
      user(TRR_MODE) && P.getIntPref(TRR_MODE) == 5, P.getIntPref(TRR_MODE, -1));
P.setStringPref(MODE, "auto");
check("dnsMode auto: no user value for network.trr.mode", !user(TRR_MODE));
P.setIntPref(TRR_MODE, 5);
// An unknown dnsMode chose nothing, so the use answer stays for the screen.
P.setStringPref(USE, "work");
for (const bad of ["Always", "3", ""]) {
  P.setStringPref(MODE, bad);
  check(`dnsMode "${bad}" changes nothing and is cleared`,
        P.getIntPref(TRR_MODE) == 5 && !user(MODE));
  check(`dnsMode "${bad}" leaves the use answer`,
        P.getStringPref(USE, "") == "work", P.getStringPref(USE, ""));
}
P.setIntPref(MODE, 3);
check("a dnsMode of the wrong type changes nothing and is cleared",
      P.getIntPref(TRR_MODE) == 5 && !user(MODE));
check("a dnsMode of the wrong type leaves the use answer",
      P.getStringPref(USE, "") == "work", P.getStringPref(USE, ""));
P.clearUserPref(USE);
resetOutputs();

// Provider.
for (const p of PROVIDERS.filter(p => p.id != "quad9")) {
  P.setStringPref(DNS, p.id);
  // Settings' menu shows "Custom" whenever network.trr.uri equals
  // network.trr.custom_uri (config/privacy.mjs:3705-3717), so only
  // network.trr.uri is written.
  check(`dns ${p.id}: network.trr.uri set to ${p.uri}, network.trr.custom_uri not written`,
        P.getStringPref(URI) == p.uri && !user(CUSTOM_URI),
        `${P.getStringPref(URI)} ${user(CUSTOM_URI)}`);
  check(`dns ${p.id}: input cleared`, !user(DNS));
}
P.setStringPref(DNS, "quad9");
check("dns quad9: network.trr.uri back to Glyph's default",
      !user(URI) && !user(CUSTOM_URI));
P.setStringPref(CUSTOM_URI, "https://dns.example.invalid/dns-query");
P.setStringPref(DNS, "cloudflare");
check("dns cloudflare: a custom address in network.trr.custom_uri is kept",
      P.getStringPref(URI) == "https://cloudflare-dns.com/dns-query" &&
      P.getStringPref(CUSTOM_URI) == "https://dns.example.invalid/dns-query");
P.clearUserPref(CUSTOM_URI);
P.setStringPref(DNS, "mullvad");
for (const value of ["custom", "Quad9", "https://evil.example/dns-query", ""]) {
  P.setStringPref(DNS, value);
  check(`dns "${value}" writes nothing and is cleared`,
        P.getStringPref(URI) == "https://dns.mullvad.net/dns-query" && !user(DNS));
}
P.setBoolPref(DNS, true);
check("a dns of the wrong type writes nothing and is cleared",
      P.getStringPref(URI) == "https://dns.mullvad.net/dns-query" && !user(DNS));
check("providerForURI finds a provider",
      GlyphFirstRun.providerForURI("https://cloudflare-dns.com/dns-query")?.id == "cloudflare");
check("providerForURI returns null for another URL",
      GlyphFirstRun.providerForURI("https://example.com/dns-query") === null);
resetOutputs();

// A profile from before Settings listed the providers: the module wrote the
// provider to network.trr.custom_uri too. _showProviderByName, run by init,
// clears that copy and nothing else.
const MULLVAD = "https://dns.mullvad.net/dns-query", OTHER = "https://dns.example.invalid/dns-query";
P.setStringPref(URI, MULLVAD);
P.setStringPref(CUSTOM_URI, MULLVAD);
GlyphFirstRun._showProviderByName();
check("an old first-run provider in network.trr.custom_uri is cleared, network.trr.uri kept",
      !user(CUSTOM_URI) && P.getStringPref(URI) == MULLVAD);
P.setStringPref(URI, OTHER);
P.setStringPref(CUSTOM_URI, OTHER);
GlyphFirstRun._showProviderByName();
check("a custom address is kept in both prefs",
      P.getStringPref(URI) == OTHER && P.getStringPref(CUSTOM_URI) == OTHER);
P.setStringPref(URI, "https://cloudflare-dns.com/dns-query");
P.setStringPref(CUSTOM_URI, MULLVAD);
GlyphFirstRun._showProviderByName();
check("a listed provider in network.trr.custom_uri that is not the one in use is kept",
      P.getStringPref(CUSTOM_URI) == MULLVAD);
// A locked pref reads its default (modules/libpref/Preferences.cpp:1290), so
// each is locked at Mullvad's address, the value that would let the clear
// through if the module did not check the lock.
const D = P.getDefaultBranch("");
for (const locked of [CUSTOM_URI, URI]) {
  const before = D.getStringPref(locked, "");
  P.setStringPref(URI, MULLVAD);
  P.setStringPref(CUSTOM_URI, MULLVAD);
  D.setStringPref(locked, MULLVAD);
  P.lockPref(locked);
  GlyphFirstRun._showProviderByName();
  P.unlockPref(locked);
  D.setStringPref(locked, before);
  check(`with ${locked} locked, network.trr.custom_uri is left alone`,
        user(CUSTOM_URI) && P.getStringPref(CUSTOM_URI) == MULLVAD);
}
resetOutputs();

// Search suggestions.
P.setBoolPref(SUGGEST, false);
check("suggest false: browser.search.suggest.enabled false (user value)",
      user(SUG) && !P.getBoolPref(SUG));
check("suggest is cleared once applied", !user(SUGGEST));
P.setBoolPref(SUGGEST, true);
check("suggest true: no user value, so the default (true) applies",
      !user(SUG) && P.getBoolPref(SUG));
P.setBoolPref(SUG, false);
for (const [kind, set] of [["string", () => P.setStringPref(SUGGEST, "true")],
                           ["int", () => P.setIntPref(SUGGEST, 1)]]) {
  set();
  check(`a suggest of type ${kind} changes nothing and is cleared`,
        user(SUG) && !P.getBoolPref(SUG) && !user(SUGGEST));
}
resetOutputs();

// What about:welcome's SET_PREF writes, through Firefox's own code
// (toolkit/components/messaging-system/lib/SpecialMessageActions.sys.mjs).
const { SpecialMessageActions } = ChromeUtils.importESModule(
  "resource://messaging-system/lib/SpecialMessageActions.sys.mjs");
const win = Services.wm.getMostRecentWindow("navigator:browser");
await SpecialMessageActions.handleAction(
  { type: "SET_PREF", data: { pref: { name: "glyph.firstrun.dnsMode", value: "network" } } }, win.gBrowser.selectedBrowser);
check("SET_PREF's namespaced write is applied", user(TRR_MODE) && P.getIntPref(TRR_MODE) == 5);
check("... and its input cleared", !user(MODE));
resetOutputs();

check("nothing left in any input pref", !withUserValue(INPUTS).length, withUserValue(INPUTS));
return results;
})();
"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="browser executable")
    ap.add_argument("--module", help="a GlyphFirstRun.sys.mjs to load instead of the built-in one")
    args = ap.parse_args(argv)

    url = MODULE_URL
    if args.module:
        module = Path(args.module).resolve()
        url = f"resource://glyph-firstrun-test/{module.name}"
    run = _load_run()
    with tempfile.TemporaryDirectory(prefix="glyph-firstrun-") as work:
        browser = run.Browser(args.browser, work)
        try:
            browser.start(prefs=START_PREFS)
        except run.BrowserDied as e:
            print(f"The browser did not start: {e}", file=sys.stderr)
            print(browser.log_tail(), file=sys.stderr)
            browser.stop()
            return 2
        try:
            if args.module:
                browser.script("chrome", MAP_MODULE_DIR, [module.parent.as_uri() + "/"])
            results = browser.script("chrome", CHECKS, [url, not args.module])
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

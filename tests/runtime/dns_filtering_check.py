#!/usr/bin/env python3
"""Runtime check of Glyph's filtering-network detection and the DNS choice record.

    tests/runtime/dns_filtering_check.py --browser PATH

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless, driven over Marionette by tests/compat/run.py's Browser, and
scripts in its chrome context read and drive two modules:
GlyphDnsFiltering (patches/ui/140-dns-filtering-detection.patch) and
GlyphFirstRun (patches/ui/070-first-run-choices-module.patch). It checks:

- Glyph's defaults: network.trr.mode has no Glyph default (0), and
  doh-rollout.mode is 2 on a new profile before any check;
- the checks the module counts are exactly the ones docs/DECISIONS.md names
  (canary, Google and YouTube SafeSearch, Zscaler, parental controls,
  enterprise policy, VPN, DNS proxy, NRPT);
- doh-rollout.disable-heuristics is true, so Firefox's DoHController runs no
  check, and Glyph's detection still runs with it set;
- detection drives the mode, with the checks' result mocked (no network
  needed): each named check answering "disable_doh" alone makes the default
  of doh-rollout.mode 0, the resolver's mode 0 without a restart and the
  stored result true; the ignored keys and "policy_without_doh" do not; all
  passing makes it 2 again and stores false. doh-rollout.mode never gets a
  user value;
- detection runs only while network.trr.mode is 0: with a user value of 2 a
  network change runs no check, and clearing it starts one;
- the first-run screen's "Always" records glyph.dns.firstRunChoice and keeps
  network.trr.mode 2 as a user value, which a filtering result cannot
  override, and which survives a restart; a later change of network.trr.mode
  to another behaviour clears the record; a locked network.trr.mode is left
  alone;
- profiles started once from a prefs.js: one with the record "always" and
  no user value (what "Always" leaves when a default changes under it) gets
  network.trr.mode 2 back before the startup check, so no run starts (the
  module's count of runs started, not a finished run, so it does not depend
  on timing); one
  with no record and no user value (a profile from before this change: no
  earlier build wrote the record, so its "Always" cannot be told from the
  default) keeps the default and is detected; one with the network's DNS
  (5) keeps it and runs no check; a record contradicted by a user value is
  dropped; a leftover user value of doh-rollout.mode is cleared at init;
- the stored result is used at startup: a profile that stored true starts
  with doh-rollout.mode 0 before its check, one that stored false with 2.

A build without patches/ui/140-dns-filtering-detection.patch fails the
first check: GlyphDnsFiltering cannot be imported. Stock Firefox 161.0.1
fails too (no Glyph modules).

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

FILTERING_MODULE = "moz-src:///browser/components/protections/GlyphDnsFiltering.sys.mjs"
FIRSTRUN_MODULE = "moz-src:///browser/components/protections/GlyphFirstRun.sys.mjs"
TRR_MODE = "network.trr.mode"
ROLLOUT_MODE = "doh-rollout.mode"
STORED = "glyph.dns.filteringNetwork"
CHOICE = "glyph.dns.firstRunChoice"

# docs/DECISIONS.md (Privacy, DNS): the checks that count.
NAMED_CHECKS = ["browserParent", "canary", "google", "nrpt", "policy", "proxy", "vpn", "youtube",
                "zscalerCanary"]

# No DoH confirmation query, so the provider is not contacted when the mode
# turns encrypted (netwerk/dns/TRRService.cpp:851-853 in Firefox 161.0.1).
START_PREFS = {"network.trr.confirmationNS": "skip"}


def _load_run():
    # Reuse the compatibility test's browser driver rather than a copy of it.
    spec = importlib.util.spec_from_file_location("compat_run", ROOT / "tests" / "compat" / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _async(body):
    # ExecuteScript waits for the promise an async body returns.
    return "return (async () => {" + body + "})();"


PRELUDE = f"""
const {{ GlyphDnsFiltering, FILTERING_CHECKS }} = ChromeUtils.importESModule({json.dumps(FILTERING_MODULE)});
const {{ GlyphFirstRun }} = ChromeUtils.importESModule({json.dumps(FIRSTRUN_MODULE)});
const P = Services.prefs;
const D = P.getDefaultBranch("");
const pref = n => {{
  const t = P.getPrefType(n);
  const value = t == P.PREF_INT ? P.getIntPref(n) : t == P.PREF_BOOL ? P.getBoolPref(n)
    : t == P.PREF_STRING ? P.getStringPref(n) : null;
  let def = null;
  try {{ def = D.getIntPref(n); }} catch (e) {{}}
  return {{ user: P.prefHasUserValue(n), value, def, locked: P.prefIsLocked(n) }};
}};
const sleep = ms => new Promise(r => setTimeout(r, ms));
const {{ setTimeout }} = ChromeUtils.importESModule("resource://gre/modules/Timer.sys.mjs");
const pass = () => Object.fromEntries(
  [...FILTERING_CHECKS, "privateDns", "steeredProvider"].map(k => [k, "enable_doh"]));
let calls = 0;
const mock = over => {{ GlyphDnsFiltering.checks = async () => {{ calls++; return {{ ...pass(), ...over }}; }}; }};
const state = () => ({{
  trrMode: pref({json.dumps(TRR_MODE)}), rollout: pref({json.dumps(ROLLOUT_MODE)}),
  stored: pref({json.dumps(STORED)}), choice: pref({json.dumps(CHOICE)}),
  resolverMode: Services.dns.currentTrrMode, active: GlyphDnsFiltering._active,
  startup: GlyphDnsFiltering.startup, lastRun: GlyphDnsFiltering.lastRun,
  runsStarted: GlyphDnsFiltering.runsStarted,
  disableHeuristics: {{ user: P.prefHasUserValue("doh-rollout.disable-heuristics"),
    value: P.getBoolPref("doh-rollout.disable-heuristics", false) }},
}});
"""

STARTUP = _async(PRELUDE + """
await GlyphDnsFiltering.whenIdle();
const s = state();
s.checkNames = FILTERING_CHECKS;
s.lastRun = GlyphDnsFiltering.lastRun;
return s;
""")

# Each check alone, mocked: what the module decides, what it stores, and the
# resolver's mode afterwards.
MOCKED = _async(PRELUDE + """
await GlyphDnsFiltering.whenIdle();
const out = [];
const one = async (label, over) => {
  mock(over);
  const filtering = await GlyphDnsFiltering.run("test");
  out.push({ label, filtering, ...state() });
};
for (const name of [...FILTERING_CHECKS, "privateDns", "steeredProvider"]) {
  await one(name, { [name]: "disable_doh" });
  await one("pass after " + name, {});
}
await one("policy_without_doh", { policy: "policy_without_doh" });
return out;
""")

# Detection runs only while network.trr.mode is 0.
GATED = _async(PRELUDE + """
mock({});
P.setIntPref("network.trr.mode", 2);
const off = { active: GlyphDnsFiltering._active };
calls = 0;
Services.obs.notifyObservers(null, "network:link-status-changed", "changed");
await sleep(2500);
off.calls = calls;
P.clearUserPref("network.trr.mode");
const on = { active: GlyphDnsFiltering._active };
const deadline = Date.now() + 20000;
while (!calls && Date.now() < deadline) {
  await sleep(250);
}
await GlyphDnsFiltering.whenIdle();
on.calls = calls;
return { off, on };
""")

# The first-run screen's three DNS choices, as SET_PREF writes them.
CHOOSE = _async(PRELUDE + """
const [value] = arguments;
P.setStringPref("messaging-system-action.glyph.firstrun.dnsMode", value);
await sleep(100);
return state();
""")

ALWAYS_THEN_FILTERING = _async(PRELUDE + """
mock({ canary: "disable_doh" });
const filtering = await GlyphDnsFiltering.run("test");
return { filtering, ...state() };
""")

SET_MODE = _async(PRELUDE + """
const [value] = arguments;
if (value === null) { P.clearUserPref("network.trr.mode"); } else { P.setIntPref("network.trr.mode", value); }
await sleep(100);
return state();
""")

# A locked network.trr.mode (at 0, not the recorded 2) is not changed by the
# record at startup; GlyphFirstRun's startup step is run again to see it.
LOCKED = _async(PRELUDE + """
P.clearUserPref("network.trr.mode");
P.lockPref("network.trr.mode");
P.setStringPref("glyph.dns.firstRunChoice", "always");
GlyphFirstRun._keepDnsChoice();
const s = state();
P.unlockPref("network.trr.mode");
return s;
""")

STATE = _async(PRELUDE + "return state();")


def prefs_js(prefs):
    return "".join(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in prefs.items())


class Check:
    def __init__(self, results):
        self.results = results

    def check(self, name, ok, detail=""):
        self.results.append((name, bool(ok), "" if ok else detail))
        return ok


def run_checks(c, browser, run):
    def script(body, *args):
        value = browser.script("chrome", body, list(args))
        if value is None:
            raise RuntimeError("a chrome script returned nothing")
        return value

    # 1. A new profile.
    browser.start(prefs=START_PREFS)
    s = script(STARTUP)
    c.check("new profile: network.trr.mode has no user value and reads 0",
            not s["trrMode"]["user"] and s["trrMode"]["value"] == 0, s["trrMode"])
    c.check("new profile: no stored result, doh-rollout.mode 2 until the first check",
            s["startup"] == {"stored": None, "rolloutMode": 2}, s["startup"])
    c.check("the module counts exactly the checks docs/DECISIONS.md names",
            sorted(s["checkNames"]) == NAMED_CHECKS, s["checkNames"])
    c.check("doh-rollout.disable-heuristics is true (glyph.cfg), so Firefox's DoHController runs no check",
            s["disableHeuristics"]["value"] is True, s["disableHeuristics"])
    c.check("with it set, Glyph's detection still runs: active, and the startup run started",
            s["active"] is True and s["runsStarted"] >= 1, (s["active"], s["runsStarted"]))
    c.check("doh-rollout.mode has no user value after the startup run", not s["rollout"]["user"], s["rollout"])

    rows = script(MOCKED)
    for r in rows:
        label = r["label"]
        name = label.replace("pass after ", "")
        counts = name in NAMED_CHECKS
        if label.startswith("pass after"):
            ok = (r["filtering"] is False and r["rollout"]["value"] == 2 and r["rollout"]["def"] == 2
                  and r["resolverMode"] == 2 and r["stored"]["user"] and r["stored"]["value"] is False)
            c.check(f"mocked: all passing after {name}: doh-rollout.mode 2, resolver 2, stored false", ok, r)
        elif counts:
            ok = (r["filtering"] is True and r["rollout"]["value"] == 0 and r["rollout"]["def"] == 0
                  and not r["rollout"]["user"] and r["resolverMode"] == 0
                  and r["stored"]["user"] and r["stored"]["value"] is True)
            c.check(f"mocked: {name} trips: doh-rollout.mode 0 (default branch), resolver 0, stored true", ok, r)
        else:
            ok = r["filtering"] is False and r["rollout"]["value"] == 2 and r["resolverMode"] == 2
            c.check(f"mocked: {name} does not count", ok, r)

    g = script(GATED)
    c.check("network.trr.mode 2: detection stops and a network change runs no check",
            g["off"]["active"] is False and g["off"]["calls"] == 0, g["off"])
    c.check("network.trr.mode cleared: detection starts and checks",
            g["on"]["active"] is True and g["on"]["calls"] >= 1, g["on"])

    a = script(CHOOSE, "always")
    c.check("\"Always\": network.trr.mode 2 as a user value, recorded, resolver 2, no detection",
            a["trrMode"]["user"] and a["trrMode"]["value"] == 2 and a["choice"]["value"] == "always"
            and a["resolverMode"] == 2 and a["active"] is False, a)
    f = script(ALWAYS_THEN_FILTERING)
    c.check("\"Always\": a filtering result does not change the resolver's mode",
            f["filtering"] is True and f["resolverMode"] == 2 and f["trrMode"]["value"] == 2, f)
    n = script(CHOOSE, "network")
    c.check("\"Use the network's DNS\": network.trr.mode 5, recorded",
            n["trrMode"]["value"] == 5 and n["trrMode"]["user"] and n["choice"]["value"] == "network", n)
    u = script(CHOOSE, "auto")
    c.check("\"Encrypted, except on networks that filter\": no user value, recorded, detection on",
            not u["trrMode"]["user"] and u["choice"]["value"] == "auto" and u["active"] is True, u)
    x = script(SET_MODE, 2)
    c.check("a later change in Settings to another behaviour clears the record",
            not x["choice"]["user"] and x["trrMode"]["value"] == 2, x)
    lk = script(LOCKED)
    c.check("a locked network.trr.mode is not changed by the record",
            lk["trrMode"]["value"] == 0 and not lk["trrMode"]["user"] and lk["choice"]["value"] == "always", lk)

    # Choose "Always" again and restart the same profile.
    script(SET_MODE, None)
    script(CHOOSE, "always")
    profile = browser.profile
    browser.stop()
    browser.start(prefs=START_PREFS, profile=profile)
    r = script(STATE)
    c.check("restart: \"Always\" survives: network.trr.mode 2 (user value), recorded, resolver 2",
            r["trrMode"]["user"] and r["trrMode"]["value"] == 2 and r["choice"]["value"] == "always"
            and r["resolverMode"] == 2 and r["active"] is False, r)
    browser.stop()

    # 2. Profiles as earlier builds left them, and stored results.
    cases = [
        ("record \"always\" with no user value (a default changed under it): mode 2 restored, no check sent",
         {CHOICE: "always"},
         lambda r: r["trrMode"]["user"] and r["trrMode"]["value"] == 2 and r["choice"]["value"] == "always"
         and r["resolverMode"] == 2 and r["active"] is False and r["runsStarted"] == 0),
        ("pre-change, nothing recorded and no user value: the default, detection on",
         {},
         lambda r: not r["trrMode"]["user"] and r["trrMode"]["value"] == 0 and not r["choice"]["user"]
         and r["active"] is True),
        ("pre-change network's DNS: 5 kept, no detection",
         {TRR_MODE: 5},
         lambda r: r["trrMode"]["value"] == 5 and r["active"] is False and r["runsStarted"] == 0),
        ("a record a user value contradicts is dropped",
         {CHOICE: "always", TRR_MODE: 5},
         lambda r: r["trrMode"]["value"] == 5 and not r["choice"]["user"]),
        ("a leftover user value of doh-rollout.mode is cleared at init",
         {ROLLOUT_MODE: 0},
         lambda r: not r["rollout"]["user"] and r["startup"] == {"stored": None, "rolloutMode": 2}),
        ("stored yes: doh-rollout.mode 0 at startup, before the check",
         {STORED: True},
         lambda r: r["startup"] == {"stored": True, "rolloutMode": 0}),
        ("stored no: doh-rollout.mode 2 at startup",
         {STORED: False},
         lambda r: r["startup"] == {"stored": False, "rolloutMode": 2}),
    ]
    for i, (name, prefs, judge) in enumerate(cases):
        profile = Path(browser.work) / f"earlier-{i}"
        profile.mkdir()
        (profile / "prefs.js").write_text(
            prefs_js({"trailhead.firstrun.didSeeAboutWelcome": True, **prefs}))
        browser.start(prefs=START_PREFS, profile=profile)
        try:
            r = script(STATE)
            c.check(name, judge(r), r)
        finally:
            browser.stop()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="browser executable")
    args = ap.parse_args(argv)

    run = _load_run()
    results = []
    with tempfile.TemporaryDirectory(prefix="glyph-dns-filtering-") as work:
        browser = run.Browser(args.browser, work)
        c = Check(results)
        try:
            run_checks(c, browser, run)
        except run.BrowserDied as e:
            print(f"The browser did not start or stopped: {e}", file=sys.stderr)
            print(browser.log_tail(), file=sys.stderr)
            browser.stop()
            return 2
        except RuntimeError as e:
            c.check("the check ran to the end", False, e)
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

#!/usr/bin/env python3
"""Runtime check: the refusing-proxy harness catches a request that leaves.

    tests/runtime/network_guard_check.py --browser PATH

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile and Glyph's own settings, driven over
Marionette by tests/compat/run.py's Browser, behind the refusing proxy of
tests/runtime/newtab_network_check.py with its prefs (proxy_prefs) and its
observers (WATCH). Every check that says nothing leaves the machine uses that
harness; this check proves the harness can tell when something does. It
makes, in one session:

1. A Remote Settings request (Utils.fetch of the server's root,
   services/settings/Utils.sys.mjs:249), as the harness runs it. The proxy
   refuses it, and Remote Settings must not retry it without the proxy: the
   proxy records its host and the stop observer sees no channel leave.
2. The same request with network.proxy.allow_bypass true for its duration,
   as the harness ran before issue #115. Glyph locks the pref false
   (settings/glyph.cfg, issue #118), so the step unlocks it first and locks
   it again after; a locked pref reads its locked value whatever is set
   (modules/libpref/Preferences.cpp:1291). Remote Settings retries the
   request without the proxy (Utils.sys.mjs:249-267), the way it reached
   Mozilla's servers in #113's CI runs, and the stop observer must catch that
   retry. network.http.connection-timeout is 5 seconds for the call, as in
   step 3: where the guard drops the retry's packets instead of refusing
   them (pf on test-macos.yml's Intel runner), the step ran past
   Marionette's 30-second script timeout with Firefox's default of 90
   seconds (modules/libpref/init/all.js:1192; run 50657510201).
3. A request made without the proxy on purpose: network.proxy.type 0 for its
   duration, a fetch of http://192.0.2.1/ (an address for documentation,
   RFC 5737, routed nowhere), with network.http.connection-timeout at 5
   seconds (modules/libpref/init/all.js:1192) so it ends quickly where
   nothing refuses it. The stop observer must catch it.

On Linux CI it runs under scripts/ci/net_guard.py with --expect-dst 192.0.2.1
and --expect-dns firefox.settings.services.mozilla.com: the guard must also
see the packet of step 3 and the lookup of step 2, refuse both, and see
nothing else leave. The check fails if any step does not do what it must.

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import importlib.util
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
TARGET = "http://192.0.2.1/"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Remote Settings' fetch of its server's root, with allow_bypass set for the
# call's duration when asked, unlocked for it if locked, and a 5-second
# connection timeout (step 2 in the docstring says why). Returns the address
# and the error, if any.
RS_FETCH = r"""
return (async () => {
const { Utils } = ChromeUtils.importESModule("resource://services-settings/Utils.sys.mjs");
const P = Services.prefs;
const name = "network.proxy.allow_bypass";
const url = Utils.SERVER_URL + "/";
const allow = arguments[0];
const locked = P.prefIsLocked(name);
if (locked) {
  P.unlockPref(name);
}
// Read after unlocking: a locked pref reads its default, not its user value
// (modules/libpref/Preferences.cpp:1291).
const before = P.getBoolPref(name);
const hadUserValue = P.prefHasUserValue(name);
P.setBoolPref(name, allow);
let error = null, status = null, timeout = null;
try {
  timeout = P.getIntPref("network.http.connection-timeout");
  P.setIntPref("network.http.connection-timeout", 5);
  status = (await Utils.fetch(url)).status;
} catch (e) {
  error = String(e);
} finally {
  // Put back what was there: the user value, or none. Setting a user value
  // equal to the default clears it instead (modules/libpref/Preferences.cpp:
  // 940-947), so a harness value of false over Glyph's locked false comes back
  // as no user value, which reads the same.
  if (hadUserValue) {
    P.setBoolPref(name, before);
  } else {
    P.clearUserPref(name);
  }
  if (locked) {
    P.lockPref(name);
  }
  if (timeout !== null) {
    P.setIntPref("network.http.connection-timeout", timeout);
  }
}
return { url, status, error, before, hadUserValue, userValueAfter: P.prefHasUserValue(name), locked,
         relocked: P.prefIsLocked(name) };
})();
"""

# A fetch with no proxy at all, for its duration.
DIRECT_FETCH = r"""
return (async () => {
const P = Services.prefs;
const type = P.getIntPref("network.proxy.type");
const timeout = P.getIntPref("network.http.connection-timeout");
P.setIntPref("network.proxy.type", 0);
P.setIntPref("network.http.connection-timeout", 5);
let error = null, status = null;
try {
  status = (await fetch(arguments[0], { cache: "no-store" })).status;
} catch (e) {
  error = String(e);
} finally {
  P.setIntPref("network.proxy.type", type);
  P.setIntPref("network.http.connection-timeout", timeout);
}
return { status, error, type: P.getIntPref("network.proxy.type") };
})();
"""

DIRECT = "return window.__glyphDirect || [];"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="browser executable")
    args = ap.parse_args(argv)

    run = _load("compat_run", ROOT / "tests" / "compat" / "run.py")
    net = _load("newtab_network_check", HERE / "newtab_network_check.py")
    results = []

    def check(name, ok, detail=""):
        results.append((name, bool(ok), "" if ok else detail))

    proxy = net.RefusingProxy()
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    prefs = {"remote.prefs.recommended": False, **net.proxy_prefs(proxy.server_address[1])}
    with tempfile.TemporaryDirectory(prefix="glyph-net-guard-") as work:
        browser = run.Browser(args.browser, Path(work) / "profile")
        try:
            browser.start(prefs=prefs)
        except run.BrowserDied as e:
            print(f"The browser did not start: {e}", file=sys.stderr)
            print(browser.log_tail(), file=sys.stderr)
            browser.stop()
            proxy.shutdown()
            return 2
        try:
            browser.script("chrome", net.WATCH)
            check("the profile sets network.proxy.allow_bypass false",
                  browser.script("chrome", 'return Services.prefs.getBoolPref("network.proxy.allow_bypass");')
                  is False)

            def step(script, arg):
                p0 = len(proxy.seen)
                d0 = len(browser.script("chrome", DIRECT))
                got = browser.script("chrome", script, [arg])
                time.sleep(2)
                return got, {h for _, _, h, _ in proxy.seen[p0:]}, browser.script("chrome", DIRECT)[d0:]

            # 1. Remote Settings as the harness runs it.
            got, hosts, direct = step(RS_FETCH, False)
            host = urlsplit(got["url"]).hostname
            print(f"1. Remote Settings' fetch of {got['url']}: {got}; proxy saw {sorted(hosts)}; "
                  f"stopped without a proxy: {direct}")
            check("1. Remote Settings' request reaches the proxy", host in hosts, sorted(hosts))
            check("1. ... is refused there", got["error"] is not None, got)
            check("1. ... and is not retried without the proxy", not direct, direct)

            # 2. The same with allow_bypass true, as before #115.
            got, hosts, direct = step(RS_FETCH, True)
            print(f"2. The same with network.proxy.allow_bypass true: {got}; proxy saw {sorted(hosts)}; "
                  f"stopped without a proxy: {direct}")
            caught = [d for d in direct if d["left"] and urlsplit(d["url"]).hostname == host]
            check("2. with network.proxy.allow_bypass true, Remote Settings retries without the proxy, "
                  "and the stop observer catches it", caught, direct)
            check("2. ... and the pref is false again afterwards, locked again if it was, and left with no "
                  "user value it did not have",
                  browser.script("chrome", 'return Services.prefs.getBoolPref("network.proxy.allow_bypass");')
                  is False and got["relocked"] == got["locked"] and (got["hadUserValue"] or not got["userValueAfter"]),
                  got)

            # 3. A request without the proxy, on purpose.
            got, hosts, direct = step(DIRECT_FETCH, TARGET)
            print(f"3. A fetch of {TARGET} with no proxy: {got}; stopped without a proxy: {direct}")
            caught = [d for d in direct if d["left"] and d["url"] == TARGET]
            check(f"3. a request to {TARGET} without the proxy is caught by the stop observer", caught, direct)
            check("3. ... and the proxy is back on afterwards", got["type"] == 1, got)
            check("3. ... and it did not go through the proxy", "192.0.2.1" not in hosts, sorted(hosts))
        except RuntimeError as e:
            check("the check ran to the end", False, e)
        finally:
            browser.stop()
            proxy.shutdown()

    failed = 0
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}: {name}" + (f" ({detail})" if detail else ""))
        failed += not ok
    print(f"{len(results) - failed} of {len(results)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

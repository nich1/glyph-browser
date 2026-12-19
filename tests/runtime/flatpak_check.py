#!/usr/bin/env python3
"""Runtime check: Glyph's own updater is off in the Flatpak, and only there.

    tests/runtime/flatpak_check.py --browser PATH --work DIR
        --updates on|off --packaged yes|no --policy yes|no [--flatpak]
    tests/runtime/flatpak_check.py selftest

PATH starts the browser: a build's glyph, or (with --flatpak) a wrapper
that runs the installed Flatpak, `flatpak run --filesystem=DIR
io.github.nich1.Glyph "$@"` (flatpak.yml writes it). DIR must exist and be
where the Flatpak can read and write: the profile and the local page go
there. The browser starts headless with a fresh profile in DIR and Glyph's
own settings, driven over Marionette by tests/compat/run.py's Browser, with
every request sent to the refusing proxy of
tests/runtime/newtab_network_check.py, which records the host.

The check reads, in the browser's chrome context:
- Services.sysinfo isPackagedApp, which must be --packaged (Firefox sets it
  inside a Flatpak, or when is-packaged-app sits in the program's folder,
  xpcom/base/nsSystemInfo.cpp:1759-1761);
- whether the DisableAppUpdate policy is in force (the appUpdate feature
  disallowed, browser/components/enterprisepolicies/Policies.sys.mjs:
  1133-1139), which must be --policy;
- the update service's `disabled`, which must be true unless --updates on
  (toolkit/mozapps/update/UpdateServiceStub.sys.mjs:210-216).

Then it asks for an update the two ways Firefox does: the background
check, as the update timer starts it (the update service's notify,
UpdateService.sys.mjs:3555-3556), and the About window's check
(AppUpdater.check, AppUpdater.sys.mjs:227-310). With --updates off, neither
may reach the update feed's host (Services.appinfo.updateURL, the
[AppUpdate] URL, patches/updater/010-update-url.patch) in 20 seconds, nor
may anything else in the session, and the About window must end with "no
updater" when --packaged yes, or "disabled by policy" otherwise
(AppUpdater.sys.mjs:253-268). The proxy must have seen some of the
session's traffic, so a browser that went round it cannot pass. With --updates on (the plain tarball, the
control that shows this check can fail), the feed's host must be asked.

With --flatpak it also checks that it runs inside a Flatpak (/.flatpak-info
exists), that a local page in DIR loads, that the profile was created
(times.json, written when a profile is first used), and that the browser
quits when Marionette asks it to (exit status 0, not killed).

Test-only prefs, in the profile: app.update.disabledForTesting false, since
Marionette's recommended prefs set it to true and the update service is
then disabled whatever the build (UpdateServiceStub.sys.mjs:198-216);
remote.prefs.recommended false, as the other network checks set it;
app.update.lastUpdateTime.background-update-timer the time of the start, so
the update timer's own check is not due during the test
(toolkit/components/timermanager/UpdateTimerManager.sys.mjs:201-207); and
the proxy prefs of newtab_network_check.py. None of them turns the updater
off: the control run (--updates on) runs with the same prefs.

`selftest` runs the --updates off verdict on made-up proxy records: it must
fail with no traffic, with a request to the feed, or with a short watch.

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import importlib.util
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

STATE = """
const aus = Cc["@mozilla.org/updates/update-service;1"].getService(Ci.nsIApplicationUpdateService);
return (async () => ({
  packaged: Services.sysinfo.getProperty("isPackagedApp"),
  policyBlocks: !Services.policies.isAllowed("appUpdate"),
  disabled: aus.disabled,
  updateURL: Services.appinfo.updateURL,
  flatpakInfo: await IOUtils.exists("/.flatpak-info"),
}))();
"""

BACKGROUND = """
Cc["@mozilla.org/updates/update-service;1"].getService(Ci.nsITimerCallback).notify(null);
return true;
"""

ABOUT = """
const { AppUpdater } = ChromeUtils.importESModule("resource://gre/modules/AppUpdater.sys.mjs");
const au = new AppUpdater();
const names = Object.fromEntries(Object.entries(AppUpdater.STATUS).map(([k, v]) => [v, k]));
return (async () => {
  const done = au.check().then(() => "finished", e => "threw " + e);
  const how = await Promise.race([done, new Promise(r => setTimeout(() => r("still running"), 20000))]);
  const status = names[au.status] || String(au.status);
  au.stop();
  return { how, status };
})();
"""

PAGE = "<!doctype html><title>Glyph Flatpak smoke test</title><p id=ok>loaded</p>"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Check:
    def __init__(self):
        self.results = []

    def __call__(self, name, ok, detail=""):
        self.results.append((name, bool(ok), detail))


def feed_requests(proxy, host):
    with proxy.lock:
        return [s for s in proxy.seen if s[2] == host]


def hosts(seen):
    return "hosts asked: " + ", ".join(sorted({s[2] for s in seen}))


def judge_off(check, seen, host, waited):
    """With updates off: the watch lasted 20 s, the browser's requests did
    reach the proxy (so none could have gone round it unseen), and none of
    them was to the update feed's host. seen is the proxy's (t, method,
    host, target) list."""
    check("watched for an update request for 20 seconds", waited >= 20, f"{waited:.1f} s")
    check("the proxy saw the browser's traffic", seen, f"{len(seen)} requests")
    check(f"no request to the update feed's host {host}", host and not [s for s in seen if s[2] == host], hosts(seen))


def selftest():
    host = "nich1.github.io"
    other = (0.3, "CONNECT", "dns.quad9.net", "dns.quad9.net:443")
    feed = (1.0, "CONNECT", host, host + ":443")
    cases = [
        ("traffic, none to the feed", [other], 20.0, True),
        ("no traffic at all", [], 20.0, False),
        ("a request to the feed", [other, feed], 20.0, False),
        ("watched too short", [other], 19.0, False),
        ("no feed host known", [other], 20.0, False, ""),
    ]
    failed = 0
    for name, seen, waited, want, *h in cases:
        check = Check()
        judge_off(check, seen, h[0] if h else host, waited)
        got = all(ok for _, ok, _ in check.results)
        print(f"{'ok  ' if got == want else 'FAIL'} {name}: {'passes' if got else 'fails'}")
        failed += got != want
    print("flatpak_check.py selftest: " + ("all passed" if not failed else f"{failed} failed"))
    return 1 if failed else 0


def run_checks(run, net, args, check):
    work = Path(args.work).resolve()
    proxy = net.RefusingProxy()
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    prefs = {
        "remote.prefs.recommended": False,
        "app.update.disabledForTesting": False,
        "app.update.lastUpdateTime.background-update-timer": int(time.time()),
        **net.proxy_prefs(proxy.server_address[1]),
    }
    browser = run.Browser(args.browser, work / "session")
    try:
        browser.start(prefs=prefs)
    except run.BrowserDied:
        print(browser.log_tail(), file=sys.stderr)
        browser.stop()
        proxy.shutdown()
        raise
    try:
        state = browser.script("chrome", STATE)
        print(f"State: {state}")
        host = urlsplit(state["updateURL"] or "").hostname or ""
        check("the build has an update feed address", host, state["updateURL"])
        want_packaged = args.packaged == "yes"
        want_policy = args.policy == "yes"
        check(f"isPackagedApp is {want_packaged}", state["packaged"] is want_packaged, state["packaged"])
        check(f"DisableAppUpdate policy in force: {want_policy}", state["policyBlocks"] is want_policy, state["policyBlocks"])
        want_disabled = args.updates == "off"
        check(f"the update service's disabled is {want_disabled}", state["disabled"] is want_disabled, state["disabled"])

        start = time.time()
        browser.script("chrome", BACKGROUND)
        about = browser.script("chrome", ABOUT)
        print(f"About window's check: {about}")
        if args.updates == "on":
            # The control: the feed's host must be asked, through the proxy.
            while time.time() - start < 30 and not feed_requests(proxy, host):
                time.sleep(0.5)
            got = feed_requests(proxy, host)
            check(f"the update check asked {host} (control)", got, hosts(proxy.seen))
        else:
            while time.time() - start < 20:
                time.sleep(0.5)
            waited = time.time() - start
            with proxy.lock:
                seen = list(proxy.seen)
            judge_off(check, seen, host, waited)
            want_status = "NO_UPDATER" if want_packaged else "UPDATE_DISABLED_BY_POLICY"
            check(f"the About window's check ends at {want_status}", about.get("status") == want_status, about)

        if args.flatpak:
            check("runs inside a Flatpak (/.flatpak-info)", state["flatpakInfo"] is True, state["flatpakInfo"])
            page = work / "page.html"
            page.write_text(PAGE, encoding="utf-8")
            browser.send("Marionette:SetContext", {"value": "content"})
            browser.send("WebDriver:Navigate", {"url": page.as_uri()})
            title = browser.script("content", "return document.title;")
            check("a local page loads", title == "Glyph Flatpak smoke test", title)
        print(f"Requests the proxy saw: {proxy.seen}")
    finally:
        proc = browser.proc
        browser.stop()
        proxy.shutdown()
    if args.flatpak:
        # Browser.stop asks Marionette to quit, and kills the browser only
        # if it has not exited 30 seconds later.
        check("the browser quits when asked", proc is not None and proc.returncode == 0,
              None if proc is None else f"exit {proc.returncode}")
        profile = browser.profile
        check("the profile was created (times.json)", (profile / "times.json").is_file(),
              sorted(p.name for p in profile.iterdir()))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["selftest"]:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="the browser, or a wrapper that runs the Flatpak")
    ap.add_argument("--work", required=True, help="a folder the browser can read and write")
    ap.add_argument("--updates", choices=["on", "off"], required=True)
    ap.add_argument("--packaged", choices=["yes", "no"], required=True)
    ap.add_argument("--policy", choices=["yes", "no"], required=True)
    ap.add_argument("--flatpak", action="store_true", help="the browser is the installed Flatpak")
    args = ap.parse_args(argv)
    if not Path(args.work).is_dir():
        ap.error(f"no folder {args.work}")

    run = _load("compat_run", ROOT / "tests" / "compat" / "run.py")
    net = _load("newtab_network_check", HERE / "newtab_network_check.py")
    check = Check()
    try:
        run_checks(run, net, args, check)
    except run.BrowserDied as e:
        print(f"The browser did not start or stopped: {e}", file=sys.stderr)
        return 2
    except RuntimeError as e:
        check("the check ran to the end", False, e)

    failed = 0
    for name, ok, detail in check.results:
        print(f"{'PASS' if ok else 'FAIL'}: {name}" + (f" ({detail})" if detail else ""))
        failed += not ok
    print(f"{len(check.results) - failed} of {len(check.results)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

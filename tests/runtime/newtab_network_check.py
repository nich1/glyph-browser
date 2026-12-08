#!/usr/bin/env python3
"""Runtime check: the new tab and home pages reach no feed on the network.

    tests/runtime/newtab_network_check.py --browser PATH [--wait S]
        [--region XX] [--out FILE] [--screenshot FILE]

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile and Glyph's own settings, driven over
Marionette by tests/compat/run.py's Browser, opens about:newtab and
about:home, and waits --wait seconds (default 45). Every connection the
browser tries is recorded two ways:

- a proxy on 127.0.0.1, set in the profile for HTTP and HTTPS, from the first
  moment the browser runs. It records the host of each request (and of each
  CONNECT tunnel, so HTTPS and WebSocket hosts too) and refuses it with 403,
  so nothing leaves the machine;
- an observer of "http-on-opening-request" in the browser's chrome context,
  from the moment Marionette is connected. It records the full address of
  every HTTP channel and who started it (the system, a page, an add-on).

It also reads Glyph's new tab prefs in the chrome context and, in the
about:newtab page, whether a weather widget is drawn.

The check fails if:

- any request goes to a host one of the new tab's network feeds uses
  (FEED_HOSTS): Mozilla's Merino service, which the weather widget asks for
  the forecast and, with no location set, for the location of the
  computer's IP address (browser/extensions/newtab/lib/WeatherFeed.sys.mjs:365,
  :398; browser/components/urlbar/private/GeolocationUtils.sys.mjs:84-88),
  and the stories, ads and sponsored-shortcut services;
- about:newtab or about:home itself requests anything from the network (it
  loaded wallpaper images from Mozilla's Remote Settings attachments);
- a host is outside ALLOWED_HOSTS, the connections docs/DECISIONS.md
  ("Background connections") allows, and is not one of NOT_NEW_TAB, the
  connections outside the new tab page this check reports but does not
  judge;
- a channel the observer saw did not go through the proxy;
- a new tab pref Glyph sets (NEWTAB_PREFS) does not read false, or a weather
  widget is drawn.

The profile's test prefs: remote.prefs.recommended false, so Marionette does
not apply its recommended prefs. Those turn off the new tab's feeds
(browser.newtabpage.activity-stream.testing.shouldInitializeFeeds,
widgets.enabled) and blank Merino's address and the region lookup
(remote/shared/RecommendedPreferences.sys.mjs:144, :150, :160, :218), so
with them the check could not fail. browser.search.region (--region,
default US; toolkit/modules/Region.sys.mjs:90, :172), because the proxy
refuses the region lookup, and the weather widget is only offered in
regions on Firefox's list (browser/app/profile/firefox.js:2027). Then the
proxy prefs (modules/libpref/init/all.js:1414-1422,
StaticPrefList.yaml:16274) and network.proxy.failover_direct false, so a
request the proxy refuses is not retried without it
(netwerk/protocol/http/nsHttpChannel.cpp:4009-4019).

A Glyph build of 161.0.1 with the settings of main before the new tab prefs
(built 2026-12-06) fails: it asks Merino for the weather, draws the weather
widget and loads four wallpaper images.

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import base64
import importlib.util
import json
import socket
import socketserver
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

# Hosts the new tab's network feeds use. Any request to one fails the check.
FEED_HOSTS = {
    # Merino: weather, hourly forecast, IP geolocation, location search,
    # picture of the day, framed widgets, stories
    # (browser/app/profile/firefox.js:752-768; widgets.framed.endpoint.*,
    # widgets.pictureOfTheDay.endpoint in ActivityStream.sys.mjs).
    "merino.services.mozilla.com",
    "merino.services.allizom.org",
    "ohttp-gateway-merino.services.mozilla.com",
    "ohttp-merino.mozilla.fastly-edge.com",
    # Stories, sponsored content and ads (discoverystream.endpoints,
    # unifiedAds.endpoint).
    "getpocket.cdn.mozilla.net",
    "firefox-api-proxy.cdn.mozilla.net",
    "ads.mozilla.org",
    "ads.allizom.org",
    # Sponsored shortcuts (browser.topsites.contile.endpoint).
    "contile.services.mozilla.com",
}

# Pages whose own requests fail the check.
NEWTAB_PAGES = ("about:newtab", "about:home", "about:welcome")

# Hosts of the connections docs/DECISIONS.md "Background connections" allows.
# Matched exactly or as a parent domain, so each entry is as narrow as the
# service.
ALLOWED_HOSTS = {
    # Keep: CRLite and blocklists from Mozilla and its two site-fix lists,
    # through Remote Settings, with their attachments and the certificate
    # chain their signatures are checked against.
    "firefox.settings.services.mozilla.com",
    "firefox-settings-attachments.cdn.mozilla.net",
    "content-signature-2.cdn.mozilla.net",
    # Keep: extension update checks.
    "versioncheck.addons.mozilla.org",
    "versioncheck-bg.addons.mozilla.org",
    "addons.mozilla.org",
    "addons.cdn.mozilla.net",
    # Keep: the captive portal check (captivedetect.canonicalURL and
    # network.connectivity-service.IPv4/IPv6.url, all.js:3241-3263).
    "firefox-portal-detection.com",
    # Keep: update checks to Glyph's feed (patches/updater/010-update-url.patch).
    "nich1.github.io",
    # Privacy > DNS: DNS over HTTPS to Quad9.
    "dns.quad9.net",
    # On, with a first-run toggle: search suggestions to DuckDuckGo.
    "duckduckgo.com",
}

# Keep: uBlock Origin list updates. Hosts of the lists Glyph turns on and of
# uBlock Origin's own assets; allowed unless the observer saw something other
# than uBlock Origin ask one of them.
UBLOCK_ID = "uBlock0@raymondhill.net"
UBLOCK_HOSTS = {
    "cdn.jsdelivr.net",
    "cdn.statically.io",
    "ublockorigin.github.io",
    "ublockorigin.pages.dev",
    "raw.githubusercontent.com",
    "curbengh.github.io",
    "malware-filter.gitlab.io",
    "malware-filter.pages.dev",
    "phishing-filter.pages.dev",
    "urlhaus-filter.pages.dev",
    "pgl.yoyo.org",
    "publicsuffix.org",
    "easylist.to",
    "secure.fanboy.co.nz",
}

# Connections outside the new tab page, seen in a fresh profile, that
# docs/DECISIONS.md does not list under Keep. Not this check's subject:
# reported, not judged. Each needs its own change.
NOT_NEW_TAB = {
    "location.services.mozilla.com":
        "region lookup (browser.region.network.url, all.js:3087)",
    "push.services.mozilla.com":
        "push service, at startup (dom.push.serverURL, all.js:3185); "
        "DECISIONS: only once a site has permission",
    "aus5.mozilla.org":
        "plugin (GMP) update check, at startup (media.gmp-manager.url, all.js:3460)",
    "ciscobinary.openh264.org":
        "OpenH264 download, at startup; DECISIONS: only when a site needs it",
    "update.googleapis.com":
        "Widevine component update (browser/app/profile/firefox.js)",
    "redirector.gvt1.com":
        "Widevine download",
    "services.addons.mozilla.org":
        "add-on metadata for installed add-ons (AddonRepository)",
}

AS = "browser.newtabpage.activity-stream."
# Each must read false (settings/glyph.cfg).
NEWTAB_PREFS = [
    AS + "feeds.weatherfeed",
    AS + "system.showWeather",
    AS + "widgets.system.weather.enabled",
    AS + "newtabWallpapers.enabled",
]


def _load_run():
    spec = importlib.util.spec_from_file_location("compat_run", ROOT / "tests" / "compat" / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RefusingProxy(socketserver.ThreadingTCPServer):
    """An HTTP proxy that records each request's host and refuses it."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self):
        self.seen = []  # (seconds since start, method, host, target)
        self.start = time.time()
        self.lock = threading.Lock()
        super().__init__(("127.0.0.1", 0), ProxyHandler)

    def record(self, method, host, target):
        with self.lock:
            self.seen.append((round(time.time() - self.start, 1), method, host, target))


class ProxyHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(10)
        try:
            line = self.rfile.readline(8192).decode("latin-1").strip()
            while True:
                header = self.rfile.readline(8192)
                if header in (b"\r\n", b"\n", b""):
                    break
        except (OSError, socket.timeout):
            return
        parts = line.split()
        if len(parts) < 2:
            return
        method, target = parts[0], parts[1]
        if method == "CONNECT":
            host = target.rsplit(":", 1)[0].strip("[]")
        else:
            host = urlsplit(target).hostname or ""
        self.server.record(method, host.lower(), target)
        try:
            self.wfile.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        except OSError:
            pass


WATCH = r"""
if (!window.__glyphNet) {
  const seen = [];
  Services.obs.addObserver({
    observe(subject) {
      try {
        const ch = subject.QueryInterface(Ci.nsIChannel);
        const li = ch.loadInfo;
        const p = li && (li.triggeringPrincipal || li.loadingPrincipal);
        seen.push({
          url: ch.URI.spec,
          origin: p ? (p.isSystemPrincipal ? "system" : p.originNoSuffix) : "",
          addon: p && p.addonId ? p.addonId : "",
        });
      } catch (e) {}
    },
  }, "http-on-opening-request");
  window.__glyphNet = seen;
}
return true;
"""

OPEN_TABS = r"""
const sys = Services.scriptSecurityManager.getSystemPrincipal();
for (const url of ["about:newtab", "about:home"]) {
  gBrowser.selectedTab = gBrowser.addTab(url, {triggeringPrincipal: sys});
}
return gBrowser.tabs.length;
"""

READ_STATE = r"""
const P = Services.prefs;
const prefs = {};
for (const n of arguments[0]) {
  const t = P.getPrefType(n);
  let v = null;
  if (t == P.PREF_BOOL) v = P.getBoolPref(n);
  else if (t == P.PREF_STRING) v = P.getStringPref(n);
  else if (t == P.PREF_INT) v = P.getIntPref(n);
  prefs[n] = {value: v, locked: P.prefIsLocked(n)};
}
return {prefs, requests: window.__glyphNet || []};
"""

# In the about:newtab page: is a weather widget drawn? The Nova widget is
# .weather-widget (content-src/components/Widgets/Weather/Weather.jsx), the
# older one .weather (content-src/components/Weather/Weather.jsx).
READ_PAGE = r"""
const sel = ".weather-widget, .weather, .weather-forecast-widget";
const found = [...document.querySelectorAll(sel)].filter(e => e.getClientRects().length);
return {
  url: location.href,
  ready: document.readyState,
  weather: found.map(e => String(e.className)).slice(0, 5),
};
"""


def matches(host, hosts):
    return any(host == h or host.endswith("." + h) for h in hosts)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="browser executable")
    ap.add_argument("--wait", type=float, default=45, help="seconds to watch after opening the pages")
    ap.add_argument("--region", default="US", help="home region of the profile (default US)")
    ap.add_argument("--out", help="write everything recorded here, as JSON")
    ap.add_argument("--screenshot", help="save a screenshot of about:newtab here (PNG)")
    args = ap.parse_args(argv)

    run = _load_run()
    proxy = RefusingProxy()
    port = proxy.server_address[1]
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    prefs = {
        "remote.prefs.recommended": False,
        "browser.search.region": args.region,
        "network.proxy.type": 1,
        "network.proxy.http": "127.0.0.1",
        "network.proxy.http_port": port,
        "network.proxy.ssl": "127.0.0.1",
        "network.proxy.ssl_port": port,
        "network.proxy.no_proxies_on": "",
        "network.proxy.failover_direct": False,
    }

    results = []

    def check(name, ok, detail=""):
        results.append((name, bool(ok), detail))

    with tempfile.TemporaryDirectory(prefix="glyph-newtab-") as work:
        browser = run.Browser(args.browser, Path(work) / "browser")
        try:
            browser.start(prefs=prefs)
        except run.BrowserDied as e:
            print(f"The browser did not start: {e}", file=sys.stderr)
            print(browser.log_tail(), file=sys.stderr)
            browser.stop()
            proxy.shutdown()
            return 2
        try:
            browser.script("chrome", WATCH)
            browser.script("chrome", OPEN_TABS)
            time.sleep(args.wait)
            state = browser.script("chrome", READ_STATE, [NEWTAB_PREFS])
            page = None
            try:
                browser.send("Marionette:SetContext", {"value": "content"})
                handles = browser.send("WebDriver:GetWindowHandles")
                handles = handles["value"] if isinstance(handles, dict) else handles
                for handle in handles:
                    browser.send("WebDriver:SwitchToWindow", {"handle": handle})
                    r = browser.send("WebDriver:ExecuteScript", {"script": READ_PAGE, "args": []})["value"]
                    if r["url"] == "about:newtab":
                        page = r
                        break
                if page and args.screenshot:
                    png = browser.send("WebDriver:TakeScreenshot", {"full": False})["value"]
                    Path(args.screenshot).write_bytes(base64.b64decode(png))
                    print(f"Screenshot: {args.screenshot}")
            except RuntimeError as e:
                page = {"error": str(e)}
        finally:
            browser.stop()
            proxy.shutdown()

    channels = state["requests"]
    proxied = {h for _, _, h, _ in proxy.seen if h}
    observed = {urlsplit(r["url"]).hostname or "" for r in channels} - {""}

    print(f"Through the proxy, {len(proxy.seen)} requests:")
    for t, method, host, target in proxy.seen:
        print(f"  {t:6.1f}s {method:7} {target}")
    print(f"Seen by the observer, {len(channels)} channels:")
    for r in channels:
        print(f"  {r['url'][:150]}  (from {r['addon'] or r['origin']})")

    feed = sorted(h for h in proxied | observed if matches(h, FEED_HOSTS))
    check("no request to a new tab feed service (Merino, stories, ads)", not feed, ", ".join(feed))

    from_page = sorted({r["url"] for r in channels if r["origin"].startswith(NEWTAB_PAGES)})
    check("about:newtab and about:home request nothing from the network", not from_page,
          ", ".join(u[:120] for u in from_page))

    not_ublock = {urlsplit(r["url"]).hostname for r in channels if r["addon"] != UBLOCK_ID}
    outside, elsewhere = [], []
    for h in sorted(proxied | observed):
        if matches(h, FEED_HOSTS) or matches(h, ALLOWED_HOSTS):
            continue
        if matches(h, UBLOCK_HOSTS) and h not in not_ublock:
            continue
        if h in NOT_NEW_TAB:
            elsewhere.append(h)
            continue
        outside.append(h)
    check("no other host outside docs/DECISIONS.md's allowed connections", not outside, ", ".join(outside))

    bypassed = sorted(observed - proxied - {"localhost", "127.0.0.1"})
    check("every channel the observer saw went through the proxy", not bypassed, ", ".join(bypassed))

    for name, p in state["prefs"].items():
        check(f"{name} is false", p["value"] is False, json.dumps(p))
    check("about:newtab was read", page and "weather" in page, json.dumps(page))
    if page and "weather" in page:
        check("about:newtab draws no weather widget", not page["weather"], ", ".join(page["weather"]))

    if args.out:
        Path(args.out).write_text(json.dumps({
            "proxy": proxy.seen, "channels": channels, "prefs": state["prefs"], "page": page,
        }, indent=2))

    for h in elsewhere:
        print(f"NOTE: {h}: {NOT_NEW_TAB[h]}. Not the new tab page; not judged here.")
    failed = 0
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}: {name}" + (f" ({detail})" if detail else ""))
        failed += not ok
    print(f"{len(results) - failed} of {len(results)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

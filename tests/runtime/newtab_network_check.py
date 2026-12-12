#!/usr/bin/env python3
"""Runtime check: what a fresh profile reaches on the network.

    tests/runtime/newtab_network_check.py --browser PATH [--wait S]
        [--region XX] [--out FILE] [--screenshot FILE]

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile and Glyph's own settings, driven over
Marionette by tests/compat/run.py's Browser. It runs twice:

1. The new tab run. Opens about:newtab and about:home, in a profile whose
   home region is --region (default US), and waits --wait seconds (default
   45).
2. The startup run. A second fresh profile with no home region, so Firefox
   looks its region up as it does on a real first start, waits --wait
   seconds, then does what a user may do later, one step at a time, and
   watches what each step reaches (AFTER_STEPS): opens a page that starts a
   WebRTC connection with OpenH264 disabled, then with it enabled, then
   with its updates turned off by the user; turns DRM on; lets a page
   subscribe to push; and restarts the browser on the same profile with a
   push subscription stored.

Every connection the browser tries is recorded three ways:

- a proxy on 127.0.0.1, set in the profile for HTTP and HTTPS, from the first
  moment the browser runs (proxy_prefs). It records the host of each request
  (and of each CONNECT tunnel, so HTTPS and WebSocket hosts too) and refuses
  it with 403. The profile also sets network.proxy.allow_bypass false:
  without it, Remote Settings retries a request the proxy refused without the
  proxy (services/settings/Utils.sys.mjs:249-267), and in #113's CI runs it
  reached Mozilla's servers that way (issue #115). Glyph locks it false in
  settings/glyph.cfg since issue #118, which tests/runtime/proxy_bypass_check.py
  checks without this profile pref;
- an observer of "http-on-opening-request" in the browser's chrome context,
  from the moment Marionette is connected. It records the full address of
  every HTTP channel and who started it (the system, a page, an add-on);
- an observer of "http-on-stop-request" (WATCH) that records every channel to
  a host other than this machine that finished without a proxy and either
  connected somewhere, failed on the network (NETWORK_STATUSES) or was opened
  with bypassProxy set: a request that tried to leave the machine on its own.

On Linux CI the whole check also runs under scripts/ci/net_guard.py, which
refuses and counts any packet the browser sends that is not to this machine,
and any DNS lookup, so nothing leaves the machine. The step fails if
anything tried, except the lookups tests/runtime/startup_dns.txt lists with
the decision or open issue behind each, which it reports.

The pages the startup run opens come from a server on localhost, which
Firefox never sends through a proxy (network.proxy.allow_hijacking_localhost,
false, modules/libpref/init/StaticPrefList.yaml:15636).

It also reads Glyph's new tab prefs in the chrome context, which widgets the
new tab's widget panel offers (from Activity Stream's own state, judged by its
own WidgetsRegistry.mjs), and, in the about:newtab page, whether a weather
widget is drawn.

The check fails if, in either run before the AFTER_STEPS:

- any request goes to a host one of the new tab's network feeds uses
  (FEED_HOSTS): Mozilla's Merino service, which the weather widget asks for
  the forecast and, with no location set, for the location of the
  computer's IP address (browser/extensions/newtab/lib/WeatherFeed.sys.mjs:365,
  :398; browser/components/urlbar/private/GeolocationUtils.sys.mjs:84-88),
  and the stories, ads and sponsored-shortcut services;
- any request goes to a STARTUP_HOSTS service: Mozilla's push server, the
  plugin update service, the OpenH264 or Widevine downloads, the region
  lookup. docs/DECISIONS.md ("Background connections") allows these only
  once they are needed, or not at all;
- about:newtab or about:home itself requests anything from the network (it
  loaded wallpaper images from Mozilla's Remote Settings attachments);
- a host is outside ALLOWED_HOSTS, the connections docs/DECISIONS.md
  ("Background connections") allows, and is not one of NOT_JUDGED, the
  connections this check reports but does not judge;
- a channel to Remote Settings' backup domain (REMOTE_SETTINGS_BACKUP) was
  not started by the system. The domain itself is allowed whether or not a
  run reaches it, which depends on how the primary server's request fails;
- a channel the observer saw did not go through the proxy: its host never
  reached the proxy, or the stop observer saw a channel leave without it
  (direct_channels), at any time, the AFTER_STEPS and the restart included;
- a new tab pref Glyph sets (NEWTAB_PREFS) does not read false, the widget
  panel offers a widget that loads from the network (NETWORK_WIDGETS), or a
  weather widget is drawn.

And if an AFTER_STEPS step does not do what it must: with OpenH264
disabled, or its updates turned off by the user after the first download, a
WebRTC connection must run no plugin check; the first WebRTC connection, with
DRM off, must start the OpenH264 download and reach nothing of Widevine's;
turning DRM on must start the Widevine download, and not OpenH264's; a push
subscription from a page with notification permission must connect to the
push server, with the broadcast listeners; after a restart, a profile with a
push subscription must connect to the push server.

The profile's test prefs: remote.prefs.recommended false, so Marionette does
not apply its recommended prefs. Those turn off the new tab's feeds
(browser.newtabpage.activity-stream.testing.shouldInitializeFeeds,
widgets.enabled) and blank Merino's address and the region lookup
(remote/shared/RecommendedPreferences.sys.mjs:144, :150, :160, :218), so
with them the check could not fail. In the new tab run, browser.search.region
(--region; toolkit/modules/Region.sys.mjs:90, :172), because the weather
widget is only offered in regions on Firefox's list
(browser/app/profile/firefox.js:2045); the startup run sets none. Then the
proxy prefs (proxy_prefs).

A Glyph build of 161.0.1 with the settings of main before the new tab prefs
(built 2026-12-06) fails: it asks Merino for the weather, draws the weather
widget and loads four wallpaper images. The same build with the settings of
main before the startup prefs and patches fails too: it connects to the push
server, asks aus5.mozilla.org and update.googleapis.com for plugins,
downloads OpenH264 and looks up its region.

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import base64
import functools
import http.server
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
    # (browser/app/profile/firefox.js:766-782; widgets.framed.endpoint.*,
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
    # network.connectivity-service.IPv4/IPv6.url, all.js:3245-3267).
    "firefox-portal-detection.com",
    # Keep: update checks to Glyph's feed (patches/updater/010-update-url.patch).
    "nich1.github.io",
    # Privacy > DNS: DNS over HTTPS to Quad9.
    "dns.quad9.net",
    # On, with a first-run toggle: search suggestions to DuckDuckGo.
    "duckduckgo.com",
}

# Keep: Remote Settings' backup domain (docs/DECISIONS.md, Background
# connections > Keep, chosen 2026-12-11, issue #121). When a request of
# Firefox's own (system principal, not a page load) to an essential domain
# fails while the network is up, the channel retries it on that domain's
# fallback (netwerk/protocol/http/nsHttpChannel.cpp:9224-9232, :9575-9598,
# network.essential_domains_fallback, StaticPrefList.yaml:17961, true), from
# the list in services/settings/dumps/main/moz-essential-domain-fallbacks.json
# (loaded by netwerk/base/EssentialDomainsRemoteSettings.sys.mjs:42-57). It
# maps firefox.settings.services.mozilla.com to this host. Whether it is
# reached depends on how the primary request fails, so it is judged the same
# either way: allowed, as long as every channel the observer saw to it was
# started by the system, as a fallback must be. The list's other backup hosts
# are not allowed.
REMOTE_SETTINGS_BACKUP = "firefox-settings.mozilla-backup.org"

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

# Services docs/DECISIONS.md ("Background connections") allows only once
# they are needed, or not at all. Firefox reached each of them in a fresh
# profile before Glyph turned it off. Any request to one before the
# AFTER_STEPS fails the check.
STARTUP_HOSTS = {
    "push.services.mozilla.com":
        "push server (dom.push.serverURL, modules/libpref/init/all.js:3189); "
        "only once a site has a push subscription "
        "(patches/privacy/push-connect-on-subscription.patch)",
    "aus5.mozilla.org":
        "plugin update service, for OpenH264 and Widevine (media.gmp-manager.url, "
        "all.js:3464); only once a plugin is wanted "
        "(patches/privacy/gmp-download-when-needed.patch)",
    "ciscobinary.openh264.org":
        "OpenH264 download; only when a site first needs it "
        "(media.gmp-gmpopenh264.autoupdate, glyph.cfg)",
    "update.googleapis.com":
        "Widevine update service (media.gmp-manager.chromium-update-url, "
        "browser/app/profile/firefox.js:2671); only after DRM is turned on",
    "redirector.gvt1.com": "Widevine download; only after DRM is turned on",
    "edgedl.me.gvt1.com":
        "Widevine download (toolkit/content/gmp-sources/widevinecdm.json); "
        "only after DRM is turned on",
    "location.services.mozilla.com":
        "region lookup (browser.region.network.url, all.js:3091); off",
}
# Widevine's download also has mirrors on www.google.com, a host this check
# does not otherwise judge, so it is matched by address.
WIDEVINE_URL_PREFIXES = ("https://www.google.com/dl/release2/chrome_component/",)

# Connections seen in a fresh profile that docs/DECISIONS.md does not list
# under Keep and that are not this check's subject: reported, not judged.
# Each needs its own change.
NOT_JUDGED = {
    "services.addons.mozilla.org":
        "add-on metadata for installed add-ons (AddonRepository)",
}

# Hosts of the pages the startup run serves itself.
LOCAL_HOSTS = {"localhost", "127.0.0.1"}

AS = "browser.newtabpage.activity-stream."
# Each must read false (settings/glyph.cfg).
NEWTAB_PREFS = [
    AS + "feeds.weatherfeed",
    AS + "system.showWeather",
    AS + "widgets.system.weather.enabled",
    AS + "widgets.system.pictureOfTheDay.enabled",
    AS + "widgets.system.crossword.enabled",
    AS + "newtabWallpapers.enabled",
]

# New tab widgets whose content comes from the network: Merino, a page framed
# from Merino's widget list (`framed: true` in
# browser/extensions/newtab/common/WidgetsRegistry.mjs), or, for recent
# searches, its trending tab (content-src/components/Widgets/RecentSearches/
# RecentSearches.jsx:28-31). The owner decided on 2026-12-08 that these are
# hidden: neither drawn nor offered in the widget panel. Lists, focus timer,
# clocks and privacy keep their data in the profile.
NETWORK_WIDGETS = ["weather", "pictureOfTheDay", "crossword", "stocks", "recentSearches",
                   "horoscopes", "travel", "solitaire", "wrexhamAFC"]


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


def proxy_prefs(port):
    """The prefs that send every request of a profile to the refusing proxy on
    127.0.0.1:port, with no way around it. Every check that runs behind
    RefusingProxy uses these."""
    return {
        # Manual proxy for HTTP and HTTPS (modules/libpref/init/all.js:1413-1421,
        # StaticPrefList.yaml:16354), with no host exempt.
        "network.proxy.type": 1,
        "network.proxy.http": "127.0.0.1",
        "network.proxy.http_port": port,
        "network.proxy.ssl": "127.0.0.1",
        "network.proxy.ssl_port": port,
        "network.proxy.no_proxies_on": "",
        # A request whose proxy connection fails is not sent again without it
        # (netwerk/protocol/http/nsHttpChannel.cpp:4004-4014). Glyph locks it
        # false too (settings/glyph.cfg, issue #118);
        # tests/runtime/proxy_bypass_check.py checks the build's own value.
        "network.proxy.failover_direct": False,
        # No channel may skip the proxy. Remote Settings' fetch retries a
        # request that failed through a proxy with bypassProxy set
        # (services/settings/Utils.sys.mjs:253-267, :298), which
        # ServiceRequest passes on to the channel while this pref is true
        # (toolkit/modules/ServiceRequest.sys.mjs:131-135, :149-151), and
        # such a channel never asks the proxy service
        # (nsHttpChannel.cpp:8074-8076; HttpBaseChannel.cpp:4145-4147). The
        # pref is true unless Firefox is built with proxy bypass protection
        # (StaticPrefList.yaml:16409-16416). Issue #115. Glyph locks it false
        # (settings/glyph.cfg, issue #118); this keeps a build without the
        # lock from reaching the network too. tests/runtime/proxy_bypass_check.py
        # sets neither pref, to check the build's own values.
        "network.proxy.allow_bypass": False,
    }


# Network errors after which a channel that used no proxy did try to reach the
# network: a name lookup, a connection, or an answer. A channel stopped before
# any of that (cancelled, blocked) ends with another status.
NETWORK_STATUSES = [
    "NS_OK", "NS_ERROR_UNKNOWN_HOST", "NS_ERROR_CONNECTION_REFUSED", "NS_ERROR_NET_TIMEOUT",
    "NS_ERROR_NET_RESET", "NS_ERROR_NET_INTERRUPT", "NS_ERROR_NET_PARTIAL_TRANSFER",
    "NS_ERROR_NET_TIMEOUT_EXTERNAL",
]

WATCH = r"""
if (!window.__glyphDirect) {
  // Channels to a host other than this machine that stopped without a proxy.
  const direct = [];
  const local = new Set(["localhost", "127.0.0.1", "[::1]", "::1"]);
  const network = new Set(NETWORK_STATUSES);
  // Channels told to skip the proxy (nsIHttpChannelInternal.bypassProxy),
  // read as they open: such a channel tries the network without the proxy,
  // whatever status it ends with.
  const bypassed = new Set();
  Services.obs.addObserver({
    observe(subject) {
      try {
        const ch = subject.QueryInterface(Ci.nsIHttpChannelInternal);
        if (ch.bypassProxy) {
          bypassed.add(subject.QueryInterface(Ci.nsIIdentChannel).channelId);
        }
      } catch (e) {}
    },
  }, "http-on-opening-request");
  Services.obs.addObserver({
    observe(subject) {
      try {
        const ch = subject.QueryInterface(Ci.nsIChannel);
        const pi = ch.QueryInterface(Ci.nsIProxiedChannel).proxyInfo;
        if (pi && pi.type != "direct") {
          return;
        }
        const host = ch.URI.host;
        if (local.has(host) || host.endsWith(".localhost")) {
          return;
        }
        let remote = "";
        try {
          remote = ch.QueryInterface(Ci.nsIHttpChannelInternal).remoteAddress;
        } catch (e) {}
        const status = ChromeUtils.getXPCOMErrorName(ch.status);
        const loopback = /^(127\.|::1$|::ffff:127\.)/.test(remote);
        const bypass = bypassed.has(ch.QueryInterface(Ci.nsIIdentChannel).channelId);
        direct.push({
          url: ch.URI.spec,
          remote,
          status,
          bypass,
          left: (remote && !loopback) || network.has(status) || bypass,
        });
      } catch (e) {}
    },
  }, "http-on-stop-request");
  window.__glyphDirect = direct;
}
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
""".replace("NETWORK_STATUSES", json.dumps(NETWORK_STATUSES))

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

# Which widgets the new tab's widget panel offers, as the panel decides it
# (WidgetsManagementPanel.jsx:37-41: isWidgetToggleVisible, and
# isWeatherAvailable for Weather), from Activity Stream's own pref state.
READ_WIDGETS = r"""
const { AboutNewTab } = ChromeUtils.importESModule("resource:///modules/AboutNewTab.sys.mjs");
const R = ChromeUtils.importESModule("resource://newtab/common/WidgetsRegistry.mjs");
const store = AboutNewTab.activityStream && AboutNewTab.activityStream.store;
if (!store) return {error: "Activity Stream has no store"};
const prefs = store.getState().Prefs.values;
const out = {};
for (const w of R.WIDGET_REGISTRY) {
  out[w.id] = {
    toggle: R.isWidgetToggleVisible(w, prefs) && (w.id != "weather" || R.isWeatherAvailable(prefs)),
    addable: R.isWidgetAddable(w, prefs),
  };
}
return {widgets: out, region: prefs.region || null};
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


AFTER_PAGES = {
    # A WebRTC connection: createOffer asks the browser for permission
    # (dom/media/PeerConnection.sys.mjs:926-951), which is where Glyph starts
    # the OpenH264 download (WebRTCParent.sys.mjs, rtcpeer:Request).
    "rtc.html": """<!doctype html><title>rtc</title><script>
const pc = new RTCPeerConnection();
pc.addTransceiver("video");
pc.createOffer().then(o => { document.title = "offer h264=" + /H264/i.test(o.sdp); },
                      e => { document.title = "offer failed " + e.name; });
</script>""",
    # A push subscription, from a page whose origin has notification
    # permission (granted by the test, as a user would).
    "push.html": """<!doctype html><title>push</title><script>
(async () => {
  try {
    const reg = await navigator.serviceWorker.register("sw.js");
    await navigator.serviceWorker.ready;
    await reg.pushManager.subscribe({userVisibleOnly: true});
    document.title = "subscribed";
  } catch (e) { document.title = "subscribe failed " + e.name; }
})();
</script>""",
    "sw.js": "self.addEventListener('push', () => {});\n",
}

OPEN_URL = r"""
const sys = Services.scriptSecurityManager.getSystemPrincipal();
gBrowser.selectedTab = gBrowser.addTab(arguments[0], {triggeringPrincipal: sys});
return true;
"""

GRANT_NOTIFICATIONS = r"""
const p = Services.scriptSecurityManager.createContentPrincipalFromOrigin(arguments[0]);
Services.perms.addFromPrincipal(p, "desktop-notification", Services.perms.ALLOW_ACTION);
return Services.perms.testPermissionFromPrincipal(p, "desktop-notification");
"""

# The push service's state (patches/privacy/push-connect-on-subscription.patch).
READ_PUSH = r"""
const { PushService } = ChromeUtils.importESModule("moz-src:///dom/push/PushService.sys.mjs");
const svc = PushService._service;
return {deferred: PushService._glyphDeferred, broadcasts: svc ? svc._broadcastListeners : null};
"""

SET_BOOL = r"""
Services.prefs.setBoolPref(arguments[0], arguments[1]);
return true;
"""

# Stores a push subscription for the page's origin in the push database, as
# a successful register would (dom/push/PushServiceWebSocket.sys.mjs,
# _handleRegisterReply; PushDB.sys.mjs put). Returns how many unexpired
# records the database then holds.
STORE_SUBSCRIPTION = r"""
return (async () => {
const { PushService } = ChromeUtils.importESModule("moz-src:///dom/push/PushService.sys.mjs");
await PushService._db.put({
  channelID: "6c0c6ea6-0000-4000-8000-000000000001",
  pushEndpoint: "https://updates.push.services.mozilla.com/wpush/v1/glyph-test",
  scope: arguments[0],
  originAttributes: "",
  version: null,
  pushCount: 0,
  lastPush: 0,
  quota: 16,
  ctime: Date.now(),
  systemRecord: false,
});
return (await PushService._db.getAllUnexpired()).length;
})();
"""

READ_PREF = r"""
const n = arguments[0];
const t = Services.prefs.getPrefType(n);
return t == Services.prefs.PREF_BOOL ? Services.prefs.getBoolPref(n) : null;
"""


def serve_pages(work):
    """Serve AFTER_PAGES from a folder on localhost; returns (server, origin)."""
    root = Path(work) / "pages"
    root.mkdir()
    for name, body in AFTER_PAGES.items():
        (root / name).write_text(body)

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    server = socketserver.ThreadingTCPServer(
        ("127.0.0.1", 0), functools.partial(Quiet, directory=str(root)))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://localhost:{server.server_address[1]}"


class Recorder:
    """The proxy and the chrome observer of one browser session."""

    def __init__(self, browser, proxy):
        self.browser = browser
        self.proxy = proxy
        self.direct = []  # what WATCH's stop observer saw, from each start

    def collect_direct(self):
        """Keep what the stop observer saw; call before the browser stops."""
        self.direct += self.browser.script("chrome", "return window.__glyphDirect || [];")

    def mark(self):
        return len(self.proxy.seen), len(self.channels())

    def channels(self):
        return self.browser.script("chrome", "return window.__glyphNet || [];")

    def hosts_since(self, mark):
        p0, c0 = mark
        hosts = {h for _, _, h, _ in self.proxy.seen[p0:] if h}
        chans = self.channels()[c0:]
        hosts |= {urlsplit(r["url"]).hostname or "" for r in chans} - {""}
        return hosts, chans

    def wait_for(self, mark, want, timeout):
        """Wait until a host in `want` is reached; returns (hosts, channels, seconds)."""
        start = time.time()
        while True:
            hosts, chans = self.hosts_since(mark)
            if any(matches(h, want) for h in hosts) or time.time() - start > timeout:
                return hosts, chans, round(time.time() - start, 1)
            time.sleep(1)


# What a user may do after startup, in this order, and what each must reach.
# WebRTC first, with DRM still off: its plugin check must not ask Google about
# Widevine. Then the user turns OpenH264's updates off, so the DRM step can
# show that turning DRM on fetches Widevine and not OpenH264. The restart
# comes last (run_restart).
AFTER_STEPS = ["webrtc-openh264-disabled", "webrtc", "webrtc-updates-off-by-user", "drm", "push",
               "restart-with-subscription"]
# Where Widevine itself downloads from. The proxy refuses the plugin update
# service, so Firefox falls back to its built-in list
# (toolkit/modules/GMPInstallManager.sys.mjs:322-329;
# toolkit/content/gmp-sources/widevinecdm.json).
WIDEVINE_DOWNLOAD = {"redirector.gvt1.com", "edgedl.me.gvt1.com"}
# Everything that asks about or fetches Widevine: Google's update service
# (GMPInstallManager.sys.mjs:391-430) and the downloads.
WIDEVINE_ANY = {"update.googleapis.com", "gvt1.com"}
# Everything a plugin check or download reaches.
GMP_ANY = {"aus5.mozilla.org", "ciscobinary.openh264.org"} | WIDEVINE_ANY
# Seconds to keep watching after a step reached its service, so a step's
# check is finished before the next step starts.
SETTLE = 5
# Seconds to watch a step that must reach nothing.
QUIET = 15


def run_after_steps(rec, check, origin, timeout):
    b = rec.browser

    def widevine_in(hosts, chans):
        return sorted({h for h in hosts if matches(h, WIDEVINE_ANY)}
                      | {r["url"][:80] for r in chans if r["url"].startswith(WIDEVINE_URL_PREFIXES)})

    def openh264_updates():
        return b.script("chrome", READ_PREF, ["media.gmp-gmpopenh264.autoupdate"])

    def user_value(name):
        return b.script("chrome", "return Services.prefs.prefHasUserValue(arguments[0]);", [name])

    # 1. OpenH264 disabled in Add-ons and themes > Plugins
    # (media.gmp-gmpopenh264.enabled false): a WebRTC connection must not turn
    # its updates on or fetch it.
    b.script("chrome", SET_BOOL, ["media.gmp-gmpopenh264.enabled", False])
    mark = rec.mark()
    b.script("chrome", OPEN_URL, [origin + "/rtc.html"])
    time.sleep(QUIET)
    hosts, chans = rec.hosts_since(mark)
    print(f"After a WebRTC connection with OpenH264 disabled ({QUIET}s): {', '.join(sorted(hosts)) or 'nothing'}")
    hit = sorted(h for h in hosts if matches(h, GMP_ANY))
    check("with OpenH264 disabled, a WebRTC connection runs no plugin check", not hit, ", ".join(hit))
    auto = openh264_updates()
    check("... and leaves OpenH264's updates off", auto is False and not user_value(
        "media.gmp-gmpopenh264.autoupdate"), json.dumps(auto))
    b.script("chrome", "Services.prefs.clearUserPref(arguments[0]); return true;",
             ["media.gmp-gmpopenh264.enabled"])

    # 2. The first WebRTC connection a site starts, with DRM still off.
    mark = rec.mark()
    b.script("chrome", OPEN_URL, [origin + "/rtc.html"])
    hosts, chans, took = rec.wait_for(mark, {"ciscobinary.openh264.org"}, timeout)
    time.sleep(SETTLE)
    hosts, chans = rec.hosts_since(mark)
    print(f"After a page started a WebRTC connection ({took}s, then {SETTLE}s): "
          f"{', '.join(sorted(hosts)) or 'nothing'}")
    check("the first WebRTC connection starts the OpenH264 download",
          any(matches(h, {"ciscobinary.openh264.org"}) for h in hosts))
    auto = openh264_updates()
    check("... and turns OpenH264's updates on", auto is True, json.dumps(auto))
    widevine = widevine_in(hosts, chans)
    check("... and, with DRM off, asks Google about Widevine nothing", not widevine, ", ".join(widevine))

    # 3. The user turns OpenH264's updates off (about:config, or Plugins >
    # Update automatically). A later WebRTC connection must leave that alone.
    b.script("chrome", SET_BOOL, ["media.gmp-gmpopenh264.autoupdate", False])
    mark = rec.mark()
    b.script("chrome", OPEN_URL, [origin + "/rtc.html"])
    time.sleep(QUIET)
    hosts, chans = rec.hosts_since(mark)
    print(f"After a WebRTC connection with OpenH264's updates off by the user ({QUIET}s): "
          f"{', '.join(sorted(hosts)) or 'nothing'}")
    hit = sorted(h for h in hosts if matches(h, GMP_ANY))
    check("with OpenH264's updates turned off by the user, a WebRTC connection runs no plugin check",
          not hit, ", ".join(hit))
    auto = openh264_updates()
    check("... and keeps the user's choice", auto is False, json.dumps(auto))

    # 4. Turning DRM on, as Firefox's "Enable DRM" button does
    # (browser/actors/EncryptedMediaParent.sys.mjs:16-27). Firefox checks for
    # Widevine 10 seconds later (GMPProvider.sys.mjs:29, :544, :557-574).
    mark = rec.mark()
    b.script("chrome", 'Services.prefs.setBoolPref("media.eme.enabled", true); return true;')
    hosts, chans, took = rec.wait_for(mark, WIDEVINE_DOWNLOAD, timeout)
    time.sleep(SETTLE)
    hosts, chans = rec.hosts_since(mark)
    print(f"After turning DRM on ({took}s, then {SETTLE}s): {', '.join(sorted(hosts)) or 'nothing'}")
    widevine = sorted({h for h in hosts if matches(h, WIDEVINE_DOWNLOAD)}
                      | {r["url"][:80] for r in chans if r["url"].startswith(WIDEVINE_URL_PREFIXES)})
    check("turning DRM on starts the Widevine download", widevine, ", ".join(widevine))
    check("turning DRM on does not download OpenH264 while its updates are off",
          not any(matches(h, {"ciscobinary.openh264.org"}) for h in hosts))

    # 5. A push subscription from a page the user allowed to notify.
    mark = rec.mark()
    perm = b.script("chrome", GRANT_NOTIFICATIONS, [origin])
    b.script("chrome", OPEN_URL, [origin + "/push.html"])
    hosts, chans, took = rec.wait_for(mark, {"push.services.mozilla.com"}, timeout)
    print(f"After a page with notification permission ({perm}) subscribed to push "
          f"({took}s): {', '.join(sorted(hosts)) or 'nothing'}")
    check("a push subscription connects to the push server",
          any(matches(h, {"push.services.mozilla.com"}) for h in hosts))
    # Firefox's WebSocket code would connect for the request by itself
    # (dom/push/PushServiceWebSocket.sys.mjs, _queueRequest), but without the
    # broadcast listeners for its hello, and the service would keep ignoring
    # broadcast subscriptions. The patch connects first, with them.
    push = b.script("chrome", READ_PUSH)
    check("... with the broadcast listeners, and no longer deferred",
          push.get("deferred") is False and isinstance(push.get("broadcasts"), dict), json.dumps(push))


def run_restart(rec, check, origin, wait):
    """6. A profile with a push subscription connects at its next startup.

    The proxy refuses the push server, so the subscription the push step asked
    for was never stored; this stores one as the push service would, then
    restarts the browser on the same profile."""
    b = rec.browser
    stored = b.script("chrome", STORE_SUBSCRIPTION, [origin + "/"])
    check("a push subscription was stored for the restart", stored == 1, json.dumps(stored))
    profile = b.profile
    rec.collect_direct()
    b.stop()
    p0 = len(rec.proxy.seen)
    b.start(prefs=rec.prefs, profile=profile)
    b.script("chrome", WATCH)
    start = time.time()
    while time.time() - start < wait:
        if any(matches(h, {"push.services.mozilla.com"}) for _, _, h, _ in rec.proxy.seen[p0:] if h):
            break
        time.sleep(1)
    took = round(time.time() - start, 1)
    hit = any(matches(h, {"push.services.mozilla.com"}) for _, _, h, _ in rec.proxy.seen[p0:] if h)
    print(f"After a restart with a push subscription ({took}s): push server {'reached' if hit else 'not reached'}")
    check("after a restart, a profile with a push subscription connects to the push server", hit)


def judge_startup(tag, proxy_seen, channels, check):
    """The checks on what a fresh profile reached on its own."""
    proxied = {h for _, _, h, _ in proxy_seen if h}
    observed = {urlsplit(r["url"]).hostname or "" for r in channels} - {""}
    reached = proxied | observed

    feed = sorted(h for h in reached if matches(h, FEED_HOSTS))
    check(f"{tag}: no request to a new tab feed service (Merino, stories, ads)", not feed, ", ".join(feed))

    from_page = sorted({r["url"] for r in channels if r["origin"].startswith(NEWTAB_PAGES)})
    check(f"{tag}: about:newtab and about:home request nothing from the network", not from_page,
          ", ".join(u[:120] for u in from_page))

    for host, what in STARTUP_HOSTS.items():
        hit = sorted(h for h in reached if matches(h, {host}))
        check(f"{tag}: nothing reaches {host} at startup: {what}", not hit, ", ".join(hit))
    widevine = sorted({r["url"][:120] for r in channels if r["url"].startswith(WIDEVINE_URL_PREFIXES)})
    check(f"{tag}: no Widevine download from www.google.com at startup", not widevine, ", ".join(widevine))

    backup = [r for r in channels if (urlsplit(r["url"]).hostname or "") == REMOTE_SETTINGS_BACKUP]
    print(f"[{tag}] Remote Settings' backup domain {REMOTE_SETTINGS_BACKUP}: "
          f"{'reached' if REMOTE_SETTINGS_BACKUP in reached else 'not reached'}, "
          f"{len(backup)} channels seen by the observer")
    check(f"{tag}: when {REMOTE_SETTINGS_BACKUP} is reached, the observer sees the channel that "
          "reached it, so its origin is judged", REMOTE_SETTINGS_BACKUP not in reached or backup,
          "reached with no channel seen")
    not_system = [r for r in backup if r["origin"] != "system"]
    check(f"{tag}: {REMOTE_SETTINGS_BACKUP}, Remote Settings' backup domain, is reached only by "
          "the browser's own requests", not not_system,
          ", ".join(f"{r['url'][:100]} (from {r['addon'] or r['origin']})" for r in not_system))

    not_ublock = {urlsplit(r["url"]).hostname for r in channels if r["addon"] != UBLOCK_ID}
    outside, elsewhere = [], []
    for h in sorted(reached):
        if (matches(h, FEED_HOSTS) or matches(h, ALLOWED_HOSTS) or h in STARTUP_HOSTS
                or h in LOCAL_HOSTS or h == REMOTE_SETTINGS_BACKUP):
            continue
        if matches(h, UBLOCK_HOSTS) and h not in not_ublock:
            continue
        if h in NOT_JUDGED:
            elsewhere.append(h)
            continue
        outside.append(h)
    check(f"{tag}: no other host outside docs/DECISIONS.md's allowed connections", not outside,
          ", ".join(outside))

    bypassed = sorted(observed - proxied - LOCAL_HOSTS)
    check(f"{tag}: every host the observer saw reached the proxy", not bypassed, ", ".join(bypassed))
    return elsewhere


def judge_direct(tag, direct, check):
    """No channel left the machine without the proxy (WATCH's stop observer).
    Returns the channels that stopped without a proxy before the network."""
    left = [d for d in direct if d["left"]]
    check(f"{tag}: no channel tried to reach the network without the proxy", not left,
          ", ".join(f"{d['url'][:100]} ({d['status']}{', ' + d['remote'] if d['remote'] else ''})"
                    for d in left[:10]))
    return [d for d in direct if not d["left"]]


def print_traffic(tag, proxy_seen, channels):
    print(f"[{tag}] Through the proxy, {len(proxy_seen)} requests:")
    for t, method, host, target in proxy_seen:
        print(f"  {t:6.1f}s {method:7} {target}")
    print(f"[{tag}] Seen by the observer, {len(channels)} channels:")
    for r in channels:
        print(f"  {r['url'][:150]}  (from {r['addon'] or r['origin']})")


def session(run, args, work, name, extra_prefs, body):
    """Start a fresh profile behind a new refusing proxy, run body(recorder),
    stop. Returns (proxy, body's result, the channels WATCH's stop observer
    saw stop without a proxy), or None if the browser did not start."""
    proxy = RefusingProxy()
    port = proxy.server_address[1]
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    prefs = {
        "remote.prefs.recommended": False,
        **extra_prefs,
        **proxy_prefs(port),
    }
    browser = run.Browser(args.browser, Path(work) / name)
    try:
        browser.start(prefs=prefs)
    except run.BrowserDied as e:
        print(f"The browser did not start: {e}", file=sys.stderr)
        print(browser.log_tail(), file=sys.stderr)
        browser.stop()
        proxy.shutdown()
        return None
    try:
        browser.script("chrome", WATCH)
        rec = Recorder(browser, proxy)
        rec.prefs = prefs
        got = body(rec)
        rec.collect_direct()
        return proxy, got, rec.direct
    finally:
        browser.stop()
        proxy.shutdown()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="browser executable")
    ap.add_argument("--wait", type=float, default=45, help="seconds to watch after startup in each run")
    ap.add_argument("--step-wait", type=float, default=45,
                    help="most seconds to wait for each step after startup to reach its service")
    ap.add_argument("--region", default="US", help="home region of the new tab run's profile (default US)")
    ap.add_argument("--out", help="write everything recorded here, as JSON")
    ap.add_argument("--screenshot", help="save a screenshot of about:newtab here (PNG)")
    args = ap.parse_args(argv)

    run = _load_run()
    results = []

    def check(name, ok, detail=""):
        results.append((name, bool(ok), detail))

    def newtab_body(rec):
        browser = rec.browser
        browser.script("chrome", OPEN_TABS)
        time.sleep(args.wait)
        state = browser.script("chrome", READ_STATE, [NEWTAB_PREFS])
        widgets = browser.script("chrome", READ_WIDGETS)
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
        return {"state": state, "widgets": widgets, "page": page}

    def startup_body(rec):
        time.sleep(args.wait)
        p0, c0 = rec.mark()
        channels = rec.channels()
        server, origin = serve_pages(rec.work)
        try:
            run_after_steps(rec, check, origin, args.step_wait)
            after = rec.channels()[c0:]
            run_restart(rec, check, origin, args.wait)
        finally:
            server.shutdown()
        return {"startup_proxy": list(rec.proxy.seen[:p0]), "startup_channels": channels[:c0],
                "after_proxy": list(rec.proxy.seen[p0:]), "after_channels": after}

    with tempfile.TemporaryDirectory(prefix="glyph-newtab-") as work:
        r1 = session(run, args, work, "newtab", {"browser.search.region": args.region}, newtab_body)
        if r1 is None:
            return 2
        proxy1, got1, direct1 = r1

        def startup_with_work(rec):
            rec.work = work
            return startup_body(rec)

        r2 = session(run, args, work, "startup", {}, startup_with_work)
        if r2 is None:
            return 2
        _, got2, direct2 = r2

    channels1 = got1["state"]["requests"]
    print_traffic("new tab run", proxy1.seen, channels1)
    print_traffic("startup run, before the steps", got2["startup_proxy"], got2["startup_channels"])
    print_traffic("startup run, the steps", got2["after_proxy"], got2["after_channels"])

    elsewhere = judge_startup("new tab run", proxy1.seen, channels1, check)
    elsewhere += judge_startup("startup run", got2["startup_proxy"], got2["startup_channels"], check)
    stopped = judge_direct("new tab run", direct1, check)
    stopped += judge_direct("startup run, the steps and the restart included", direct2, check)
    for d in stopped:
        print(f"NOTE: stopped without a proxy before reaching the network: {d['url'][:120]} ({d['status']})")

    for name, p in got1["state"]["prefs"].items():
        check(f"{name} is false", p["value"] is False, json.dumps(p))
    widgets = got1["widgets"]
    check("the widget panel's state was read", widgets and "widgets" in widgets, json.dumps(widgets))
    if widgets and "widgets" in widgets:
        for wid in NETWORK_WIDGETS:
            w = widgets["widgets"].get(wid)
            check(f"the {wid} widget, which loads from the network, is neither offered nor addable",
                  w is not None and not w["toggle"] and not w["addable"], json.dumps(w))
    page = got1["page"]
    check("about:newtab was read", page and "weather" in page, json.dumps(page))
    if page and "weather" in page:
        check("about:newtab draws no weather widget", not page["weather"], ", ".join(page["weather"]))

    if args.out:
        Path(args.out).write_text(json.dumps({
            "newtab": {"proxy": proxy1.seen, "channels": channels1, "prefs": got1["state"]["prefs"],
                       "widgets": widgets, "page": page},
            "startup": got2,
            "direct": {"newtab": direct1, "startup": direct2},
        }, indent=2))

    for h in sorted(set(elsewhere)):
        print(f"NOTE: {h}: {NOT_JUDGED[h]}. Not judged here.")
    failed = 0
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}: {name}" + (f" ({detail})" if detail else ""))
        failed += not ok
    print(f"{len(results) - failed} of {len(results)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

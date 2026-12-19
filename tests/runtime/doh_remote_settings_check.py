#!/usr/bin/env python3
"""Runtime check: the doh-config and doh-providers Remote Settings collections are gone.

    tests/runtime/doh_remote_settings_check.py --browser PATH [--wait S]

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile and Glyph's own settings, driven over
Marionette by tests/compat/run.py's Browser, behind the refusing proxy of
tests/runtime/newtab_network_check.py with its prefs (proxy_prefs): every
HTTP and HTTPS request is recorded by host and refused, and none may skip the
proxy (the stop observer of its WATCH; issue #115). It runs twice:
once with no home region, as a new Glyph profile starts, and once with
browser.search.region US, the only way a user gets a home region in Glyph
(the region lookup is off), which in Firefox 162.0.1 is what lets DoHConfig
go on to read its collections (toolkit/components/doh/DoHConfig.sys.mjs:
183-227, :320-322).
Then it starts once more for each of EXISTING_PROFILES, a profile folder
whose prefs.js an earlier Glyph could have written, and reads Settings' DNS
over HTTPS page.

Each run watches these moments: startup (after the browser-first-window-ready
listeners ran, then --wait seconds), Settings opened on the privacy pane,
Settings' DNS over HTTPS page, in the first run the provider choices made
there, and a Remote Settings poll. At each it records,
for each collection:

- Remote Settings' own log lines naming main/doh-config or
  main/doh-providers. The profile sets services.settings.loglevel to debug and
  browser.dom.window.dump.enabled, so Remote Settings logs to the browser's
  output from the first moment (services/settings/Utils.sys.mjs:28-40,
  toolkit/modules/Console.sys.mjs:612): creating a client ("Instantiated new
  client", services/settings/remote-settings.sys.mjs:179), reading or
  importing its local copy, syncing it;
- every HTTP channel whose address names the collection
  (".../collections/doh-config/..."), seen by an observer of
  "http-on-opening-request" from the moment Marionette is connected;
- whether the profile's Remote Settings database holds any data for it
  (Database.getLastModified, services/settings/Database.sys.mjs:191): a get()
  or a sync fills it, from the packaged dump or from the server.

It also records whether DoHController.sys.mjs and DoHConfig.sys.mjs are
loaded (Cu.isESModuleLoaded).

The poll. Remote Settings syncs, at each poll, every collection the server
lists that has a registered client, a local database or a packaged dump
(remote-settings.sys.mjs:188-216, :531-545). The check replaces
Utils.fetchLatestChanges for one poll with a server answer listing
main/doh-config, main/doh-providers and, as a control, main/example (whose
dump Firefox ships, services/settings/dumps/main/moz.build:26), each newer
than any copy, and for that poll points Utils.SERVER_URL (read by each
client's sync, RemoteSettingsClient.sys.mjs:404) at a local Remote Settings
server (LocalServer), which records each changeset asked for and answers with
an empty one. The control must be synced (its changeset asked of the local
server, its sync logged), or the poll proved nothing; neither DoH collection
may be asked for. Before issue #115 the poll's requests went to Mozilla's
server: the proxy refused them, and Remote Settings retried them without it.

The startup bundle. Before the poll, the check also pulls Remote Settings'
startup bundle once, with its content replaced by changesets for the same
three collections (Utils.fetchChangesetsBundle,
services/settings/Utils.sys.mjs:648-674). Firefox imports every collection in
it (remote-settings.sys.mjs:258-339), and Mozilla's bundle carries both DoH
collections. The control must be read from it.

The check fails if, in either run:

- DoHController is loaded at startup, or DoHConfig is (nothing at startup
  needs it once DoHController is not started);
- at any moment, a log line or a channel names either collection, or the
  database holds data for either;
- Settings' privacy pane has no DNS over HTTPS section, or the DNS over HTTPS
  page's provider menu is not what Glyph's settings give: DoHConfig's
  provider list Quad9, Mullvad and Cloudflare, from doh-rollout.provider-list
  in settings/glyph.cfg (DoHConfig.sys.mjs:64-74, :96-107, :128-134), the
  menu offering those three plus "Custom" (in both Settings' setting and the
  rendered moz-select), Quad9 marked as the default and selected.
  docs/DECISIONS.md (DNS) chose this menu on 2026-12-11;
- in the first run only (MENU_CHOICES): choosing each provider in the menu
  (Setting.userChange, what the moz-select's change event calls) does not
  set network.trr.uri to its address with network.trr.custom_uri untouched
  and the menu showing it; choosing Custom and entering an address does not
  make that address the provider, shown as Custom; or a first-run screen
  choice (the input pref about:welcome's SET_PREF writes,
  messaging-system-action.glyph.firstrun.dns) does not set network.trr.uri
  alone and show the provider by name in the menu;
- an existing profile (EXISTING_PROFILES, a prefs.js written before the
  browser starts) does not keep its provider: one whose first-run choice was
  written to network.trr.custom_uri too, as before 2026-12-11, must keep
  network.trr.uri and show the provider by name, its custom_uri cleared by
  GlyphFirstRun at startup; one with a custom address must keep it in both
  prefs and show Custom with it;
- the poll did not sync the control collection, or asked the local server
  for either DoH collection, or the bundle pull did not read the control;
- any request tried the network without the proxy (the stop observer);
- the build ships a dump of either collection (in the browser's
  defaults/settings/main next to the executable, or as Remote Settings sees
  it, Utils.hasLocalDump, services/settings/Utils.sys.mjs:415-426), or
  Remote Settings no longer sees the control's dump.

Firefox 161.0.1 without patches/privacy/doh-no-remote-settings.patch fails:
DoHController.init runs at every start (browser/components/
BrowserComponents.manifest:183) and imports DoHConfig, which creates both
clients as it loads (DoHConfig.sys.mjs:52-53, :430); with a home region it
reads both, which imports the packaged dumps
(services/settings/static-dumps/main/moz.build:8-11;
RemoteSettingsClient.sys.mjs:488-512), and the poll syncs both. With no
region, a build of main still imported both at startup from Mozilla's
startup bundle (#113, CI run 48793248196; it reached Mozilla by
skipping the proxy, issue #115). Its output starts with what it
saw ("[capture]" lines), the evidence for issue #111.

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import http.server
import importlib.util
import json
import re
import socketserver
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

COLLECTIONS = ["doh-config", "doh-providers"]
CONTROL = "example"
MODULES = {
    "DoHController": "moz-src:///toolkit/components/doh/DoHController.sys.mjs",
    "DoHConfig": "moz-src:///toolkit/components/doh/DoHConfig.sys.mjs",
}
QUAD9 = "https://dns.quad9.net/dns-query"
# Glyph's three named providers (patches/ui/070-first-run-choices-module.patch).
PROVIDERS = [
    {"UIName": "Quad9", "uri": QUAD9},
    {"UIName": "Mullvad", "uri": "https://dns.mullvad.net/dns-query"},
    {"UIName": "Cloudflare", "uri": "https://cloudflare-dns.com/dns-query"},
]
PROVIDER_URIS = [p["uri"] for p in PROVIDERS]
URI = "network.trr.uri"
CUSTOM_URI = "network.trr.custom_uri"
FIRSTRUN_DNS = "messaging-system-action.glyph.firstrun.dns"
# A custom provider's address for the checks. The proxy refuses it like any
# other host, and no DoH confirmation query is sent (TEST_PREFS).
CUSTOM = "https://dns.example.invalid/dns-query"
# No DoH confirmation query to a provider the check switches to
# (netwerk/dns/TRRService.cpp:851-853 in Firefox 162.0.1), as in
# tests/runtime/firstrun_check.py.
TEST_PREFS = {"network.trr.confirmationNS": "skip"}

# Profiles as an earlier Glyph left them: their prefs.js, and what each must
# show after the update.
EXISTING_PROFILES = [
    {
        "label": "first-run Mullvad, from before 2026-12-11",
        "prefs": {URI: PROVIDERS[1]["uri"], CUSTOM_URI: PROVIDERS[1]["uri"]},
        "uri": PROVIDERS[1]["uri"], "custom_user": False, "menu": PROVIDERS[1]["uri"],
    },
    {
        "label": "custom address",
        "prefs": {URI: CUSTOM, CUSTOM_URI: CUSTOM},
        "uri": CUSTOM, "custom_user": True, "custom": CUSTOM, "menu": "custom",
    },
]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _async(body):
    # ExecuteScript waits for the promise an async body returns.
    return "return (async () => {" + body + "})();"


# browser.contentblocking.category gets a user value from
# ContentBlockingPrefs.init, a browser-first-window-ready listener
# (browser/components/protections/ContentBlockingPrefs.sys.mjs:384-411). The
# category's listeners are called one after another in one loop
# (toolkit/modules/BrowserUtils.sys.mjs, callModulesFromCategory), so once it
# is set, DoHController.init has been called too, if it is listed.
READY = """
return Services.prefs.prefHasUserValue("browser.contentblocking.category");
"""

STATE = _async(f"""
const {{ Database }} = ChromeUtils.importESModule("resource://services-settings/Database.sys.mjs");
const names = arguments[0];
const out = {{ loaded: {{}}, db: {{}}, channels: (window.__glyphNet || []).map(r => r.url) }};
for (const [k, u] of Object.entries({json.dumps(MODULES)})) {{
  out.loaded[k] = Cu.isESModuleLoaded(u);
}}
for (const c of names) {{
  out.db[c] = await new Database("main/" + c).getLastModified();
}}
return out;
""")

OPEN_SETTINGS = """
const tab = gBrowser.addTrustedTab("about:preferences#privacy");
gBrowser.selectedTab = tab;
return true;
"""

PANE_STATE = """
const doc = gBrowser.selectedBrowser.contentDocument;
if (!doc || doc.readyState != "complete") {
  return "loading";
}
return doc.getElementById("dohBox") ? "doh" : "loading";
"""

# The DNS over HTTPS page: the pane the "Advanced settings" button loads
# (browser/components/preferences/config/privacy.mjs:895-900; pane name from
# setting-element.mjs:27-31).
OPEN_DOH = """
gBrowser.selectedBrowser.contentWindow.gotoPref("paneDnsOverHttps");
return true;
"""

# The provider menu as Settings builds it (dohProviderSelect,
# config/privacy.mjs:3660-3751) and as the page renders it (moz-option
# children of the moz-select, setting-control.mjs:72).
DOH_UI = f"""
const win = gBrowser.selectedBrowser.contentWindow;
const doc = win.document;
const sel = doc.getElementById("dohProviderSelect");
if (!sel) {{
  return null;
}}
const setting = win.Preferences.getSetting("dohProviderSelect");
const config = setting.getControlConfig({{}});
const custom = doc.getElementById("dohCustomProvider");
const {{ DoHConfigController }} = ChromeUtils.importESModule({json.dumps(MODULES["DoHConfig"])});
const P = Services.prefs;
const pref = n => ({{ value: P.getStringPref(n, ""), user: P.prefHasUserValue(n) }});
return {{
  configOptions: config.options.map(o => o.value),
  defaultOption: (config.options.find(o => o.l10nId == "connection-dns-over-https-url-item-default") || {{}}).value || null,
  names: config.options.map(o => (o.l10nArgs || {{}}).name || null),
  rendered: [...sel.querySelectorAll("moz-option")].map(o => o.value ?? o.getAttribute("value")),
  value: setting.value,
  selected: sel.value,
  custom: custom ? custom.value : null,
  providerList: DoHConfigController.currentConfig.providerList.map(p => p.uri),
  uri: pref({json.dumps(URI)}),
  customUri: pref({json.dumps(CUSTOM_URI)}),
}};
"""

# Chooses a menu item as the moz-select's change event does
# (Setting.userChange, toolkit/content/preferences/Setting.mjs:389-394), or,
# with a second argument, enters that address in the Custom field
# (dohCustomProvider, config/privacy.mjs:3639-3657). Then DOH_UI.
CHOOSE = f"""
const [value, address] = arguments;
const win = gBrowser.selectedBrowser.contentWindow;
win.Preferences.getSetting("dohProviderSelect").userChange(value);
if (address) {{
  win.Preferences.getSetting("dohCustomProvider").userChange(address);
}}
await new Promise(r => win.requestAnimationFrame(() => win.setTimeout(r, 200)));
return (() => {{ {{DOH_UI_BODY}} }})();
"""

# Writes the first-run screen's provider input, as about:welcome's SET_PREF
# does; GlyphFirstRun applies it from its pref observer. Then DOH_UI.
FIRSTRUN = f"""
const [id] = arguments;
Services.prefs.setStringPref({json.dumps(FIRSTRUN_DNS)}, id);
const win = gBrowser.selectedBrowser.contentWindow;
await new Promise(r => win.requestAnimationFrame(() => win.setTimeout(r, 200)));
const input = Services.prefs.prefHasUserValue({json.dumps(FIRSTRUN_DNS)});
const ui = await (async () => {{ {{DOH_UI_BODY}} }})();
return {{ ...ui, inputLeft: input }};
"""

RESET = f"""
Services.prefs.clearUserPref({json.dumps(URI)});
Services.prefs.clearUserPref({json.dumps(CUSTOM_URI)});
return true;
"""

CHOOSE = _async(CHOOSE.replace("{DOH_UI_BODY}", DOH_UI))
FIRSTRUN = _async(FIRSTRUN.replace("{DOH_UI_BODY}", DOH_UI))


# One poll, with the server's answer replaced: each collection named changed
# at a time newer than any copy, and the server is the local one (arguments[1])
# for the poll's duration, so each collection's changeset request goes there.
POLL = _async(f"""
const {{ Utils }} = ChromeUtils.importESModule("resource://services-settings/Utils.sys.mjs");
const {{ RemoteSettings }} = ChromeUtils.importESModule("resource://services-settings/remote-settings.sys.mjs");
const names = arguments[0];
const server = Object.getOwnPropertyDescriptor(Utils, "SERVER_URL");
Object.defineProperty(Utils, "SERVER_URL", {{ get: () => arguments[1], configurable: true }});
const stamp = 4102444800000;
const original = Utils.fetchLatestChanges;
Utils.fetchLatestChanges = async () => ({{
  changes: names.map(c => ({{ bucket: "main", collection: c, last_modified: stamp }})),
  timestamp: '"' + stamp + '"',
  serverTimeMillis: Date.now(),
  backoffSeconds: undefined,
  ageSeconds: 0,
}});
let error = null;
try {{
  await RemoteSettings.pollChanges({{ trigger: "manual", full: true }});
}} catch (e) {{
  error = String(e);
}} finally {{
  Utils.fetchLatestChanges = original;
  Object.defineProperty(Utils, "SERVER_URL", server);
}}
return {{ error, server: Utils.SERVER_URL }};
""")

# One pull of Remote Settings' startup bundle, with the bundle replaced by
# one changeset per collection named. Firefox pulls the bundle the first time
# a client with no local data and no dump is read, and imports every
# collection in it, registering a client for each
# (remote-settings.sys.mjs:258-339; RemoteSettingsClient.sys.mjs:505). Mozilla's
# bundle carries doh-config and doh-providers: a Glyph build of main imported
# both from it at startup. The fake changesets carry no signature, so a
# collection that is not skipped logs "Verify signature of bundled changeset"
# and then its invalid signature, and is not imported.
BUNDLE = _async("""
const { Utils } = ChromeUtils.importESModule("resource://services-settings/Utils.sys.mjs");
const { RemoteSettings } = ChromeUtils.importESModule("resource://services-settings/remote-settings.sys.mjs");
const names = arguments[0];
await RemoteSettings._ongoingExtractBundlePromise;
RemoteSettings._ongoingExtractBundlePromise = null;
const original = Utils.fetchChangesetsBundle;
Utils.fetchChangesetsBundle = async () => names.map(c => ({
  metadata: { bucket: "main", id: c },
  timestamp: 4102444800000,
  changes: [],
}));
let pulled = null;
let error = null;
try {
  pulled = await RemoteSettings.pullStartupBundle();
} catch (e) {
  error = String(e);
} finally {
  Utils.fetchChangesetsBundle = original;
}
return { pulled, error };
""")

DUMPS = _async("""
const { Utils } = ChromeUtils.importESModule("resource://services-settings/Utils.sys.mjs");
const out = {};
for (const c of arguments[0]) {
  out[c] = await Utils.hasLocalDump("main", c);
}
return out;
""")


def names_in(text, collection):
    """Remote Settings log lines naming the collection (main/<collection>)."""
    pat = re.compile(r"\bmain/" + re.escape(collection) + r"\b(?!-)")
    return [line.strip()[:240] for line in text.splitlines() if pat.search(line)]


def channels_for(urls, collection):
    pat = re.compile(r"/collections/" + re.escape(collection) + r"(/|\?|$)")
    return [u for u in urls if pat.search(u)]


def wait_for(fn, timeout, step=0.5):
    deadline = time.time() + timeout
    value = fn()
    while not value and time.time() < deadline:
        time.sleep(step)
        value = fn()
    return value


class Check:
    def __init__(self):
        self.results = []

    def __call__(self, name, ok, detail=""):
        self.results.append((name, bool(ok), "" if ok else detail))
        return ok


class LocalServer(socketserver.ThreadingTCPServer):
    """A Remote Settings server on localhost for the poll: it records the path
    of each request and answers a changeset request with an empty changeset
    (no signature, so the sync then fails its signature check, which is
    logged), anything else with 404."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self):
        self.paths = []
        super().__init__(("127.0.0.1", 0), LocalHandler)
        threading.Thread(target=self.serve_forever, daemon=True).start()
        self.url = f"http://localhost:{self.server_address[1]}/v1"

    def asked_for(self, collection):
        pat = re.compile(r"/collections/" + re.escape(collection) + r"(/|\?|$)")
        return [p for p in list(self.paths) if pat.search(p)]


class LocalHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.server.paths.append(self.path)
        m = re.search(r"/buckets/([^/]+)/collections/([^/?]+)/changeset", self.path)
        if not m:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        stamp = 4102444800000
        body = json.dumps({"metadata": {"bucket": m.group(1), "id": m.group(2), "last_modified": stamp},
                           "changes": [], "timestamp": stamp}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def session(run, net, args, work, label, extra_prefs, check):
    proxy = net.RefusingProxy()
    port = proxy.server_address[1]
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    local = LocalServer()
    prefs = {
        # Marionette's recommended prefs point Remote Settings at a dummy
        # server and turn its logging off (remote/shared/
        # RecommendedPreferences.sys.mjs:405-408): the check runs without them.
        "remote.prefs.recommended": False,
        "services.settings.loglevel": "debug",
        "browser.dom.window.dump.enabled": True,
        **TEST_PREFS,
        **extra_prefs,
        **net.proxy_prefs(port),
    }
    browser = run.Browser(args.browser, Path(work) / label)
    every = COLLECTIONS + [CONTROL]
    try:
        browser.start(prefs=prefs)
        script = lambda body, *a: browser.script("chrome", body, list(a))
        ready = wait_for(lambda: script(READY), 60)
        check(f"[{label}] startup finished (browser-first-window-ready listeners ran)", ready)
        script(net.WATCH)
        time.sleep(args.wait)

        moments = []

        def observe(moment):
            s = script(STATE, every)
            log = browser.log_path.read_text(errors="replace")
            s["log"] = {c: names_in(log, c) for c in every}
            s["channelsFor"] = {c: channels_for(s["channels"], c) for c in every}
            moments.append((moment, s))
            return s

        start = observe("startup")
        check(f"[{label}] startup: DoHController is not loaded",
              start["loaded"]["DoHController"] is False, start["loaded"])
        check(f"[{label}] startup: DoHConfig is not loaded",
              start["loaded"]["DoHConfig"] is False, start["loaded"])

        script(OPEN_SETTINGS)
        pane = wait_for(lambda: script(PANE_STATE) == "doh", 30)
        check(f"[{label}] Settings' privacy pane shows its DNS over HTTPS section", pane)
        time.sleep(3)
        observe("Settings, privacy pane")

        script(OPEN_DOH)
        ui = wait_for(lambda: script(DOH_UI), 30)
        time.sleep(3)
        ui = script(DOH_UI) or ui
        check(f"[{label}] Settings' DNS over HTTPS page has the provider menu", ui, ui)
        if ui:
            check_menu(check, label, ui, QUAD9)
        observe("Settings, DNS over HTTPS page")

        if args.choices and ui:
            menu_choices(check, label, script)
            observe("Settings, after the provider choices")

        if args.poll:
            bundle = script(BUNDLE, every)
            time.sleep(2)
            b = observe("startup bundle")
            print(f"[capture] [{label}] startup bundle: {bundle}")
            control = [line for line in b["log"][CONTROL] if "bundled changeset" in line]
            check(f"[{label}] startup bundle: the control collection main/{CONTROL} was read from it",
                  control, b["log"][CONTROL][-5:])

            poll = script(POLL, every, local.url)
            time.sleep(3)
            p = observe("Remote Settings poll")
            print(f"[capture] [{label}] poll: {poll}; the local server was asked for: {local.paths}")
            check(f"[{label}] poll: the control collection main/{CONTROL} was synced "
                  "(its changeset asked of the local server, its sync logged)",
                  local.asked_for(CONTROL) and p["log"][CONTROL],
                  {"local": local.paths, "log": p["log"][CONTROL][:5]})
            check(f"[{label}] poll: the server was the local one for the poll only",
                  poll.get("server") != local.url, poll)
            for c in COLLECTIONS:
                check(f"[{label}] poll: the local server was not asked for main/{c}",
                      not local.asked_for(c), local.paths)

        dumps = script(DUMPS, every)
        direct = script("return window.__glyphDirect || [];")
    finally:
        browser.stop()
        proxy.shutdown()
        local.shutdown()

    net.judge_direct(f"[{label}]", direct, check)

    for moment, s in moments:
        for c in COLLECTIONS:
            print(f"[capture] [{label}] {moment}: main/{c}: modules loaded {s['loaded']}, "
                  f"database last_modified {s['db'][c]}, {len(s['log'][c])} log lines, "
                  f"{len(s['channelsFor'][c])} requests")
            for line in s["log"][c]:
                print(f"[capture]     log: {line}")
            for url in s["channelsFor"][c]:
                print(f"[capture]     request: {url}")
            check(f"[{label}] {moment}: no Remote Settings log line names main/{c}",
                  not s["log"][c], s["log"][c][:5])
            check(f"[{label}] {moment}: no request for main/{c}",
                  not s["channelsFor"][c], s["channelsFor"][c][:5])
            check(f"[{label}] {moment}: the profile's Remote Settings database holds nothing for main/{c}",
                  s["db"][c] is None, s["db"][c])
    hosts = sorted({h for _, _, h, _ in proxy.seen})
    print(f"[capture] [{label}] hosts the proxy refused: {', '.join(hosts) or 'none'}")
    return dumps


def check_menu(check, label, ui, selected):
    """The provider menu lists Glyph's three providers plus Custom, Quad9 as
    the default, and shows `selected`."""
    check(f"[{label}] DoHConfig's provider list is Quad9, Mullvad and Cloudflare "
          "(doh-rollout.provider-list, no list from doh-providers)",
          ui["providerList"] == PROVIDER_URIS, ui)
    check(f"[{label}] the provider menu offers Quad9, Mullvad, Cloudflare and Custom, "
          "in Settings and as rendered",
          ui["configOptions"] == PROVIDER_URIS + ["custom"]
          and ui["rendered"] == PROVIDER_URIS + ["custom"], ui)
    check(f"[{label}] the menu names them Quad9, Mullvad and Cloudflare, Quad9 marked as the default",
          ui["names"][:3] == [p["UIName"] for p in PROVIDERS] and ui["defaultOption"] == QUAD9, ui)
    check(f"[{label}] the menu shows {selected}, in Settings and as rendered",
          ui["value"] == selected and ui["selected"] == selected, ui)


def menu_choices(check, label, script):
    """Each menu choice and each first-run choice sets the right address."""
    for p in PROVIDERS[1:] + PROVIDERS[:1]:
        ui = script(CHOOSE, p["uri"])
        check(f"[{label}] choosing {p['UIName']} in the menu sets network.trr.uri to {p['uri']}, "
              "leaves network.trr.custom_uri alone and shows it",
              ui and ui["uri"]["value"] == p["uri"] and not ui["customUri"]["user"]
              and ui["value"] == p["uri"] and ui["selected"] == p["uri"], ui)
    ui = script(CHOOSE, "custom", CUSTOM)
    check(f"[{label}] choosing Custom and entering an address makes it the provider, shown as Custom",
          ui and ui["uri"]["value"] == CUSTOM and ui["customUri"]["value"] == CUSTOM
          and ui["value"] == "custom" and ui["custom"] == CUSTOM, ui)
    ui = script(CHOOSE, PROVIDERS[2]["uri"])
    check(f"[{label}] choosing Cloudflare after a custom address sets it and keeps the address for Custom",
          ui and ui["uri"]["value"] == PROVIDERS[2]["uri"] and ui["customUri"]["value"] == CUSTOM
          and ui["value"] == PROVIDERS[2]["uri"], ui)
    script(RESET)
    for p in PROVIDERS[1:] + PROVIDERS[:1]:
        ui = script(FIRSTRUN, p["UIName"].lower())
        want_user = p["uri"] != QUAD9
        check(f"[{label}] the first-run choice {p['UIName']} sets network.trr.uri alone "
              f"({'a user value' if want_user else 'back to the default'}) and the menu shows it by name",
              ui and not ui["inputLeft"] and ui["uri"]["value"] == p["uri"]
              and ui["uri"]["user"] == want_user and not ui["customUri"]["user"]
              and ui["value"] == p["uri"] and ui["selected"] == p["uri"], ui)
    script(RESET)


def existing_profile(run, net, args, work, case, check):
    """Starts a profile whose prefs.js an earlier Glyph wrote, and reads its
    provider and the menu."""
    label = "existing profile, " + case["label"]
    proxy = net.RefusingProxy()
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    profile = Path(work) / ("existing-" + str(EXISTING_PROFILES.index(case)))
    profile.mkdir(parents=True)
    (profile / "prefs.js").write_text(
        "".join(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in case["prefs"].items()))
    prefs = {"remote.prefs.recommended": False, **TEST_PREFS, **net.proxy_prefs(proxy.server_address[1])}
    # The profile is given to start(), so the browser's own folder holds only
    # its log.
    run_dir = profile.parent / (profile.name + "-run")
    run_dir.mkdir()
    browser = run.Browser(args.browser, run_dir)
    try:
        browser.start(prefs=prefs, profile=profile)
        script = lambda body, *a: browser.script("chrome", body, list(a))
        script(net.WATCH)
        check(f"[{label}] startup finished", wait_for(lambda: script(READY), 60))
        script(OPEN_SETTINGS)
        wait_for(lambda: script(PANE_STATE) == "doh", 30)
        script(OPEN_DOH)
        ui = wait_for(lambda: script(DOH_UI), 30)
        time.sleep(2)
        ui = script(DOH_UI) or ui
        direct = script("return window.__glyphDirect || [];")
    finally:
        browser.stop()
        proxy.shutdown()
    check(f"[{label}] Settings' DNS over HTTPS page has the provider menu", ui, ui)
    if ui:
        check(f"[{label}] network.trr.uri is still {case['uri']}",
              ui["uri"]["value"] == case["uri"] and ui["uri"]["user"], ui["uri"])
        if case["custom_user"]:
            check(f"[{label}] network.trr.custom_uri is still {case['custom']}, shown in the Custom field",
                  ui["customUri"]["user"] and ui["customUri"]["value"] == case["custom"]
                  and ui["custom"] == case["custom"], ui)
        else:
            check(f"[{label}] network.trr.custom_uri, which named a listed provider, was cleared",
                  not ui["customUri"]["user"], ui["customUri"])
        check_menu(check, label, ui, case["menu"])
    net.judge_direct(f"[{label}]", direct, check)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="browser executable")
    ap.add_argument("--wait", type=float, default=15, help="seconds to watch after startup")
    args = ap.parse_args(argv)

    run = _load("compat_run", ROOT / "tests" / "compat" / "run.py")
    net = _load("newtab_network_check", HERE / "newtab_network_check.py")
    check = Check()
    with tempfile.TemporaryDirectory(prefix="glyph-doh-rs-") as work:
        try:
            args.choices, args.poll = True, True
            dumps = session(run, net, args, work, "no region", {}, check)
            args.choices, args.poll = False, False
            session(run, net, args, work, "region US", {"browser.search.region": "US"}, check)
            for case in EXISTING_PROFILES:
                existing_profile(run, net, args, work, case, check)
        except run.BrowserDied as e:
            print(f"The browser did not start or stopped: {e}", file=sys.stderr)
            return 2
        except RuntimeError as e:
            check("the check ran to the end", False, e)
            dumps = None

    if dumps is not None:
        # A build's dist/bin has the dumps as files; a package has them inside
        # browser/omni.ja, where only Remote Settings' own lookup sees them.
        main_dir = Path(args.browser).resolve().parent / "browser" / "defaults" / "settings" / "main"
        for c in COLLECTIONS:
            shipped = (main_dir / f"{c}.json").exists()
            print(f"[capture] dump main/{c}: Remote Settings sees one: {dumps[c]}; "
                  f"file in {main_dir}: {shipped}")
            check(f"the build ships no dump of main/{c}", dumps[c] is False and not shipped,
                  {"hasLocalDump": dumps[c], "file": shipped})
        check(f"the build still ships Remote Settings dumps (main/{CONTROL}'s)", dumps[CONTROL] is True, dumps)

    failed = 0
    for name, ok, detail in check.results:
        print(f"{'PASS' if ok else 'FAIL'}: {name}" + (f" ({detail})" if detail else ""))
        failed += not ok
    print(f"{len(check.results) - failed} of {len(check.results)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

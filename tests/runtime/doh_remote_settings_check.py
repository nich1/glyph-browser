#!/usr/bin/env python3
"""Runtime check: the doh-config and doh-providers Remote Settings collections are gone.

    tests/runtime/doh_remote_settings_check.py --browser PATH [--wait S]

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile and Glyph's own settings, driven over
Marionette by tests/compat/run.py's Browser, behind the refusing proxy of
tests/runtime/newtab_network_check.py: every HTTP and HTTPS request is
recorded by host and refused. It runs twice:
once with no home region, as a new Glyph profile starts, and once with
browser.search.region US, the only way a user gets a home region in Glyph
(the region lookup is off), which in Firefox 161.0.1 is what lets DoHConfig
go on to read its collections (toolkit/components/doh/DoHConfig.sys.mjs:
183-227, :320-322).

Each run watches four moments: startup (after the browser-first-window-ready
listeners ran, then --wait seconds), Settings opened on the privacy pane,
Settings' DNS over HTTPS page, and a Remote Settings poll. At each it records,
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
  (Database.getLastModified, services/settings/Database.sys.mjs:189): a get()
  or a sync fills it, from the packaged dump or from the server.

It also records whether DoHController.sys.mjs and DoHConfig.sys.mjs are
loaded (Cu.isESModuleLoaded).

The poll. Remote Settings syncs, at each poll, every collection the server
lists that has a registered client, a local database or a packaged dump
(remote-settings.sys.mjs:188-216, :531-545). The check replaces
Utils.fetchLatestChanges for one poll with a server answer listing
main/doh-config, main/doh-providers and, as a control, main/example (whose
dump Firefox ships, services/settings/dumps/main/moz.build:26), each newer
than any copy. The control must be synced (its changeset requested and
logged), or the poll proved nothing.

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
  provider list empty, the menu offering only "Custom" (in both Settings'
  setting and the rendered moz-select), "Custom" selected and its address
  Quad9's (settings/glyph.cfg). docs/DECISIONS.md (DNS) chose this menu on
  2026-12-09;
- the menu does not follow doh-rollout.provider-list, the preference
  DoHConfig reads its provider list from when Remote Settings gives none
  (DoHConfig.sys.mjs:64-74, :96-107, :128-134): set to Quad9, Mullvad and
  Cloudflare it must offer them, Quad9 first as the default, and offer only
  "Custom" again once cleared (first run only);
- the poll did not sync the control collection, or the bundle pull did not
  read it;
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
RemoteSettingsClient.sys.mjs:476-500), and the poll syncs both. With no
region, a build of main still imported both at startup from Mozilla's
startup bundle (#113, CI run 48793248196). Its output starts with what it
saw ("[capture]" lines), the evidence for issue #111.

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import importlib.util
import json
import re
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
PROVIDER_LIST_PREF = "doh-rollout.provider-list"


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
# (browser/components/preferences/config/privacy.mjs:1124-1129; pane name from
# setting-element.mjs:27-31).
OPEN_DOH = """
gBrowser.selectedBrowser.contentWindow.gotoPref("paneDnsOverHttps");
return true;
"""

# The provider menu as Settings builds it (dohProviderSelect,
# config/privacy.mjs:3759-3850) and as the page renders it (moz-option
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
return {{
  configOptions: config.options.map(o => o.value),
  rendered: [...sel.querySelectorAll("moz-option")].map(o => o.value ?? o.getAttribute("value")),
  value: setting.value,
  custom: custom ? custom.value : null,
  providerList: DoHConfigController.currentConfig.providerList.map(p => p.uri),
}};
"""

# Sets or clears doh-rollout.provider-list and reads the menu Settings builds.
WITH_PROVIDER_LIST = f"""
const [value] = arguments;
if (value === null) {{
  Services.prefs.clearUserPref({json.dumps(PROVIDER_LIST_PREF)});
}} else {{
  Services.prefs.setStringPref({json.dumps(PROVIDER_LIST_PREF)}, value);
}}
const win = gBrowser.selectedBrowser.contentWindow;
const {{ DoHConfigController }} = ChromeUtils.importESModule({json.dumps(MODULES["DoHConfig"])});
const config = win.Preferences.getSetting("dohProviderSelect").getControlConfig({{}});
return {{
  configOptions: config.options.map(o => o.value),
  defaultOption: (config.options.find(o => o.l10nId == "connection-dns-over-https-url-item-default") || {{}}).value || null,
  names: config.options.map(o => (o.l10nArgs || {{}}).name || null),
  providerList: DoHConfigController.currentConfig.providerList.map(p => p.uri),
}};
"""

# One poll, with the server's answer replaced: each collection named changed
# at a time newer than any copy. The poll's own requests for each collection
# then go out as usual (and the proxy refuses them).
POLL = _async(f"""
const {{ Utils }} = ChromeUtils.importESModule("resource://services-settings/Utils.sys.mjs");
const {{ RemoteSettings }} = ChromeUtils.importESModule("resource://services-settings/remote-settings.sys.mjs");
const names = arguments[0];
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
}}
return {{ error }};
""")

# One pull of Remote Settings' startup bundle, with the bundle replaced by
# one changeset per collection named. Firefox pulls the bundle the first time
# a client with no local data and no dump is read, and imports every
# collection in it, registering a client for each
# (remote-settings.sys.mjs:258-339; RemoteSettingsClient.sys.mjs:493). Mozilla's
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


def session(run, net, args, work, label, extra_prefs, check):
    proxy = net.RefusingProxy()
    port = proxy.server_address[1]
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    prefs = {
        # Marionette's recommended prefs point Remote Settings at a dummy
        # server and turn its logging off (remote/shared/
        # RecommendedPreferences.sys.mjs:405-408): the check runs without them.
        "remote.prefs.recommended": False,
        "services.settings.loglevel": "debug",
        "browser.dom.window.dump.enabled": True,
        **extra_prefs,
        "network.proxy.type": 1,
        "network.proxy.http": "127.0.0.1",
        "network.proxy.http_port": port,
        "network.proxy.ssl": "127.0.0.1",
        "network.proxy.ssl_port": port,
        "network.proxy.no_proxies_on": "",
        "network.proxy.failover_direct": False,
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
            check(f"[{label}] DoHConfig's provider list is empty (no list from doh-providers)",
                  ui["providerList"] == [], ui)
            check(f"[{label}] the provider menu offers only Custom, in Settings and as rendered",
                  ui["configOptions"] == ["custom"] and ui["rendered"] == ["custom"], ui)
            check(f"[{label}] Custom is selected, with Quad9's address",
                  ui["value"] == "custom" and ui["custom"] == QUAD9, ui)
        observe("Settings, DNS over HTTPS page")

        if args.provider_list and ui:
            listed = script(WITH_PROVIDER_LIST, json.dumps(PROVIDERS))
            want = [p["uri"] for p in PROVIDERS]
            check(f"[{label}] with {PROVIDER_LIST_PREF} set, the menu offers Quad9 (default), "
                  "Mullvad, Cloudflare and Custom",
                  listed["providerList"] == want and listed["configOptions"] == want + ["custom"]
                  and listed["defaultOption"] == QUAD9
                  and listed["names"][:3] == [p["UIName"] for p in PROVIDERS], listed)
            cleared = script(WITH_PROVIDER_LIST, None)
            check(f"[{label}] with {PROVIDER_LIST_PREF} cleared, only Custom again",
                  cleared["providerList"] == [] and cleared["configOptions"] == ["custom"], cleared)

        if args.poll:
            bundle = script(BUNDLE, every)
            time.sleep(2)
            b = observe("startup bundle")
            print(f"[capture] [{label}] startup bundle: {bundle}")
            control = [line for line in b["log"][CONTROL] if "bundled changeset" in line]
            check(f"[{label}] startup bundle: the control collection main/{CONTROL} was read from it",
                  control, b["log"][CONTROL][-5:])

            poll = script(POLL, every)
            time.sleep(3)
            p = observe("Remote Settings poll")
            print(f"[capture] [{label}] poll: {poll}")
            check(f"[{label}] poll: the control collection main/{CONTROL} was synced "
                  "(its changeset requested, its sync logged)",
                  p["channelsFor"][CONTROL] and p["log"][CONTROL],
                  {"channels": p["channelsFor"][CONTROL], "log": p["log"][CONTROL][:5]})

        dumps = script(DUMPS, every)
    finally:
        browser.stop()
        proxy.shutdown()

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
            args.provider_list, args.poll = True, True
            dumps = session(run, net, args, work, "no region", {}, check)
            args.provider_list, args.poll = False, False
            session(run, net, args, work, "region US", {"browser.search.region": "US"}, check)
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

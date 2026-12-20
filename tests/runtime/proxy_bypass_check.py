#!/usr/bin/env python3
"""Runtime check: Remote Settings does not go around the user's proxy.

    tests/runtime/proxy_bypass_check.py --browser PATH [--wait S]

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile and Glyph's own settings, driven over
Marionette by tests/compat/run.py's Browser, with WATCH, the stop observer of
tests/runtime/newtab_network_check.py.

Firefox 162.0.1 has two ways for a system request to leave without the user's
proxy, and Glyph locks the pref behind each one false in settings/glyph.cfg
(issue #118):

- network.proxy.allow_bypass (StaticPrefList.yaml:16409-16416, true unless
  built with proxy bypass protection). Remote Settings' fetch retries a
  request that failed through a proxy with bypassProxy set
  (services/settings/Utils.sys.mjs:249-267, :298) unless it is false:
  ServiceRequest reads it before it sets bypassProxy
  (toolkit/modules/ServiceRequest.sys.mjs:133-135, :149-151), and so does the
  retry (Utils.sys.mjs:260). A channel with bypassProxy never asks the proxy
  service (netwerk/protocol/http/nsHttpChannel.cpp:8074-8076).
- network.proxy.failover_direct (StaticPrefList.yaml:16399-16405, true in
  builds with direct failover, Firefox's default, toolkit/moz.configure:
  1948-1963). When the proxy refuses the connection, cannot be found, times
  out or resets it (nsHttpChannel.cpp:9797-9802), and the proxy has no
  failover of its own, a beConservative channel, which every ServiceRequest
  and the update check is (ServiceRequest.sys.mjs:131;
  toolkit/mozapps/update/UpdateService.sys.mjs:5654), is sent again with no
  proxy unless it is false (nsHttpChannel.cpp:4004-4014).

The other checks' proxy prefs (newtab_network_check.py's proxy_prefs) set
both false themselves, so they cannot tell whether the build does. This check
builds its own (proxy_prefs): the proxy's address and nothing else, and it
fails if the profile it starts would set either pref other than as the run
says. It runs three fresh profiles:

1. "glyph.cfg alone": the profile sets neither pref. The proxy on 127.0.0.1
   records each request's host and refuses it with 403, except plain HTTP
   requests for FAKE_HOST, which it answers as a Remote Settings server.
2. "profile says true": the profile sets both true, as the harness's
   opposite, or a user in about:config, would. A locked pref reads its locked
   value whatever the profile says (modules/libpref/Preferences.cpp:1291), so
   the result must be the same.
3. "proxy unreachable": the profile sets neither pref, and the proxy's port is
   one nothing listens on, so every connection to it is refused.

In each it checks:

- both prefs: false, locked, false on the default branch, and the glyph.cfg
  Firefox loaded (general.config.filename in the GRE directory,
  extensions/pref/autoconfig/src/nsReadConfig.cpp:252) has their lockPref
  lines; whether the profile has a user value of each (none, or true and
  ignored);
- ServiceRequest's bypassProxyEnabled is false, and a channel cannot be told
  to skip the proxy: setting nsIHttpChannelInternal.bypassProxy fails and it
  reads false (netwerk/protocol/http/HttpBaseChannel.cpp:4145-4166);
- a Remote Settings poll of Mozilla's server (Utils.SERVER_URL as the build
  has it): the poll fails, and Remote Settings does not retry without the
  proxy: ServiceRequest.logProxySource, which Utils.fetch calls only just
  before that retry (Utils.sys.mjs:265), is never called for
  "remote-settings", and no channel is opened with bypassProxy set. With the
  refusing proxy, the proxy sees the poll. With the proxy unreachable, no
  channel to Mozilla's server stops without a proxy at all: a failover to no
  proxy would be one;
- for the whole session, startup included, WATCH's stop observer sees no
  channel try the network without the proxy.

And in run 1, that Remote Settings still works:

- through a working proxy: a poll with Utils.SERVER_URL at http://FAKE_HOST/v1
  goes to the proxy, which answers it, and Remote Settings syncs a collection
  of the check's own (COLLECTION_PROXIED, signature checks off for it) and
  holds its record;
- with no proxy: network.proxy.type 0 for the poll's duration (the setting
  "No proxy"; Firefox's default is 5, the system's proxy settings,
  modules/libpref/init/StaticPrefList.yaml:16354; restored after),
  Utils.SERVER_URL at a Remote Settings server on localhost, and Remote
  Settings syncs COLLECTION_DIRECT from it, with no channel opened with
  bypassProxy. localhost is never sent through a proxy
  (network.proxy.allow_hijacking_localhost, false, StaticPrefList.yaml:15636),
  so this sync is the same with a proxy set; what the step changes is that
  the whole browser has none.

On Linux CI it runs under scripts/ci/net_guard.py with
--allow-dns-file tests/runtime/startup_dns.txt: a request without the proxy,
a retry or a failover, looks up firefox.settings.services.mozilla.com, which
the guard refuses and fails on, so nothing reaches the network.

A Glyph build of main before issue #118 (Firefox 162.0, no lock, run
48888676025, with the allow_bypass checks only) fails: the pref is true and
unlocked, a channel takes bypassProxy, and the poll of Mozilla's server is
retried without the proxy (logProxySource called, a bypassProxy channel
opened, the stop observer and the guard see it).

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import http.server
import importlib.util
import json
import re
import socket
import socketserver
import sys
import tempfile
import threading
import time
from email.utils import formatdate
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

# The prefs Glyph locks false so no system request leaves without the proxy.
PREFS = ["network.proxy.allow_bypass", "network.proxy.failover_direct"]
# Mozilla's Remote Settings server (AppConstants.REMOTE_SETTINGS_SERVER_URLS[0]).
RS_HOST = "firefox.settings.services.mozilla.com"
# A host only the proxy knows (RFC 6761: .invalid never resolves).
FAKE_HOST = "remote-settings.glyph.invalid"
COLLECTION_PROXIED = "glyph-proxy-check-proxied"
COLLECTION_DIRECT = "glyph-proxy-check-direct"
STAMP = 4102444800000


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _async(body):
    # ExecuteScript waits for the promise an async body returns.
    return "return (async () => {" + body + "})();"


def rs_answer(path, collection):
    """A Remote Settings server's answer to path, offering one record of
    `collection`: (status, JSON body)."""
    p = urlsplit(path).path
    if p.endswith("/buckets/monitor/collections/changes/changeset"):
        return 200, {"metadata": {}, "timestamp": STAMP,
                     "changes": [{"bucket": "main", "collection": collection, "last_modified": STAMP}]}
    m = re.search(r"/buckets/main/collections/([^/]+)/changeset$", p)
    if m and m.group(1) == collection:
        return 200, {"metadata": {"bucket": "main", "id": collection, "last_modified": STAMP},
                     "timestamp": STAMP,
                     "changes": [{"id": "record", "last_modified": STAMP, "collection": collection}]}
    return 404, {"code": 404, "errno": 111, "error": "Not Found"}


def http_response(status, body):
    data = json.dumps(body).encode()
    reason = {200: "OK", 403: "Forbidden", 404: "Not Found"}[status]
    return (f"HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\n"
            f"Date: {formatdate(usegmt=True)}\r\nContent-Length: {len(data)}\r\n"
            "Connection: close\r\n\r\n").encode() + data


class Proxy(socketserver.ThreadingTCPServer):
    """An HTTP proxy on 127.0.0.1 that records each request's host and
    refuses it with 403, except plain HTTP requests for FAKE_HOST, which it
    answers as a Remote Settings server offering self.collection."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self):
        self.seen = []  # (method, host, target)
        self.collection = None
        self.lock = threading.Lock()
        super().__init__(("127.0.0.1", 0), ProxyHandler)
        threading.Thread(target=self.serve_forever, daemon=True).start()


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
        with self.server.lock:
            self.server.seen.append((method, host.lower(), target))
        if method == "GET" and host.lower() == FAKE_HOST and self.server.collection:
            reply = http_response(*rs_answer(target, self.server.collection))
        else:
            reply = b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
        try:
            self.wfile.write(reply)
        except OSError:
            pass


class LocalServer(socketserver.ThreadingTCPServer):
    """A Remote Settings server on localhost offering self.collection."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, collection):
        self.paths = []
        self.collection = collection
        super().__init__(("127.0.0.1", 0), LocalHandler)
        threading.Thread(target=self.serve_forever, daemon=True).start()
        self.url = f"http://localhost:{self.server_address[1]}/v1"


class LocalHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.server.paths.append(self.path)
        status, body = rs_answer(self.path, self.server.collection)
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


# Records, from now on, every channel opened with bypassProxy set and every
# call of ServiceRequest.logProxySource, which Remote Settings makes only just
# before it retries a request without the proxy (Utils.sys.mjs:265).
HOOKS = """
if (!window.__glyphBypass) {
  const opened = [];
  Services.obs.addObserver({
    observe(subject) {
      try {
        const ch = subject.QueryInterface(Ci.nsIHttpChannelInternal);
        if (ch.bypassProxy) {
          opened.push(subject.QueryInterface(Ci.nsIChannel).URI.spec);
        }
      } catch (e) {}
    },
  }, "http-on-opening-request");
  window.__glyphBypass = opened;
  const retries = [];
  const { ServiceRequest } = ChromeUtils.importESModule("resource://gre/modules/ServiceRequest.sys.mjs");
  const original = ServiceRequest.logProxySource;
  ServiceRequest.logProxySource = function (channel, service) {
    let url = "";
    try { url = channel.URI.spec; } catch (e) {}
    retries.push({ service, url });
    return original.apply(this, arguments);
  };
  window.__glyphRetries = retries;
}
return true;
"""

COUNTS = "return { bypass: window.__glyphBypass.slice(), retries: window.__glyphRetries.slice() };"

# Each pref of arguments[0]: its value, lock, default and user value, and
# whether the glyph.cfg Firefox loaded locks it false.
PREF_STATE = _async("""
const P = Services.prefs;
const { ServiceRequest } = ChromeUtils.importESModule("resource://gre/modules/ServiceRequest.sys.mjs");
const cfgName = P.getDefaultBranch("").getStringPref("general.config.filename", "");
let lines = null;
if (cfgName) {
  const file = Services.dirsvc.get("GreD", Ci.nsIFile);
  file.append(cfgName);
  try {
    lines = (await IOUtils.readUTF8(file.path)).split(/\\r?\\n/);
  } catch (e) {
    lines = String(e);
  }
}
const out = { cfgName, bypassProxyEnabled: new ServiceRequest().bypassProxyEnabled, prefs: {} };
for (const name of arguments[0]) {
  out.prefs[name] = {
    value: P.getBoolPref(name, null),
    locked: P.prefIsLocked(name),
    defaultValue: P.getDefaultBranch("").getBoolPref(name, null),
    userValue: P.prefHasUserValue(name),
    cfgHasLock: Array.isArray(lines) ? lines.includes(`lockPref("${name}", false);`) : lines,
  };
}
return out;
""")


# Tries to tell a channel (never opened) to skip the proxy.
SET_BYPASS = """
const { NetUtil } = ChromeUtils.importESModule("resource://gre/modules/NetUtil.sys.mjs");
const ch = NetUtil.newChannel({ uri: "http://192.0.2.1/", loadUsingSystemPrincipal: true })
  .QueryInterface(Ci.nsIHttpChannelInternal);
let error = null;
try {
  ch.bypassProxy = true;
} catch (e) {
  error = e.name || String(e);
}
return { error, reads: ch.bypassProxy };
"""

# One poll, with Utils.SERVER_URL at arguments[0] (or as the build has it, if
# null) for its duration, and a client of arguments[1] (if any) registered,
# with signature checks off. Returns the poll's error and the records the
# client then holds.
POLL = _async("""
const { Utils } = ChromeUtils.importESModule("resource://services-settings/Utils.sys.mjs");
const { RemoteSettings } = ChromeUtils.importESModule("resource://services-settings/remote-settings.sys.mjs");
const [url, collection, noProxy] = arguments;
const P = Services.prefs;
const saved = Object.getOwnPropertyDescriptor(Utils, "SERVER_URL");
if (url) {
  Object.defineProperty(Utils, "SERVER_URL", { get: () => url, configurable: true });
}
let client = null;
if (collection) {
  client = RemoteSettings(collection);
  client.verifySignature = false;
}
const proxyType = P.getIntPref("network.proxy.type");
if (noProxy) {
  P.setIntPref("network.proxy.type", 0);
}
let error = null;
const server = Utils.SERVER_URL;
try {
  await RemoteSettings.pollChanges({ trigger: "manual", full: true });
} catch (e) {
  error = String(e);
} finally {
  if (noProxy) {
    P.setIntPref("network.proxy.type", proxyType);
  }
  if (url) {
    Object.defineProperty(Utils, "SERVER_URL", saved);
  }
}
let records = null;
if (client) {
  records = (await client.get({ syncIfEmpty: false })).map(r => r.id);
}
return { error, server, records, proxyType: P.getIntPref("network.proxy.type") };
""")


class Check:
    def __init__(self):
        self.results = []

    def __call__(self, name, ok, detail=""):
        self.results.append((name, bool(ok), "" if ok else detail))
        return ok


# The proxy's address and nothing else: no pref that decides whether a request
# may leave without the proxy (PREFS), which is what this check judges.
def proxy_prefs(port):
    return {
        "network.proxy.type": 1,
        "network.proxy.http": "127.0.0.1",
        "network.proxy.http_port": port,
        "network.proxy.ssl": "127.0.0.1",
        "network.proxy.ssl_port": port,
        "network.proxy.no_proxies_on": "",
    }


def closed_port():
    """A port on 127.0.0.1 that nothing listens on."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def session(run, net, args, work, label, user_value, mode, check):
    """mode: "full" (run 1), "refusing" (run 2) or "unreachable" (run 3)."""
    proxy = Proxy()
    port = closed_port() if mode == "unreachable" else proxy.server_address[1]
    prefs = {"remote.prefs.recommended": False, **proxy_prefs(port)}
    if user_value is not None:
        prefs.update({name: user_value for name in PREFS})
    for name in PREFS:
        check(f"[{label}] the profile sets {name} only as this run says ({user_value})",
              prefs.get(name) == user_value, prefs.get(name))
    browser = run.Browser(args.browser, Path(work) / label.replace(" ", "-"))
    local = None
    try:
        browser.start(prefs=prefs)
        script = lambda body, *a: browser.script("chrome", body, list(a))
        script(net.WATCH)
        script(HOOKS)
        time.sleep(args.wait)

        state = script(PREF_STATE, PREFS)
        print(f"[{label}] prefs: {json.dumps(state)}")
        for name in PREFS:
            st = state["prefs"][name]
            check(f"[{label}] {name} reads false", st["value"] is False, st)
            check(f"[{label}] {name} is locked", st["locked"] is True, st)
            check(f"[{label}] {name} is false on the default branch", st["defaultValue"] is False, st)
            check(f"[{label}] the glyph.cfg Firefox loaded ({state['cfgName']}) locks {name} false",
                  st["cfgHasLock"] is True, st)
            check(f"[{label}] the profile has {'no' if user_value is None else 'its own'} user value of {name}",
                  st["userValue"] is (user_value is not None), st)
        check(f"[{label}] ServiceRequest's bypassProxyEnabled is false",
              state["bypassProxyEnabled"] is False, state)

        got = script(SET_BYPASS)
        print(f"[{label}] setting bypassProxy on a channel: {got}")
        check(f"[{label}] a channel cannot be told to skip the proxy (bypassProxy refused, reads false)",
              got["error"] is not None and got["reads"] is False, got)

        tag = "proxy unreachable" if mode == "unreachable" else "refusing proxy"
        before = script(COUNTS)
        d0 = len(script("return window.__glyphDirect || [];"))
        p0 = len(proxy.seen)
        got = script(POLL, None, None, False)
        time.sleep(3)
        after = script(COUNTS)
        stopped = script("return window.__glyphDirect || [];")[d0:]
        hosts = sorted({h for _, h, _ in proxy.seen[p0:]})
        retries = [r for r in after["retries"][len(before["retries"]):] if r["service"] == "remote-settings"]
        bypass = after["bypass"][len(before["bypass"]):]
        to_rs = [d for d in stopped if urlsplit(d["url"]).hostname == RS_HOST]
        print(f"[{label}] poll of {got['server']}: {got['error']}; proxy saw {hosts}; "
              f"retries {retries}; bypassProxy channels {bypass}; stopped without a proxy {to_rs}")
        if mode == "unreachable":
            # The profile points at the closed port, not at this listening proxy.
            check(f"[{label}] {tag}: the profile's proxy is the closed port (the listening proxy saw nothing)",
                  not proxy.seen and port != proxy.server_address[1], proxy.seen[:5])
        else:
            check(f"[{label}] {tag}: the poll of Mozilla's server went to the proxy", RS_HOST in hosts, hosts)
        check(f"[{label}] {tag}: the poll failed", got["error"] is not None, got)
        check(f"[{label}] {tag}: Remote Settings did not retry without the proxy "
              "(ServiceRequest.logProxySource not called)", not retries, retries)
        check(f"[{label}] {tag}: no channel was opened with bypassProxy set", not bypass, bypass)
        check(f"[{label}] {tag}: no channel to Mozilla's server stopped without a proxy "
              "(no retry, no failover to no proxy)", not to_rs, to_rs)

        if mode == "full":
            # Through a working proxy.
            proxy.collection = COLLECTION_PROXIED
            p0 = len(proxy.seen)
            before = script(COUNTS)
            got = script(POLL, f"http://{FAKE_HOST}/v1", COLLECTION_PROXIED, False)
            proxy.collection = None
            after = script(COUNTS)
            asked = [t for m, h, t in proxy.seen[p0:] if h == FAKE_HOST]
            print(f"[{label}] poll through a working proxy: {got}; the proxy answered {asked}")
            check(f"[{label}] working proxy: the poll succeeded", got["error"] is None, got)
            check(f"[{label}] working proxy: its requests went through the proxy",
                  any(f"/collections/{COLLECTION_PROXIED}/changeset" in t for t in asked), asked)
            check(f"[{label}] working proxy: Remote Settings synced the collection and holds its record",
                  got["records"] == ["record"], got)
            check(f"[{label}] working proxy: no channel was opened with bypassProxy set",
                  after["bypass"] == before["bypass"], after["bypass"])

            # With no proxy.
            local = LocalServer(COLLECTION_DIRECT)
            p0 = len(proxy.seen)
            before = script(COUNTS)
            got = script(POLL, local.url, COLLECTION_DIRECT, True)
            after = script(COUNTS)
            hosts = sorted({h for _, h, _ in proxy.seen[p0:]})
            print(f"[{label}] poll with no proxy: {got}; the local server answered {local.paths}; "
                  f"proxy saw {hosts}")
            check(f"[{label}] no proxy: the poll succeeded", got["error"] is None, got)
            check(f"[{label}] no proxy: the local server answered it",
                  any(f"/collections/{COLLECTION_DIRECT}/changeset" in p for p in local.paths), local.paths)
            check(f"[{label}] no proxy: Remote Settings synced the collection and holds its record",
                  got["records"] == ["record"], got)
            check(f"[{label}] no proxy: no channel was opened with bypassProxy set",
                  after["bypass"] == before["bypass"], after["bypass"])
            check(f"[{label}] no proxy: the proxy setting is back afterwards", got["proxyType"] == 1, got)

        direct = script("return window.__glyphDirect || [];")
    finally:
        browser.stop()
        proxy.shutdown()
        if local:
            local.shutdown()

    stopped = net.judge_direct(f"[{label}] the whole session", direct, check)
    for d in stopped:
        print(f"NOTE: [{label}] stopped without a proxy before reaching the network: {d['url'][:120]} ({d['status']})")
    print(f"[{label}] hosts the proxy saw: {', '.join(sorted({h for _, h, _ in proxy.seen})) or 'none'}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="browser executable")
    ap.add_argument("--wait", type=float, default=15, help="seconds to watch after startup")
    args = ap.parse_args(argv)

    run = _load("compat_run", ROOT / "tests" / "compat" / "run.py")
    net = _load("newtab_network_check", HERE / "newtab_network_check.py")
    check = Check()
    with tempfile.TemporaryDirectory(prefix="glyph-proxy-bypass-") as work:
        try:
            session(run, net, args, work, "glyph.cfg alone", None, "full", check)
            session(run, net, args, work, "profile says true", True, "refusing", check)
            session(run, net, args, work, "proxy unreachable", None, "unreachable", check)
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

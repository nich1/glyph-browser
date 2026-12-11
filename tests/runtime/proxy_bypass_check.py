#!/usr/bin/env python3
"""Runtime check: Remote Settings never skips the user's proxy.

    tests/runtime/proxy_bypass_check.py --browser PATH [--wait S]

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile and Glyph's own settings, driven over
Marionette by tests/compat/run.py's Browser, behind a proxy on 127.0.0.1
(PROXY_PREFS) that records each request's host and refuses it, as
tests/runtime/newtab_network_check.py's RefusingProxy does, except for
FAKE_HOST, for which it answers as a Remote Settings server would.

Firefox 162.0's Remote Settings fetch retries a request that failed through a
proxy with bypassProxy set (services/settings/Utils.sys.mjs:249-267, :298),
unless network.proxy.allow_bypass is false: ServiceRequest reads it before it
sets bypassProxy (toolkit/modules/ServiceRequest.sys.mjs:133-135, :149-151),
and so does the retry (Utils.sys.mjs:260). A channel with bypassProxy never
asks the proxy service (netwerk/protocol/http/nsHttpChannel.cpp:8074-8076).
The pref is true unless Firefox is built with proxy bypass protection
(modules/libpref/init/StaticPrefList.yaml:16409-16416); Glyph locks it false
in settings/glyph.cfg (issue #118).

The other checks' proxy prefs (newtab_network_check.py's proxy_prefs) set
network.proxy.allow_bypass false themselves, so they cannot tell whether the
build does. This check never takes it from there: PROXY_PREFS is proxy_prefs
without that pref. It runs two fresh profiles:

1. "glyph.cfg alone": the profile does not set network.proxy.allow_bypass.
2. "profile says true": the profile sets it true, as the harness's opposite,
   or a user in about:config, would. A locked pref reads its locked value
   whatever the profile says (modules/libpref/Preferences.cpp:1291), so the
   result must be the same.

In each it checks:

- the pref: false, locked, false on the default branch, and the glyph.cfg
  Firefox loaded (general.config.filename in the GRE directory,
  extensions/pref/autoconfig/src/nsReadConfig.cpp:252) has the lockPref line;
  whether the profile has a user value (1: none, 2: true, still ignored);
- ServiceRequest's bypassProxyEnabled is false, and a channel cannot be told
  to skip the proxy: setting nsIHttpChannelInternal.bypassProxy fails and it
  reads false (netwerk/protocol/http/HttpBaseChannel.cpp:4145-4166);
- a Remote Settings poll of Mozilla's server (Utils.SERVER_URL as the build
  has it) with the refusing proxy: the proxy sees it and refuses it, the poll
  fails, and Remote Settings does not retry without the proxy:
  ServiceRequest.logProxySource, which Utils.fetch calls only just before
  that retry (Utils.sys.mjs:265), is never called for "remote-settings"; no
  channel is opened with bypassProxy set; and, for the whole session (startup
  included), WATCH's stop observer sees no channel try the network without
  the proxy.

And in run 1, that Remote Settings still works:

- through a working proxy: a poll with Utils.SERVER_URL at http://FAKE_HOST/v1
  goes to the proxy, which answers it, and Remote Settings syncs a collection
  of the check's own (COLLECTION_PROXIED, signature checks off for it) and
  holds its record;
- with no proxy: network.proxy.type 0 for the poll's duration (the setting
  "No proxy"; Firefox's default is 5, the system's proxy settings,
  modules/libpref/init/StaticPrefList.yaml:16354; restored after),
  Utils.SERVER_URL
  at a Remote Settings server on localhost, and Remote Settings syncs
  COLLECTION_DIRECT from it, with no channel opened with bypassProxy and
  nothing reaching the refusing proxy for it. localhost is never sent through
  a proxy (network.proxy.allow_hijacking_localhost, false,
  StaticPrefList.yaml:15636), so this sync is the same with a proxy set;
  what the step changes is that the whole browser has none.

On Linux CI it runs under scripts/ci/net_guard.py with
--allow-dns-file tests/runtime/startup_dns.txt: a retry without the proxy
looks up firefox.settings.services.mozilla.com, which the guard refuses and
fails on, so nothing reaches the network.

A Glyph build of main before issue #118 (Firefox 162.0, no lock) fails: the
pref is true and unlocked, a channel takes bypassProxy, and the poll of
Mozilla's server is retried without the proxy (logProxySource called, a
bypassProxy channel opened, the stop observer and the guard see it).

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

PREF = "network.proxy.allow_bypass"
LOCK_LINE = f'lockPref("{PREF}", false);'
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

PREF_STATE = _async(f"""
const P = Services.prefs;
const name = {json.dumps(PREF)};
const {{ ServiceRequest }} = ChromeUtils.importESModule("resource://gre/modules/ServiceRequest.sys.mjs");
const out = {{
  value: P.getBoolPref(name),
  locked: P.prefIsLocked(name),
  defaultValue: P.getDefaultBranch("").getBoolPref(name),
  userValue: P.prefHasUserValue(name),
  bypassProxyEnabled: new ServiceRequest().bypassProxyEnabled,
  cfgName: P.getDefaultBranch("").getStringPref("general.config.filename", ""),
  cfgHasLock: null,
}};
if (out.cfgName) {{
  const file = Services.dirsvc.get("GreD", Ci.nsIFile);
  file.append(out.cfgName);
  try {{
    out.cfgHasLock = (await IOUtils.readUTF8(file.path)).split(/\\r?\\n/).includes({json.dumps(LOCK_LINE)});
  }} catch (e) {{
    out.cfgHasLock = String(e);
  }}
}}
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


def proxy_prefs(net, port):
    """newtab_network_check.py's proxy prefs without network.proxy.allow_bypass:
    the value must come from the build."""
    prefs = net.proxy_prefs(port)
    prefs.pop(PREF)
    return prefs


def session(run, net, args, work, label, user_value, full, check):
    proxy = Proxy()
    prefs = {"remote.prefs.recommended": False, **proxy_prefs(net, proxy.server_address[1])}
    if user_value is not None:
        prefs[PREF] = user_value
    check(f"[{label}] the profile's prefs set {PREF} only as this run says",
          prefs.get(PREF) == user_value, prefs.get(PREF))
    browser = run.Browser(args.browser, Path(work) / label.replace(" ", "-"))
    local = None
    try:
        browser.start(prefs=prefs)
        script = lambda body, *a: browser.script("chrome", body, list(a))
        script(net.WATCH)
        script(HOOKS)
        time.sleep(args.wait)

        state = script(PREF_STATE)
        print(f"[{label}] {PREF}: {json.dumps(state)}")
        check(f"[{label}] {PREF} reads false", state["value"] is False, state)
        check(f"[{label}] {PREF} is locked", state["locked"] is True, state)
        check(f"[{label}] {PREF} is false on the default branch", state["defaultValue"] is False, state)
        check(f"[{label}] the glyph.cfg Firefox loaded has {LOCK_LINE}", state["cfgHasLock"] is True, state)
        check(f"[{label}] the profile has {'no' if user_value is None else 'its own'} user value of {PREF}",
              state["userValue"] is (user_value is not None), state)
        check(f"[{label}] ServiceRequest's bypassProxyEnabled is false", state["bypassProxyEnabled"] is False, state)

        got = script(SET_BYPASS)
        print(f"[{label}] setting bypassProxy on a channel: {got}")
        check(f"[{label}] a channel cannot be told to skip the proxy (bypassProxy refused, reads false)",
              got["error"] is not None and got["reads"] is False, got)

        before = script(COUNTS)
        p0 = len(proxy.seen)
        got = script(POLL, None, None, False)
        time.sleep(3)
        after = script(COUNTS)
        hosts = sorted({h for _, h, _ in proxy.seen[p0:]})
        retries = [r for r in after["retries"][len(before["retries"]):] if r["service"] == "remote-settings"]
        bypass = after["bypass"][len(before["bypass"]):]
        print(f"[{label}] poll of {got['server']}: {got['error']}; proxy saw {hosts}; "
              f"retries {retries}; bypassProxy channels {bypass}")
        check(f"[{label}] refusing proxy: the poll of Mozilla's server went to the proxy", RS_HOST in hosts, hosts)
        check(f"[{label}] refusing proxy: the poll failed", got["error"] is not None, got)
        check(f"[{label}] refusing proxy: Remote Settings did not retry without the proxy "
              "(ServiceRequest.logProxySource not called)", not retries, retries)
        check(f"[{label}] refusing proxy: no channel was opened with bypassProxy set", not bypass, bypass)

        if full:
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
            session(run, net, args, work, "glyph.cfg alone", None, True, check)
            session(run, net, args, work, "profile says true", True, False, check)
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

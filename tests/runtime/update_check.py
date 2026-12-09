#!/usr/bin/env python3
"""The browser's side of an update, in a build with the updater.

    tests/runtime/update_check.py --install DIR --mar FILE --newer V
        [--older V ...] [--plain-download]
        [--feed FEED --channel C --target T]

DIR is an installed or unpacked build with the updater, which this script
changes: it adds an AppUpdateURL policy to DIR/distribution/policies.json, so
give it a copy. FILE is a complete MAR for the --newer version.

The script serves an update feed on 127.0.0.1 and starts the browser headless
with a fresh profile, driven over Marionette (tests/compat/run.py's Browser).
In the browser's chrome context it runs Firefox's own update check
(nsIUpdateChecker.checkForUpdates) and update choice
(nsIApplicationUpdateService.selectUpdate) once per offered version:

  --older V   an update with appVersion V must not be chosen. Give the
              installed build's own update version and older ones: the
              replays patches/updater/030-update-version.patch refuses.
  --newer V   an update with appVersion V must be chosen, and then
              downloaded with downloadUpdate into the browser's update
              directory: the update service reaches STATE_PENDING with V as
              its ready update, and the feed served the whole MAR.

Each offer has a build ID the installed build does not have, as a replay of
another build would.

--feed FEED serves a feed as scripts/release/feed.py wrote it (FEED holds
update/<channel>/<target>/update.xml) instead of a made-up offer, for the
--newer check and the download, and the AppUpdateURL policy then keeps
Glyph's own path, /update/%CHANNEL%/%BUILD_TARGET%/update.xml
(patches/updater/010-update-url.patch). The browser must ask for
update/C/T/update.xml exactly, its built-in update URL
(Services.appinfo.updateURL, which an AppUpdateURL policy replaces,
toolkit/mozapps/update/UpdateService.sys.mjs:5501-5509, before
UpdateUtils.formatUpdateURL fills in the variables, :5524) must be
feed.py's FEED_URL, and the feed's offer must be FILE, at its GitHub Releases
address, for appVersion --newer. The MAR is served from 127.0.0.1 in place
of that address. The --older offers stay made up, on the same path.

--plain-download also checks that the MAR came through Firefox's own
downloader, not Windows' Background Intelligent Transfer Service (BITS):
AppConstants.MOZ_BITS_DOWNLOAD is false, the downloaded patch has no BITS
job (the bitsId and bitsResult properties the BITS path sets,
toolkit/mozapps/update/UpdateService.sys.mjs:6582 and :7103), and every
request for the MAR carried the browser's user agent rather than BITS's.

Test-only prefs, in the profile: app.update.disabledForTesting false, since
Marionette's recommended prefs set it to true and the update service then
refuses to work (toolkit/mozapps/update/UpdateServiceStub.sys.mjs:198-216);
app.update.staging.enabled false, so the download stops at STATE_PENDING
without running the updater; app.update.lastUpdateTime.background-update-timer
the time of the start, so the browser's own background check is not due for
app.update.interval (6 hours) and does not run during the test
(toolkit/components/timermanager/UpdateTimerManager.sys.mjs:201-207 read it,
:246 fires the check at that time plus the interval).

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import http.server
import importlib.util
import json
import re
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
# A build ID no build has: each offer is "another build".
OFFER_BUILD_ID = "20990101000000"
# Where feed.py's MARs live, and the URL every build asks (feed.py, FEED_URL).
RELEASES = "https://github.com/nich1/glyph-browser/releases"
FEED_URL = "https://nich1.github.io/glyph-updates/update/%CHANNEL%/%BUILD_TARGET%/update.xml"


def _load_run():
    spec = importlib.util.spec_from_file_location("compat_run", ROOT / "tests" / "compat" / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Feed:
    """A static feed on 127.0.0.1: update.xml and the MAR, with byte ranges,
    which Firefox's incremental downloader asks for. Records each request."""

    def __init__(self, mar, feed_dir=None):
        self.mar = Path(mar).read_bytes()
        self.xml = b"<?xml version=\"1.0\"?><updates></updates>"
        self.requests = []
        # --feed: update.xml files from feed.py, served at their own paths
        # unless an offer() replaces them; the MAR at /download/<its name>.
        self.feed_dir = Path(feed_dir) if feed_dir else None
        self.override = None
        self.mar_path = f"/download/{Path(mar).name}" if feed_dir else "/update.mar"
        feed = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_HEAD(self):
                # BITS asks for the size first; the browser's downloader doesn't.
                self._log("HEAD")
                if self.path.split("?", 1)[0] == feed.mar_path:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(len(feed.mar)))
                    self.send_header("Accept-Ranges", "bytes")
                    self.end_headers()
                else:
                    self.send_response(404)
                    self.end_headers()

            def _log(self, method):
                feed.requests.append(
                    {"method": method, "path": self.path.split("?", 1)[0],
                     "range": self.headers.get("Range"),
                     "user_agent": self.headers.get("User-Agent")})

            def do_GET(self):
                path = self.path.split("?", 1)[0]
                self._log("GET")
                if feed.feed_dir is None and path == "/update.xml":
                    self._send(200, feed.xml, "text/xml")
                elif feed.feed_dir is not None and path.startswith("/update/") and path.endswith("/update.xml"):
                    if feed.override is not None:
                        self._send(200, feed.override, "text/xml")
                        return
                    f = feed.feed_dir / path.lstrip("/")
                    if ".." in path.split("/") or not f.is_file():
                        self._send(404, b"", "text/plain")
                        return
                    self._send(200, feed.local(f.read_text(encoding="utf-8")).encode(), "text/xml")
                elif path == feed.mar_path:
                    self._send_mar()
                else:
                    self._send(404, b"", "text/plain")

            def _send(self, code, body, ctype, extra=None):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def _send_mar(self):
                data, total = feed.mar, len(feed.mar)
                rng = self.headers.get("Range")
                if not rng:
                    self._send(200, data, "application/octet-stream", {"Accept-Ranges": "bytes"})
                    return
                try:
                    unit, spec = rng.split("=", 1)
                    start_s, end_s = spec.split("-", 1)
                    start = int(start_s)
                    end = int(end_s) if end_s else total - 1
                except ValueError:
                    self._send(400, b"", "text/plain")
                    return
                if unit.strip() != "bytes" or start >= total:
                    self._send(416, b"", "text/plain", {"Content-Range": f"bytes */{total}"})
                    return
                end = min(end, total - 1)
                self._send(206, data[start:end + 1], "application/octet-stream",
                           {"Content-Range": f"bytes {start}-{end}/{total}", "Accept-Ranges": "bytes"})

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def local(self, xml):
        """A feed.py file with the MAR's GitHub Releases address replaced by
        this server's."""
        return re.sub(re.escape(RELEASES) + r"/download/[^/\"]+/", f"{self.url}/download/", xml)

    def offer(self, version):
        if self.feed_dir is not None:
            self.override = self.made_up(version)
            return
        self.xml = self.made_up(version)

    def made_up(self, version):
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n<updates>\n'
            f'  <update type="minor" appVersion="{version}" displayVersion="{version}" '
            f'buildID="{OFFER_BUILD_ID}" detailsURL="{self.url}/details">\n'
            f'    <patch type="complete" URL="{self.url}{self.mar_path}" size="{len(self.mar)}"/>\n'
            "  </update>\n</updates>\n"
        ).encode()

    def use_feed(self):
        self.override = None

    def close(self):
        self.server.shutdown()


CHECK = """
return (async () => {
  const CS = Cc["@mozilla.org/updates/update-checker;1"].getService(Ci.nsIUpdateChecker);
  const AUS = Cc["@mozilla.org/updates/update-service;1"]
    .getService(Ci.nsIApplicationUpdateService);
  const { AppConstants } = ChromeUtils.importESModule(
    "resource://gre/modules/AppConstants.sys.mjs");
  const out = {
    appVersion: Services.appinfo.version,
    baseURL: Services.appinfo.updateURL,
    buildID: Services.appinfo.appBuildID,
    updater: AppConstants.MOZ_UPDATER,
    bits: AppConstants.MOZ_BITS_DOWNLOAD,
    disabled: AUS.disabled,
    canCheck: AUS.canCheckForUpdates,
    url: await CS.getUpdateURL(CS.FOREGROUND_CHECK),
  };
  const result = await CS.checkForUpdates(CS.FOREGROUND_CHECK).result;
  out.checksAllowed = result.checksAllowed;
  out.succeeded = result.succeeded;
  out.offered = result.updates.map(u => u.appVersion);
  const update = await AUS.selectUpdate(result.updates);
  out.selected = update ? update.appVersion : null;
  return out;
})();
"""

DOWNLOAD = """
const [timeoutMs] = arguments;
return (async () => {
  const CS = Cc["@mozilla.org/updates/update-checker;1"].getService(Ci.nsIUpdateChecker);
  const AUS = Cc["@mozilla.org/updates/update-service;1"]
    .getService(Ci.nsIApplicationUpdateService);
  const UM = Cc["@mozilla.org/updates/update-manager;1"].getService(Ci.nsIUpdateManager);
  const result = await CS.checkForUpdates(CS.FOREGROUND_CHECK).result;
  const update = await AUS.selectUpdate(result.updates);
  if (!update) {
    return { error: "no update chosen" };
  }
  const out = { started: await AUS.downloadUpdate(update), success: AUS.DOWNLOAD_SUCCESS };
  const deadline = Date.now() + timeoutMs;
  while (AUS.currentState != AUS.STATE_PENDING && Date.now() < deadline) {
    await new Promise(r => setTimeout(r, 500));
  }
  out.state = AUS.currentState;
  out.pending = AUS.STATE_PENDING;
  const ready = await UM.getReadyUpdate();
  out.ready = ready ? ready.appVersion : null;
  out.readyState = ready ? ready.state : null;
  // UpdatePatch is also a property bag, read as Firefox does at
  // UpdateService.sys.mjs:1609-1611;
  // its getProperty gives null for a name it does not hold.
  const patch = ready && ready.selectedPatch
    ? ready.selectedPatch.QueryInterface(Ci.nsIWritablePropertyBag) : null;
  out.bitsId = patch ? patch.getProperty("bitsId") : null;
  out.bitsResult = patch ? patch.getProperty("bitsResult") : null;
  const mar = Services.dirsvc.get("UpdRootD", Ci.nsIFile);
  mar.append("updates");
  mar.append("0");
  mar.append("update.mar");
  out.marPath = mar.path;
  out.marSize = mar.exists() ? mar.fileSize : -1;
  return out;
})();
"""

failures = 0


def ok(msg):
    print(f"PASS  {msg}")


def fail(msg):
    global failures
    failures += 1
    print(f"FAIL  {msg}")


def add_policy(install, url):
    dist = Path(install) / "distribution"
    dist.mkdir(exist_ok=True)
    path = dist / "policies.json"
    data = json.loads(path.read_text()) if path.is_file() else {"policies": {}}
    data.setdefault("policies", {})["AppUpdateURL"] = url
    path.write_text(json.dumps(data, indent=2) + "\n")


def find_exe(install):
    for name in ("glyph.exe", "glyph"):
        p = Path(install) / name
        if p.is_file():
            return p
    raise SystemExit(f"no glyph or glyph.exe in {install}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--install", required=True)
    ap.add_argument("--mar", required=True)
    ap.add_argument("--newer", required=True)
    ap.add_argument("--older", action="append", default=[])
    ap.add_argument("--plain-download", action="store_true")
    ap.add_argument("--timeout", type=int, default=300, help="seconds the download may take")
    ap.add_argument("--feed", help="a feed as scripts/release/feed.py wrote it")
    ap.add_argument("--channel", help="with --feed: the channel the build must ask for")
    ap.add_argument("--target", help="with --feed: the build target it must ask for")
    args = ap.parse_args(argv)
    if args.feed and not (args.channel and args.target):
        ap.error("--feed needs --channel and --target")
    want_path = f"/update/{args.channel}/{args.target}/update.xml" if args.feed else None
    if args.feed:
        served = Path(args.feed) / want_path.lstrip("/")
        if not served.is_file():
            raise SystemExit(f"{served} does not exist: the feed has no file for {args.channel} and {args.target}")
        xml = served.read_text(encoding="utf-8")
        want_url = f"{RELEASES}/download/"
        if f'URL="{want_url}' not in xml or f'/{Path(args.mar).name}"' not in xml \
                or f'appVersion="{args.newer}"' not in xml:
            raise SystemExit(f"{served} does not offer {Path(args.mar).name} from {want_url} as appVersion {args.newer}:\n{xml}")
        print(f"      feed file {want_path}:\n{xml}")

    run = _load_run()
    feed = Feed(args.mar, args.feed)
    if args.feed:
        add_policy(args.install, f"{feed.url}/update/%CHANNEL%/%BUILD_TARGET%/update.xml")
    else:
        add_policy(args.install, f"{feed.url}/update.xml")
    work = Path(tempfile.mkdtemp(prefix="glyph-update-check-"))
    browser = run.Browser(find_exe(args.install), work)
    try:
        try:
            browser.start(prefs={
                "app.update.disabledForTesting": False,
                "app.update.staging.enabled": False,
                "app.update.lastUpdateTime.background-update-timer": int(time.time()),
                "app.update.log": True,
            })
        except run.BrowserDied as e:
            print(f"FAIL  the browser did not start: {e}")
            print(browser.log_tail())
            return 2
        browser.send("WebDriver:SetTimeouts", {"script": (args.timeout + 60) * 1000})

        for version in args.older:
            feed.offer(version)
            got = browser.script("chrome", CHECK)
            print(f"      offered {version}: {json.dumps(got)}")
            if not (got["checksAllowed"] and got["succeeded"] and got["offered"] == [version]):
                fail(f"the update check did not read the offer of {version} from {feed.url}")
            elif got["selected"] is None:
                ok(f"an update with appVersion {version} is not chosen "
                   f"(installed: Firefox {got['appVersion']}, build ID {got['buildID']})")
            else:
                fail(f"an update with appVersion {version} is chosen as newer")

        if args.feed:
            feed.use_feed()
            before_check = len(feed.requests)
        else:
            feed.offer(args.newer)
        got = browser.script("chrome", CHECK)
        print(f"      offered {args.newer}: {json.dumps(got)}")
        if got["selected"] == args.newer:
            ok(f"an update with appVersion {args.newer} is chosen")
        else:
            fail(f"an update with appVersion {args.newer} is not chosen")
        if args.feed:
            asked = sorted({r["path"] for r in feed.requests[before_check:] if r["path"].endswith("/update.xml")})
            if asked == [want_path]:
                ok(f"the browser asked for {want_path}, the feed file for its channel and build target")
            else:
                fail(f"the browser asked for {asked}, not {want_path}")
            if got.get("baseURL") == FEED_URL:
                ok(f"the build's own update URL is {FEED_URL}")
            else:
                fail(f"the build's own update URL is {got.get('baseURL')!r}, not {FEED_URL}")

        before = len(feed.requests)
        dl = browser.script("chrome", DOWNLOAD, [args.timeout * 1000])
        print(f"      download: {json.dumps(dl)}")
        mar_requests = [r for r in feed.requests[before:] if r["path"] == feed.mar_path]
        size = len(feed.mar)
        if dl.get("started") != dl.get("success"):
            fail(f"downloadUpdate did not start the download: {dl}")
        elif dl.get("state") != dl.get("pending") or dl.get("ready") != args.newer:
            fail(f"the download did not finish within {args.timeout} s as the ready update {args.newer}")
        elif dl.get("marSize") != size:
            fail(f"{dl.get('marPath')} has {dl.get('marSize')} bytes, the MAR {size}")
        else:
            ok(f"the update downloaded: {dl['marPath']}, {size} bytes, ready update {args.newer} "
               f"in state {dl['readyState']}, over {len(mar_requests)} request(s)")

        if args.plain_download:
            agents = sorted({r["user_agent"] or "" for r in mar_requests})
            print(f"      MAR requests: {json.dumps(mar_requests)}")
            if got.get("bits") is not False:
                fail(f"AppConstants.MOZ_BITS_DOWNLOAD is {got.get('bits')!r}, want false")
            else:
                ok("AppConstants.MOZ_BITS_DOWNLOAD is false: the build has no BITS downloads")
            if dl.get("bitsId") is not None or dl.get("bitsResult") is not None:
                fail(f"the patch has a BITS job: bitsId {dl.get('bitsId')!r}, bitsResult {dl.get('bitsResult')!r}")
            else:
                ok("the downloaded patch has no BITS job (no bitsId, no bitsResult)")
            if not mar_requests:
                fail("the feed saw no request for the MAR")
            elif any("BITS" in a or "Firefox/" not in a for a in agents):
                fail(f"the MAR was not fetched by the browser's own downloader: user agents {agents}")
            else:
                ok(f"every MAR request carried the browser's user agent: {agents}")
    except run.BrowserDied as e:
        fail(f"the browser died: {e}")
        print(browser.log_tail())
    except RuntimeError as e:
        fail(f"a script in the browser failed: {e}")
    finally:
        browser.stop()
        feed.close()
        shutil.rmtree(work, ignore_errors=True)

    if failures:
        print(f"update check FAILED: {failures}")
        return 1
    print("update check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

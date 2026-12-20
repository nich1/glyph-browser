#!/usr/bin/env python3
"""Top-sites smoke test: drive a Glyph build through a list of sites and report.

    tests/compat/run.py --browser PATH [--sites FILE] [--out DIR] [--timeout S]

PATH is the browser executable of an unpacked build (glyph or firefox). The
browser starts headless with a fresh profile and is driven over Marionette,
using the minimal client in scripts/check-package.py (no packages needed).

For each site in the list (tests/compat/sites.json by default) it records:
whether the page loaded (document.readyState "complete" within the timeout),
the final URL, the HTTP status of the top-level document when the browser
exposes it, the page title, the number of console errors from web content
during the visit, and a screenshot of the viewport.

It also reads back, in the browser's chrome context, every lockPref line of
glyph.cfg (--cfg, default settings/glyph.cfg) plus a few policy-managed Firefox Suggest prefs, once
after startup and again after the last site, and reports value and lock.

Once after startup it checks that Mozilla's site fixes are live: the built-in
add-on webcompat@mozilla.org is active and its interventions switch is on
(docs/site-interventions.md, section 6, step 1). If not, the run still visits
every site, and then exits 3.

Writes to DIR (default compat-results/): results.json, report.md and
screenshots/<site>.png. A site that fails is reported, not fatal.

Exit codes: 0 the run finished (whatever the sites did); 1 the harness broke
or the browser died and could not be restarted; 2 the browser did not start;
3 the run finished but Mozilla's site fixes are not live.
"""

import argparse
import base64
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
CFG = ROOT / "settings" / "glyph.cfg"


def _load_check_package():
    # scripts/check-package.py has a hyphen in its name, so load it by path.
    spec = importlib.util.spec_from_file_location(
        "check_package", ROOT / "scripts" / "check-package.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_cp = _load_check_package()
Marionette = _cp.Marionette
LOCKPREF = _cp.LOCKPREF

# Prefs Firefox Suggest's enterprise policy sets (docs/DEFAULTS.md, "Firefox
# Suggest"); reported for their value, not checked against glyph.cfg.
# Names: browser/app/profile/firefox.js:598, :610, :631 at Firefox 162.0.1.
EXTRA_PREFS = [
    "browser.urlbar.suggest.quicksuggest.all",
    "browser.urlbar.suggest.quicksuggest.sponsored",
    "browser.urlbar.quicksuggest.online.enabled",
]
# Mozilla's site fixes (docs/site-interventions.md). The add-on's id is in
# browser/extensions/webcompat/manifest.json:8; its interventions switch is
# extensions.webcompat.enable_interventions (modules/libpref/init/all.js:4243,
# read at browser/extensions/webcompat/lib/interventions.js:444-447, where a
# missing pref counts as on; this run is stricter and counts it as off);
# granularOverrides (all.js:795) is where
# Glyph's own per-site fixes go; remoteOverrides.enabled
# (StaticPrefList.yaml:18811) lets Mozilla's remote overrides apply.
WEBCOMPAT_ID = "webcompat@mozilla.org"
WEBCOMPAT_SWITCH = "extensions.webcompat.enable_interventions"
WEBCOMPAT_PREFS = [
    WEBCOMPAT_SWITCH,
    "privacy.fingerprintingProtection.granularOverrides",
    "privacy.fingerprintingProtection.remoteOverrides.enabled",
]
# Called out first in the report: docs/DEFAULTS.md notes its lock is not yet
# confirmed in a running build.
FOCUS_PREF = "browser.urlbar.quicksuggest.enabled"


class BrowserDied(Exception):
    """The connection to the browser broke: it crashed, hung or quit."""


# --- Scripts run inside the browser --------------------------------------------

READ_PREFS = """
const [names] = arguments;
const P = Services.prefs;
function read(n) {
  switch (P.getPrefType(n)) {
    case P.PREF_BOOL: return P.getBoolPref(n);
    case P.PREF_INT: return P.getIntPref(n);
    case P.PREF_STRING: return P.getStringPref(n);
    default: return null;
  }
}
return {
  prefs: names.map(n => ({name: n, exists: P.getPrefType(n) != P.PREF_INVALID,
                          locked: P.prefIsLocked(n), value: read(n)})),
  app: {name: Services.appinfo.name, version: Services.appinfo.version,
        buildID: Services.appinfo.appBuildID, os: Services.appinfo.OS},
};
"""

# The site-fix add-on's state. Returns a promise, which Marionette awaits, as
# READ_EXTENSION in scripts/checks/30-extensions.py does.
READ_WEBCOMPAT = """
const [id] = arguments;
return (async () => {
  const { AddonManager } = ChromeUtils.importESModule(
    "resource://gre/modules/AddonManager.sys.mjs");
  const addon = await AddonManager.getAddonByID(id);
  return {
    installed: !!addon,
    active: addon ? addon.isActive : false,
    version: addon ? addon.version : null,
  };
})();
"""

# Console errors from web content logged at or after a time (ms since epoch).
# Content processes forward their errors to the parent's console service
# (dom/ipc/ContentParent.cpp, RecvScriptErrorInternal), which keeps only the
# last 250 messages (xpcom/base/nsConsoleService.cpp), so a busy page can
# push older ones out: "capped" says the count may be a lower bound.
CONSOLE_ERRORS = """
const [since] = arguments;
const all = Services.console.getMessageArray() || [];
const errors = all.filter(m => m instanceof Ci.nsIScriptError
  && m.timeStamp >= since
  && !m.isFromChromeContext
  && !(m.flags & (Ci.nsIScriptError.warningFlag | Ci.nsIScriptError.infoFlag)));
return {
  messages: errors.map(m => [m.category, m.errorMessage.slice(0, 300)]),
  capped: all.length >= 250 && all[0].timeStamp >= since,
};
"""


def report_only(category):
    """True for console messages a page's Report-Only CSP causes.

    A Report-Only policy blocks nothing: the browser only logs what it would
    have blocked, at error level. Firefox names these CSP_CSPRO*
    (dom/security/nsCSPContext.cpp:1745-1850; nsCSPUtils.cpp:257 adds "CSP_").
    CSP_tooManyReports is logged when a page's violation reports hit the rate
    limit, at most once per 2 s window (nsCSPContext.cpp:1232-1247), for
    either kind of policy. Counting it here can drop only that notice: each
    enforced violation still logs its own CSP_CSP* message, which counts.
    """
    return category.startswith("CSP_CSPRO") or category == "CSP_tooManyReports"


def summarize_console(messages, capped):
    """Count error-level messages, keeping report-only CSP apart."""
    by_category = {}
    for category, _ in messages:
        by_category[category] = by_category.get(category, 0) + 1
    real = [(c, m) for c, m in messages if not report_only(c)]
    return {
        "console_errors": len(real),
        "console_report_only": len(messages) - len(real),
        "console_errors_capped": capped,
        "console_by_category": by_category,
        "console_samples": [f"[{c}] {m}" for c, m in real[:5]],
    }

PAGE_STATE = """
const nav = performance.getEntriesByType("navigation")[0];
return {
  readyState: document.readyState,
  url: location.href,
  title: document.title,
  status: nav && nav.responseStatus ? nav.responseStatus : null,
};
"""


# --- The browser ---------------------------------------------------------------


# Test-harness prefs for a restart on the same profile (profile=...). They
# are NOT Glyph product settings, and settings/glyph.cfg does not set them;
# whether Glyph itself turns the prompt off is the owner's decision.
#
# browser.shell.checkDefaultBrowser: the second start of a profile shows
# Firefox's "make this your default browser" prompt, a tab-modal
# Services.prompt.asyncConfirmEx (browser/components/DefaultBrowserCheck.sys.mjs:72),
# some time after startup: BrowserGlue._maybeShowDefaultBrowserPrompt runs
# as an idle startup task (browser/components/BrowserGlue.sys.mjs:1019-1022,
# :1596). The first start skips it (browser.shell.skipDefaultBrowserCheckOnFirstRun,
# true in browser/app/profile/firefox.js:293; DefaultBrowserCheck.sys.mjs:166-173,
# :205-215); the second shows it whenever the browser is not the system's
# default, as on CI. Marionette then refuses every command with "unexpected
# alert open: Unexpected confirmEx dialog" (test-macos.yml run 50568884043,
# attempt 1). With the pref false, shouldCheckDefaultBrowser is false
# (browser/components/shell/ShellService.sys.mjs:166-168) and
# _maybeShowDefaultBrowserPrompt skips only its `if (willPrompt)` block
# (BrowserGlue.sys.mjs:1648-1685): the prompt, and Nimbus's
# setToDefaultPrompt ready() and recordExposureEvent(), which read the local
# experiment store and record telemetry (toolkit/components/nimbus/
# ExperimentAPI.sys.mjs:570-578, :1055-1083) and fetch nothing. The
# ASRouter trigger after it still runs (BrowserGlue.sys.mjs:1688). All at
# FIREFOX_162_0_1_RELEASE.
RESTART_PREFS = {"browser.shell.checkDefaultBrowser": False}


class Browser:
    def __init__(self, exe, work):
        self.exe = Path(exe)
        self.work = Path(work)
        self.proc = None
        self.client = None
        self.log = None
        self.starts = 0

    def start(self, wait=120, prefs=None, profile=None):
        """prefs: extra user prefs, {name: value}, for a test that needs them.
        profile: an existing profile folder to start again (a restart), instead
        of a fresh one."""
        self.starts += 1
        restart = profile is not None
        if profile is None:
            profile = self.work / f"profile-{self.starts}"
            profile.mkdir(parents=True)
        else:
            profile = Path(profile)
            # The previous run's port; Marionette writes the new one.
            (profile / "MarionetteActivePort").unlink(missing_ok=True)
        self.profile = profile
        # Port 0: Marionette picks a free port and writes it to the profile.
        # Nothing else is set unless the caller asks: the test runs Glyph's
        # own settings.
        lines = ['user_pref("marionette.port", 0);']
        if restart:
            lines += [f"user_pref({json.dumps(k)}, {json.dumps(v)});" for k, v in RESTART_PREFS.items()]
        lines += [f"user_pref({json.dumps(k)}, {json.dumps(v)});" for k, v in (prefs or {}).items()]
        (profile / "user.js").write_text("\n".join(lines) + "\n")
        env = dict(os.environ)
        env["MOZ_HEADLESS"] = "1"
        # Lets Marionette run chrome-context scripts (reading prefs, the console)
        # (remote/components/RemoteAgent.sys.mjs, MOZ_REMOTE_ALLOW_SYSTEM_ACCESS).
        env["MOZ_REMOTE_ALLOW_SYSTEM_ACCESS"] = "1"
        self.log_path = self.work / f"browser-{self.starts}.log"
        self.log = open(self.log_path, "wb")
        cmd = [str(self.exe), "--headless", "--marionette", "--no-remote", "--profile", str(profile)]
        if sys.platform == "win32":
            # Windows starts through a launcher process that exits at once
            # unless told to wait.
            cmd.append("--wait-for-browser")
        try:
            self.proc = subprocess.Popen(cmd, env=env, stdout=self.log, stderr=subprocess.STDOUT)
        except OSError as e:
            raise BrowserDied(f"cannot run {self.exe}: {e}") from e
        port_file = profile / "MarionetteActivePort"
        deadline = time.time() + wait
        while not (port_file.exists() and port_file.read_text().strip()):
            if self.proc.poll() is not None or time.time() > deadline:
                raise BrowserDied(f"the browser did not start Marionette within {wait} seconds")
            time.sleep(0.5)
        self.client = Marionette(int(port_file.read_text().strip()))
        self.send("WebDriver:NewSession", {"capabilities": {"pageLoadStrategy": "normal"}})
        self.send("WebDriver:SetWindowRect", {"width": 1366, "height": 768})

    def send(self, command, params=None):
        """Send a command. Raises BrowserDied if the connection breaks and
        RuntimeError for an error Marionette reports."""
        try:
            return self.client.send(command, params)
        except (ConnectionError, OSError, socket.timeout, ValueError) as e:
            raise BrowserDied(f"{command}: {type(e).__name__}: {e}") from e

    def script(self, context, script, args=None):
        self.send("Marionette:SetContext", {"value": context})
        return self.send("WebDriver:ExecuteScript", {"script": script, "args": args or []})["value"]

    def log_tail(self, chars=3000):
        try:
            return self.log_path.read_text(errors="replace")[-chars:]
        except OSError:
            return ""

    def stop(self):
        if self.client is not None:
            try:
                self.client.send("Marionette:Quit", {"flags": ["eForceQuit"]})
            except Exception:
                pass
            try:
                self.client.sock.close()
            except OSError:
                pass
            self.client = None
        if self.proc is not None:
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            self.proc = None
        if self.log is not None:
            self.log.close()
            self.log = None
            keep_log(self.log_path)


def keep_log(path):
    """Copies a browser log into the folder $GLYPH_BROWSER_LOGS names, if it
    is set (test-macos.yml uploads it when a check fails): the checks' work
    folders are temporary and gone by then."""
    keep = os.environ.get("GLYPH_BROWSER_LOGS")
    if not keep or not path or not Path(path).is_file():
        return
    try:
        dest = Path(keep)
        dest.mkdir(parents=True, exist_ok=True)
        name = f"{time.strftime('%H%M%S')}-{os.getpid()}-{Path(path).parent.name}-{Path(path).name}"
        shutil.copyfile(path, dest / name)
    except OSError as e:
        print(f"could not keep {path}: {e}", file=sys.stderr)


# --- One site ------------------------------------------------------------------


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "site"


def visit(browser, site, timeout, shots, settle=0):
    """Load one site and return its result. Raises BrowserDied."""
    r = {
        "name": site["name"],
        "url": site["url"],
        "loaded": False,
        "ready_state": None,
        "final_url": None,
        "status": None,
        "title": None,
        "seconds": None,
        "console_errors": None,
        "console_report_only": None,
        "console_errors_capped": False,
        "console_by_category": {},
        "console_samples": [],
        "screenshot": None,
        "error": None,
    }
    if site.get("note"):
        r["note"] = site["note"]

    since = time.time() * 1000
    start = time.monotonic()
    nav_ok = False
    try:
        browser.send("Marionette:SetContext", {"value": "content"})
        browser.send("WebDriver:SetTimeouts", {"pageLoad": int(timeout * 1000), "script": 30000})
        browser.send("WebDriver:Navigate", {"url": site["url"]})
        nav_ok = True
    except RuntimeError as e:
        # Page-load timeout, an error page (DNS, TLS, connection reset), ...
        r["error"] = str(e)[:500]
    r["seconds"] = round(time.monotonic() - start, 1)
    # Single-page apps keep rendering after the load event; give them a moment
    # before the title and screenshot are taken.
    if nav_ok and settle:
        time.sleep(settle)

    try:
        state = browser.script("content", PAGE_STATE)
        r["ready_state"] = state["readyState"]
        r["final_url"] = state["url"]
        r["title"] = state["title"]
        r["status"] = state["status"]
    except RuntimeError as e:
        r["error"] = r["error"] or f"reading page state: {str(e)[:300]}"
        for key, cmd in (("final_url", "WebDriver:GetCurrentURL"), ("title", "WebDriver:GetTitle")):
            try:
                r[key] = browser.send(cmd)["value"]
            except RuntimeError:
                pass
    # Navigate returns once the page is "complete", or raises: page-load
    # timeout, error page (about:neterror, about:certerror; these also reach
    # "complete"), bad certificate. After a timeout the page read above can
    # still be the previous about:blank, so any navigation error means not loaded.
    r["loaded"] = nav_ok and r["ready_state"] == "complete" and r["final_url"] != "about:blank"
    # A 4xx/5xx page (often a bot challenge for CI's datacenter addresses)
    # renders, but it isn't the site working.
    if r["loaded"] and isinstance(r["status"], int) and r["status"] >= 400:
        r["loaded"] = False
        r["error"] = r["error"] or f"HTTP {r['status']}"

    try:
        browser.send("Marionette:SetContext", {"value": "content"})
        png = base64.b64decode(browser.send("WebDriver:TakeScreenshot", {"full": False})["value"])
        path = shots / f"{slug(site['name'])}.png"
        path.write_bytes(png)
        r["screenshot"] = f"screenshots/{path.name}"
    except RuntimeError as e:
        r["error"] = r["error"] or f"screenshot: {str(e)[:300]}"

    try:
        c = browser.script("chrome", CONSOLE_ERRORS, [since])
        r.update(summarize_console(c["messages"], c["capped"]))
    except RuntimeError as e:
        r["error"] = r["error"] or f"console: {str(e)[:300]}"

    # Leave the page so its scripts stop before the next visit.
    try:
        browser.send("Marionette:SetContext", {"value": "content"})
        browser.send("WebDriver:Navigate", {"url": "about:blank"})
    except RuntimeError:
        pass
    return r


# --- Settings ------------------------------------------------------------------


def locked_prefs(cfg=CFG):
    """lockPref("name", value) pairs from glyph.cfg, in file order."""
    if not cfg.is_file():
        return []
    return [(m[1], json.loads(m[2])) for m in LOCKPREF.finditer(cfg.read_text())]


def read_settings(browser, wanted):
    names = [n for n, _ in wanted]
    names += [n for n in [FOCUS_PREF] + EXTRA_PREFS + WEBCOMPAT_PREFS if n not in names]
    got = browser.script("chrome", READ_PREFS, [names])
    return got["app"], got["prefs"]


def judge_webcompat(addon, prefs):
    """Whether Mozilla's site fixes are live: the add-on is active and its
    interventions switch is on. prefs is a READ_PREFS reading."""
    switch = next((p for p in prefs or [] if p["name"] == WEBCOMPAT_SWITCH), None)
    switch_on = bool(switch and switch["exists"] and switch["value"] is True)
    addon = addon or {}
    return {
        "installed": bool(addon.get("installed")),
        "active": bool(addon.get("active")),
        "version": addon.get("version"),
        "switch_on": switch_on,
        "error": addon.get("error"),
        "ok": bool(addon.get("active")) and switch_on,
    }


def judge_prefs(wanted, start, end):
    """Combine the start and end readings into one row per pref."""
    want = dict(wanted)
    first = {p["name"]: p for p in start or []}
    rows = []
    for p in end or start or []:
        name = p["name"]
        row = {
            "name": name,
            "value": p["value"],
            "locked": p["locked"],
            "exists": p["exists"],
            "in_glyph_cfg": name in want,
        }
        if name in want:
            w = want[name]
            row["expected"] = w
            # type() too: in Python True == 1.
            row["ok"] = bool(p["locked"] and type(p["value"]) is type(w) and p["value"] == w)
        s = first.get(name)
        if s is not None and (s["value"], s["locked"]) != (p["value"], p["locked"]):
            row["at_start"] = {"value": s["value"], "locked": s["locked"]}
        rows.append(row)
    # The pref the docs flag goes first.
    rows.sort(key=lambda r: r["name"] != FOCUS_PREF)
    return rows


# --- Report --------------------------------------------------------------------


def cell(value, limit=80):
    """Text safe for one Markdown table cell."""
    if value is None or value == "":
        return ""
    text = " ".join(str(value).split())
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("<", "&lt;").replace(">", "&gt;")


def jsval(v):
    return json.dumps(v)


def render_report(results):
    sites = results["sites"]
    app = results.get("browser") or {}
    loaded = sum(1 for s in sites if s["loaded"])
    lines = ["## Compatibility smoke test", ""]
    if app:
        lines.append(
            f"Browser: {cell(app.get('name'))} {cell(app.get('version'))} "
            f"(build {cell(app.get('buildID'))}, {cell(app.get('os'))})."
        )
    if results.get("source"):
        lines.append(f"Build: {cell(results['source'], 200)}.")
    lines.append(f"Run: {results.get('started', '')}, page-load timeout {results.get('timeout')} s.")
    lines.append("")
    lines.append(f"**{loaded} of {len(sites)} sites loaded.** A failed site does not fail the job.")
    lines.append("")
    lines.append("| Site | Loaded | Status | Time | Console errors | Title | Final URL | Problem |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for s in sites:
        errors = s["console_errors"]
        if errors is None:
            errors_text = "n/a"
        else:
            errors_text = f"≥{errors}" if s.get("console_errors_capped") else str(errors)
            if s.get("console_report_only"):
                errors_text += f" (+{s['console_report_only']} report-only)"
        mark = "yes" if s["loaded"] else f"no ({cell(s['ready_state']) or 'not read'})"
        lines.append(
            "| "
            + " | ".join(
                [
                    cell(s["name"]),
                    mark,
                    cell(s["status"]) or "n/a",
                    f"{s['seconds']} s" if s["seconds"] is not None else "",
                    errors_text,
                    cell(s["title"], 60),
                    cell(s["final_url"], 70),
                    cell(s["error"], 120),
                ]
            )
            + " |"
        )
    lines.append("")
    lines.append(
        "Status is the HTTP status of the top-level document "
        "(`PerformanceNavigationTiming.responseStatus`), n/a when not exposed. "
        "Console errors count error-level console messages from web content during the "
        "visit (script errors, CSP and cookie rejections; categories in results.json); "
        "≥ means the browser's console buffer overflowed. "
        "Report-only counts messages from a site's Report-Only security policy, which "
        "blocks nothing; they are not counted as errors, but a flood of them can "
        "overflow the buffer."
    )

    wc = results.get("webcompat")
    if wc is not None:
        lines += ["", "### Mozilla's site fixes", ""]
        state = "active" if wc["active"] else ("installed but not active" if wc["installed"] else "not installed")
        if wc.get("error"):
            state = f"unreadable ({cell(wc['error'])})"
        switch = "on" if wc["switch_on"] else "off"
        verdict = "live" if wc["ok"] else "**NOT live**"
        lines.append(
            f"`{WEBCOMPAT_ID}` {cell(wc['version']) or ''} is {state}; "
            f"`{WEBCOMPAT_SWITCH}` is {switch}. Mozilla's site fixes are {verdict}."
        )

    prefs = results.get("prefs") or []
    if prefs:
        lines += ["", "### Locked settings, read back from the running build", ""]
        focus = next((p for p in prefs if p["name"] == FOCUS_PREF), None)
        if focus is not None:
            verdict = "locked" if focus["locked"] else "NOT locked"
            lines.append(
                f"`{FOCUS_PREF}` = `{jsval(focus['value'])}`, {verdict}"
                + (" (as glyph.cfg wants)." if focus.get("ok") else ".")
            )
            lines.append("")
        bad = [p for p in prefs if p.get("ok") is False]
        checked = [p for p in prefs if "ok" in p]
        if checked:
            lines.append(
                f"{len(checked) - len(bad)} of {len(checked)} `lockPref` lines of glyph.cfg in effect "
                "after the last site."
            )
        else:
            lines.append("No `lockPref` lines to check: the glyph.cfg given was empty or missing.")
        lines.append("")
        lines.append("| Pref | Value | Locked | glyph.cfg | OK | Changed since startup |")
        lines.append("|---|---|---|---|---|---|")
        for p in prefs:
            value = jsval(p["value"]) if p["exists"] else "(no such pref)"
            lines.append(
                "| "
                + " | ".join(
                    [
                        f"`{cell(p['name'])}`",
                        f"`{cell(value)}`",
                        "yes" if p["locked"] else "no",
                        f"`{cell(jsval(p['expected']))}`" if p["in_glyph_cfg"] else "not set",
                        {True: "yes", False: "**no**"}.get(p.get("ok"), ""),
                        cell(
                            f"was {jsval(p['at_start']['value'])}, "
                            f"{'locked' if p['at_start']['locked'] else 'unlocked'}"
                        )
                        if "at_start" in p
                        else "",
                    ]
                )
                + " |"
            )
    if results.get("harness_error"):
        lines += ["", f"**Harness error:** {cell(results['harness_error'], 500)}"]
    lines += ["", "Screenshots and results.json are in the run's `compat-results` artifact.", ""]
    return "\n".join(lines)


# --- Main ----------------------------------------------------------------------


def run(args):
    out = Path(args.out)
    shots = out / "screenshots"
    shots.mkdir(parents=True, exist_ok=True)
    sites = json.loads(Path(args.sites).read_text(encoding="utf-8"))["sites"]
    if args.only:
        keep = {n.lower() for n in args.only}
        sites = [s for s in sites if s["name"].lower() in keep]
    wanted = locked_prefs(Path(args.cfg))
    results = {
        "started": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "timeout": args.timeout,
        "source": args.source,
        "browser": None,
        "sites": [],
        "prefs": [],
        "webcompat": None,
        "harness_error": None,
    }
    work = Path(tempfile.mkdtemp(prefix="glyph-compat-"))
    browser = Browser(args.browser, work)
    code = 0

    def save():
        (out / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        (out / "report.md").write_text(render_report(results), encoding="utf-8")

    try:
        try:
            browser.start()
            results["browser"], start_prefs = read_settings(browser, wanted)
            try:
                addon = browser.script("chrome", READ_WEBCOMPAT, [WEBCOMPAT_ID])
            except RuntimeError as e:  # a failed read is a finding, not a failed start
                addon = {"error": str(e)}
            results["webcompat"] = judge_webcompat(addon, start_prefs)
        except (BrowserDied, RuntimeError) as e:
            results["harness_error"] = f"the browser did not start: {e}"
            print(browser.log_tail(), file=sys.stderr)
            save()
            return 2

        for site in sites:
            print(f"--> {site['name']}: {site['url']}", flush=True)
            try:
                r = visit(browser, site, args.timeout, shots, args.settle)
            except BrowserDied as e:
                r = {
                    "name": site["name"], "url": site["url"], "loaded": False,
                    "ready_state": None, "final_url": None, "status": None,
                    "title": None, "seconds": None, "console_errors": None,
                    "screenshot": None, "error": f"browser crashed or hung: {e}",
                }
                print(browser.log_tail(), file=sys.stderr)
                browser.stop()
                try:
                    browser.start()
                except (BrowserDied, RuntimeError) as e2:
                    results["sites"].append(r)
                    results["harness_error"] = f"the browser could not be restarted: {e2}"
                    code = 1
                    break
            results["sites"].append(r)
            print(
                f"    loaded={r['loaded']} status={r['status']} errors={r['console_errors']} "
                f"title={r['title']!r} error={r['error']!r}",
                flush=True,
            )

        if code == 0:
            try:
                _, end_prefs = read_settings(browser, wanted)
                results["prefs"] = judge_prefs(wanted, start_prefs, end_prefs)
                if not results["webcompat"]["ok"]:
                    code = 3
            except (BrowserDied, RuntimeError) as e:
                results["prefs"] = judge_prefs(wanted, start_prefs, None)
                results["harness_error"] = f"reading settings after the run: {e}"
                code = 1
    except Exception as e:  # anything else is a bug in the harness
        results["harness_error"] = f"{type(e).__name__}: {e}"
        code = 1
        raise
    finally:
        browser.stop()
        save()
        shutil.rmtree(work, ignore_errors=True)
    return code


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--browser", required=True, help="browser executable of an unpacked build")
    parser.add_argument("--sites", default=str(HERE / "sites.json"), help="site list (default: tests/compat/sites.json)")
    parser.add_argument("--out", default="compat-results", help="output folder (default: compat-results)")
    parser.add_argument("--timeout", type=float, default=45, help="page-load timeout per site, seconds (default: 45)")
    parser.add_argument("--cfg", default=str(CFG), help="glyph.cfg whose lockPref lines to check (default: settings/glyph.cfg)")
    parser.add_argument("--settle", type=float, default=3, help="seconds to wait after a load before reading the page (default: 3)")
    parser.add_argument("--only", nargs="*", help="run only these site names")
    parser.add_argument("--source", help="free text naming the build, shown in the report")
    args = parser.parse_args(argv)
    # Page titles can hold any character; never let printing one end the run.
    sys.stdout.reconfigure(errors="replace")
    code = run(args)
    report = Path(args.out) / "report.md"
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary and report.is_file():
        with open(summary, "a", encoding="utf-8") as f:
            f.write(report.read_text(encoding="utf-8"))
    print(f"wrote {report}" if report.is_file() else "no report written")
    return code


if __name__ == "__main__":
    sys.exit(main())

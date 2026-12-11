#!/usr/bin/env python3
"""Runtime check of Glyph's first-run screens in about:welcome, in a built browser.

    tests/runtime/firstrun_screens_check.py --browser PATH [--modules DIR] [--out DIR]

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile, driven over Marionette by
tests/compat/run.py's Browser, with Marionette's recommended prefs off
(remote.prefs.recommended false), because they replace the welcome page
with about:blank (remote/shared/RecommendedPreferences.sys.mjs:423). Then:

- the new profile's first tab is about:welcome, showing Glyph's first screen
  (GLYPH_FIRSTRUN_USE), not Firefox's own; the transitions and the language
  pack offer are off;
- the first screen has the question, the note beside it and three radios in
  a radiogroup named by the question; the keyboard reaches and operates it;
- each answer (personal device, school or work, shared or family, skipped)
  preselects the DNS behaviour and shows the reason docs/first-run.md
  (sections 2.2 and 5) gives, and keeping it writes the prefs section 2.2
  gives: network.trr.mode, network.trr.uri and network.trr.custom_uri,
  browser.search.suggest.enabled. The answer pref is set only between screen
  1 and screen 2. "School or work" never shows the provider screen;
- "Custom…" opens Settings at DNS over HTTPS and writes no provider;
- opened again with Mullvad, no search suggestions and the network's DNS
  already chosen, every screen preselects them, so pressing through changes
  nothing;
- with network.trr.mode and browser.search.suggest.enabled locked, the
  screens that would write them are not shown;
- during every flow, no HTTP request is made by the welcome page itself; the
  requests the browser makes meanwhile are printed.

Every flow records the screen ids the page renders, so a screen shown for an
instant before about:welcome's targeting replaces it is caught.

--modules DIR loads GlyphFirstRun.sys.mjs and GlyphFirstRunScreens.sys.mjs
from DIR instead of the built-in ones and opens about:welcome itself, to try
a change without a build. The first check (the new profile's first tab) then
does not apply, and the text checks fail unless the build has
browser/glyph/firstrun.ftl.

Stock Firefox 161.0.1, or a Glyph build without
patches/ui/120-first-run-screens.patch, fails the first check: a new profile
opens no about:welcome (the unofficial branding's and Glyph's
startup.homepage_welcome_url is empty).

With --out, a screenshot of each first-run screen is saved there.

A script run in the page returns null when the page's document goes away
while it runs: Marionette's executeScript is not retried after its window
actor is destroyed, and answers null instead
(remote/marionette/actors/MarionetteCommandsParent.sys.mjs:414-418 and
:473-485 in Firefox 161.0.1). The welcome page's last screen navigates the
tab to about:home, so a read of the page then can meet a document being
replaced. Waiting for the page to leave treats that as "not left yet" and
reads again; anywhere else a missing value fails "the check ran to the end"
with what was being read, not a TypeError.

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import base64
import importlib.util
import json
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

IN = "messaging-system-action.glyph.firstrun."
USE = IN + "use"
TRR_MODE = "network.trr.mode"
URI = "network.trr.uri"
CUSTOM_URI = "network.trr.custom_uri"
SUGGEST = "browser.search.suggest.enabled"
OUTPUTS = [TRR_MODE, URI, CUSTOM_URI, SUGGEST]
MULLVAD = "https://dns.mullvad.net/dns-query"
CLOUDFLARE = "https://cloudflare-dns.com/dns-query"

# The profile's prefs at start. No DoH confirmation query, so a provider the
# flows pick is not contacted (netwerk/dns/TRRService.cpp:851-853 in Firefox
# 161.0.1), as in firstrun_check.py.
START_PREFS = {
    "remote.prefs.recommended": False,
    "network.trr.confirmationNS": "skip",
}

# English text from browser/locales/en-US/browser/glyph/firstrun.ftl
# (patches/ui/120-first-run-screens.patch), with Glyph's brand name.
TEXT = {
    "title": "Welcome to Glyph",
    "question": "Where will you mostly use Glyph?",
    "note": "Your answer is only used to suggest settings. It stays on this device and is never sent anywhere.",
    "presets": "Recommended settings",
    "reason-personal": "Recommended: your lookups stay private on every network you join.",
    "reason-work": "Recommended: school and work networks often need their own DNS for filters and internal sites.",
    "reason-shared": "Recommended: private lookups, while family filters on your network keep working.",
    "reason-default": "Glyph’s default: private lookups, except on networks that ask browsers to use their DNS.",
    "dns": "Encrypted DNS provider",
    "suggest": "Search suggestions",
}

USE_IDS = {"personal": "glyph-use-a", "work": "glyph-use-b", "shared": "glyph-use-c"}


def _load_run():
    # Reuse the compatibility test's browser driver rather than a copy of it.
    spec = importlib.util.spec_from_file_location("compat_run", ROOT / "tests" / "compat" / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _async(body):
    # ExecuteScript waits for the promise an async body returns.
    return "return (async () => {" + body + "})();"


# --- Chrome context -------------------------------------------------------

# A copy of the modules given with --modules: chrome code loads system
# modules only from trusted schemes, so the folder is mapped to resource://.
LOAD_MODULES = """
const [dirUri] = arguments;
Services.io.getProtocolHandler("resource")
  .QueryInterface(Ci.nsIResProtocolHandler)
  .setSubstitution("glyph-firstrun-test", Services.io.newURI(dirUri));
const { GlyphFirstRun } = ChromeUtils.importESModule(
  "resource://glyph-firstrun-test/GlyphFirstRun.sys.mjs");
const { GlyphFirstRunScreens } = ChromeUtils.importESModule(
  "resource://glyph-firstrun-test/GlyphFirstRunScreens.sys.mjs");
GlyphFirstRun.init();
GlyphFirstRunScreens.init();
"""

# The tabs of the first window, and the settings about:welcome reads. The
# feature variables are what AboutWelcomeParent hands the page
# (browser/components/aboutwelcome/actors/AboutWelcomeParent.sys.mjs:416-424).
STARTUP_STATE = """
const { NimbusFeatures } = ChromeUtils.importESModule(
  "resource://nimbus/ExperimentAPI.sys.mjs");
const win = Services.wm.getMostRecentWindow("navigator:browser");
const vars = NimbusFeatures.aboutwelcome.getAllVariables();
let screens = null;
try {
  screens = JSON.parse(Services.prefs.getStringPref("browser.aboutwelcome.screens", ""));
} catch (e) {}
return {
  tabs: win ? win.gBrowser.tabs.map(t => t.linkedBrowser.currentURI.spec) : [],
  welcomeUrl: Services.prefs.getStringPref("startup.homepage_welcome_url", ""),
  screenIds: Array.isArray(screens) ? screens.map(s => s.id) : null,
  transitions: Services.prefs.getBoolPref("browser.aboutwelcome.transitions", true),
  languageMismatchEnabled: vars.languageMismatchEnabled,
};
"""

READ_PREFS = """
const [names] = arguments;
const P = Services.prefs;
const out = {};
for (const n of names) {
  const t = P.getPrefType(n);
  const value = t == P.PREF_INT ? P.getIntPref(n) : t == P.PREF_BOOL ? P.getBoolPref(n)
    : t == P.PREF_STRING ? P.getStringPref(n) : null;
  out[n] = { user: P.prefHasUserValue(n), value, locked: P.prefIsLocked(n) };
}
return out;
"""

# Sets the prefs a flow starts from: {name: value}, null clears the user
# value. A [value] array locks the pref at that default value.
SET_PREFS = """
const [prefs] = arguments;
const P = Services.prefs;
const D = P.getDefaultBranch("");
for (const [n, v] of Object.entries(prefs)) {
  if (v === null) {
    if (P.prefIsLocked(n)) {
      P.unlockPref(n);
    }
    P.clearUserPref(n);
    continue;
  }
  const value = Array.isArray(v) ? v[0] : v;
  const set = (b, x) => typeof x == "boolean" ? b.setBoolPref(n, x)
    : typeof x == "number" ? b.setIntPref(n, x) : b.setStringPref(n, x);
  if (Array.isArray(v)) {
    P.clearUserPref(n);
    set(D, value);
    P.lockPref(n);
  } else {
    set(P, value);
  }
}
"""

# Watches every HTTP channel the browser opens (http-on-opening-request) and
# whether the welcome page, or anything loaded into it, started it.
NET_START = """
const obs = {
  log: [],
  observe(subject) {
    const ch = subject.QueryInterface(Ci.nsIHttpChannel);
    const li = ch.loadInfo;
    const who = [li?.loadingPrincipal, li?.triggeringPrincipal]
      .map(p => p?.isSystemPrincipal ? "system" : (p?.spec || p?.origin || ""));
    let page = "";
    try {
      page = li?.browsingContext?.top?.currentURI?.spec || "";
    } catch (e) {}
    this.log.push({ url: ch.URI.spec, who, page });
  },
};
Services.obs.addObserver(obs, "http-on-opening-request");
// Each script runs in its own scope; the window keeps the observer.
Services.wm.getMostRecentWindow("navigator:browser").__glyphNet = obs;
"""

NET_STOP = """
const win = Services.wm.getMostRecentWindow("navigator:browser");
const obs = win.__glyphNet;
delete win.__glyphNet;
Services.obs.removeObserver(obs, "http-on-opening-request");
return obs.log;
"""

# The tabs open now, in the first window.
TABS = """
const win = Services.wm.getMostRecentWindow("navigator:browser");
return win.gBrowser.tabs.map(t => t.linkedBrowser.currentURI.spec);
"""

CLOSE_OTHER_TABS = """
const win = Services.wm.getMostRecentWindow("navigator:browser");
for (const t of [...win.gBrowser.tabs]) {
  if (!t.linkedBrowser.currentURI.spec.startsWith("about:welcome") &&
      !t.linkedBrowser.currentURI.spec.startsWith("about:home") &&
      win.gBrowser.tabs.length > 1) {
    win.gBrowser.removeTab(t);
  }
}
"""

# --- Content context (the about:welcome page) -----------------------------

PAGE_HELPERS = """
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function until(fn, ms = 15000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    try {
      const v = fn();
      if (v) {
        return v;
      }
    } catch (e) {}
    await sleep(50);
  }
  return fn();
}
const screenId = () =>
  (document.querySelector("main.screen")?.className.match(/GLYPH_FIRSTRUN_[A-Z]+|AW_[A-Z_]+/) || [null])[0];
const text = id => document.getElementById(id)?.textContent.trim() || "";
function state() {
  const container = document.querySelector(".multi-select-container");
  const label = document.getElementById("multi-stage-multi-select-label");
  const items = [...document.querySelectorAll(".multi-select-container input")].map(i => ({
    id: i.id,
    type: i.type,
    checked: i.checked,
    label: text(i.id + "-label"),
    description: text(i.id + "-description"),
  }));
  const note = document.getElementById("mainContentSubheader");
  return {
    id: screenId(),
    url: location.href,
    ready: document.readyState,
    title: text("mainContentHeader"),
    subtitle: note?.textContent.trim() || "",
    label: label?.textContent.trim() || "",
    role: container?.getAttribute("role") || "",
    labelledBy: container?.getAttribute("aria-labelledby") || "",
    noteBeforeGroup: !!(note && container &&
      note.compareDocumentPosition(container) & Node.DOCUMENT_POSITION_FOLLOWING),
    active: document.activeElement?.id || document.activeElement?.tagName || "",
    mainLabelledBy: document.querySelector("main.screen")?.getAttribute("aria-labelledby") || "",
    items,
  };
}
"""

# Starts recording the screen ids the page renders, in order, on the page's
# root element, and waits for the first screen and its text.
PAGE_WATCH = PAGE_HELPERS + """
await until(() => document.readyState == "complete" && screenId());
const root = document.documentElement;
root.dataset.glyphScreens = screenId();
new MutationObserver(() => {
  const id = screenId();
  const seen = root.dataset.glyphScreens.split(" ");
  if (id && seen[seen.length - 1] != id) {
    root.dataset.glyphScreens += " " + id;
  }
}).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["class"] });
await until(() => text("mainContentHeader"), 5000);
return state();
"""

PAGE_STATE = PAGE_HELPERS + "return state();"

# Waits for a screen (or for the page to leave about:welcome), then for its
# item text, and returns its state.
PAGE_WAIT = PAGE_HELPERS + """
const [want] = arguments;
await until(() => want == "LEFT" ? !location.href.startsWith("about:welcome") : screenId() == want);
if (want != "LEFT") {
  await until(() => [...document.querySelectorAll(".multi-select-container label")]
    .every(l => l.textContent.trim()), 5000);
  await sleep(300);
}
return state();
"""

# Clicks an item (by id) or a button ("primary", "secondary").
PAGE_CLICK = PAGE_HELPERS + """
const [what] = arguments;
const el = what == "primary" ? document.querySelector("button[value='primary_button']")
  : what == "secondary" ? document.querySelector("button[value='secondary_button']")
  : document.getElementById(what);
if (!el) {
  return false;
}
// After this script returns, so that a click that leaves the page does not
// unload the document under it.
setTimeout(() => el.click(), 0);
return true;
"""

PAGE_SCREENS = """
return (document.documentElement.dataset.glyphScreens || "").split(" ").filter(Boolean);
"""

KEY = {"tab": "", "enter": "", "down": "", "space": " "}


class NoValue(RuntimeError):
    """A script gave back nothing where a value was expected."""


class Check:
    def __init__(self, browser, results):
        self.b = browser
        self.results = results
        self.screens = []

    def check(self, name, ok, detail=""):
        self.results.append([name, bool(ok), str(detail)])
        return bool(ok)

    def chrome(self, script, args=None):
        return self.b.script("chrome", script, args)

    def chrome_value(self, what, script, args=None):
        """A chrome script that must return a value: NoValue if it does not."""
        value = self.chrome(script, args)
        if value is None:
            raise NoValue(f"reading {what} in the browser returned nothing")
        return value

    def content(self, what, script, args=None):
        """A script in the page that must return a value. Marionette returns
        null when the page's document goes away while the script runs: that
        is NoValue, naming what was read, rather than a None to subscript."""
        value = self.b.script("content", script, args)
        if value is None:
            tabs = self.chrome_value("the tabs", TABS)
            raise NoValue(f"reading {what} from the page returned nothing: its document went away "
                          f"while the script ran (tabs now {tabs})")
        return value

    def page(self, what, script, args=None):
        return self.content(what, _async(script), args)

    def prefs(self, names=OUTPUTS + [USE]):
        p = self.chrome_value("prefs", READ_PREFS, [names])
        missing = [n for n in names if n not in p]
        if missing:
            raise NoValue(f"reading prefs returned none for {missing}")
        return p

    def keys(self, *names):
        actions = []
        for n in names:
            actions += [{"type": "keyDown", "value": KEY[n]}, {"type": "keyUp", "value": KEY[n]}]
        self.b.send("WebDriver:PerformActions", {"actions": [{"type": "key", "id": "kb", "actions": actions}]})
        self.b.send("WebDriver:ReleaseActions", {})


def open_welcome(c):
    c.b.send("Marionette:SetContext", {"value": "content"})
    c.b.send("WebDriver:Navigate", {"url": "about:welcome"})
    return c.page("the first screen", PAGE_WATCH)


def left(state):
    # Another document, loaded: not the welcome page, and not the empty
    # document a tab can hold for a moment while the next one loads.
    return (not state["url"].startswith("about:welcome") and state["url"] != "about:blank"
            and state["ready"] == "complete")


def wait(c, screen):
    if screen != "LEFT":
        state = c.page(f"the page while waiting for {screen}", PAGE_WAIT, [screen])
        # The page's record goes with it when it navigates away.
        c.screens = c.content("the screens the page rendered", PAGE_SCREENS)
        return state
    # The page navigates away: poll until the tab shows another document,
    # loaded. A read that meets the welcome page's document being replaced
    # returns null (NoValue): the page has not left yet, so read again.
    deadline = time.time() + 30
    while True:
        try:
            state = c.page("the page while waiting for it to leave about:welcome", PAGE_STATE)
            if left(state):
                return state
            if time.time() > deadline:
                return state  # the caller's "reaches LEFT" check reports where it stayed
        except RuntimeError:
            if time.time() > deadline:
                raise
        time.sleep(0.3)


def checked(state):
    return [i["id"] for i in state["items"] if i["checked"]]


def item(state, item_id):
    return next((i for i in state["items"] if i["id"] == item_id), {})


def presets_expectation(c, use, state, recommended, reason):
    c.check(f"{use}: screen 2 is Recommended settings", state["id"] == "GLYPH_FIRSTRUN_PRESETS"
            and state["title"] == TEXT["presets"], f"{state['id']} {state['title']!r}")
    c.check(f"{use}: screen 2 preselects {recommended}", checked(state) == [f"glyph-dnsmode-{recommended}"],
            checked(state))
    c.check(f"{use}: the preselected item gives the reason for this use",
            item(state, f"glyph-dnsmode-{recommended}").get("description") == TEXT[reason],
            item(state, f"glyph-dnsmode-{recommended}").get("description"))
    c.check(f"{use}: screen 2 offers the three DNS behaviours in a radiogroup",
            [i["id"] for i in state["items"]] == ["glyph-dnsmode-always", "glyph-dnsmode-auto", "glyph-dnsmode-network"]
            and state["role"] == "radiogroup", [i["id"] for i in state["items"]])


def flow(c, name, steps, net_log):
    """Runs one pass through the screens. steps is a list of (action, arg):
    ("click", id), ("primary", None), ("secondary", None), ("keys", [...]),
    ("wait", screen id or "LEFT"), ("check", fn(state))."""
    c.chrome(NET_START)
    first = open_welcome(c)
    c.screens = [first["id"]]
    state = first
    try:
        for action, arg in steps:
            if action == "click":
                c.check(f"{name}: {arg} is on the page", c.page(f"{arg} to click", PAGE_CLICK, [arg]))
            elif action in ("primary", "secondary"):
                c.check(f"{name}: the {action} button is on the page",
                        c.page(f"the {action} button to click", PAGE_CLICK, [action]))
            elif action == "keys":
                c.keys(*arg)
                time.sleep(0.3)
            elif action == "wait":
                state = wait(c, arg)
                if not c.check(f"{name}: reaches {arg}", state["id"] == arg or (arg == "LEFT" and left(state)),
                               f"at {state['id']} {state['url']}"):
                    break
            elif action == "check":
                arg(state)
            elif action == "state":
                state = c.page("the page's state", PAGE_STATE)
    finally:
        screens = c.screens
        log = c.chrome_value("the network log", NET_STOP)
    net_log.append((name, log))
    page_requests = [r for r in log if r["page"].startswith("about:welcome")
                     or any(w.startswith("about:welcome") for w in r["who"])]
    c.check(f"{name}: the welcome page itself made no HTTP request", not page_requests,
            [r["url"] for r in page_requests])
    return first, state, screens


def run_checks(c, built_in, out):
    # 1. A new profile shows Glyph's screens.
    deadline = time.time() + 60
    start = c.chrome_value("the startup state", STARTUP_STATE)
    while built_in and not any(t.startswith("about:welcome") for t in start["tabs"]) and time.time() < deadline:
        time.sleep(0.5)
        start = c.chrome_value("the startup state", STARTUP_STATE)
    if built_in:
        on_welcome = any(t.startswith("about:welcome") for t in start["tabs"])
        if not c.check("a new profile's first tab is about:welcome", on_welcome,
                       f"tabs {start['tabs']}, startup.homepage_welcome_url {start['welcomeUrl']!r}"):
            return
        c.b.send("Marionette:SetContext", {"value": "content"})
        first = c.page("the first screen", PAGE_WATCH)
        c.check("about:welcome shows Glyph's first screen, not Firefox's",
                first["id"] == "GLYPH_FIRSTRUN_USE", first["id"])
    c.check("browser.aboutwelcome.screens holds Glyph's screens",
            start["screenIds"] and start["screenIds"][0] == "GLYPH_FIRSTRUN_USE"
            and "GLYPH_FIRSTRUN_SUGGEST" in start["screenIds"], start["screenIds"])
    c.check("about:welcome's transitions are off", start["transitions"] is False, start["transitions"])
    c.check("about:welcome's language pack offer is off (no addons.mozilla.org request)",
            start["languageMismatchEnabled"] is False, start["languageMismatchEnabled"])

    net = []
    shots = []

    def shot(label):
        if not out:
            return
        try:
            png = c.b.send("WebDriver:TakeScreenshot", {"full": False})["value"]
            path = Path(out) / f"firstrun-{len(shots) + 1}-{label}.png"
            path.write_bytes(base64.b64decode(png))
            shots.append(path)
        except RuntimeError as e:
            print(f"No screenshot: {e}")

    def reset():
        c.chrome(SET_PREFS, [{n: None for n in OUTPUTS + [USE]}])

    def no_use(name):
        return lambda s: c.check(f"{name}: no use answer is kept after screen 2",
                                 not c.prefs([USE])[USE]["user"])

    # 2. School or work, by keyboard: screen 1's text and structure, then the
    # network's DNS, no provider screen, suggestions kept.
    reset()

    def screen1(s):
        c.check("screen 1: title", s["title"] == TEXT["title"], s["title"])
        c.check("screen 1: the question names the radiogroup",
                s["role"] == "radiogroup" and s["labelledBy"] == "multi-stage-multi-select-label"
                and s["label"] == TEXT["question"], f"{s['role']} {s['labelledBy']} {s['label']!r}")
        c.check("screen 1: the privacy note is shown beside the question", s["subtitle"] == TEXT["note"],
                s["subtitle"])
        c.check("screen 1: the note comes before the options in reading order", s["noteBeforeGroup"])
        # The bundle focuses the screen's main element, named by the heading
        # and the note (aboutwelcome.bundle.js:1683-1697 and :2222-2229, in
        # Firefox 161.0.1).
        c.check("screen 1: focus starts on the screen, named by its heading",
                s["active"] == "MAIN" and s["mainLabelledBy"].startswith("mainContentHeader"),
                f"{s['active']} {s['mainLabelledBy']!r}")
        c.check("screen 1: three answers, none preselected",
                [i["id"] for i in s["items"]] == list(USE_IDS.values()) and not checked(s),
                [(i["id"], i["checked"]) for i in s["items"]])
        shot("use")

    def kb_reached(s):
        c.check("keyboard: Tab and an arrow key select an answer", checked(s) == [USE_IDS["work"]],
                f"checked {checked(s)}, focus on {s['active']}")

    def work_presets(s):
        presets_expectation(c, "work", s, "network", "reason-work")
        c.check("work: the answer is kept while screen 2 is shown",
                c.prefs([USE])[USE]["value"] == "work", c.prefs([USE])[USE])
        shot("presets-work")

    def work_after(s):
        p = c.prefs()
        c.check("work: network.trr.mode 5 (user value)", p[TRR_MODE]["user"] and p[TRR_MODE]["value"] == 5,
                p[TRR_MODE])

    def work_done(s):
        p = c.prefs()
        c.check("work: no provider and no suggestion pref written",
                not p[URI]["user"] and not p[CUSTOM_URI]["user"] and not p[SUGGEST]["user"], p)

    _, _, screens = flow(c, "work", [
        ("check", screen1),
        ("keys", ["tab", "down"]),
        ("state", None),
        ("check", kb_reached),
        ("keys", ["tab", "enter"]),
        ("wait", "GLYPH_FIRSTRUN_PRESETS"),
        ("check", work_presets),
        ("primary", None),
        ("wait", "GLYPH_FIRSTRUN_SUGGEST"),
        ("check", work_after),
        ("check", no_use("work")),
        ("primary", None),
        ("wait", "LEFT"),
        ("check", work_done),
    ], net)
    c.check("work: the provider screen is never rendered",
            "GLYPH_FIRSTRUN_DNS" not in screens, screens)

    # 3. Personal device: always encrypted, Mullvad, suggestions off.
    reset()

    def personal_dns(s):
        c.check("personal: screen 3 is the provider, Quad9 preselected",
                s["title"] == TEXT["dns"] and checked(s) == ["glyph-dns-quad9"]
                and [i["id"] for i in s["items"]] == ["glyph-dns-quad9", "glyph-dns-mullvad",
                                                      "glyph-dns-cloudflare", "glyph-dns-custom"],
                f"{s['title']!r} {checked(s)}")
        p = c.prefs()
        default_mode = p[TRR_MODE]["value"] if not p[TRR_MODE]["user"] else None
        # libpref keeps no user value equal to the default
        # (modules/libpref/Preferences.cpp:936-946): while glyph.cfg's default
        # mode is 2, "always" leaves none; with another default it must.
        c.check("personal: network.trr.mode 2, a user value unless 2 is the default",
                p[TRR_MODE]["value"] == 2 and (p[TRR_MODE]["user"] or default_mode == 2), p[TRR_MODE])
        shot("provider")

    def personal_suggest(s):
        p = c.prefs()
        c.check("personal: Mullvad written to network.trr.uri and network.trr.custom_uri",
                p[URI]["value"] == MULLVAD and p[CUSTOM_URI]["value"] == MULLVAD
                and p[URI]["user"] and p[CUSTOM_URI]["user"], (p[URI], p[CUSTOM_URI]))
        c.check("screen 4: suggestions, checked", s["title"] == TEXT["suggest"]
                and checked(s) == ["glyph-suggest"], f"{s['title']!r} {checked(s)}")
        shot("suggest")

    def personal_done(s):
        p = c.prefs()
        c.check("personal: browser.search.suggest.enabled false (user value)",
                p[SUGGEST]["user"] and p[SUGGEST]["value"] is False, p[SUGGEST])
        c.check("personal: the flow ends on the new tab page", s["url"].startswith("about:home"), s["url"])

    _, _, screens = flow(c, "personal", [
        ("click", USE_IDS["personal"]),
        ("primary", None),
        ("wait", "GLYPH_FIRSTRUN_PRESETS"),
        ("check", lambda s: presets_expectation(c, "personal", s, "always", "reason-personal")),
        ("primary", None),
        ("wait", "GLYPH_FIRSTRUN_DNS"),
        ("check", personal_dns),
        ("check", no_use("personal")),
        ("click", "glyph-dns-mullvad"),
        ("primary", None),
        ("wait", "GLYPH_FIRSTRUN_SUGGEST"),
        ("check", personal_suggest),
        ("click", "glyph-suggest"),
        ("primary", None),
        ("wait", "LEFT"),
        ("check", personal_done),
    ], net)
    c.check("personal: screens rendered in order, each once",
            screens == ["GLYPH_FIRSTRUN_USE", "GLYPH_FIRSTRUN_PRESETS", "GLYPH_FIRSTRUN_DNS",
                        "GLYPH_FIRSTRUN_SUGGEST"], screens)

    # 4. Shared or family computer: Glyph's defaults kept everywhere.
    reset()

    def shared_done(s):
        p = c.prefs()
        left = [n for n in OUTPUTS + [USE] if p[n]["user"]]
        c.check("shared: keeping every preselection leaves no user value", not left, left)

    _, _, screens = flow(c, "shared", [
        ("click", USE_IDS["shared"]),
        ("primary", None),
        ("wait", "GLYPH_FIRSTRUN_PRESETS"),
        ("check", lambda s: presets_expectation(c, "shared", s, "auto", "reason-shared")),
        ("primary", None),
        ("wait", "GLYPH_FIRSTRUN_DNS"),
        ("primary", None),
        ("wait", "GLYPH_FIRSTRUN_SUGGEST"),
        ("primary", None),
        ("wait", "LEFT"),
        ("check", shared_done),
    ], net)
    c.check("shared: screens rendered in order, each once",
            screens == ["GLYPH_FIRSTRUN_USE", "GLYPH_FIRSTRUN_PRESETS", "GLYPH_FIRSTRUN_DNS",
                        "GLYPH_FIRSTRUN_SUGGEST"], screens)

    # 5. Skipped: Glyph's default preselected with its own line; "Custom…"
    # opens Settings and writes no provider.
    reset()

    def skipped_presets(s):
        presets_expectation(c, "skipped", s, "auto", "reason-default")
        c.check("skipped: no use answer is stored", not c.prefs([USE])[USE]["user"])

    def custom_opened(s):
        tabs = c.chrome_value("the tabs", TABS)
        # openPreferences("privacy-doh") opens the privacy pane, which
        # resolves the legacy name to its DNS over HTTPS subcategory
        # (browser/components/preferences/preferences.js:780-786).
        c.check("custom: Settings opens on the privacy pane in a new tab",
                any(t.startswith("about:preferences#privacy") for t in tabs), tabs)
        p = c.prefs()
        c.check("custom: no provider pref written", not p[URI]["user"] and not p[CUSTOM_URI]["user"],
                (p[URI], p[CUSTOM_URI]))
        c.chrome(CLOSE_OTHER_TABS)

    flow(c, "skipped", [
        ("secondary", None),
        ("wait", "GLYPH_FIRSTRUN_PRESETS"),
        ("check", skipped_presets),
        ("primary", None),
        ("wait", "GLYPH_FIRSTRUN_DNS"),
        ("click", "glyph-dns-custom"),
        ("primary", None),
        ("wait", "GLYPH_FIRSTRUN_SUGGEST"),
        ("check", custom_opened),
        ("primary", None),
        ("wait", "LEFT"),
    ], net)

    # 6. Opened again by hand after earlier choices: each screen preselects
    # what the prefs already say, so pressing through changes nothing.
    reset()
    before = {URI: CLOUDFLARE, CUSTOM_URI: CLOUDFLARE, SUGGEST: False}
    c.chrome(SET_PREFS, [before])

    def kept(s):
        p = c.prefs()
        c.check("reopened: pressing through keeps Cloudflare and suggestions off",
                p[URI]["value"] == CLOUDFLARE and p[CUSTOM_URI]["value"] == CLOUDFLARE
                and p[SUGGEST]["value"] is False and not p[TRR_MODE]["user"], p)

    flow(c, "reopened", [
        ("secondary", None),
        ("wait", "GLYPH_FIRSTRUN_PRESETS"),
        ("check", lambda s: c.check("reopened: screen 2 preselects Glyph's default",
                                    checked(s) == ["glyph-dnsmode-auto"], checked(s))),
        ("primary", None),
        ("wait", "GLYPH_FIRSTRUN_DNS"),
        ("check", lambda s: c.check("reopened: screen 3 preselects Cloudflare",
                                    checked(s) == ["glyph-dns-cloudflare"], checked(s))),
        ("primary", None),
        ("wait", "GLYPH_FIRSTRUN_SUGGEST"),
        ("check", lambda s: c.check("reopened: screen 4 is unchecked", checked(s) == [], checked(s))),
        ("primary", None),
        ("wait", "LEFT"),
        ("check", kept),
    ], net)
    # The network's DNS chosen before: screen 2 preselects it.
    reset()
    c.chrome(SET_PREFS, [{TRR_MODE: 5}])
    flow(c, "reopened network", [
        ("secondary", None),
        ("wait", "GLYPH_FIRSTRUN_PRESETS"),
        ("check", lambda s: c.check("reopened: screen 2 preselects the network's DNS",
                                    checked(s) == ["glyph-dnsmode-network"], checked(s))),
        ("primary", None),
        ("wait", "GLYPH_FIRSTRUN_SUGGEST"),
        ("check", lambda s: c.check("reopened: network.trr.mode still 5",
                                    c.prefs([TRR_MODE])[TRR_MODE]["value"] == 5)),
    ], net)

    # 7. Locked by an administrator: network.trr.mode (locked at 2, not Glyph's default 0)
    # and browser.search.suggest.enabled. Only the provider screen is left.
    reset()
    c.chrome(SET_PREFS, [{TRR_MODE: [2], SUGGEST: [True]}])
    try:
        first, _, screens = flow(c, "locked", [
            ("wait", "GLYPH_FIRSTRUN_DNS"),
            ("primary", None),
            ("wait", "LEFT"),
        ], net)
        c.check("locked: the screens that would write a locked pref are not shown",
                first["id"] == "GLYPH_FIRSTRUN_DNS" and screens == ["GLYPH_FIRSTRUN_DNS"],
                f"first {first['id']}, rendered {screens}")
    finally:
        c.chrome(SET_PREFS, [{TRR_MODE: None, SUGGEST: None}])
        c.chrome("""
const D = Services.prefs.getDefaultBranch("");
D.setIntPref("network.trr.mode", 0);
D.setBoolPref("browser.search.suggest.enabled", true);
""")

    print("HTTP requests the browser made during the flows (none may come from the welcome page):")
    for name, log in net:
        print(f"  {name}: {len(log)}")
        for r in log:
            print(f"    {r['url'][:140]}  (loading/triggering: {', '.join(r['who']) or '-'}; page: {r['page'] or '-'})")
    if shots:
        print("Screenshots: " + ", ".join(str(p) for p in shots))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="browser executable")
    ap.add_argument("--modules", help="a folder with GlyphFirstRun.sys.mjs and GlyphFirstRunScreens.sys.mjs to load")
    ap.add_argument("--out", help="directory for screenshots")
    args = ap.parse_args(argv)
    if args.out:
        Path(args.out).mkdir(parents=True, exist_ok=True)

    run = _load_run()
    results = []
    with tempfile.TemporaryDirectory(prefix="glyph-firstrun-screens-") as work:
        browser = run.Browser(args.browser, work)
        try:
            browser.start(prefs=START_PREFS)
        except run.BrowserDied as e:
            print(f"The browser did not start: {e}", file=sys.stderr)
            print(browser.log_tail(), file=sys.stderr)
            browser.stop()
            return 2
        c = Check(browser, results)
        try:
            if args.modules:
                browser.script("chrome", LOAD_MODULES, [Path(args.modules).resolve().as_uri() + "/"])
            run_checks(c, not args.modules, args.out)
        except RuntimeError as e:
            c.check("the check ran to the end", False, e)
        finally:
            browser.stop()

    failed = 0
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}: {name}" + (f" ({detail})" if detail else ""))
        failed += not ok
    print(f"{len(results) - failed} of {len(results)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

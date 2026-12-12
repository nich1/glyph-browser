#!/usr/bin/env python3
"""Runtime check: every AI feature is off, as docs/DECISIONS.md chose on 2026-12-11.

    tests/runtime/ai_off_check.py --browser PATH [--wait S]

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile and Glyph's own settings, driven over
Marionette by tests/compat/run.py's Browser, behind the refusing proxy of
tests/runtime/newtab_network_check.py with its prefs (proxy_prefs): every
HTTP and HTTPS request is recorded by host and refused, and none may skip the
proxy (the stop observer of its WATCH; issue #115). On Linux CI it runs under
scripts/ci/net_guard.py, which refuses and reports any packet or name lookup
that leaves the machine.

The profile sets only Marionette's port, the proxy prefs and
remote.prefs.recommended false. Marionette's recommended prefs would turn the
ML engine and Translations off themselves (browser.ml.enable and
browser.translations.enable, remote/shared/RecommendedPreferences.sys.mjs:138,
:214), which is what this check judges, so it runs without them, and fails if
any pref it judges has a user value before it touches anything.

Line numbers are Firefox 162.0's. The check fails unless, in the built
browser:

1. Prefs and policy. The AIControls policy is active with Default blocked
   and locked, Translations available and not locked; each pref the policy
   sets (browser/components/enterprisepolicies/Policies.sys.mjs:158-218) and
   each AI pref settings/glyph.cfg locks has its value, locked (PREFS),
   with no user value; Translations' own pref is on and not locked.
2. The features, as Firefox's AI Controls read them: the AIFeature of each of
   the eight features (browser/components/preferences/
   OnDeviceModelManager.mjs:13-27, :138-161) says blocked, except
   Translations, which is not blocked.
3. The ML engine refuses to start. createEngine() rejects with
   "MLEngine is disabled" (toolkit/components/ml/content/
   EngineProcess.sys.mjs:1227-1232), for an ONNX pipeline and for a
   llama.cpp one (which with browser.ml.llama.hwInference on goes to the
   hardware text generation engine instead, :1399-1404); the native ONNX
   runtime probe answers false without starting a process (:1241-1244); no
   "inference" process runs; the OpenAI backend is gone
   (patches/privacy/ml-remove-openai-backend.patch): "openai" is not a
   backend, PipelineOptions refuses it (:1023-1034) and openai.mjs is not
   packaged.
4. No model download is attempted, from startup to the end of the run
   (after the engine attempts, Settings and the page steps): no request to
   the model hub's host (browser.ml.modelHubRootUrl, modules/libpref/init/
   all.js:3640) through the proxy or seen by the chrome observer; no
   request for, no Remote Settings log line naming (the profile sets
   services.settings.loglevel debug and browser.dom.window.dump.enabled, so
   Remote Settings logs to the browser's output, services/settings/
   Utils.sys.mjs:28-40), and no local data in the profile for the ML
   engine's collections (ML_COLLECTIONS: toolkit/components/ml/actors/
   MLEngineParent.sys.mjs:50-57, toolkit/components/ml/content/
   Utils.sys.mjs:62), where the WASM runtime and model options come from;
   no request for Smart Window's prompts collection (REQUEST_ONLY); and no
   "ml-model-download-progress" notification
   (toolkit/components/ml/ipc/HWInferenceParent.cpp:163).
5. The AI UI entry points are gone:
   - the sidebar: the chatbot, Page Assist and widgets tools are not
     visible (browser/components/sidebar/browser-sidebar.js:106-110), the
     View > Sidebar chatbot item is hidden (:79-82), and sidebar.main.tools
     has no "aichat";
   - Settings: the AI Controls pane and its category button are removed
     (browser/components/preferences/preferences.js:284-291;
     widgets/setting-pane/setting-pane.mjs:116-130);
   - context menus: on a page from a local server, with text selected, the
     content area menu's chatbot menu (#context-ask-chat) and "Preview link"
     (#context-previewlink) are hidden or absent, and GenAI.canShowAskChat
     says no for the page, tab and sidebar tool menus
     (browser/components/genai/GenAI.sys.mjs:1698-1729);
   - Smart Window: AIWindow.isAIWindowEnabled() is false, which hides the
     app menu's "New Smart Window" item (browser/components/customizableui/
     content/panelUI.js:1252);
   - the page sees no SpeechRecognition interface (dom/webidl/
     SpeechRecognition.webidl:49), on a secure (localhost) page.

A build of main before the AI decision fails 1, 2, 3, 4 and 5: no policy,
the prefs unlocked, the features available; createEngine asks Remote
Settings for the ML runtime (logged, step 4) and builds the model hub
address of the llama.cpp model before refusing it; the chatbot is in the
sidebar and the context menu, and the AI Controls pane is in Settings.

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import functools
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
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

# (pref, value, locked). The first block is what the AIControls policy sets
# (Policies.sys.mjs:160-217) with "Default": blocked and locked and
# "Translations": available, not locked; the rest is settings/glyph.cfg.
PREFS = [
    ("browser.ai.control.default", "blocked", True),
    ("browser.ai.control.pdfjsAltText", "blocked", True),
    ("browser.ai.control.smartTabGroups", "blocked", True),
    ("browser.ai.control.linkPreviewKeyPoints", "blocked", True),
    ("browser.ai.control.sidebarChatbot", "blocked", True),
    ("browser.ai.control.smartWindow", "blocked", True),
    ("browser.ai.control.speechRecognition", "blocked", True),
    ("browser.ai.control.generatedWidgets", "blocked", True),
    ("browser.ml.chat.enabled", False, True),
    ("browser.ml.chat.page", False, True),
    ("pdfjs.enableAltText", False, True),
    ("browser.ml.linkPreview.enabled", False, True),
    ("browser.tabs.groups.smart.userEnabled", False, True),
    ("browser.ai.control.translations", "available", False),
    ("browser.translations.enable", True, False),
    # settings/glyph.cfg
    ("browser.ml.enable", False, True),
    ("browser.ml.llama.hwInference", False, True),
    ("extensions.ml.enabled", False, True),
    ("browser.ml.chat.menu", False, True),
    ("browser.ml.pageAssist.enabled", False, True),
    ("browser.smartwindow.enabled", False, True),
    ("browser.smartwindow.aitab.enabled", False, True),
    ("browser.smartwindow.firstrun.singlePageWithAutoModel", False, True),
    ("browser.smartwindow.autoTabGrouping.enabled", False, True),
    ("browser.smartwindow.autoTabGrouping.preloadModels", False, True),
    ("browser.smartwindow.smartformfill.enabled", False, True),
    ("browser.smartwindow.agent.enabled", False, True),
    ("browser.smartwindow.agent.suggestions.enabled", False, True),
    ("browser.smartwindow.searchTheWebFast", False, True),
    ("browser.smartwindow.searchTheWebAnswers", False, True),
    ("browser.smartwindow.location.enabled", False, True),
    ("browser.pageextractor.googledocs.enabled", False, True),
    ("browser.pageextractor.youtube.enabled", False, True),
    ("browser.tabs.groups.smart.enabled", False, True),
    ("browser.widgets.generated.enabled", False, True),
    ("media.webspeech.recognition.enable", False, True),
    ("extensions.formautofill.useml", False, True),
    ("places.semanticHistory.featureGate", False, True),
    ("places.semanticHistory.smartwindow.featureGate", False, True),
    ("browser.urlbar.quicksuggest.mlEnabled", False, True),
    ("browser.urlbar.yelp.mlEnabled", False, True),
    ("browser.preferences.aiControls", False, True),
]

POLICY = {
    "Default": {"Value": "blocked", "Locked": True},
    "Translations": {"Value": "available", "Locked": False},
}

# AIFeature modules (OnDeviceModelManager.mjs:13-27), and whether each must
# be blocked.
FEATURES = [
    ("SidebarChatbot", "moz-src:///browser/components/genai/GenAI.sys.mjs", "GenAI", True),
    ("LinkPreviewKeyPoints", "moz-src:///browser/components/genai/LinkPreview.sys.mjs", "LinkPreview", True),
    ("PDFAltText", "resource://pdf.js/PdfJsAIFeature.sys.mjs", "PdfJsGuessAltTextFeature", True),
    ("SmartTabGroups", "moz-src:///browser/components/tabbrowser/SmartTabGrouping.sys.mjs",
     "SmartTabGroupingManager", True),
    ("SmartWindow", "moz-src:///browser/components/aiwindow/ui/modules/AIWindow.sys.mjs", "AIWindow", True),
    ("SpeechRecognition", "moz-src:///dom/media/webspeech/recognition/SpeechRecognitionFeature.sys.mjs",
     "SpeechRecognitionFeature", True),
    ("CustomWidgets", "moz-src:///browser/components/widgets/GeneratedWidgetsFeature.sys.mjs",
     "GeneratedWidgetsFeature", True),
    ("Translations", "chrome://global/content/translations/TranslationsFeature.sys.mjs",
     "TranslationsFeature", False),
]

# The ML engine's Remote Settings collections: none may be touched.
ML_COLLECTIONS = [
    "ml-onnx-runtime", "ml-inference-options", "ml-model-allow-deny-list",
    "ml-inference-words-block-list",
]
# Smart Window's prompts: AIWindow.init, a browser-window-delayed-startup
# listener in every window (browser/components/aiwindow/ui/aiwindow.manifest:6),
# reads them at every start (AIWindow.sys.mjs:164), which imports the packaged
# dump (services/settings/dumps/main/ai-window-prompts.json) with no request.
# Prefs cannot stop that; only a request for them fails the check.
REQUEST_ONLY = ["ai-window-prompts"]

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>Glyph AI check</title></head>
<body><p id="text">Glyph checks that no AI feature offers itself on this page.</p>
<p><a id="link" href="/other.html">A link to another page</a></p></body></html>
"""


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _async(body):
    # ExecuteScript waits for the promise an async body returns.
    return "return (async () => {" + body + "})();"


# browser.contentblocking.category gets a user value from a
# browser-first-window-ready listener (browser/components/protections/
# ContentBlockingPrefs.sys.mjs:384-411): startup's listeners have run.
READY = 'return Services.prefs.prefHasUserValue("browser.contentblocking.category");'

# Counts "ml-model-download-progress" notifications from now on.
WATCH_ML = """
if (!window.__glyphMlProgress) {
  const seen = [];
  Services.obs.addObserver({ observe(s, t, d) { seen.push(String(d).slice(0, 200)); } },
                           "ml-model-download-progress");
  window.__glyphMlProgress = seen;
}
return true;
"""

READ_PREFS = """
const P = Services.prefs;
return arguments[0].map(name => {
  const t = P.getPrefType(name);
  let value = null;
  if (t == P.PREF_BOOL) value = P.getBoolPref(name);
  else if (t == P.PREF_STRING) value = P.getStringPref(name);
  else if (t == P.PREF_INT) value = P.getIntPref(name);
  return { name, exists: t != P.PREF_INVALID, value, locked: P.prefIsLocked(name),
           user: P.prefHasUserValue(name) };
});
"""

READ_POLICY = """
return {
  status: Services.policies.status,
  active: Services.policies.status == Services.policies.ACTIVE,
  ai: (Services.policies.getActivePolicies() || {}).AIControls || null,
};
"""

READ_FEATURES = _async("""
const out = {};
for (const [key, url, name] of arguments[0]) {
  try {
    const feature = ChromeUtils.importESModule(url)[name];
    out[key] = { isBlocked: feature.isBlocked, isEnabled: feature.isEnabled };
  } catch (e) {
    out[key] = { error: String(e) };
  }
}
return out;
""")

# Each attempt is given 60 seconds: a refused engine rejects at once, an
# allowed one starts the inference process and asks the model hub.
ENGINE = _async("""
const { setTimeout } = ChromeUtils.importESModule("resource://gre/modules/Timer.sys.mjs");
const EP = ChromeUtils.importESModule("chrome://global/content/ml/EngineProcess.sys.mjs");
const inference = () => ChromeUtils.getAllDOMProcesses().filter(p => p.remoteType == "inference").length;
async function attempt(options) {
  const timeout = new Promise(r => setTimeout(() => r({ outcome: "no answer in 60 s" }), 60000));
  const run = EP.createEngine(options).then(
    engine => { try { engine.terminate?.(); } catch (e) {} return { outcome: "started" }; },
    e => ({ outcome: "refused", error: String(e && e.message || e) }));
  return Promise.race([run, timeout]);
}
const out = {};
out.onnx = await attempt({
  featureId: "about-inference", engineId: "glyph-ai-off-check",
  taskName: "summarization", modelId: "Mozilla/glyph-ai-off-check", modelRevision: "main",
});
out.llama = await attempt({
  featureId: "about-inference", engineId: "glyph-ai-off-check-llama",
  taskName: "text-generation", backend: "llama.cpp",
  modelId: "Mozilla/glyph-ai-off-check-gguf", modelRevision: "main", modelFile: "model.gguf",
});
const probe = await Promise.race([
  EP.EngineProcess.requestIsNativeOnnxRuntimeAvailable().then(v => v, e => "error: " + e),
  new Promise(r => setTimeout(() => r("no answer in 30 s"), 30000)),
]);
out.nativeProbe = probe;
out.inferenceProcesses = inference();
out.openaiBackend = EP.BACKENDS.openai ?? null;
try {
  new EP.PipelineOptions({ taskName: "text-generation", backend: "openai", modelId: "x" });
  out.openaiOptions = "accepted";
} catch (e) {
  out.openaiOptions = "refused: " + String(e && e.message || e).slice(0, 200);
}
try {
  const r = await fetch("chrome://global/content/ml/openai.mjs");
  out.openaiModule = r.ok ? "packaged" : "status " + r.status;
} catch (e) {
  out.openaiModule = "absent";
}
out.modelHub = Services.prefs.getStringPref("browser.ml.modelHubRootUrl", "");
return out;
""")

SIDEBAR = _async("""
const win = Services.wm.getMostRecentWindow("navigator:browser");
await win.SidebarController.promiseInitialized;
const out = {};
for (const id of ["viewGenaiChatSidebar", "viewGenaiPageAssistSidebar", "viewWidgetsSidebar"]) {
  const s = win.SidebarController.sidebars.get(id);
  out[id] = s ? !!s.visible : null;
}
const item = win.document.getElementById("menu_genaiChatSidebar");
out.viewMenuItem = item ? (item.hidden ? "hidden" : "shown") : "absent";
out.tools = Services.prefs.getStringPref("sidebar.main.tools", "");
const { AIWindow } = ChromeUtils.importESModule(
  "moz-src:///browser/components/aiwindow/ui/modules/AIWindow.sys.mjs");
out.smartWindowEnabled = AIWindow.isAIWindowEnabled();
return out;
""")

OPEN_SETTINGS = """
const tab = gBrowser.addTrustedTab("about:preferences");
gBrowser.selectedTab = tab;
return true;
"""

SETTINGS = """
const doc = gBrowser.selectedBrowser.contentDocument;
if (!doc || doc.readyState != "complete" || !doc.getElementById("category-general")) {
  return null;
}
const button = doc.getElementById("category-ai-features");
const pane = doc.querySelector('setting-pane[name="paneAi"]');
const win = gBrowser.selectedBrowser.contentWindow;
let visible = null;
try {
  visible = win.SettingPaneManager ? win.SettingPaneManager.isVisible("ai") : null;
} catch (e) {}
return {
  button: button ? (button.hidden ? "hidden" : "shown") : "absent",
  pane: pane ? "present" : "absent",
  managerVisible: visible,
};
"""

PAGE_READY = """
const b = gBrowser.selectedBrowser;
return b.currentURI.spec == arguments[0] && !b.webProgress.isLoadingDocument;
"""

# In the page: selects the paragraph's text and returns the link's position.
SELECT = """
getSelection().selectAllChildren(document.getElementById("text"));
const r = document.getElementById("link").getBoundingClientRect();
return { x: r.left + 4, y: r.top + r.height / 2 };
"""

# Opens the content area context menu on the link with a trusted contextmenu
# event, as a right click does, and reads its AI items.
CONTEXT_MENU = _async("""
const { setTimeout } = ChromeUtils.importESModule("resource://gre/modules/Timer.sys.mjs");
const sleep = ms => new Promise(r => setTimeout(r, ms));
const rect = arguments[0];
const b = gBrowser.selectedBrowser;
const menu = document.getElementById("contentAreaContextMenu");
const shown = new Promise(r => menu.addEventListener("popupshown", () => r(true), { once: true }));
const box = b.getBoundingClientRect();
window.synthesizeMouseEvent("contextmenu", box.left + rect.x, box.top + rect.y, { button: 2, clickCount: 1 });
const opened = await Promise.race([shown, sleep(10000).then(() => false)]);
// The chatbot menu is filled in asynchronously.
await sleep(1500);
const state = id => {
  const el = document.getElementById(id);
  return el ? (el.hidden || el.collapsed ? "hidden" : "shown") : "absent";
};
const out = { opened, askChat: state("context-ask-chat"), previewLink: state("context-previewlink"),
              linkItem: state("context-openlinkintab") };
menu.hidePopup();
const { GenAI } = ChromeUtils.importESModule("moz-src:///browser/components/genai/GenAI.sys.mjs");
const selection = { text: "Glyph checks", fullText: "Glyph checks" };
out.canShowAskChat = {};
for (const source of ["page", "tab", "tool"]) {
  try {
    out.canShowAskChat[source] = GenAI.canShowAskChat(b, source, [gBrowser.selectedTab], selection);
  } catch (e) {
    out.canShowAskChat[source] = "error: " + e;
  }
}
return out;
""")

SPEECH = "return [typeof window.SpeechRecognition, typeof window.webkitSpeechRecognition, window.isSecureContext];"

NETWORK = _async("""
const { Database } = ChromeUtils.importESModule("resource://services-settings/Database.sys.mjs");
const db = {};
for (const c of arguments[0]) {
  db[c] = await new Database("main/" + c).getLastModified();
}
return { db, channels: (window.__glyphNet || []).map(r => r.url),
         progress: window.__glyphMlProgress || [], direct: window.__glyphDirect || [] };
""")


def serve(work):
    root = Path(work) / "pages"
    root.mkdir()
    (root / "index.html").write_text(PAGE)
    (root / "other.html").write_text("<!doctype html><title>other</title>")

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(root)))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://localhost:{server.server_address[1]}/index.html"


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


def start_prefs(net, port):
    prefs = {
        "remote.prefs.recommended": False,
        # Remote Settings logs each collection it touches to the browser's
        # output (services/settings/Utils.sys.mjs:28-40, toolkit/modules/
        # Console.sys.mjs:612), as tests/runtime/doh_remote_settings_check.py
        # reads it. Neither pref touches an AI feature.
        "services.settings.loglevel": "debug",
        "browser.dom.window.dump.enabled": True,
        **net.proxy_prefs(port),
    }
    judged = {name for name, _, _ in PREFS} | {"sidebar.main.tools"}
    leaked = sorted(judged & set(prefs))
    if leaked:
        raise SystemExit(f"the harness would set prefs this check judges: {leaked}")
    return prefs


def run_session(run, net, args, work, check):
    proxy = net.RefusingProxy()
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    server, page = serve(work)
    browser = run.Browser(args.browser, Path(work) / "profile")
    try:
        browser.start(prefs=start_prefs(net, proxy.server_address[1]))
        browser.send("WebDriver:SetTimeouts", {"script": 240000})
        script = lambda body, *a: browser.script("chrome", body, list(a))
        script(net.WATCH)
        script(WATCH_ML)
        check("startup finished (browser-first-window-ready listeners ran)", wait_for(lambda: script(READY), 60))
        time.sleep(args.wait)

        # 1. Prefs and policy, read before the check changes anything.
        prefs = script(READ_PREFS, [p for p, _, _ in PREFS])
        got = {p["name"]: p for p in prefs}
        for name, value, locked in PREFS:
            p = got[name]
            check(f"pref {name} is {json.dumps(value)}{', locked' if locked else ', not locked'}, "
                  "with no user value",
                  p["exists"] and p["value"] == value and p["locked"] == locked and not p["user"], p)
        policy = script(READ_POLICY)
        check("the enterprise policies are active", policy["active"], policy)
        check("the AIControls policy is Default blocked and locked, Translations available and not locked",
              policy["ai"] == POLICY, policy["ai"])

        # 2. The features as AI Controls read them.
        feats = script(READ_FEATURES, [[k, u, n] for k, u, n, _ in FEATURES])
        for key, _, _, blocked in FEATURES:
            f = feats.get(key, {})
            if blocked:
                check(f"AI feature {key} is blocked", f.get("isBlocked") is True and f.get("isEnabled") is False, f)
            else:
                check(f"{key} is not blocked (LibreWolf keeps it available)", f.get("isBlocked") is False, f)

        # 5. UI entry points: sidebar and Smart Window.
        sb = script(SIDEBAR)
        for tool in ["viewGenaiChatSidebar", "viewGenaiPageAssistSidebar", "viewWidgetsSidebar"]:
            check(f"sidebar tool {tool} is not visible", sb[tool] is False, sb)
        check("View > Sidebar has no chatbot item", sb["viewMenuItem"] in ("hidden", "absent"), sb)
        check("sidebar.main.tools has no aichat", "aichat" not in sb["tools"].split(","), sb["tools"])
        check("Smart Window is not enabled (no New Smart Window item in the app menu)",
              sb["smartWindowEnabled"] is False, sb)

        # Context menus and the page's speech interface, on a local page in
        # the session's own tab, so Marionette's content context is that page.
        browser.send("Marionette:SetContext", {"value": "content"})
        browser.send("WebDriver:Navigate", {"url": page})
        loaded = wait_for(lambda: script(PAGE_READY, page), 30)
        check("the local page loaded", loaded)
        if loaded:
            time.sleep(1)
            rect = browser.script("content", SELECT)
            cm = script(CONTEXT_MENU, rect)
            check("the content area context menu opened on the page", cm["opened"]
                  and cm["linkItem"] == "shown", cm)
            check("the context menu has no chatbot menu", cm["askChat"] in ("hidden", "absent"), cm)
            check("the context menu has no Preview link item", cm["previewLink"] in ("hidden", "absent"), cm)
            for source, ok in cm["canShowAskChat"].items():
                check(f"GenAI offers no chatbot entry in the {source} menu", ok is False, cm["canShowAskChat"])
            speech = browser.script("content", SPEECH)
            check("the page runs in a secure context", speech[2] is True, speech)
            check("the page sees no SpeechRecognition interface",
                  speech[0] == "undefined" and speech[1] == "undefined", speech)

        # Settings.
        script(OPEN_SETTINGS)
        st = wait_for(lambda: script(SETTINGS), 30)
        time.sleep(2)
        st = script(SETTINGS) or st
        check("Settings opened", st, st)
        if st:
            check("Settings has no AI Controls category button", st["button"] in ("absent", "hidden"), st)
            check("Settings has no AI Controls pane", st["pane"] == "absent" and st["managerVisible"] is not True, st)

        # 3. The engine, last of the steps: on a build that allows it, it
        # starts downloading, which step 4 then sees.
        eng = script(ENGINE)
        print(f"[capture] engine: {json.dumps(eng)}")
        for key, label in (("onnx", "an ONNX pipeline"), ("llama", "a llama.cpp pipeline")):
            e = eng[key]
            check(f"createEngine refuses {label}: MLEngine is disabled",
                  e.get("outcome") == "refused" and "MLEngine is disabled" in e.get("error", ""), e)
        check("the native ONNX runtime probe answers false", eng["nativeProbe"] is False, eng["nativeProbe"])
        check("no inference process runs", eng["inferenceProcesses"] == 0, eng["inferenceProcesses"])
        check("the ML engine has no OpenAI backend", eng["openaiBackend"] is None, eng["openaiBackend"])
        check("PipelineOptions refuses the openai backend", eng["openaiOptions"].startswith("refused"),
              eng["openaiOptions"])
        check("the OpenAI client (openai.mjs) is not packaged", eng["openaiModule"] != "packaged",
              eng["openaiModule"])
        time.sleep(5)

        # 4. No model download, from startup to here.
        nw = script(NETWORK, ML_COLLECTIONS + REQUEST_ONLY)
    finally:
        browser.stop()
        proxy.shutdown()
        server.shutdown()

    hub = urlsplit(eng.get("modelHub") or "https://model-hub.mozilla.org/").hostname
    proxied = sorted({h for _, _, h, _ in proxy.seen if h})
    print(f"[capture] hosts the proxy refused: {', '.join(proxied) or 'none'}")
    seen_hosts = {urlsplit(u).hostname or "" for u in nw["channels"]}
    check(f"no request to the model hub ({hub})", hub not in proxied and hub not in seen_hosts,
          [u for u in nw["channels"] if urlsplit(u).hostname == hub][:5] or proxied)
    for c in ML_COLLECTIONS + REQUEST_ONLY:
        asked = [u for u in nw["channels"] if f"/collections/{c}/" in u or u.endswith(f"/collections/{c}")]
        check(f"no request for the Remote Settings collection main/{c}", not asked, asked[:3])
    for c in ML_COLLECTIONS:
        check(f"the profile's Remote Settings database holds nothing for main/{c}", nw["db"][c] is None, nw["db"][c])
    log = browser.log_path.read_text(errors="replace")
    for c in ML_COLLECTIONS + REQUEST_ONLY:
        lines = [l.strip()[:200] for l in log.splitlines() if re.search(r"\bmain/" + re.escape(c) + r"\b(?!-)", l)]
        print(f"[capture] Remote Settings log lines naming main/{c}: {len(lines)}")
        for l in lines[:5]:
            print(f"[capture]     {l}")
        if c in ML_COLLECTIONS:
            check(f"Remote Settings never touched main/{c} (no log line names it)", not lines, lines[:3])
    for c in REQUEST_ONLY:
        print(f"[capture] main/{c} in the profile's Remote Settings database: last_modified {nw['db'][c]}")
    check("no model download progress was reported", not nw["progress"], nw["progress"][:3])
    net.judge_direct("whole run", nw["direct"], check)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="browser executable")
    ap.add_argument("--wait", type=float, default=15, help="seconds to watch after startup")
    args = ap.parse_args(argv)

    run = _load("compat_run", ROOT / "tests" / "compat" / "run.py")
    net = _load("newtab_network_check", HERE / "newtab_network_check.py")
    check = Check()
    with tempfile.TemporaryDirectory(prefix="glyph-ai-off-") as work:
        try:
            run_session(run, net, args, work, check)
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

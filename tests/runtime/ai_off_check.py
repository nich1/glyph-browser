#!/usr/bin/env python3
"""Runtime check: every AI feature is off, as docs/DECISIONS.md chose on 2026-12-11,
page translation too and Smart Window's prompts removed, chosen 2026-12-12, and
the remaining AI startup code, data collections, about:translations and new-tab
inferred personalization removed or locked off, chosen 2026-12-13.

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

Line numbers are Firefox 162.0.1's. The check fails unless, in the built
browser:

1. Prefs and policy. The AIControls policy is active with Default blocked
   and locked and no entry of its own for any feature; each pref the policy
   sets (browser/components/enterprisepolicies/Policies.sys.mjs:158-218) and
   each AI and translations pref settings/glyph.cfg locks has its value,
   locked (PREFS), with no user value.
2. The features, as Firefox's AI Controls read them: the AIFeature of each of
   the eight features (browser/components/preferences/
   OnDeviceModelManager.mjs:13-27, :138-161) says blocked, Translations
   included.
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
   all.js:3636) through the proxy or seen by the chrome observer; no
   request for, no Remote Settings log line naming (the profile sets
   services.settings.loglevel debug and browser.dom.window.dump.enabled, so
   Remote Settings logs to the browser's output, services/settings/
   Utils.sys.mjs:28-40), and no local data in the profile for the ML
   engine's collections (ML_COLLECTIONS: toolkit/components/ml/actors/
   MLEngineParent.sys.mjs:50-57, toolkit/components/ml/content/
   Utils.sys.mjs:62), where the WASM runtime and model options come from;
   and no "ml-model-download-progress" notification
   (toolkit/components/ml/ipc/HWInferenceParent.cpp:163).
   The same for Smart Window's collections (SW_COLLECTIONS: its prompts, its
   telemetry prompts and triggers and about:smartpage's font), the
   translations collections (TRANSLATIONS_COLLECTIONS) and new-tab inferred
   personalization's location grid (NEWTAB_COLLECTIONS): no request, no log
   line, no local data, from startup (AIWindow.init read the prompts at every
   start, browser/components/aiwindow/ui/aiwindow.manifest:6,
   AIWindow.sys.mjs:164) through Settings (whose general pane read the
   language models' collection whatever the prefs, browser/components/
   preferences/main.js:254, :776), about:translations and about:newtab, which
   the check opens. None of their dumps is packaged (Utils.hasLocalDump,
   services/settings/Utils.sys.mjs:415-427). No request goes to Merino or
   the stories feed (newtab_network_check.py's FEED_HOSTS), where inferred
   personalization's location and model come from.
   Then a Remote Settings startup bundle and a poll whose answers list every
   collection above but the grid (SKIPPED: the ML engine's four are in it
   since 2026-12-13)
   (doh_remote_settings_check.py's BUNDLE and POLL: Remote Settings syncs in
   a poll every listed collection with a registered client, a local
   database or a packaged dump, services/settings/remote-settings.sys.mjs:
   188-217, :533-539, and imports every collection a bundle carries,
   :258-339) must not ask the local server for, log or import any of them,
   while the control collection main/example (its dump shipped,
   services/settings/dumps/main/moz.build:26) is read from the bundle and
   synced by the poll, or the bundle and poll proved nothing. That is the
   only way the check sees what a poll does: the proxy refuses the real
   changes feed, so a real poll never lists anything here.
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
     SpeechRecognition.webidl:49), on a secure (localhost) page;
   - translation: the page has no Translations actor (getActor throws "No
     such JSWindowActor", dom/ipc/WindowGlobalActor.cpp:209-213, because it
     is registered only while browser.translations.enable is true,
     toolkit/modules/ActorManagerParent.sys.mjs:647, :925-945), and the
     context menu has no "Translate selection" item (#context-translate-
     selection, browser/base/content/nsContextMenu.sys.mjs:2792-2805).
6. The AI startup hooks are gone (HOOKS, patches/privacy/
   ai-no-startup-hooks.patch): once startup's idle tasks have run, no
   category entry names AIWindow.init, onFirstWindowReady, uninit or
   unloadWindow, MonitorAgent.init or uninit, FxaSignedInWatcher.init,
   LinkPreview.init or GenAI.init; the modules only they loaded (UNLOADED)
   are not loaded (GenAI.sys.mjs unless the sidebar launcher rendered its
   hidden chatbot button, which loads it too); and the state each init left is
   absent: AIWindow is not initialized and has no state for the window,
   AIWindowToolbarButtons observes neither the locale nor the region, and
   the window has no link-preview-card element. It runs first, before the
   steps that import GenAI, LinkPreview and AIWindow themselves. The
   smoke and compat tests (tests/compat) show normal browsing still works.
7. about:translations is gone (patches/privacy/
   translations-no-about-page.patch): opening it shows the same error page
   as an about: address Firefox never had (UNKNOWN_ABOUT), no about: module
   is registered for it, its page is not packaged while a file beside it
   still is, the app menu's More tools has no button for it and
   TranslationsParent.openAboutTranslationsPage, called with no
   about:translations tab open, opens no tab and leaves the selected one.
8. New-tab inferred personalization is off (settings/glyph.cfg): after
   about:newtab opens, Activity Stream has not created its feed, neither
   its module nor the location grid's is loaded and no interest vector was
   computed; its three prefs are locked false (step 1) and it fetched
   nothing (step 4).
9. The unhooking breaks no chrome code: after the steps above have opened
   the content area's context menu on a link and Settings, and a second
   window has opened and closed and the tab context menu has opened, the
   console holds no error whose file, or a file in its stack, is AI code
   (AI_SOURCES: aiwindow, genai, link preview), while a control error
   logged with such a file is found.

A build of main before the decisions of 2026-12-13 (a Windows build of
2026-12-11 with main's settings/ and its patched remote-settings.sys.mjs,
TranslationsParent.sys.mjs and Smart Window Utils.sys.mjs swapped in, run
2026-12-13) fails 6 (every
hook listed, every module loaded, AIWindow initialized,
AIWindowToolbarButtons observing, the card defined), 7 (about:translations
loads its page, the module is registered, the button is there), 8 (the feed
created, its module loaded) and 4 for the seven collections added to the
skip set (the bundle instantiates a client for each and the poll asks the
local server for each), and the three new prefs in 1.
A build of main before the AI decision fails 1, 2, 3, 4 and 5: no policy,
the prefs unlocked, the features available; createEngine asks Remote
Settings for the ML runtime (logged, step 4) and builds the model hub
address of the llama.cpp model before refusing it; the chatbot is in the
sidebar and the context menu, and the AI Controls pane is in Settings.
A build of main before the decisions of 2026-12-12 should fail 1, 2 and 5
for Translations, and 4, from the code (no such build was run against this
version of the check): main/ai-window-prompts is imported at startup (its
log lines and local data), Settings creates a client for
main/translations-models-v2 (logged) and syncs it through the refusing
proxy, the dumps of main/ai-window-prompts, main/translations-models and
main/translations-wasm are packaged, and the bundle reads and the poll
syncs those three.

Which assertions tell the changes apart (a reviewer's reading, 2026-12-12):
the TranslationsParent guard is shown by "no request for
main/translations-models-v2" (the chrome observer sees a request even when
the proxy refuses it); the dump removals by the packaged-dump checks; the
skip set by the bundle and poll logs. The single log-line check over the
whole run also fails on an unpatched build, but from the bundle step, so it
does not single out the guard. Two checks cannot fail in this run and prove
nothing on their own: no local data for main/translations-models-v2 (without
the guard the sync goes through the refusing proxy and fails, leaving the
database empty anyway), and the poll not asking for
main/translations-wasm-v2 (no build creates a client for it during the run,
ships its dump or fills its database).

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import functools
import http.server
import importlib.util
import json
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
# (Policies.sys.mjs:160-217) with "Default": blocked and locked for all eight
# features; the rest is settings/glyph.cfg.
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
    ("browser.ai.control.translations", "blocked", True),
    ("browser.translations.enable", False, True),
    # settings/glyph.cfg
    ("browser.translations.select.enable", False, True),
    ("browser.translations.quickAction.enabled", False, True),
    ("browser.translations.automaticallyPopup", False, True),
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
    # New-tab inferred personalization (chosen 2026-12-13): the feed is not
    # started (browser/extensions/newtab/lib/ActivityStream.sys.mjs:2884-2889,
    # :2968-2971), and both of its switches are off (:1323-1328, :1404-1409).
    ("browser.newtabpage.activity-stream.feeds.inferredpersonalizationfeed", False, True),
    ("browser.newtabpage.activity-stream.discoverystream.sections.personalization.inferred.enabled",
     False, True),
    ("browser.newtabpage.activity-stream.discoverystream.sections.personalization.inferred.user.enabled",
     False, True),
]

POLICY = {
    "Default": {"Value": "blocked", "Locked": True},
}

# AIFeature modules (OnDeviceModelManager.mjs:13-27), and whether each must
# be blocked (all must).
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
     "TranslationsFeature", True),
]

# The ML engine's Remote Settings collections: none may be touched.
ML_COLLECTIONS = [
    "ml-onnx-runtime", "ml-inference-options", "ml-model-allow-deny-list",
    "ml-inference-words-block-list",
]
# Smart Window's prompts, removed by patches/privacy/smartwindow-no-prompts.patch,
# and its telemetry prompts and triggers (browser/components/aiwindow/models/
# TelemetryUtils.sys.mjs:57-58) and about:smartpage's font (browser/components/
# aiwindow/ui/modules/AITabHeadingFont.sys.mjs:11), which
# patches/privacy/ai-no-remote-settings-collections.patch adds to the skip set
# with the ML engine's four.
SW_COLLECTIONS = ["ai-window-prompts", "ai-window-telemetry-prompts", "ai-window-telemetry-triggers",
                  "ai-window-aitab"]
# The translations collections: the language models and the translation
# engine (toolkit/components/translations/TranslationsUtils.mjs:39-49), and
# the older names whose dumps Firefox 162 still ships
# (services/settings/dumps/main/moz.build:34-35)
# (patches/privacy/translations-off.patch).
TRANSLATIONS_COLLECTIONS = ["translations-models-v2", "translations-wasm-v2",
                            "translations-models", "translations-wasm"]
# What the bundle and the poll must skip: every collection above.
SKIPPED = ML_COLLECTIONS + SW_COLLECTIONS + TRANSLATIONS_COLLECTIONS
# New-tab inferred personalization's location grid
# (browser/extensions/newtab/lib/InferredModel/LocationInterestGrid.sys.mjs:10,
# :26-30): never read, since the feed is not started. It is not in the skip
# set, so the bundle and poll do not list it.
NEWTAB_COLLECTIONS = ["newtab-location-interest-grid"]
WATCHED = SKIPPED + NEWTAB_COLLECTIONS
# Packaged dumps that must be gone.
NO_DUMP = SW_COLLECTIONS + ["translations-models", "translations-wasm"]
# Remote Settings' bundle and poll must still read and sync this one, which
# Firefox ships a dump of (services/settings/dumps/main/moz.build:26).
CONTROL = "example"

# The AI code Firefox started with every AI feature off, unhooked by
# patches/privacy/ai-no-startup-hooks.patch (chosen 2026-12-13): (category,
# module, function) of each manifest line it removes, from
# browser/components/aiwindow/ui/aiwindow.manifest:1-7 and
# browser/components/BrowserComponents.manifest:73, :206.
HOOKS = [
    ("browser-first-window-ready", "moz-src:///browser/components/aiwindow/ui/modules/AIWindow.sys.mjs",
     "AIWindow.onFirstWindowReady"),
    ("browser-idle-startup", "moz-src:///browser/components/aiwindow/models/agents/MonitorAgent.sys.mjs",
     "MonitorAgent.init"),
    ("browser-idle-startup", "moz-src:///browser/components/aiwindow/models/auth/FxaSignedInWatcher.sys.mjs",
     "FxaSignedInWatcher.init"),
    ("browser-quit-application-granted", "moz-src:///browser/components/aiwindow/ui/modules/AIWindow.sys.mjs",
     "AIWindow.uninit"),
    ("browser-quit-application-granted",
     "moz-src:///browser/components/aiwindow/models/agents/MonitorAgent.sys.mjs", "MonitorAgent.uninit"),
    ("browser-window-delayed-startup", "moz-src:///browser/components/aiwindow/ui/modules/AIWindow.sys.mjs",
     "AIWindow.init"),
    ("browser-window-unload", "moz-src:///browser/components/aiwindow/ui/modules/AIWindow.sys.mjs",
     "AIWindow.unloadWindow"),
    ("browser-window-delayed-startup", "moz-src:///browser/components/genai/LinkPreview.sys.mjs",
     "LinkPreview.init"),
    ("browser-idle-startup", "moz-src:///browser/components/genai/GenAI.sys.mjs", "GenAI.init"),
]
# Modules only those hooks loaded at startup: none may be loaded once
# startup's idle tasks have run. GenAI.sys.mjs runs GenAI.init as it loads
# (browser/components/genai/GenAI.sys.mjs:2654), so it must not be loaded at
# all. AIWindow.sys.mjs is loaded by browser.js whatever the
# hooks, and AIWindowToolbarButtons.sys.mjs on every location change
# (browser/base/content/browser.js:2353, AIWindow.updateImmersiveView,
# AIWindow.sys.mjs:1019-1024), so their init is judged by its effects
# instead.
UNLOADED = [
    "moz-src:///browser/components/aiwindow/ui/modules/SmartWindowTelemetry.sys.mjs",
    "moz-src:///browser/components/aiwindow/ui/modules/SmartActionsToolbar.sys.mjs",
    "moz-src:///browser/components/aiwindow/models/agents/MonitorAgent.sys.mjs",
    "moz-src:///browser/components/aiwindow/models/auth/FxaSignedInWatcher.sys.mjs",
    "moz-src:///browser/components/genai/LinkPreview.sys.mjs",
    "moz-src:///browser/components/genai/GenAI.sys.mjs",
]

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

# Waits for startup's idle tasks, which run the browser-idle-startup listeners
# (moz-src:///browser/components/BrowserGlue.sys.mjs:971-975; the promise
# resolves after them, :1205-1216), then reads the category entries, the
# modules and AIWindow's and LinkPreview's per-window state.
STARTUP = _async("""
const { setTimeout } = ChromeUtils.importESModule("resource://gre/modules/Timer.sys.mjs");
const { BrowserInitState } = ChromeUtils.importESModule("moz-src:///browser/components/BrowserGlue.sys.mjs");
const idle = await Promise.race([BrowserInitState.startupIdleTaskPromise.then(() => true),
                                 new Promise(r => setTimeout(() => r(false), 120000))]);
const [hooks, modules] = arguments;
const entries = {};
for (const [category] of hooks) {
  entries[category] ??= [...Services.catMan.enumerateCategory(category)].map(e => [e.entry, e.value]);
}
const hooked = hooks.filter(([category, url, fn]) =>
  entries[category].some(([entry, value]) => entry.split("#")[0] == url && value == fn)).map(h => h[2]);
const loaded = modules.filter(url => Cu.isESModuleLoaded(url));
const aiWindowLoaded = Cu.isESModuleLoaded(
  "moz-src:///browser/components/aiwindow/ui/modules/AIWindow.sys.mjs");
const { AIWindow } = ChromeUtils.importESModule(
  "moz-src:///browser/components/aiwindow/ui/modules/AIWindow.sys.mjs");
const win = Services.wm.getMostRecentWindow("navigator:browser");
// AIWindowToolbarButtons.init observes the app locale and the region
// (AIWindowToolbarButtons.sys.mjs:81-87); nothing else adds it as an observer.
const buttons = "moz-src:///browser/components/aiwindow/ui/modules/AIWindowToolbarButtons.sys.mjs";
let buttonsObserving = null;
if (Cu.isESModuleLoaded(buttons)) {
  const { AIWindowToolbarButtons } = ChromeUtils.importESModule(buttons);
  buttonsObserving = ["intl:app-locales-changed", "browser-region-updated"].filter(topic =>
    [...Services.obs.enumerateObservers(topic)].some(o => o === AIWindowToolbarButtons ||
                                                         o.wrappedJSObject === AIWindowToolbarButtons));
}
return {
  idle, hooked, loaded, aiWindowLoaded, buttonsObserving,
  // Both set by the first AIWindow.init (AIWindow.sys.mjs:115-117, :165).
  aiWindowInitialized: AIWindow._initialized,
  aiWindowState: AIWindow._windowStates.has(win),
  // Defined in the window by LinkPreview.init (LinkPreview.sys.mjs:519-530).
  linkPreviewCard: !!win.customElements.get("link-preview-card"),
  // A control: these entries must still be read, or the check reads nothing.
  control: entries["browser-idle-startup"].length,
  // The sidebar launcher reads the chatbot's provider, and so loads GenAI,
  // whenever it renders its tools, the hidden chatbot included
  // (browser/components/sidebar/sidebar-main.mjs:768-776, :843-844, :953-957;
  // the chatbot is always in its list, browser-sidebar.js:194-213, :2019-2041).
  launcher: {
    rendered: !!win.document.querySelector("sidebar-main")?.hasUpdated,
    chatbotListed: win.SidebarController.toolsAndExtensions.has("viewGenaiChatSidebar"),
  },
};
""")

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
              translateSelection: state("context-translate-selection"),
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

# The page's Translations actor, and Translations as Firefox reads it.
TRANSLATIONS = """
const wg = gBrowser.selectedBrowser.browsingContext.currentWindowGlobal;
let actor = "registered";
try {
  wg.getActor("Translations");
} catch (e) {
  actor = e.name + ": " + e.message;
}
const { TranslationsParent } = ChromeUtils.importESModule("resource://gre/actors/TranslationsParent.sys.mjs");
return { actor, enabled: TranslationsParent.AIFeature.isEnabled };
"""

OPEN_URL = """
const tab = gBrowser.addTrustedTab(arguments[0]);
gBrowser.selectedTab = tab;
return true;
"""

# The selected tab once it has finished loading arguments[0]: the document
# it shows (an error page's address names the error) and its title.
LOADED = """
const b = gBrowser.selectedBrowser;
if (b.currentURI.spec != arguments[0] || b.webProgress.isLoadingDocument || !b.documentURI) {
  return null;
}
return { document: b.documentURI.spec, title: b.contentTitle };
"""

# about:translations is gone (patches/privacy/translations-no-about-page.patch):
# no about: module for it (docshell/build/components.conf:45,
# docshell/base/nsAboutRedirector.cpp:229-234), its page is not packaged
# (toolkit/components/translations/jar.mn:6-8), the app menu's More tools has
# no button for it (browser/base/content/appmenu-viewcache.inc.xhtml:496-499),
# and TranslationsParent.openAboutTranslationsPage, which that button's
# command and the Translate quick action call (browser/base/content/
# browser-sets.js:154-158, browser/components/urlbar/
# QuickActionsLoaderDefault.sys.mjs:307-310), opens nothing.
ABOUT_TRANSLATIONS_GONE = _async("""
const { setTimeout } = ChromeUtils.importESModule("resource://gre/modules/Timer.sys.mjs");
const out = {};
out.module = "@mozilla.org/network/protocol/about;1?what=translations" in Cc;
out.control = "@mozilla.org/network/protocol/about;1?what=preferences" in Cc;
// A missing chrome:// file rejects with a TypeError ("NetworkError when
// attempting to fetch resource."); a file still in the same folder of the
// same jar is the control, which must load, or "absent" proves nothing.
const probe = async url => {
  try {
    const r = await fetch(url);
    return r.ok ? "packaged" : "status " + r.status;
  } catch (e) {
    return e.name == "TypeError" ? "absent" : e.name + ": " + e.message;
  }
};
out.page = await probe("chrome://global/content/translations/about-translations.html");
out.pageControl = await probe("chrome://global/content/translations/translations-engine.sys.mjs");
const moreTools = PanelMultiView.getViewNode(document, "appmenu-moreTools");
out.menuButton = !!moreTools?.querySelector("#appmenu-abouttranslations-button");
out.moreToolsView = !!moreTools;
const { TranslationsParent } = ChromeUtils.importESModule("resource://gre/actors/TranslationsParent.sys.mjs");
// Upstream the opener switches to a tab already showing about:translations
// (switchToTabHavingURI, TranslationsParent.sys.mjs:5015-5021) instead of
// opening one, so the tabs the check opened are closed first.
for (const tab of [...gBrowser.tabs]) {
  if (gBrowser.tabs.length > 1 && tab.linkedBrowser.currentURI.spec.startsWith("about:translations")) {
    gBrowser.removeTab(tab);
  }
}
out.leftOpen = gBrowser.tabs.filter(t => t.linkedBrowser.currentURI.spec.startsWith("about:translations")).length;
const before = gBrowser.tabs.length;
const selectedBefore = gBrowser.selectedTab;
await TranslationsParent.openAboutTranslationsPage({ browserWindow: window, targetLanguage: "en" });
await new Promise(r => setTimeout(r, 2000));
out.tabsOpened = gBrowser.tabs.length - before;
out.selectedUnchanged = gBrowser.selectedTab === selectedBefore;
out.selected = gBrowser.selectedBrowser.currentURI.spec;
return out;
""")

# New-tab inferred personalization: Activity Stream's store, after about:newtab
# has opened. The feed is created only while its pref is true
# (browser/extensions/newtab/lib/Store.sys.mjs:133-137, :100-107); its module
# and the location grid's load only with it
# (ActivityStream.sys.mjs:30-31, InferredPersonalizationFeed.sys.mjs:16-17).
NEWTAB_STATE = """
const { AboutNewTab } = ChromeUtils.importESModule("resource:///modules/AboutNewTab.sys.mjs");
const as = AboutNewTab.activityStream;
const store = as?.initialized ? as.store : null;
if (!store) {
  return null;
}
return {
  feeds: [...store.feeds.keys()],
  inferred: store.getState().InferredPersonalization,
  feedModule: Cu.isESModuleLoaded("resource://newtab/lib/InferredPersonalizationFeed.sys.mjs"),
  gridModule: Cu.isESModuleLoaded("resource://newtab/lib/InferredModel/LocationInterestGrid.sys.mjs"),
};
"""

# Chrome code the unhooking could break: the AI modules' own files, the link
# preview card's included. compat/run.py counts only content errors.
AI_SOURCES = ["/aiwindow/", "/genai/", "linkpreview", "link-preview"]

# Opens a second browser window and closes it again, so AIWindow's and
# LinkPreview's per-window code (startup and unload) runs once more without
# the hooks, then opens the tab context menu on the selected tab.
WINDOW_AND_TAB_MENU = _async("""
const { setTimeout } = ChromeUtils.importESModule("resource://gre/modules/Timer.sys.mjs");
const sleep = ms => new Promise(r => setTimeout(r, ms));
const timeout = (p, ms) => Promise.race([p, sleep(ms).then(() => false)]);
const out = {};
const win2 = OpenBrowserWindow();
out.windowOpened = await timeout(new Promise(r => {
  const obs = subject => {
    if (subject == win2) {
      Services.obs.removeObserver(obs, "browser-delayed-startup-finished");
      r(true);
    }
  };
  Services.obs.addObserver(obs, "browser-delayed-startup-finished");
}), 30000);
await sleep(1000);
const closed = new Promise(r => win2.addEventListener("unload", () => r(true), { once: true }));
win2.close();
out.windowClosed = await timeout(closed, 30000);
await sleep(1000);
window.focus();
const menu = document.getElementById("tabContextMenu");
const shown = new Promise(r => menu.addEventListener("popupshown", () => r(true), { once: true }));
const r = gBrowser.selectedTab.getBoundingClientRect();
window.synthesizeMouseEvent("contextmenu", r.left + r.width / 2, r.top + r.height / 2,
                            { button: 2, clickCount: 1 });
out.tabMenuOpened = await timeout(shown, 10000);
await sleep(1000);
menu.hidePopup();
return out;
""")

# Every error the console holds whose file, or a file in its stack, is one of
# arguments[0]. A control error with such a file is logged first, so a reader
# that finds nothing has proved something.
CHROME_ERRORS = """
const sources = arguments[0];
const control = "chrome://glyph-check/content/genai/control.js";
const e = Cc["@mozilla.org/scripterror;1"].createInstance(Ci.nsIScriptError);
e.init("Glyph check control error", control, 1, 1, Ci.nsIScriptError.errorFlag, "chrome javascript");
Services.console.logMessage(e);
const ai = s => !!s && sources.some(p => s.toLowerCase().includes(p));
const found = [];
for (const m of Services.console.getMessageArray()) {
  if (!(m instanceof Ci.nsIScriptError) || m.flags & Ci.nsIScriptError.warningFlag) {
    continue;
  }
  const files = [m.sourceName];
  for (let f = m.stack; f; f = f.parent) {
    files.push(f.source);
  }
  if (files.some(ai)) {
    found.push({ message: m.errorMessage, source: m.sourceName, line: m.lineNumber });
  }
}
return { control: found.some(f => f.source == control), errors: found.filter(f => f.source != control) };
"""

NETWORK = _async("""
const { Database } = ChromeUtils.importESModule("resource://services-settings/Database.sys.mjs");
const db = {};
for (const c of arguments[0]) {
  db[c] = await new Database("main/" + c).getLastModified();
}
return { db, channels: (window.__glyphNet || []).map(r => r.url),
         progress: window.__glyphMlProgress || [], direct: window.__glyphDirect || [] };
""")


# An about: page Firefox has never had.
UNKNOWN_ABOUT = "about:glyph-no-such-page"


def error_of(document):
    """The error an error page's address names (about:neterror?e=...), or the
    address itself for any other document."""
    if not document.startswith("about:neterror"):
        return document
    query = urlsplit(document).query
    return dict(p.split("=", 1) for p in query.split("&") if "=" in p).get("e", "")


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


def run_session(run, net, rs, args, work, check):
    proxy = net.RefusingProxy()
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    server, page = serve(work)
    local = rs.LocalServer()
    browser = run.Browser(args.browser, Path(work) / "profile")
    try:
        browser.start(prefs=start_prefs(net, proxy.server_address[1]))
        browser.send("WebDriver:SetTimeouts", {"script": 240000})
        script = lambda body, *a: browser.script("chrome", body, list(a))
        script(net.WATCH)
        script(WATCH_ML)
        check("startup finished (browser-first-window-ready listeners ran)", wait_for(lambda: script(READY), 60))
        time.sleep(args.wait)

        # 6. The AI startup hooks, first: the later steps import GenAI,
        # LinkPreview and AIWindow themselves.
        su = script(STARTUP, [list(h) for h in HOOKS], UNLOADED)
        print(f"[capture] startup: {json.dumps(su)}")
        check("startup's idle tasks finished", su["idle"] is True, su)
        check("the category manager still lists startup's other idle listeners", su["control"] > 0, su)
        for _, _, fn in HOOKS:
            check(f"no startup hook runs {fn}", fn not in su["hooked"], su["hooked"])
        for url in UNLOADED:
            if url.endswith("/GenAI.sys.mjs"):
                # GenAI.init's own hook is checked above; the sidebar launcher
                # may load the module itself when it renders (STARTUP).
                launcher = su["launcher"]
                check("GenAI.sys.mjs is not loaded after startup, unless the sidebar launcher rendered "
                      "the hidden chatbot's button", url not in su["loaded"]
                      or (launcher["rendered"] and launcher["chatbotListed"]), su)
                continue
            check(f"{url.rsplit('/', 1)[-1]} is not loaded after startup", url not in su["loaded"], su["loaded"])
        check("AIWindow.init never ran (AIWindow is not initialized and holds no state for the window)",
              su["aiWindowInitialized"] is False and su["aiWindowState"] is False, su)
        check("AIWindowToolbarButtons.init never ran (it observes neither the locale nor the region)",
              not su["buttonsObserving"], su)
        check("LinkPreview.init never ran in the window (no link-preview-card element defined)",
              su["linkPreviewCard"] is False, su)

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
        check("the AIControls policy is Default blocked and locked, with no entry of its own for any feature",
              policy["ai"] == POLICY, policy["ai"])

        # 2. The features as AI Controls read them.
        feats = script(READ_FEATURES, [[k, u, n] for k, u, n, _ in FEATURES])
        for key, _, _, blocked in FEATURES:
            f = feats.get(key, {})
            if blocked:
                check(f"AI feature {key} is blocked", f.get("isBlocked") is True and f.get("isEnabled") is False, f)
            else:
                check(f"{key} is not blocked", f.get("isBlocked") is False, f)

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
            check("the context menu has no Translate selection item",
                  cm["translateSelection"] in ("hidden", "absent"), cm)
            tr = script(TRANSLATIONS)
            check("the page has no Translations actor (No such JSWindowActor)",
                  tr["actor"].startswith("NotFoundError") and "No such JSWindowActor" in tr["actor"], tr)
            check("Translations is not enabled", tr["enabled"] is False, tr)

        # Settings.
        script(OPEN_SETTINGS)
        st = wait_for(lambda: script(SETTINGS), 30)
        time.sleep(2)
        st = script(SETTINGS) or st
        check("Settings opened", st, st)
        if st:
            check("Settings has no AI Controls category button", st["button"] in ("absent", "hidden"), st)
            check("Settings has no AI Controls pane", st["pane"] == "absent" and st["managerVisible"] is not True, st)

        # 7. about:translations fails as an about: page Firefox does not have,
        # and nothing opens it.
        pages = {}
        for url in ("about:translations", UNKNOWN_ABOUT):
            script(OPEN_URL, url)
            pages[url] = wait_for(lambda: script(LOADED, url), 30)
            time.sleep(1)
            pages[url] = script(LOADED, url) or pages[url]
        print(f"[capture] about pages: {json.dumps(pages)}")
        gone, unknown = pages["about:translations"], pages[UNKNOWN_ABOUT]
        check(f"{UNKNOWN_ABOUT} shows an error page", unknown and unknown["document"].startswith("about:neterror"),
              unknown)
        check(f"about:translations shows the same error page as {UNKNOWN_ABOUT}",
              gone and unknown and error_of(gone["document"]) == error_of(unknown["document"]), pages)
        tg = script(ABOUT_TRANSLATIONS_GONE)
        print(f"[capture] about:translations: {json.dumps(tg)}")
        check("no about: module is registered for about:translations", tg["module"] is False and tg["control"], tg)
        check("the translations folder's other files are still packaged (control)",
              tg["pageControl"] == "packaged", tg)
        check("about:translations' page is not packaged", tg["page"] == "absent", tg)
        check("the app menu's More tools has no Translations button",
              tg["moreToolsView"] and not tg["menuButton"], tg)
        check("TranslationsParent.openAboutTranslationsPage opens nothing", tg["leftOpen"] == 0
              and tg["tabsOpened"] == 0 and tg["selectedUnchanged"]
              and not tg["selected"].startswith("about:translations"), tg)

        # 8. New-tab inferred personalization: off, its feed never created.
        script(OPEN_URL, "about:newtab")
        ns = wait_for(lambda: script(NEWTAB_STATE), 30)
        time.sleep(3)
        ns = script(NEWTAB_STATE) or ns
        print(f"[capture] new tab: {json.dumps(ns)}")
        check("Activity Stream started (about:newtab opened)", ns and ns["feeds"], ns)
        if ns:
            check("the inferred personalization feed is not created",
                  "feeds.inferredpersonalizationfeed" not in ns["feeds"], ns["feeds"])
            check("the inferred personalization modules are not loaded",
                  ns["feedModule"] is False and ns["gridModule"] is False, ns)
            inferred = ns["inferred"] or {}
            check("no interest vector was computed",
                  inferred.get("initialized") is False and not inferred.get("inferredInterests"), inferred)

        # 9. No chrome error from the AI code: a second window opened and
        # closed, the tab context menu, after the content area's context menu
        # on a link (step 5) and Settings (step 5) above.
        wt = script(WINDOW_AND_TAB_MENU)
        check("a second browser window opened and closed", wt["windowOpened"] and wt["windowClosed"], wt)
        check("the tab context menu opened", wt["tabMenuOpened"], wt)
        ce = script(CHROME_ERRORS, AI_SOURCES)
        print(f"[capture] chrome errors: {json.dumps(ce)}")
        check("the console reader sees an error from an AI file (control)", ce["control"], ce)
        check("no chrome error from the AI code (aiwindow, genai, link preview)", not ce["errors"], ce["errors"][:5])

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

        # The Remote Settings startup bundle and a poll, with answers that
        # list the removed collections and the control.
        dumps = script(rs.DUMPS, NO_DUMP + [CONTROL])
        bundle = script(rs.BUNDLE, SKIPPED + [CONTROL])
        time.sleep(2)
        bundle_log_size = len(browser.log_path.read_text(errors="replace"))
        poll = script(rs.POLL, SKIPPED + [CONTROL], local.url)
        time.sleep(3)

        # 4. No model download, from startup to here.
        nw = script(NETWORK, WATCHED)
    finally:
        browser.stop()
        proxy.shutdown()
        server.shutdown()
        local.shutdown()

    hub = urlsplit(eng.get("modelHub") or "https://model-hub.mozilla.org/").hostname
    proxied = sorted({h for _, _, h, _ in proxy.seen if h})
    print(f"[capture] hosts the proxy refused: {', '.join(proxied) or 'none'}")
    seen_hosts = {urlsplit(u).hostname or "" for u in nw["channels"]}
    # Inferred personalization's location comes from Merino
    # (InferredPersonalizationFeed.sys.mjs:370-376, browser/components/urlbar/
    # private/GeolocationUtils.sys.mjs:61-84), its model from the stories feed
    # (DiscoveryStreamFeed.sys.mjs:2206-2211).
    feeds = sorted(h for h in set(proxied) | seen_hosts if net.matches(h, net.FEED_HOSTS))
    check("no request to Merino or the stories feed (FEED_HOSTS)", not feeds, feeds)
    check(f"no request to the model hub ({hub})", hub not in proxied and hub not in seen_hosts,
          [u for u in nw["channels"] if urlsplit(u).hostname == hub][:5] or proxied)
    for c in WATCHED:
        asked = rs.channels_for(nw["channels"], c)
        check(f"no request for the Remote Settings collection main/{c}", not asked, asked[:3])
    for c in WATCHED:
        check(f"the profile's Remote Settings database holds nothing for main/{c}", nw["db"][c] is None, nw["db"][c])
    log = browser.log_path.read_text(errors="replace")
    for c in WATCHED:
        lines = rs.names_in(log, c)
        print(f"[capture] Remote Settings log lines naming main/{c}: {len(lines)}")
        for l in lines[:5]:
            print(f"[capture]     {l}")
        check(f"Remote Settings never touched main/{c} (no log line names it)", not lines, lines[:3])
    for c in NO_DUMP:
        check(f"the build ships no dump of main/{c}", dumps.get(c) is False, dumps)
    check(f"Remote Settings still sees the control's dump (main/{CONTROL})", dumps.get(CONTROL) is True, dumps)
    print(f"[capture] startup bundle: {bundle}")
    bundle_log, poll_log = log[:bundle_log_size], log[bundle_log_size:]
    control = [l for l in rs.names_in(bundle_log, CONTROL) if "bundled changeset" in l]
    check(f"startup bundle: the control collection main/{CONTROL} was read from it",
          control, rs.names_in(bundle_log, CONTROL)[-5:])
    print(f"[capture] poll: {poll}; the local server was asked for: {local.paths}")
    check(f"poll: the control collection main/{CONTROL} was synced "
          "(its changeset asked of the local server, its sync logged)",
          local.asked_for(CONTROL) and rs.names_in(poll_log, CONTROL), local.paths)
    check("poll: the server was the local one for the poll only", poll.get("server") != local.url, poll)
    for c in SKIPPED:
        check(f"poll: the local server was not asked for main/{c}", not local.asked_for(c), local.paths)
    check("no model download progress was reported", not nw["progress"], nw["progress"][:3])
    net.judge_direct("whole run", nw["direct"], check)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="browser executable")
    ap.add_argument("--wait", type=float, default=15, help="seconds to watch after startup")
    args = ap.parse_args(argv)

    run = _load("compat_run", ROOT / "tests" / "compat" / "run.py")
    net = _load("newtab_network_check", HERE / "newtab_network_check.py")
    rs = _load("doh_remote_settings_check", HERE / "doh_remote_settings_check.py")
    check = Check()
    with tempfile.TemporaryDirectory(prefix="glyph-ai-off-") as work:
        try:
            run_session(run, net, rs, args, work, check)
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

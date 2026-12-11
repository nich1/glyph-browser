#!/usr/bin/env python3
"""Runtime check: only local messages can run SET_PREF on the first-run inputs.

    tests/runtime/remote_messages_check.py --browser PATH

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile and Glyph's own settings, driven over
Marionette by tests/compat/run.py's Browser. Issue #80: a messaging-system
message's SET_PREF writes any pref not on its allow list as
messaging-system-action.<name>
(toolkit/components/messaging-system/lib/SpecialMessageActions.sys.mjs:486-498
in Firefox 161.0.1), so a message from Mozilla could write
messaging-system-action.glyph.firstrun.*, which GlyphFirstRun
(patches/ui/070-first-run-choices-module.patch) applies. settings/glyph.cfg
locks ASRouter's two providers of Mozilla's messages, "cfr" (Remote Settings)
and "messaging-experiments" (Nimbus), to "null". Delivery is tested for
"cfr" only: "messaging-experiments" is checked as a locked pref and as absent
from ASRouter's providers, not by delivering a Nimbus message.

In the browser's chrome context the check:

1. reads both provider prefs: locked, and "null"; and ASRouter's providers
   once it has started: neither of the two, the local "onboarding" still
   there;
2. puts one message in the "cfr" collection's local database, so no server
   is asked: an infobar whose impression action is
   SET_PREF glyph.firstrun.suggest = false, run when the infobar is shown,
   without a click (browser/components/asrouter/modules/InfoBar.sys.mjs:
   373-409). It makes ASRouter reload its providers, as a provider pref
   change does (ASRouter.sys.mjs:851-857), sends the message's trigger, and
   checks that the message was not loaded and that
   browser.search.suggest.enabled and the input pref are untouched;
3. sends the same SET_PREF from about:welcome, through its parent actor as
   the page's buttons do (browser/components/aboutwelcome/actors/
   AboutWelcomeParent.sys.mjs:262-263): GlyphFirstRun applies it, so a
   local first-run message still works;
4. as a control, unlocks the "cfr" pref, gives it Firefox's own value
   (browser/app/profile/firefox.js:2110) and repeats step 2: the message is
   loaded and its SET_PREF turns suggestions off. That shows step 2 can see
   a delivery, and that the lock is what stops it. The lock is put back.

A build without the locks (main before issue #80) fails steps 1 and 2.

The profile's test prefs: remote.prefs.recommended false, so Marionette does
not apply its recommended prefs (remote/shared/RecommendedPreferences.sys.mjs),
and the browser starts as a user's would.

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import importlib.util
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

START_PREFS = {
    "remote.prefs.recommended": False,
}

CHECKS = r"""
return (async () => {
const results = [];
function check(name, ok, detail = "") {
  results.push([name, !!ok, String(detail)]);
}
const { setTimeout } = ChromeUtils.importESModule("resource://gre/modules/Timer.sys.mjs");
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function until(test, ms) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (await test()) return true;
    await sleep(100);
  }
  return !!(await test());
}
function withTimeout(promise, ms) {
  return Promise.race([promise.then(() => true), sleep(ms).then(() => false)]);
}

const P = Services.prefs;
const BRANCH = "browser.newtabpage.activity-stream.asrouter.providers.";
const CFR = BRANCH + "cfr", EXPERIMENTS = BRANCH + "messaging-experiments";
// Firefox 161.0.1's own value (browser/app/profile/firefox.js:2110).
const CFR_FIREFOX = '{"id":"cfr","enabled":true,"type":"remote-settings","collection":"cfr","updateCycleInMs":3600000}';
const SUG = "browser.search.suggest.enabled";
const INPUT = "messaging-system-action.glyph.firstrun.suggest";
const MSG_ID = "GLYPH_TEST_REMOTE_SET_PREF";
const TRIGGER = "glyphRemoteMessagesCheck";

const { ASRouter } = ChromeUtils.importESModule("resource:///modules/asrouter/ASRouter.sys.mjs");
const { ASRouterPreferences } = ChromeUtils.importESModule("resource:///modules/asrouter/ASRouterPreferences.sys.mjs");
const { InfoBar } = ChromeUtils.importESModule("resource:///modules/asrouter/InfoBar.sys.mjs");
const { RemoteSettings } = ChromeUtils.importESModule("resource://services-settings/remote-settings.sys.mjs");
const win = Services.wm.getMostRecentWindow("navigator:browser");
const browser = () => win.gBrowser.selectedBrowser;

// Suggestions are delivered off by the message if either the input pref was
// written (stock Firefox) or GlyphFirstRun applied it.
const delivered = () => P.prefHasUserValue(INPUT) || (P.prefHasUserValue(SUG) && !P.getBoolPref(SUG));
const reset = () => { P.clearUserPref(INPUT); P.clearUserPref(SUG); };
reset();

// 1. The provider prefs, and ASRouter's providers.
for (const name of [CFR, EXPERIMENTS]) {
  check(`${name} is locked`, P.prefIsLocked(name));
  check(`${name} is "null"`, P.getStringPref(name, "") == "null", P.getStringPref(name, ""));
}
const started = await withTimeout(ASRouter.waitForInitialized, 90000);
check("ASRouter started", started);
if (!started) return results;
const ids = () => ASRouter.state.providers.map(p => p.id);
check("ASRouter has no cfr provider", !ids().includes("cfr"), ids());
check("ASRouter has no messaging-experiments provider", !ids().includes("messaging-experiments"), ids());
check("ASRouter keeps the local onboarding provider",
      ASRouter.state.providers.some(p => p.id == "onboarding" && p.type == "local"), ids());

// 2. A message in the "cfr" collection, from its local database only. An
// empty language pack collection, so loading a cfr message asks no server
// for its strings (ASRouter.sys.mjs:353-357, :421-431).
const MESSAGE = {
  id: MSG_ID,
  template: "infobar",
  trigger: { id: TRIGGER },
  content: {
    text: "Glyph remote message check",
    buttons: [],
    impression_action: {
      type: "SET_PREF",
      data: { pref: { name: "glyph.firstrun.suggest", value: false } },
    },
  },
};
await RemoteSettings("cfr").db.importChanges({}, Date.now(), [MESSAGE], { clear: true });
await RemoteSettings("ms-language-packs").db.importChanges({}, Date.now(), [], { clear: true });

async function reloadAndTrigger() {
  await ASRouter._updateMessageProviders();
  await ASRouter.loadMessagesFromAllProviders();
  const loaded = ASRouter.state.messages.some(m => m.id == MSG_ID);
  await ASRouter.sendTriggerMessage({ browser: browser(), id: TRIGGER }, true);
  // The infobar runs its impression action once it is shown.
  await until(delivered, 5000);
  return loaded;
}
async function dismissInfobar() {
  InfoBar._activeInfobar?.notification?.notification?.dismiss?.();
  await until(() => !InfoBar._activeInfobar, 5000);
}

const loadedLocked = await reloadAndTrigger();
check("a cfr message is not loaded", !loadedLocked);
check("a cfr message's SET_PREF on the first-run input is not delivered", !delivered(),
      `${INPUT} set: ${P.prefHasUserValue(INPUT)}, ${SUG}: ${P.getBoolPref(SUG)}`);
await dismissInfobar();
reset();

// 3. The same SET_PREF from about:welcome, as its buttons send it.
const tab = win.gBrowser.addTrustedTab("about:welcome");
win.gBrowser.selectedTab = tab;
const welcomeLoaded = await until(
  () => tab.linkedBrowser.browsingContext?.currentWindowGlobal?.documentURI?.spec?.startsWith("about:welcome"),
  30000);
check("about:welcome opened", welcomeLoaded);
if (welcomeLoaded) {
  const actor = tab.linkedBrowser.browsingContext.currentWindowGlobal.getActor("AboutWelcome");
  await actor.onContentMessage("AWPage:SPECIAL_ACTION",
    { type: "SET_PREF", data: { pref: { name: "glyph.firstrun.suggest", value: false } } },
    tab.linkedBrowser);
  await until(() => !P.prefHasUserValue(INPUT), 5000);
  check("about:welcome's SET_PREF on the first-run input is applied: suggestions off",
        P.prefHasUserValue(SUG) && !P.getBoolPref(SUG), P.getBoolPref(SUG));
  check("... and GlyphFirstRun cleared the input", !P.prefHasUserValue(INPUT));
}
win.gBrowser.removeTab(tab);
reset();

// 4. Control: the "cfr" provider as Firefox ships it delivers the message.
const wasLocked = P.prefIsLocked(CFR);
P.unlockPref(CFR);
P.setStringPref(CFR, CFR_FIREFOX);
const loadedOpen = await reloadAndTrigger();
check("control: with Firefox's cfr provider, the message is loaded", loadedOpen);
check("control: with Firefox's cfr provider, its SET_PREF is delivered", delivered(),
      `${SUG}: ${P.getBoolPref(SUG)}`);
await dismissInfobar();
P.clearUserPref(CFR);
if (wasLocked) P.lockPref(CFR);
await ASRouter._updateMessageProviders();
check("control: with the lock back, the message is gone",
      !ASRouter.state.messages.some(m => m.id == MSG_ID));
reset();
return results;
})();
"""


def _load_run():
    # Reuse the compatibility test's browser driver rather than a copy of it.
    spec = importlib.util.spec_from_file_location("compat_run", ROOT / "tests" / "compat" / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="browser executable")
    args = ap.parse_args(argv)

    run = _load_run()
    with tempfile.TemporaryDirectory(prefix="glyph-remote-messages-") as work:
        browser = run.Browser(args.browser, work)
        try:
            browser.start(prefs=START_PREFS)
        except run.BrowserDied as e:
            print(f"The browser did not start: {e}", file=sys.stderr)
            print(browser.log_tail(), file=sys.stderr)
            browser.stop()
            return 2
        try:
            browser.send("WebDriver:SetTimeouts", {"script": 180000})
            results = browser.script("chrome", CHECKS)
        except run.BrowserDied as e:
            print(f"The browser stopped answering: {e}", file=sys.stderr)
            print(browser.log_tail(), file=sys.stderr)
            return 2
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

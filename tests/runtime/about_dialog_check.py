#!/usr/bin/env python3
"""Runtime check: the About window is Glyph's own (patches/ui/130-about-dialog-glyph.patch).

    tests/runtime/about_dialog_check.py --browser PATH [--out DIR]

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile and Glyph's own settings, driven over
Marionette by tests/compat/run.py's Browser. In the browser window's chrome
context it opens the About window as Menu > Help > About Glyph does
(openAboutDialog(), browser/base/content/utilityOverlay.js:411-432), waits
for its strings, and reads it. Text counts only where it is shown: a text
node whose element passes checkVisibility().

Checks that fail on a build without the patch (Firefox 161.0.1's window,
browser/base/content/aboutDialog.xhtml, with the updater, as Glyph builds):

- no "designed by Mozilla, a global community" line (#communityDesc,
  string community-2), nor the nightly variant (community-exp);
- no "Want to help? Make a donation or get involved!" line (#contributeDesc,
  helpus; #contributeDescReferrals, helpus-referrals2);
- no "Submit Feedback", "Terms of Use" or "Privacy Notice" link, by element
  and by shown text;
- no link in the window points to a mozilla.org site;
- "Glyph Help" is shown and points to the project's GitHub page (Firefox's
  has no href: a click handler opens app.support.baseURL);
- Glyph's line, "Glyph is an easy-to-use, privacy-focused browser made by
  Nich, based on Firefox.", is shown.

Checks that hold on both, so the patch keeps them working:

- "Licensing Information" is shown and points to about:license;
- the update status area is shown: #updateBox with #updateDeck showing one
  of its panels, the version line has text, and the channel line
  (#currentChannelText) carries the browser's update channel. Firefox hides
  that line on the release channel (aboutDialog.js), so it is checked as
  shown only on another channel. Marionette's prefs turn the updater off for
  testing (app.update.disabledForTesting), so the deck shows no live update
  check: nothing is fetched.

With --out, a screenshot of the About window is saved there as about.png.

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import base64
import importlib.util
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

HELP_URL = "https://github.com/nich1/glyph-browser#readme"
BUILT_ON = "Glyph is an easy-to-use, privacy-focused browser made by Nich, based on Firefox."


def _load_run():
    # Reuse the compatibility test's browser driver rather than a copy of it.
    spec = importlib.util.spec_from_file_location("compat_run", ROOT / "tests" / "compat" / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


OPEN_AND_READ = r"""
const [HELP_URL, BUILT_ON] = arguments;
const results = [];
function check(name, ok, detail = "") {
  results.push([name, !!ok, String(detail)]);
}
const tick = () => new Promise(r => setTimeout(r, 100));
async function until(fn, ms = 20000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    try {
      if (await fn()) {
        return true;
      }
    } catch (e) {}
    await tick();
  }
  try {
    return !!(await fn());
  } catch (e) {
    return false;
  }
}

window.openAboutDialog();
let win = null;
await until(() => {
  win = Services.wm.getMostRecentWindow("Browser:About");
  return win && win.document.readyState == "complete";
});
check("the About window opens", win, win ? win.location.href : "no Browser:About window");
if (!win) {
  return results;
}
const doc = win.document;
await doc.l10n.ready;
const versionEl = doc.getElementById("version");
await until(() => versionEl && versionEl.textContent.trim());
// Fluent translates in batches; wait until no element with an id is still
// untranslated.
await until(() => [...doc.querySelectorAll("[data-l10n-id]")].every(
  el => el.textContent.trim() || el.hasAttribute("value") ||
        el.hasAttribute("label") || el.localName == "window" ||
        el.localName == "button" || el.id == "trademark" ||
        el.id == "currentChannelText"));
await new Promise(r => win.requestAnimationFrame(() => win.setTimeout(r, 200)));

const shown = el => !!el && el.checkVisibility({ visibilityProperty: true });
const container = doc.getElementById("aboutDialogContainer");
const walker = doc.createTreeWalker(container, win.NodeFilter.SHOW_TEXT);
let parts = [];
for (let n = walker.nextNode(); n; n = walker.nextNode()) {
  if (n.data.trim() && shown(n.parentElement)) {
    parts.push(n.data.trim());
  }
}
const text = parts.join(" ").replace(/\s+/g, " ");
const has = s => text.toLowerCase().includes(s.toLowerCase());
const links = [...container.querySelectorAll("[is='text-link'], a, label[href]")];
const linkInfo = el => `${el.id ? "#" + el.id + " " : ""}"${el.textContent.trim()}" ${el.getAttribute("href") || "(no href)"}`;
const shownLink = label => links.find(el => shown(el) && el.textContent.trim() == label);

check("no \"designed by Mozilla, a global community\" line",
      !has("designed by") && !has("global community") &&
      !shown(doc.getElementById("communityDesc")) &&
      !doc.getElementById("communityExperimentalDesc"),
      has("global community") ? text.slice(0, 300) : "");
check("no donation or get-involved line",
      !has("make a donation") && !has("get involved") && !has("want to help") &&
      !shown(doc.getElementById("contributeDesc")) &&
      !shown(doc.getElementById("contributeDescReferrals")),
      has("donation") ? text.slice(0, 300) : "");
for (const [label, id] of [["Submit Feedback", "submit-feedback"],
                           ["Terms of Use", null],
                           ["Privacy Notice", null]]) {
  const el = (id && doc.getElementById(id)) || links.find(l => l.textContent.trim() == label);
  check(`no "${label}" link`, !el && !has(label), el ? linkInfo(el) : "");
}
const mozilla = links.filter(el => {
  try {
    const host = new URL(el.getAttribute("href")).hostname;
    return host == "mozilla.org" || host.endsWith(".mozilla.org");
  } catch (e) {
    return false;
  }
});
check("no link points to a mozilla.org site", !mozilla.length,
      mozilla.map(linkInfo).join("; "));
const help = doc.getElementById("aboutDialogHelpLink");
check("\"Glyph Help\" is shown and points to the project's GitHub page",
      shown(help) && help.textContent.trim() == "Glyph Help" &&
      help.getAttribute("href") == HELP_URL,
      help ? linkInfo(help) : "no #aboutDialogHelpLink");
const builtOn = doc.getElementById("builtOnDesc");
check("Glyph's line, made by Nich, based on Firefox, is shown",
      shown(builtOn) && builtOn.textContent.trim() == BUILT_ON,
      builtOn ? builtOn.textContent.trim() : "no #builtOnDesc");

const license = shownLink("Licensing Information");
check("\"Licensing Information\" is shown and points to about:license",
      license && license.getAttribute("href") == "about:license",
      license ? linkInfo(license) : "not shown");

const deck = doc.getElementById("updateDeck");
const panel = deck && deck.selectedPanel;
check("the update status area is shown",
      shown(doc.getElementById("updateBox")) && shown(deck) && panel,
      panel ? `deck shows #${panel.id}` : "no #updateDeck panel");
check("the version line has text",
      shown(versionEl) && versionEl.textContent.trim(),
      versionEl ? versionEl.textContent.trim() : "no #version");
const channelEl = doc.getElementById("currentChannelText");
const { UpdateUtils } = ChromeUtils.importESModule(
  "resource://gre/modules/UpdateUtils.sys.mjs");
const channel = UpdateUtils.UpdateChannel;
const args = channelEl ? doc.l10n.getAttributes(channelEl).args : null;
const release = /^release($|\-)/.test(channel);
check("the channel line carries the update channel" +
      (release ? " (hidden: release channel)" : " and is shown"),
      channelEl && args && args.channel == channel &&
      (release || (shown(channelEl) && channelEl.textContent.includes(channel))),
      channelEl ? `${channel}: "${channelEl.textContent.trim()}"` : "no #currentChannelText");
results.push(["(text shown)", true, text]);
return results;
"""


def _async(body):
    # ExecuteScript waits for the promise an async body returns.
    return "return (async () => {" + body + "})();"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="browser executable")
    ap.add_argument("--out", help="directory for about.png")
    args = ap.parse_args(argv)

    run = _load_run()
    results = []
    shown_text = ""
    with tempfile.TemporaryDirectory(prefix="glyph-about-") as work:
        browser = run.Browser(args.browser, Path(work) / "browser")
        try:
            browser.start()
        except run.BrowserDied as e:
            print(f"The browser did not start: {e}", file=sys.stderr)
            print(browser.log_tail(), file=sys.stderr)
            browser.stop()
            return 2
        try:
            browser.send("WebDriver:SetTimeouts", {"script": 120000})
            # In the chrome context, window handles are chrome windows.
            browser.send("Marionette:SetContext", {"value": "chrome"})
            before = set(browser.send("WebDriver:GetWindowHandles"))
            for name, ok, detail in browser.script("chrome", _async(OPEN_AND_READ), [HELP_URL, BUILT_ON]):
                if name == "(text shown)":
                    shown_text = detail
                else:
                    results.append((name, ok, detail))
            if args.out:
                new = [h for h in browser.send("WebDriver:GetWindowHandles") if h not in before]
                out = Path(args.out)
                out.mkdir(parents=True, exist_ok=True)
                try:
                    browser.send("WebDriver:SwitchToWindow", {"handle": new[0]})
                    png = browser.send("WebDriver:TakeScreenshot", {"full": False})["value"]
                    (out / "about.png").write_bytes(base64.b64decode(png))
                    print(f"Screenshot: {out / 'about.png'}")
                except (RuntimeError, IndexError) as e:
                    # Evidence only: the window is checked above.
                    print(f"No screenshot: {e}")
        finally:
            browser.stop()

    print(f"Text shown in the About window: {shown_text}")
    failed = 0
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}: {name}" + (f" ({detail})" if detail else ""))
        failed += not ok
    print(f"{len(results) - failed} of {len(results)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

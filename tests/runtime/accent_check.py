#!/usr/bin/env python3
"""Runtime check: Glyph's violet accent ends in cyan, not orange.

    tests/runtime/accent_check.py --browser PATH [--out DIR]

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile and Glyph's own settings, driven over
Marionette by tests/compat/run.py's Browser, and reads computed styles in
the browser window (chrome context):

- the theme in effect is Glyph's Dark theme, an in-app theme
  ([theme-in-app], toolkit/modules/LightweightThemeConsumer.sys.mjs:416);
- --tab-border-color-selected-trailing, the right end of the accent
  (browser/themes/shared/tabbrowser/tab.tokens.css:117), is cyan-30;
- the selected tab's border (tabs.css:1099), the Firefox View button's
  border when open (tabs.css:3277) and the app menu's accent separator
  (customizableui/panelUI-shared.css:1823) are drawn with it. Glyph's tab
  strip has no Firefox View button by default, and the app menu builds its
  separators when it first opens, so elements matching those rules stand
  in for them;
- the toolbar gradient's right end (patches/ui/050-toolbar-gradient-cyan.patch)
  is cyan-70;
- no element of the window, shadow trees included, has a violet-to-orange
  gradient in a background or border image: one with a violet stop
  (violet-30, or the toolbar's violet-desaturated-70) and orange-30 or
  orange-70. Orange alone (the Forget button's flare,
  toolbarbutton-icons.css:233, off by default) is not the accent. The scan
  sees only stops that serialise as rgb() or rgba(): a stop mixed with
  transparent by color-mix() serialises in oklab() (the toolbar gradient
  does), and SVG gradient stops (the text-selection callout's) are not
  read, so those need their own check, as the toolbar has above.

Colours are the Nova palette's (toolkit/themes/shared/design-system/dist/
tokens-shared.css:894-939). A Glyph build without patches/ui/050 and 060
(161.0.1, built 2026-12-06) fails every colour check.
With --out, a screenshot of the window, with the (stand-in) Firefox View
button shown open, is saved there as accent.png.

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

CYAN_30 = "rgb(76, 196, 225)"  # #4cc4e1
CYAN_70 = "rgb(3, 69, 84)"  # #034554
ORANGE_30 = "rgb(255, 149, 101)"  # #ff9565


def _load_run():
    # Reuse the compatibility test's browser driver rather than a copy of it.
    spec = importlib.util.spec_from_file_location("compat_run", ROOT / "tests" / "compat" / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


READ_CHROME = r"""
const [cyan30] = arguments;
const root = document.documentElement;
const out = {
  theme: root.getAttribute("theme-effective-id"),
  inApp: root.hasAttribute("theme-in-app"),
};
// A custom property's value, resolved to a colour by a probe in the window.
function resolve(prop) {
  const probe = document.createElementNS("http://www.w3.org/1999/xhtml", "div");
  probe.style.color = `var(${prop})`;
  root.appendChild(probe);
  const value = getComputedStyle(probe).color;
  probe.remove();
  return value;
}
out.trailing = resolve("--tab-border-color-selected-trailing");
out.toolboxTrailing = resolve("--toolbox-background-gradient-trailing");

const bg = gBrowser.selectedTab.querySelector(".tab-background");
out.tabBorder = bg ? getComputedStyle(bg).backgroundImage : null;

// Glyph's default tab strip has no Firefox View button; when it is not
// placed, a button with its id in the tab strip stands in for it, so its
// rule (tabs.css:3264-3280) is read either way.
let fxview = document.getElementById("firefox-view-button");
out.fxviewPlaced = !!fxview;
if (!fxview) {
  fxview = document.createXULElement("toolbarbutton");
  fxview.id = "firefox-view-button";
  fxview.className = "toolbarbutton-1 chromeclass-toolbar-additional";
  document.getElementById("TabsToolbar-customization-target").prepend(fxview);
}
fxview.setAttribute("open", "true");
const fxIcon = fxview.querySelector(".toolbarbutton-icon");
out.fxview = fxIcon ? getComputedStyle(fxIcon).backgroundImage : null;

// The app menu's subviews are built when it first opens; the same rule
// applies to a separator placed in an element of the same class.
const XUL = "http://www.mozilla.org/keymaster/gatekeeper/there.is.only.xul";
const view = document.createElementNS(XUL, "vbox");
view.className = "PanelUI-subView";
const sep = document.createElementNS(XUL, "toolbarseparator");
sep.className = "proton-zap";
view.appendChild(sep);
root.appendChild(view);
out.separator = getComputedStyle(sep, "::before").borderImageSource;
view.remove();

// Plain stops serialise as rgb(r, g, b) or rgba(r, g, b, a); color-mix() ones
// as oklab(), which this does not match (see the docstring).
const ORANGE = /rgba?\((255, 149, 101|112, 28, 7)[,)]/;
const VIOLET = /rgba?\((184, 156, 255|62, 49, 95)[,)]/;
out.orange = [];
function scan(node) {
  for (const el of node.querySelectorAll("*")) {
    const cs = getComputedStyle(el);
    for (const v of [cs.backgroundImage, cs.borderImageSource]) {
      if (ORANGE.test(v) && VIOLET.test(v)) {
        out.orange.push(`${el.localName}${el.id ? "#" + el.id : ""}: ${v.slice(0, 160)}`);
      }
    }
    if (el.shadowRoot) {
      scan(el.shadowRoot);
    }
  }
}
scan(document);
out.orange = out.orange.slice(0, 10);
return out;
"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="browser executable")
    ap.add_argument("--out", help="directory for accent.png")
    args = ap.parse_args(argv)

    run = _load_run()
    results = []

    def check(name, ok, detail):
        results.append((name, bool(ok), detail))

    def cyan_not_orange(value):
        return bool(value) and CYAN_30 in value and ORANGE_30 not in value

    with tempfile.TemporaryDirectory(prefix="glyph-accent-") as work:
        browser = run.Browser(args.browser, Path(work) / "browser")
        try:
            browser.start()
        except run.BrowserDied as e:
            print(f"The browser did not start: {e}", file=sys.stderr)
            print(browser.log_tail(), file=sys.stderr)
            browser.stop()
            return 2
        try:
            r = browser.script("chrome", READ_CHROME, [CYAN_30])
            check("the Dark theme is in effect, as an in-app theme",
                  r["theme"] == "firefox-compact-dark@mozilla.org" and r["inApp"],
                  f"{r['theme']}, theme-in-app {r['inApp']}")
            check("the accent's right end is cyan-30", r["trailing"] == CYAN_30, r["trailing"])
            check("the selected tab's border ends in cyan", cyan_not_orange(r["tabBorder"]), r["tabBorder"])
            fx_name = "the open Firefox View button's border ends in cyan"
            if not r["fxviewPlaced"]:
                fx_name += " (a stand-in: the button is not placed)"
            check(fx_name, cyan_not_orange(r["fxview"]), r["fxview"])
            check("the app menu's accent separator ends in cyan", cyan_not_orange(r["separator"]), r["separator"])
            check("the toolbar gradient's right end is cyan-70", r["toolboxTrailing"] == CYAN_70, r["toolboxTrailing"])
            check("no element of the window draws a violet-to-orange gradient", not r["orange"], r["orange"] or "")
            if args.out:
                out = Path(args.out)
                out.mkdir(parents=True, exist_ok=True)
                try:
                    png = browser.send("WebDriver:TakeScreenshot", {"full": False})["value"]
                    (out / "accent.png").write_bytes(base64.b64decode(png))
                    print(f"Screenshot: {out / 'accent.png'}")
                except RuntimeError as e:
                    # Evidence only: the colours are checked above.
                    print(f"No screenshot: {e}")
        finally:
            browser.stop()

    failed = 0
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}: {name}" + (f" ({detail})" if detail != "" else ""))
        failed += not ok
    print(f"{len(results) - failed} of {len(results)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

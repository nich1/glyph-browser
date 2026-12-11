#!/usr/bin/env python3
"""Runtime check: websites keep a dark colour scheme under resistFingerprinting.

    tests/runtime/colour_scheme_check.py --browser PATH

PATH is the browser executable of a build (glyph, or glyph.exe). The browser
starts headless with a fresh profile, driven over Marionette by
tests/compat/run.py's Browser. With the content colour scheme set to dark
(layout.css.prefers-color-scheme.content-override = 0), it loads a page from
a local HTTP server twice and reads, in the page:

- matchMedia("(prefers-color-scheme: dark)"), what
  patches/fingerprinting/rfp-keep-color-scheme.patch keeps;
- outerHeight against innerHeight. resistFingerprinting reports the outer
  size as the inner size (RFPTarget::WindowOuterSize,
  dom/base/nsGlobalWindowOuter.cpp:3541-3549), and a browser window with
  toolbars is otherwise taller than its page, so equal heights show
  resistFingerprinting is in effect on the page.

First without resistFingerprinting, then with Strict's two prefs set
(browser.contentblocking.category "strict", privacy.resistFingerprinting
true). Stock Firefox 161.0.1 reports light the second time.

Exit codes: 0 every check passed; 1 a check failed; 2 the browser did not
start.
"""

import argparse
import functools
import http.server
import importlib.util
import sys
import tempfile
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent


def _load_run():
    # Reuse the compatibility test's browser driver rather than a copy of it.
    spec = importlib.util.spec_from_file_location("compat_run", ROOT / "tests" / "compat" / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Pref names: modules/libpref/init/StaticPrefList.yaml:11540-11547 (0 = dark),
# :18781; the category has no default (written by
# browser/components/protections/ContentBlockingPrefs.sys.mjs).
SET_DARK = """
Services.prefs.setIntPref("layout.css.prefers-color-scheme.content-override", 0);
"""

# The category first: Glyph's Strict module, when present, clears
# resistFingerprinting while the category is not "strict".
STRICT_ON = """
Services.prefs.setStringPref("browser.contentblocking.category", "strict");
Services.prefs.setBoolPref("privacy.resistFingerprinting", true);
return Services.prefs.getBoolPref("privacy.resistFingerprinting");
"""

READ_PAGE = """
return {
  dark: matchMedia("(prefers-color-scheme: dark)").matches,
  outer: outerHeight,
  inner: innerHeight,
};
"""


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", required=True, help="browser executable")
    args = ap.parse_args(argv)

    run = _load_run()
    results = []

    def check(name, ok, detail):
        results.append((name, bool(ok), detail))

    def load(browser, page_url):
        browser.send("Marionette:SetContext", {"value": "content"})
        browser.send("WebDriver:Navigate", {"url": page_url})
        return browser.script("content", READ_PAGE)

    with tempfile.TemporaryDirectory(prefix="glyph-colour-") as work:
        site = Path(work) / "site"
        site.mkdir()
        (site / "index.html").write_text("<!doctype html><title>colour scheme</title><p>test</p>\n")
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(Quiet, directory=str(site))
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_address[1]}/"

        browser = run.Browser(args.browser, Path(work) / "browser")
        try:
            browser.start()
        except run.BrowserDied as e:
            print(f"The browser did not start: {e}", file=sys.stderr)
            print(browser.log_tail(), file=sys.stderr)
            browser.stop()
            server.shutdown()
            return 2
        try:
            browser.script("chrome", SET_DARK)
            page = load(browser, url + "?standard")
            check("without resistFingerprinting: the page prefers dark", page["dark"], page)
            check("without resistFingerprinting: outer height is the window's",
                  page["outer"] > page["inner"], page)

            check("resistFingerprinting turned on", browser.script("chrome", STRICT_ON), "")
            # A new document: a page's protections are fixed when it loads.
            page = load(browser, url + "?strict")
            check("with resistFingerprinting: in effect on the page (outer height spoofed)",
                  page["outer"] == page["inner"], page)
            check("with resistFingerprinting: the page still prefers dark", page["dark"], page)
        finally:
            browser.stop()
            server.shutdown()

    failed = 0
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}: {name}" + (f" ({detail})" if detail != "" else ""))
        failed += not ok
    print(f"{len(results) - failed} of {len(results)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

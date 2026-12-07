#!/usr/bin/env python3
"""Unit tests for the parts of run.py that need no browser.

    python3 tests/compat/test_run.py
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run  # noqa: E402


def site(**kw):
    r = {
        "name": "Example", "url": "https://example.com/", "loaded": True,
        "ready_state": "complete", "final_url": "https://example.com/", "status": 200,
        "title": "Example", "seconds": 1.2, "console_errors": 0,
        "console_errors_capped": False, "screenshot": "screenshots/example.png", "error": None,
    }
    r.update(kw)
    return r


class Cell(unittest.TestCase):
    def test_escapes_table_syntax(self):
        self.assertEqual(run.cell("a | b"), "a \\| b")
        self.assertEqual(run.cell("<script>"), "&lt;script&gt;")
        self.assertEqual(run.cell("one\ntwo\tthree"), "one two three")

    def test_truncates(self):
        self.assertEqual(run.cell("x" * 10, limit=5), "xxxx…")

    def test_empty(self):
        self.assertEqual(run.cell(None), "")
        self.assertEqual(run.cell(""), "")


class Console(unittest.TestCase):
    def test_report_only_kept_apart(self):
        # Wikipedia on 2026-12-05: 249 report-only violations, then the rate-limit notice.
        msgs = [["CSP_CSPROEventHandlerScriptViolation2", "would block"]] * 249
        msgs += [["CSP_tooManyReports", "too many"], ["JavaScript Error", "boom"],
                 ["CSP_CSPInlineScriptViolation2", "blocked"]]
        c = run.summarize_console(msgs, True)
        self.assertEqual(c["console_errors"], 2)
        self.assertEqual(c["console_report_only"], 250)
        self.assertTrue(c["console_errors_capped"])
        self.assertEqual(c["console_by_category"]["CSP_CSPROEventHandlerScriptViolation2"], 249)
        self.assertEqual(c["console_samples"],
                         ["[JavaScript Error] boom", "[CSP_CSPInlineScriptViolation2] blocked"])

    def test_enforced_csp_is_an_error(self):
        self.assertFalse(run.report_only("CSP_CSPScriptViolation"))
        self.assertFalse(run.report_only("CSP_CSPInlineStyleViolation2"))
        self.assertFalse(run.report_only("JavaScript Error"))
        self.assertTrue(run.report_only("CSP_CSPROGenericViolation"))

    def test_empty(self):
        c = run.summarize_console([], False)
        self.assertEqual((c["console_errors"], c["console_report_only"], c["console_samples"]),
                         (0, 0, []))

    def test_report_column(self):
        md = run.render_report({"sites": [site(console_errors=1, console_report_only=250)],
                                "prefs": []})
        self.assertIn("| 1 (+250 report-only) |", md)


class Report(unittest.TestCase):
    def test_counts_and_rows(self):
        results = {
            "started": "2026-12-05 00:00 UTC", "timeout": 45, "source": "run 1",
            "browser": {"name": "Glyph", "version": "161.0.1", "buildID": "1", "os": "Linux"},
            "sites": [
                site(name="Good | site", title="T|itle"),
                site(name="Slow", loaded=False, ready_state="interactive", status=None,
                     error="WebDriver:Navigate: timeout: Timeout loading page after 45000ms"),
                site(name="Crashed", loaded=False, ready_state=None, console_errors=None,
                     seconds=None, error="browser crashed or hung"),
                site(name="Busy", console_errors=250, console_errors_capped=True),
            ],
            "prefs": [],
        }
        md = run.render_report(results)
        self.assertIn("**2 of 4 sites loaded.**", md)
        self.assertIn("| Good \\| site | yes | 200 | 1.2 s | 0 | T\\|itle |", md)
        self.assertIn("| Slow | no (interactive) | n/a |", md)
        self.assertIn("| Crashed | no (not read) | 200 |  | n/a |", md)
        self.assertIn("| ≥250 |", md)
        self.assertNotIn("Locked settings", md)
        # Every table row has the header's column count.
        for line in md.splitlines():
            if line.startswith("| ") and "Site" not in line:
                cols = len(line.replace("\\|", "")[1:-1].split("|"))
                self.assertEqual(cols, 8, line)

    def test_harness_error_shown(self):
        md = run.render_report({"sites": [], "harness_error": "the browser did not start"})
        self.assertIn("**0 of 0 sites loaded.**", md)
        self.assertIn("**Harness error:** the browser did not start", md)


class Prefs(unittest.TestCase):
    def reading(self, name, value, locked, exists=True):
        return {"name": name, "value": value, "locked": locked, "exists": exists}

    def test_judge(self):
        wanted = [("a.bool", False), ("a.int", 1), (run.FOCUS_PREF, False)]
        start = [
            self.reading("a.bool", False, True),
            self.reading("a.int", 1, True),
            self.reading(run.FOCUS_PREF, False, True),
            self.reading("extra", True, False),
        ]
        end = [
            self.reading("a.bool", False, True),
            self.reading("a.int", True, True),  # bool True must not pass for int 1
            self.reading(run.FOCUS_PREF, True, False),
            self.reading("extra", True, False),
        ]
        rows = run.judge_prefs(wanted, start, end)
        self.assertEqual(rows[0]["name"], run.FOCUS_PREF)
        by = {r["name"]: r for r in rows}
        self.assertTrue(by["a.bool"]["ok"])
        self.assertFalse(by["a.int"]["ok"])
        self.assertFalse(by[run.FOCUS_PREF]["ok"])
        self.assertEqual(by[run.FOCUS_PREF]["at_start"], {"value": False, "locked": True})
        self.assertNotIn("ok", by["extra"])
        self.assertNotIn("at_start", by["a.bool"])

        md = run.render_report({"sites": [], "prefs": rows})
        self.assertIn(f"`{run.FOCUS_PREF}` = `true`, NOT locked.", md)
        self.assertIn("1 of 3 `lockPref` lines of glyph.cfg in effect", md)
        self.assertIn("was false, locked", md)

    def test_no_cfg_still_reports_focus_pref(self):
        rows = run.judge_prefs([], [self.reading(run.FOCUS_PREF, False, False)], None)
        md = run.render_report({"sites": [], "prefs": rows})
        self.assertIn(f"`{run.FOCUS_PREF}` = `false`, NOT locked.", md)
        self.assertIn("No `lockPref` lines to check", md)

    def test_end_missing_uses_start(self):
        rows = run.judge_prefs([("a", 1)], [self.reading("a", 1, True)], None)
        self.assertTrue(rows[0]["ok"])

    def test_locked_prefs_parses_cfg(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "glyph.cfg"
            cfg.write_text(
                '// comment\n'
                'lockPref("x.bool", false);\n'
                'defaultPref("y", 1);\n'
                'lockPref("x.str", "data:,");\n'
                '  lockPref("x.int", -3);\n'
            )
            self.assertEqual(
                run.locked_prefs(cfg), [("x.bool", False), ("x.str", "data:,"), ("x.int", -3)]
            )

    def test_real_cfg_has_focus_pref(self):
        names = [n for n, _ in run.locked_prefs()]
        self.assertIn(run.FOCUS_PREF, names)


class SiteList(unittest.TestCase):
    def test_sites_json(self):
        sites = json.loads((Path(run.HERE) / "sites.json").read_text(encoding="utf-8"))["sites"]
        self.assertGreaterEqual(len(sites), 10)
        names = [s["name"] for s in sites]
        self.assertEqual(len(names), len(set(names)))
        slugs = [run.slug(n) for n in names]
        self.assertEqual(len(slugs), len(set(slugs)), "screenshot names would collide")
        for s in sites:
            self.assertTrue(s["url"].startswith("https://"), s)


class ReadmeMatchesExitCodes(unittest.TestCase):
    def test_every_exit_code_is_documented(self):
        # tests/compat/README.md fell behind run.py twice (#33, #50).
        import re
        here = Path(__file__).resolve().parent
        src = (here / "run.py").read_text(encoding="utf-8")
        codes = set(re.findall(r"\b(?:return|code =) ([1-9])\b", src))
        self.assertTrue(codes)
        readme = (here / "README.md").read_text(encoding="utf-8")
        para = re.search(r"The run exits (.*?)\n\n", readme, re.S)
        self.assertIsNotNone(para, "README has no 'The run exits' paragraph")
        for c in sorted(codes):
            self.assertRegex(para.group(1), rf"\b{c} if\b", f"exit code {c} is not in README.md")


class JudgeWebcompat(unittest.TestCase):
    def pref(self, value, exists=True):
        return [{"name": run.WEBCOMPAT_SWITCH, "value": value, "locked": False, "exists": exists}]

    def test_live(self):
        self.assertTrue(run.judge_webcompat({"installed": True, "active": True, "version": "1"}, self.pref(True))["ok"])

    def test_not_installed(self):
        r = run.judge_webcompat({"installed": False, "active": False, "version": None}, self.pref(True))
        self.assertFalse(r["ok"])
        self.assertFalse(r["installed"])

    def test_switch_must_be_true_not_truthy(self):
        addon = {"installed": True, "active": True, "version": "1"}
        for v in (False, 1, "true", None):
            self.assertFalse(run.judge_webcompat(addon, self.pref(v))["ok"], v)

    def test_switch_missing(self):
        addon = {"installed": True, "active": True, "version": "1"}
        self.assertFalse(run.judge_webcompat(addon, [])["ok"])
        self.assertFalse(run.judge_webcompat(addon, self.pref(True, exists=False))["ok"])

    def test_prefs_are_read(self):
        names = []
        class B:
            def script(self, context, script, args=None):
                names.extend(args[0])
                return {"app": {}, "prefs": []}
        run.read_settings(B(), [])
        for n in run.WEBCOMPAT_PREFS:
            self.assertIn(n, names)


class FakeBrowser:
    """Stands in for run.Browser: no process, scripted answers."""

    start_fails_after = None  # fail the Nth start (1-based)
    webcompat_active = True  # the site-fix add-on's isActive
    webcompat_switch = True  # extensions.webcompat.enable_interventions
    webcompat_read_fails = False

    def __init__(self, exe, work):
        self.starts = 0
        self.url = "about:blank"

    def start(self, wait=120):
        self.starts += 1
        if self.start_fails_after is not None and self.starts >= self.start_fails_after:
            raise run.BrowserDied("did not start")

    def send(self, command, params=None):
        if command == "WebDriver:Navigate":
            if params["url"] == "https://crash.example/":
                raise run.BrowserDied("connection closed")
            if params["url"] == "https://timeout.example/":
                raise RuntimeError("WebDriver:Navigate: timeout: Navigation timed out")
            self.url = params["url"]
        if command == "WebDriver:TakeScreenshot":
            return {"value": "iVBORw0KGgo="}
        return {"value": None}

    def script(self, context, script, args=None):
        if script is run.READ_PREFS:
            return {
                "app": {"name": "Fake", "version": "1", "buildID": "1", "os": "Linux"},
                "prefs": [{"name": n, "value": self.webcompat_switch if n == run.WEBCOMPAT_SWITCH else False,
                           "locked": True, "exists": True} for n in args[0]],
            }
        if script is run.READ_WEBCOMPAT:
            if self.webcompat_read_fails:
                raise RuntimeError("AddonManager not ready")
            return {"installed": True, "active": self.webcompat_active, "version": "161.1.0"}
        if script is run.PAGE_STATE:
            return {"readyState": "complete", "url": self.url, "title": "t", "status": 200}
        return {"messages": [["content javascript", "e1"], ["content javascript", "e2"]], "capped": False}

    def log_tail(self, chars=3000):
        return ""

    def stop(self):
        pass


class RunWithFakeBrowser(unittest.TestCase):
    def go(self, sites, fails_after=None, webcompat_active=True, webcompat_switch=True, webcompat_read_fails=False):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        (d / "sites.json").write_text(json.dumps({"sites": sites}))
        FakeBrowser.start_fails_after = fails_after
        FakeBrowser.webcompat_active = webcompat_active
        FakeBrowser.webcompat_switch = webcompat_switch
        FakeBrowser.webcompat_read_fails = webcompat_read_fails
        real, run.Browser = run.Browser, FakeBrowser
        try:
            args = run.argparse.Namespace(
                browser="x", sites=str(d / "sites.json"), out=str(d / "out"),
                timeout=5, settle=0, only=None, source=None, cfg=str(run.CFG),
            )
            code = run.run(args)
        finally:
            run.Browser = real
        results = json.loads((d / "out" / "results.json").read_text(encoding="utf-8"))
        report = (d / "out" / "report.md").read_text(encoding="utf-8")
        self.tmp.cleanup()
        return code, results, report

    def test_crash_then_restart_continues(self):
        code, results, report = self.go([
            {"name": "A", "url": "https://a.example/"},
            {"name": "Crash", "url": "https://crash.example/"},
            {"name": "Timeout", "url": "https://timeout.example/"},
            {"name": "B", "url": "https://b.example/"},
        ])
        self.assertEqual(code, 0)
        loaded = {s["name"]: s["loaded"] for s in results["sites"]}
        self.assertEqual(loaded, {"A": True, "Crash": False, "Timeout": False, "B": True})
        self.assertIn("browser crashed or hung", results["sites"][1]["error"])
        self.assertTrue(results["prefs"])
        self.assertIn("**2 of 4 sites loaded.**", report)
        # visit() passes the chrome script's messages through summarize_console.
        a = results["sites"][0]
        self.assertEqual((a["console_errors"], a["console_report_only"]), (2, 0))
        self.assertEqual(a["console_by_category"], {"content javascript": 2})

    def test_site_fixes_live(self):
        code, results, report = self.go([{"name": "A", "url": "https://a.example/"}])
        self.assertEqual(code, 0)
        self.assertTrue(results["webcompat"]["ok"])
        self.assertIn("Mozilla's site fixes are live.", report)

    def test_site_fixes_addon_inactive_exits_3(self):
        code, results, report = self.go([{"name": "A", "url": "https://a.example/"}], webcompat_active=False)
        self.assertEqual(code, 3)
        self.assertEqual([s["name"] for s in results["sites"]], ["A"])  # sites still visited
        self.assertIn("installed but not active", report)
        self.assertIn("**NOT live**", report)

    def test_site_fixes_switch_off_exits_3(self):
        code, results, report = self.go([{"name": "A", "url": "https://a.example/"}], webcompat_switch=False)
        self.assertEqual(code, 3)
        self.assertFalse(results["webcompat"]["switch_on"])
        self.assertIn("is off", report)

    def test_site_fixes_unreadable_exits_3_not_2(self):
        code, results, report = self.go([{"name": "A", "url": "https://a.example/"}], webcompat_read_fails=True)
        self.assertEqual(code, 3)
        self.assertIsNone(results["harness_error"])
        self.assertEqual([s["name"] for s in results["sites"]], ["A"])
        self.assertIn("unreadable (AddonManager not ready)", report)

    def test_restart_fails(self):
        code, results, report = self.go(
            [{"name": "Crash", "url": "https://crash.example/"}, {"name": "B", "url": "https://b.example/"}],
            fails_after=2,
        )
        self.assertEqual(code, 1)
        self.assertEqual([s["name"] for s in results["sites"]], ["Crash"])
        self.assertIn("could not be restarted", results["harness_error"])
        self.assertIn("**Harness error:**", report)

    def test_no_start(self):
        code, results, report = self.go([{"name": "A", "url": "https://a.example/"}], fails_after=1)
        self.assertEqual(code, 2)
        self.assertIn("did not start", results["harness_error"])


if __name__ == "__main__":
    unittest.main()

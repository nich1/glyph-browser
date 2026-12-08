#!/usr/bin/env python3
"""Open one issue for each Glyph patch the upstream trial says does not apply.

    scripts/patch-issues.py open --report FILE --version V --run-url URL
                            [--upstream-issue N] [--links FILE] [--dry-run]
    scripts/patch-issues.py selftest     the title, the dedupe and each guard
                                         behave, and removing any raise fails one

.github/workflows/upstream-trial.yml runs `open` after scripts/try-version.sh
has written its report. For each patch the report's table marks as failing
(alone or in order), it opens an issue titled

    Patch <path> does not apply to Firefox <version>

with that patch's section of the report (git apply's output, patch
--dry-run's, the failing hunks; trimmed), the patch path, the version, the
release's upstream issue and the trial run. The issue gets the `upstream`
label if the repository has one. An open issue with the same title is reused,
not duplicated, so a rerun opens nothing new. --links FILE gets one Markdown
line per patch, for the report comment. --dry-run reads the repository's
issues and labels but opens nothing.

It talks to GitHub only through the gh command (GH_TOKEN and GH_REPO from the
environment), with arguments, never through a shell. The version, the paths
and the output are checked or fenced before they reach an issue.
"""

import json
import os
import re
import subprocess
import sys
import tempfile

VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+(\.[0-9]+)?$")
PATH_RE = re.compile(r"^patches/[A-Za-z0-9_-][A-Za-z0-9._-]*(/[A-Za-z0-9_-][A-Za-z0-9._-]*)*\.patch$")
ROW_RE = re.compile(r"^\| (\d+) \| `([^`]+)` \| (.*?) \| (.*?) \| (.*?) \|$")
SUMMARY_RE = re.compile(r"^\*\*(PASS|FAIL)\*\*: of (\d+) patches, ")
LABEL = "upstream"
# GitHub caps an issue body at 65536 characters; leave room for the rest.
MAX_OUTPUT = 40000

# The lines of scripts/try-version.sh whose output parse_report reads. If one
# changes, the selftest fails, so the two are changed together.
REPORT_LINES = [
    'echo "**$verdict**: of ${#patches[@]} patches, ',
    'echo "## Patches"',
    'echo "| $i | \\`$p\\` | ${alone[$p]} | ${inorder[$p]} | ${notes[$p]:-} |"',
    'echo "### \\`$p\\`"',
]


class TrialIssueError(Exception):
    pass


def title(path, version):
    return f"Patch {path} does not apply to Firefox {version}"


def check_version(version):
    if not VERSION_RE.fullmatch(version or ""):
        raise TrialIssueError(f"not a Firefox release version: {version!r}")


def check_path(path):
    if not PATH_RE.fullmatch(path) or "/../" in path or "/./" in path:
        raise TrialIssueError(f"not a patch path under patches/: {path!r}")


def _fenced(line):
    return line.lstrip().startswith("```")


def parse_report(text):
    """Return [(path, alone, in_order, section)] for each failing patch, in report order."""
    lines = text.split("\n")
    total = None
    for line in lines:
        m = SUMMARY_RE.match(line)
        if m:
            total = int(m.group(2))
            break
    if total is None:
        raise TrialIssueError("the report has no '**PASS**/**FAIL**: of N patches' summary line")
    try:
        start = lines.index("## Patches")
    except ValueError:
        raise TrialIssueError("the report has no '## Patches' section")
    rows = []
    for line in lines[start + 1:]:
        if line.startswith("## "):
            break
        m = ROW_RE.fullmatch(line)
        if m:
            rows.append((m.group(2), m.group(3).strip(), m.group(4).strip()))
    if len(rows) != total:
        raise TrialIssueError(f"the report's summary counts {total} patches but its table has {len(rows)} rows")

    # Each patch's section: from its "### `path`" heading to the next heading
    # outside a code fence.
    sections, current, fence = {}, None, False
    for line in lines[start + 1:]:
        if not fence and (line.startswith("## ") or line.startswith("### ")):
            current = None
            m = re.fullmatch(r"^### `([^`]+)`$", line)
            if m:
                current = m.group(1)
                sections[current] = []
            continue
        if _fenced(line):
            fence = not fence
        if current is not None:
            sections[current].append(line)

    failing = []
    for path, alone, in_order in rows:
        if not (alone.startswith("**") or in_order.startswith("**")):
            continue
        check_path(path)
        if path not in sections:
            raise TrialIssueError(f"the report marks {path} as failing but has no section for it")
        failing.append((path, alone, in_order, "\n".join(sections[path]).strip()))
    return failing


def trim(text, limit=MAX_OUTPUT):
    """Cut text to at most limit characters at a line end, closing an open fence."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if "\n" in cut:
        cut = cut[:cut.rindex("\n")]
    if sum(1 for line in cut.split("\n") if _fenced(line)) % 2:
        cut += "\n```"
    return cut + "\n\n(Output cut short; the full report is in the trial run's summary.)"


def body(path, version, alone, in_order, section, upstream, run_url):
    upstream_line = f"#{upstream}" if upstream else "no open upstream issue was found"
    return "\n".join([
        f"Glyph's patch `{path}` does not apply to Firefox {version}.",
        "",
        f"- Patch: `{path}`",
        f"- Firefox version: {version}",
        f"- Alone, against the untouched source: {alone}",
        f"- In order, after the patches before it: {in_order}",
        f"- Upstream issue: {upstream_line}",
        f"- Trial run: {run_url}",
        "",
        "## Failure output",
        "",
        trim(section),
        "",
        "## To fix",
        "",
        f"Refresh the patch against Firefox {version}'s source, keeping what it does, "
        "and check it with `scripts/try-version.sh` (docs/upstream.md).",
        "",
        "Opened by the upstream-trial workflow (`scripts/patch-issues.py`). A rerun reuses this issue while it is open.",
    ])


class Gh:
    """The three things this script asks GitHub, through the gh command."""

    def _run(self, args):
        return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout

    def open_issues(self):
        return json.loads(self._run(["issue", "list", "--state", "open", "--limit", "1000",
                                     "--json", "number,title,url"]))

    def labels(self):
        return [label["name"] for label in json.loads(self._run(["label", "list", "--limit", "1000", "--json", "name"]))]

    def create(self, title_, body_, labels):
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".md", delete=False) as f:
            f.write(body_)
            name = f.name
        try:
            args = ["issue", "create", "--title", title_, "--body-file", name]
            for label in labels:
                args += ["--label", label]
            url = self._run(args).strip().split("\n")[-1]
        finally:
            os.unlink(name)
        m = re.search(r"/issues/(\d+)$", url)
        if not m:
            raise TrialIssueError(f"gh issue create printed no issue URL: {url!r}")
        return int(m.group(1)), url


def open_issues(report_text, version, run_url, upstream, gh, dry_run=False):
    """Open (or reuse) one issue per failing patch. Return [(path, number, url, state)]."""
    check_version(version)
    if not run_url.startswith("https://"):
        raise TrialIssueError(f"the run URL is not an https URL: {run_url!r}")
    if upstream and not re.fullmatch(r"[0-9]+", upstream):
        raise TrialIssueError(f"the upstream issue is not a number: {upstream!r}")
    failing = parse_report(report_text)
    if not failing:
        return []
    existing = {}
    for issue in gh.open_issues():
        existing.setdefault(issue["title"], issue)
    labels = [LABEL] if LABEL in gh.labels() else []
    results = []
    for path, alone, in_order, section in failing:
        t = title(path, version)
        if t in existing:
            results.append((path, existing[t]["number"], existing[t]["url"], "already open"))
            continue
        if dry_run:
            results.append((path, None, None, "would open"))
            continue
        number, url = gh.create(t, body(path, version, alone, in_order, section, upstream, run_url), labels)
        existing[t] = {"number": number, "title": t, "url": url}
        results.append((path, number, url, "opened"))
    return results


def links(results, version):
    out = []
    for path, number, _url, state in results:
        if number is None:
            out.append(f"- `{path}`: {state} \"{title(path, version)}\"")
        else:
            out.append(f"- `{path}`: #{number} ({state})")
    return "\n".join(out)


# --- selftest -----------------------------------------------------------------

class FakeGh:
    def __init__(self, issues=(), labels=("bug", LABEL)):
        self.issues = [dict(i) for i in issues]
        self._labels = list(labels)
        self.created = []

    def open_issues(self):
        return [i for i in self.issues if i.get("state", "open") == "open"]

    def labels(self):
        return list(self._labels)

    def create(self, title_, body_, labels):
        number = 100 + len(self.issues)
        url = f"https://github.com/o/r/issues/{number}"
        self.issues.append({"number": number, "title": title_, "url": url, "state": "open"})
        self.created.append((title_, body_, list(labels)))
        return number, url


def _report(rows, sections, total=None, verdict="FAIL"):
    total = len(rows) if total is None else total
    out = [
        "# Glyph patch trial: Firefox 162.0",
        "",
        f"**{verdict}**: of {total} patches, 1 apply cleanly, 0 with an offset, 1 fail.",
        "",
        "## Patches",
        "",
        "| # | Patch | Alone | In order | Notes |",
        "|---|---|---|---|---|",
    ]
    for i, (path, alone, in_order) in enumerate(rows, 1):
        out.append(f"| {i} | `{path}` | {alone} | {in_order} |  |")
    out.append("")
    for path, text in sections:
        out += [f"### `{path}`", "", text, ""]
    out += ["## Fix-ups", "", "`scripts/apply-fixups.py` on the patched tree: OK", "", "```", "```", ""]
    return "\n".join(out)


A = "patches/privacy/a.patch"
B = "patches/ui/010-b.patch"
C = "patches/branding/c.patch"
GOOD_ROWS = [(A, "**fails**", "**fails**"), (B, "applies cleanly", "applies"), (C, "applies cleanly", "**fails**")]
A_SECTION = "git apply:\n\n```\nerror: patch failed: browser/a.js:10\n### not a heading inside a fence\n```"
C_SECTION = "git apply:\n\n```\nerror: browser/c.js: does not apply\n```"
GOOD = _report(GOOD_ROWS, [(A, A_SECTION), (C, C_SECTION)])
RUN = "https://github.com/o/r/actions/runs/1"


def _expect_error(name, fn, text, failures):
    try:
        fn()
    except TrialIssueError as e:
        if text not in str(e):
            failures.append(f"selftest: {name}: error {e!r} does not mention {text!r}")
        return
    except Exception as e:
        failures.append(f"selftest: {name}: crashed: {e!r}")
        return
    failures.append(f"selftest: {name}: expected an error mentioning {text!r}, got none")


def selftest():
    failures = []
    checked = [0]

    def expect(name, ok, detail=""):
        checked[0] += 1
        if not ok:
            failures.append(f"selftest: {name}" + (f": {detail}" if detail else ""))

    # The title, character for character.
    want = "Patch patches/privacy/a.patch does not apply to Firefox 162.0"
    expect("title format", title(A, "162.0") == want, f"got {title(A, '162.0')!r}, want {want!r}")

    # The report: patches failing alone or only in order, not the clean one;
    # a heading inside a fence stays in the section.
    try:
        parsed = parse_report(GOOD)
        expect("parse finds the failing patches", [p[0] for p in parsed] == [A, C], f"got {[p[0] for p in parsed]}")
        expect("parse keeps a fenced heading", "### not a heading inside a fence" in parsed[0][3], parsed[0][3])
        expect("parse stops at the next section", "error: browser/c.js" not in parsed[0][3], parsed[0][3])
        expect("a passing report has no failures", parse_report(_report([(B, "applies cleanly", "applies")], [], verdict="PASS")) == [])
    except Exception as e:
        failures.append(f"selftest: parse of a good report crashed: {e!r}")

    # Opening: one issue per failing patch, with the label, the title, and a
    # body naming the patch, the version, the upstream issue and the run.
    try:
        gh = FakeGh()
        res = open_issues(GOOD, "162.0", RUN, "7", gh)
        expect("opens one issue per failing patch", [r[3] for r in res] == ["opened", "opened"], str(res))
        expect("issue titles", [c[0] for c in gh.created] == [title(A, "162.0"), title(C, "162.0")], str([c[0] for c in gh.created]))
        expect("upstream label added when it exists", all(c[2] == [LABEL] for c in gh.created), str([c[2] for c in gh.created]))
        b = gh.created[0][1] if gh.created else ""
        for part in (f"`{A}`", "Firefox version: 162.0", "Upstream issue: #7", RUN, "error: patch failed: browser/a.js:10"):
            expect(f"body has {part!r}", part in b, b[:200])

        # A rerun opens nothing, and links to the same issues.
        again = open_issues(GOOD, "162.0", RUN, "7", gh)
        expect("a rerun opens no duplicate", len(gh.created) == 2, f"{len(gh.created)} issues created")
        expect("a rerun reuses the open issues", [(r[1], r[3]) for r in again] == [(res[0][1], "already open"), (res[1][1], "already open")], str(again))
        expect("links", links(again, "162.0") == f"- `{A}`: #{res[0][1]} (already open)\n- `{C}`: #{res[1][1]} (already open)",
               links(again, "162.0"))
    except Exception as e:
        failures.append(f"selftest: opening issues crashed: {e!r}")

    try:
        # Only an open issue with exactly the title counts.
        gh = FakeGh(issues=[
            {"number": 1, "title": title(A, "162.0"), "url": "u1", "state": "closed"},
            {"number": 2, "title": title(A, "162.0") + " (old)", "url": "u2"},
            {"number": 3, "title": title(A, "162.0.1"), "url": "u3"},
            {"number": 4, "title": title(C, "162.0"), "url": "u4"},
        ], labels=("bug",))
        res = open_issues(GOOD, "162.0", RUN, "", gh)
        expect("dedupe: closed, longer or other-version titles are not duplicates; the open one is",
               [(r[0], r[3]) for r in res] == [(A, "opened"), (C, "already open")] and res[1][1] == 4, str(res))
        expect("no label when the repository has none", gh.created and gh.created[0][2] == [], str(gh.created))
        expect("body says when there is no upstream issue", gh.created and "no open upstream issue" in gh.created[0][1])

        gh = FakeGh()
        res = open_issues(GOOD, "162.0", RUN, "7", gh, dry_run=True)
        expect("a dry run opens nothing", gh.created == [] and [r[3] for r in res] == ["would open", "would open"], str(res))
    except Exception as e:
        failures.append(f"selftest: dedupe cases crashed: {e!r}")

    # Long output is cut at a line end, and an open fence is closed.
    long_section = "```\n" + "x" * 80 + "\n" * 1 + ("y" * 80 + "\n") * 1000 + "```"
    cut = trim(long_section, 2000)
    expect("trim cuts long output", len(cut) < 2200 and "cut short" in cut, str(len(cut)))
    expect("trim closes the fence", sum(1 for line in cut.split("\n") if _fenced(line)) % 2 == 0, cut[-200:])
    expect("trim leaves short output alone", trim("abc", 2000) == "abc")

    # Each guard rejects the input it should.
    cases = {
        "bad version": (lambda: open_issues(GOOD, "162.0; rm -rf /", RUN, "", FakeGh()), "not a Firefox release version"),
        "empty version": (lambda: open_issues(GOOD, "", RUN, "", FakeGh()), "not a Firefox release version"),
        "bad upstream issue": (lambda: open_issues(GOOD, "162.0", RUN, "7 --label x", FakeGh()), "not a number"),
        "version with a trailing newline": (lambda: open_issues(GOOD, "162.0\n", RUN, "", FakeGh()), "not a Firefox release version"),
        "upstream issue with a trailing newline": (lambda: open_issues(GOOD, "162.0", RUN, "7\n", FakeGh()), "not a number"),
        "run URL not https": (lambda: open_issues(GOOD, "162.0", "javascript:x", "", FakeGh()), "not an https URL"),
        "no summary line": (lambda: parse_report(GOOD.replace("**FAIL**: of", "FAIL: of")), "summary line"),
        "no Patches section": (lambda: parse_report(GOOD.replace("## Patches", "## Patch list")), "'## Patches'"),
        "table row in another format": (lambda: parse_report(GOOD.replace(f"| 2 | `{B}` |", f"| 2 | {B} |")), "has 2 rows"),
        "failing patch without a section": (lambda: parse_report(_report(GOOD_ROWS, [(A, A_SECTION)])), "has no section for it"),
        "path outside patches/": (lambda: parse_report(_report([("scripts/x.patch", "**fails**", "**fails**")], [("scripts/x.patch", "x")])), "not a patch path"),
        "path with ..": (lambda: parse_report(_report([("patches/../x.patch", "**fails**", "**fails**")], [("patches/../x.patch", "x")])), "not a patch path"),
        "path with a space": (lambda: parse_report(_report([("patches/a b.patch", "**fails**", "**fails**")], [("patches/a b.patch", "x")])), "not a patch path"),
        "gh prints no URL": (lambda: _bad_create(), "no issue URL"),
    }
    for name, (fn, text) in cases.items():
        _expect_error(name, fn, text, failures)

    # The report lines parse_report reads are still the ones try-version.sh writes.
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        with open(os.path.join(here, "try-version.sh"), encoding="utf-8") as f:
            script = f.read()
        for line in REPORT_LINES:
            expect("scripts/try-version.sh still writes the report line parse_report reads", line in script, line)
    except OSError as e:
        failures.append(f"selftest: cannot read scripts/try-version.sh: {e}")

    return failures, checked[0] + len(cases)


def _bad_create():
    gh = Gh()
    gh._run = lambda args: "something went wrong\n"
    gh.create("t", "b", [])


def main():
    if len(sys.argv) == 2 and sys.argv[1] == "selftest":
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import winversion
        failures, n = selftest()
        if not failures:
            failures, removed = winversion.guard_mutations(__file__, "TrialIssueError")
        for f in failures:
            print(f)
        if not failures:
            print(f"selftest: all {n} cases behave, and removing any of the {removed} raises fails one")
        sys.exit(1 if failures else 0)
    if len(sys.argv) >= 2 and sys.argv[1] == "open":
        import argparse
        ap = argparse.ArgumentParser(prog="patch-issues.py open")
        ap.add_argument("--report", required=True)
        ap.add_argument("--version", required=True)
        ap.add_argument("--run-url", required=True)
        ap.add_argument("--upstream-issue", default="")
        ap.add_argument("--links")
        ap.add_argument("--dry-run", action="store_true")
        args = ap.parse_args(sys.argv[2:])
        try:
            with open(args.report, encoding="utf-8") as f:
                report = f.read()
            results = open_issues(report, args.version, args.run_url, args.upstream_issue, Gh(), args.dry_run)
        except (TrialIssueError, OSError, subprocess.CalledProcessError, ValueError) as e:
            detail = getattr(e, "stderr", "") or ""
            sys.stderr.write(f"patch-issues.py: {e}\n{detail}")
            sys.exit(1)
        text = links(results, args.version)
        print(text or "No patch fails; no issue to open.")
        if args.links:
            with open(args.links, "w", encoding="utf-8") as f:
                f.write(text + "\n" if text else "")
        return
    sys.stderr.write(__doc__.split("\n\n")[1] + "\n")
    sys.exit(2)


if __name__ == "__main__":
    main()

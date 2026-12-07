#!/usr/bin/env python3
"""Check and summarise the factory ledger: one file per pull request in
docs/ledger/, explained in docs/ledger.md.

    scripts/ledger.py check      # files and rows are well formed; repeated patterns have a process fix
    scripts/ledger.py selftest   # the check rejects each kind of bad ledger it should
    scripts/ledger.py stats      # counts by pattern, where problems were caught, cost
    scripts/ledger.py fixes      # every pull request named as a process fix is merged (needs gh)

check, selftest and fixes print one problem per line and exit 1 if there are any.
On GitHub Actions (GITHUB_ACTIONS=true), where checks run only for a pull
request that exists or for main, a file still named after its branch fails.
"""
import datetime
import json
import os
import re
import tempfile
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
LEDGER_DOC = DOCS / "ledger.md"
LEDGER_DIR = DOCS / "ledger"
COLUMNS = ["Date", "PR", "Pattern", "What went wrong", "Caught by", "Earliest", "Class", "Process fix"]
# In pipeline order: a problem caught later than its "Earliest" cost that many stages.
STAGES = ["check", "preflight", "verifier", "ci-build", "merge-conflict", "owner", "after-merge"]
CLASSES = {"wrong", "unguarded", "observation", "friction"}
# A file is named <PR number>.md, or, before the pull request exists, after its
# branch with / written as - (fix/foo-bar -> fix-foo-bar.md); its rows then
# write their PR cell as the bare word new.
NUMBERED = re.compile(r"[1-9]\d*\.md")
BRANCH = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*\.md")
UNNUMBERED_PR = "new"


def cells(line):
    # Split on pipes not escaped as \| (Markdown's way to put one in a cell).
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    return [c.strip() for c in re.split(r"(?<!\\)\|", line)]


def is_none(fix):
    """True for the word none, however it is decorated (`none`, **None**, none.)."""
    return fix.strip("`*_ .").lower() == "none"


def parse(where, text):
    """The rows of one ledger file as (line, dict) pairs, and any problems.

    A file is only its table: the header, the |---| separator, then rows, up
    to the first blank line. Nothing may follow. Every line in the table must
    be a row: a line Markdown would render as a row but this parser ignored
    would hide a problem from the check.
    """
    lines = text.splitlines()
    end = next((i for i, line in enumerate(lines) if not line.strip()), len(lines))
    table = list(enumerate(lines[:end], start=1))
    if not table or cells(table[0][1]) != COLUMNS:
        return [], [f"{where}:1: the table must start with the header | {' | '.join(COLUMNS)} |"]
    if len(table) < 2 or not all(re.fullmatch(r":?-+:?", c) for c in cells(table[1][1])):
        return [], [f"{where}:2: the line under the header must be the |---| separator"]
    rows, problems = [], []
    for n, line in table[2:]:
        if not line.lstrip().startswith("|"):
            problems.append(f"{where}:{n}: a row must start with |")
            continue
        values = cells(line)
        if len(values) != len(COLUMNS):
            problems.append(f"{where}:{n}: {len(values)} cells, expected {len(COLUMNS)}")
            continue
        rows.append((n, dict(zip(COLUMNS, values))))
    for n, after in enumerate(lines[end:], start=end + 1):
        if after.strip():
            problems.append(f"{where}:{n}: nothing may follow the table, and a blank line ends it")
            break
    if not rows and not problems:
        problems.append(f"{where}: has no rows; a pull request with no problems has no file")
    return rows, problems


def valid_date(text):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return False
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return False
    return True


def check_rows(where, rows, number):
    """number: the file's pull request number, or None for a file named after its branch."""
    problems = []
    for n, r in rows:
        at = f"{where}:{n}"
        if not valid_date(r["Date"]):
            problems.append(f"{at}: date '{r['Date']}' is not a real YYYY-MM-DD date")
        if number is None:
            if r["PR"] != UNNUMBERED_PR:
                problems.append(f"{at}: PR '{r['PR']}' must be the word {UNNUMBERED_PR} in a file named after its branch")
        elif not re.fullmatch(r"#\d+", r["PR"]):
            problems.append(f"{at}: PR '{r['PR']}' is not #n")
        elif int(r["PR"][1:]) != number:
            problems.append(f"{at}: PR '{r['PR']}' in the file for #{number}; each file holds only its own pull request's rows")
        if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", r["Pattern"]):
            problems.append(f"{at}: pattern '{r['Pattern']}' is not kebab-case")
        for col in ("Caught by", "Earliest"):
            if r[col] not in STAGES:
                problems.append(f"{at}: {col} '{r[col]}' is not one of {', '.join(STAGES)}")
        if (r["Caught by"] in STAGES and r["Earliest"] in STAGES
                and STAGES.index(r["Earliest"]) > STAGES.index(r["Caught by"])):
            problems.append(f"{at}: Earliest '{r['Earliest']}' is later than Caught by '{r['Caught by']}'")
        if r["Class"] not in CLASSES:
            problems.append(f"{at}: class '{r['Class']}' is not one of {', '.join(sorted(CLASSES))}")
        if not r["What went wrong"]:
            problems.append(f"{at}: empty 'What went wrong'")
        if not is_none(r["Process fix"]) and not re.search(r"#\d+", r["Process fix"]):
            problems.append(f"{at}: a process fix must name the pull request that adds it (#n), or be the word none")
    return problems


def newest_key(hit):
    """Newest is the latest date, then the highest pull request number, then the
    later line in that pull request's file (its rows are appended in order).
    A row not yet numbered (new) is newer than any numbered row of its date.
    The order files are read in never matters."""
    where, n, r, number = hit
    return (r["Date"], float("inf") if number is None else number, where, n)


def check(files, doc_text, on_ci):
    """files: {file name in docs/ledger/: its text}. doc_text: docs/ledger.md.
    Returns (rows as (where, line, row, number), problems)."""
    problems = []
    for n, line in enumerate(doc_text.splitlines(), start=1):
        if line.strip() == "## Entries" or re.match(r"\s*\|\s*\d{4}-?\d{2}", line):
            problems.append(f"docs/ledger.md:{n}: rows go in docs/ledger/<PR number>.md, not in docs/ledger.md")
            break
    hits = []
    for name in sorted(files):
        where = f"docs/ledger/{name}"
        if NUMBERED.fullmatch(name):
            number = int(name[:-3])
        elif BRANCH.fullmatch(name) and not name[:-3].isdigit():
            number = None
            if on_ci:
                problems.append(f"{where}: still named after its branch; rename it to docs/ledger/<PR number>.md "
                                f"and write #<PR number> for {UNNUMBERED_PR} in its PR column")
        else:
            problems.append(f"{where}: must be named <PR number>.md, or <branch with / as ->.md before the pull request exists")
            continue
        rows, found = parse(where, files[name])
        problems += found + check_rows(where, rows, number)
        hits += [(where, n, r, number) for n, r in rows]
    by_pattern = defaultdict(list)
    for hit in hits:
        by_pattern[hit[2]["Pattern"]].append(hit)
    for pattern, same in by_pattern.items():
        if len(same) >= 2:
            where, n, newest, _ = max(same, key=newest_key)
            if is_none(newest["Process fix"]):
                problems.append(
                    f"{where}:{n}: pattern '{pattern}' has come back {len(same)} times; "
                    "its newest row must name a process fix (a check, script, skill step, role line or rule)"
                )
    return hits, problems


def read_dir(ledger_dir):
    files, problems = {}, []
    for path in sorted(ledger_dir.iterdir()) if ledger_dir.is_dir() else []:
        if path.is_file() and path.suffix == ".md":
            files[path.name] = path.read_text(encoding="utf-8")
        else:
            problems.append(f"docs/ledger/{path.name}: only <PR number>.md files belong in docs/ledger/")
    return files, problems


def read_ledger():
    files, problems = read_dir(LEDGER_DIR)
    return files, LEDGER_DOC.read_text(encoding="utf-8"), problems


# Each bad ledger the check must reject, and the message that proves it was
# rejected for the right reason (another rule failing would hide a regression).
# A case is a set of files in docs/ledger/; rows are written without the
# header and separator, which the selftest adds. Every case once slipped past
# the check, or guards a rule of the per-pull-request layout.
ROW1 = "| 2026-12-01 | #1 | some-pattern | first time | verifier | check | wrong | none |\n"
FIX = "a check in check.sh (#3)"
ROW2 = f"| 2026-12-02 | #2 | some-pattern | second time | ci-build | check | wrong | {FIX} |\n"
GOOD = {"1.md": ROW1, "2.md": ROW2}
LATER = "| 2026-12-03 | #2 | other-pattern | third | check | check | wrong | none |\n"


def edit(name, old, new, base=GOOD):
    assert old in base[name], f"selftest case edits '{old}', which {name} does not contain"
    return {**base, name: base[name].replace(old, new)}


def add(name, text, base=GOOD):
    return {**base, name: base.get(name, "") + text}


def row(date, pr, fix, pattern="some-pattern"):
    return f"| {date} | {pr} | {pattern} | again | verifier | check | wrong | {fix} |\n"


SELFTEST = {
    "the good ledger passes": (GOOD, None),
    "repeat whose newest row names no fix": (edit("2.md", FIX, "none"), "has come back 2 times"),
    "repeat whose fix is `none` in backticks": (edit("2.md", FIX, "`none`"), "has come back 2 times"),
    "empty process fix": (edit("2.md", FIX, ""), "must name the pull request"),
    "fix that names no pull request": (edit("2.md", FIX, "will add later"), "must name the pull request"),
    "impossible date": (edit("2.md", "2026-12-02", "2026-02-30"), "is not a real YYYY-MM-DD date"),
    "compact date": (edit("2.md", "2026-12-02", "20261202"), "is not a real YYYY-MM-DD date"),
    "week date": (edit("2.md", "2026-12-02", "2026-W49-3"), "is not a real YYYY-MM-DD date"),
    "Earliest later than Caught by": (edit("1.md", "| verifier | check |", "| verifier | owner |"), "is later than Caught by"),
    "indented row": (add("2.md", "  " + LATER.replace("other-pattern", "Bad Pattern")), "is not kebab-case"),
    "row without a leading pipe": (add("2.md", LATER.lstrip("| ")), "a row must start with |"),
    "table split by a blank line": (add("2.md", "\n" + LATER), "nothing may follow the table"),
    "table split by a blank line, then an indented row": (add("2.md", "\n  " + LATER), "nothing may follow the table"),
    "a heading after the table": (add("2.md", "\n## Next\n"), "nothing may follow the table"),
    "trailing blank lines": (add("2.md", "\n\n"), None),
    "escaped pipe in a cell": (edit("1.md", "first time", r"a \| b"), None),
    "PR not written #n": (edit("1.md", "| #1 |", "| 1 |"), "is not #n"),
    "unknown stage": (edit("1.md", "| verifier | check |", "| review | check |"), "Caught by 'review' is not one of"),
    "unknown class": (edit("1.md", "| wrong | none |", "| bug | none |"), "class 'bug'"),
    "empty What went wrong": (edit("1.md", "first time", ""), "empty 'What went wrong'"),
    "row with seven cells": (edit("1.md", "| wrong | none |", "| none |"), "cells, expected 8"),
    # Newest is decided by date, then PR number, then line; never by the order
    # files are read in.
    "repeat whose newest row by date is in the lower-numbered file": (
        edit("1.md", "2026-12-01", "2026-12-09"), "has come back 2 times"),
    "repeat on one date whose newest row by PR number is in a file read first": (
        {"10.md": row("2026-12-02", "#10", "none"), "9.md": row("2026-12-02", "#9", FIX)}, "has come back 2 times"),
    "repeat on one date, fixed in the higher PR number": (
        {"10.md": row("2026-12-02", "#10", FIX), "9.md": row("2026-12-02", "#9", "none")}, None),
    "repeat in one file whose later line names no fix": (
        {"5.md": row("2026-12-02", "#5", FIX) + row("2026-12-02", "#5", "none")}, "has come back 2 times"),
    "repeat in one file whose later line names a fix": (
        {"5.md": row("2026-12-02", "#5", "none") + row("2026-12-02", "#5", FIX)}, None),
    # The per-pull-request layout.
    "row of another pull request": (add("1.md", row("2026-12-03", "#2", FIX, "third-pattern")), "each file holds only its own"),
    "file named neither a number nor a branch": ({**GOOD, "Notes.md": ROW1}, "must be named <PR number>.md"),
    "file named with a leading zero": ({"01.md": ROW1}, "must be named <PR number>.md"),
    "file with a header and no rows": ({**GOOD, "3.md": ""}, "has no rows"),
    "file named after its branch, off CI": ({**GOOD, "fix-foo.md": row("2026-12-03", "new", "none", "other")}, None),
    "file named after its branch, on CI": (
        {**GOOD, "fix-foo.md": row("2026-12-03", "new", "none", "other")}, "still named after its branch", True),
    "file named after its branch with a numbered row": (
        {**GOOD, "fix-foo.md": row("2026-12-03", "#4", "none", "other")}, "must be the word new"),
    "numbered file with a new row": (edit("1.md", "| #1 |", "| new |"), "is not #n"),
    "repeat whose newest row is not numbered yet and names no fix": (
        {**GOOD, "fix-foo.md": row("2026-12-02", "new", "none")}, "has come back 3 times"),
}
BAD_HEADER = "| Date | PR | Pattern | What | Caught by | Earliest | Class | Process fix |\n"
BAD_SEPARATOR = "| --- | foo |" + " --- |" * (len(COLUMNS) - 2) + "\n"
DOC = "# Factory ledger\n\nThe rows are in docs/ledger/.\n"


def selftest():
    separator = "|" + "---|" * len(COLUMNS) + "\n"
    header = "| " + " | ".join(COLUMNS) + " |\n" + separator
    problems = []
    for name, (files, expected, *on_ci) in SELFTEST.items():
        _, got = check({f: header + text for f, text in files.items()}, DOC, bool(on_ci and on_ci[0]))
        if expected is None and got:
            problems.append(f"selftest: {name}: expected no problems, got {got[0]}")
        elif expected is not None and not any(expected in g for g in got):
            problems.append(f"selftest: {name}: expected a problem containing '{expected}', got {got or 'none'}")
    good = {f: header + text for f, text in GOOD.items()}
    whole = {
        "missing separator line": ({**good, "2.md": header.replace(separator, "") + ROW2}, DOC, "separator"),
        "one bad separator cell": ({**good, "2.md": header.replace(separator, BAD_SEPARATOR) + ROW2}, DOC, "separator"),
        "renamed column": ({**good, "2.md": BAD_HEADER + separator + ROW2}, DOC, "must start with the header"),
        "text above the header": ({**good, "2.md": "# PR 2\n\n" + header + ROW2}, DOC, "must start with the header"),
        "rows left in docs/ledger.md": (good, DOC + "\n" + ROW1, "not in docs/ledger.md"),
        "an Entries table left in docs/ledger.md": (good, DOC + "\n## Entries\n", "not in docs/ledger.md"),
    }
    for name, (files, doc, expected) in whole.items():
        if not any(expected in g for g in check(files, doc, False)[1]):
            problems.append(f"selftest: {name}: not rejected with '{expected}'")
    # A file that is not .md would have its rows ignored; reading the folder
    # must reject it rather than skip it.
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "1.md").write_text(header + ROW1, encoding="utf-8")
        (folder / "57.txt").write_text(header + ROW1, encoding="utf-8")
        files, got = read_dir(folder)
        if "57.txt" in files or not any("only <PR number>.md files" in g for g in got):
            problems.append("selftest: a .txt file in docs/ledger/ was not rejected")
    return problems


def fixes(hits):
    """Every pull request a process fix names must be merged. Run it just before
    merging: the pull request being merged is still open, so its own rows show."""
    problems = []
    for where, n, r, _ in hits:
        if is_none(r["Process fix"]):
            continue
        for pr in sorted(set(re.findall(r"#(\d+)", r["Process fix"]))):
            try:
                out = subprocess.run(["gh", "pr", "view", pr, "--json", "state"], capture_output=True, text=True)
            except FileNotFoundError:
                return ["fixes needs the GitHub CLI (gh), which is not installed"]
            if out.returncode:
                problems.append(f"{where}:{n}: cannot read #{pr}: {out.stderr.strip()[:120]}")
            elif json.loads(out.stdout)["state"] != "MERGED":
                problems.append(f"{where}:{n}: the process fix #{pr} is {json.loads(out.stdout)['state'].lower()}, not merged")
    return problems


def stats(hits):
    rows = [r for _, _, r, _ in hits]
    print(f"{len(rows)} entries in {len({r['PR'] for r in rows})} pull requests\n")
    print("By pattern (repeats first):")
    for pattern, count in Counter(r["Pattern"] for r in rows).most_common():
        fixed = any(not is_none(r["Process fix"]) for r in rows if r["Pattern"] == pattern)
        print(f"  {count}  {pattern}{'' if fixed else '  (no process fix yet)'}")
    print("\nCaught by:")
    for stage in STAGES:
        count = sum(r["Caught by"] == stage for r in rows)
        if count:
            print(f"  {count}  {stage}")
    late = [r for r in rows
            if r["Caught by"] in STAGES and r["Earliest"] in STAGES
            and STAGES.index(r["Caught by"]) > STAGES.index(r["Earliest"])]
    print(f"\nCaught later than they could have been: {len(late)} of {len(rows)}")
    for r in late:
        print(f"  {r['PR']} {r['Pattern']}: {r['Caught by']}, could have been {r['Earliest']}")


def main():
    commands = ("check", "selftest", "stats", "fixes")
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    if sys.argv[1] == "selftest":
        problems = selftest()
    else:
        files, doc, problems = read_ledger()
        hits, found = check(files, doc, os.environ.get("GITHUB_ACTIONS") == "true")
        problems += found
        if sys.argv[1] == "stats" and not problems:
            stats(hits)
        elif sys.argv[1] == "fixes" and not problems:
            problems = fixes(hits)
    for p in problems:
        print(p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

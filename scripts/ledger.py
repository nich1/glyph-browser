#!/usr/bin/env python3
"""Check and summarise docs/ledger.md, the factory ledger.

    scripts/ledger.py check      # rows are well formed; repeated patterns have a process fix
    scripts/ledger.py selftest   # the check rejects each kind of bad ledger it should
    scripts/ledger.py stats      # counts by pattern, where problems were caught, cost
    scripts/ledger.py fixes      # every pull request named as a process fix is merged (needs gh)

check, selftest and fixes print one problem per line and exit 1 if there are any.
"""
import datetime
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

LEDGER = Path(__file__).resolve().parent.parent / "docs" / "ledger.md"
COLUMNS = ["Date", "PR", "Pattern", "What went wrong", "Caught by", "Earliest", "Class", "Process fix"]
# In pipeline order: a problem caught later than its "Earliest" cost that many stages.
STAGES = ["check", "preflight", "verifier", "ci-build", "merge-conflict", "owner", "after-merge"]
CLASSES = {"wrong", "unguarded", "observation", "friction"}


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


def parse(text):
    """The rows of the table under "## Entries" as (line, dict) pairs, and any problems.

    The table runs from its header to the first blank line or heading. Every
    line in it must be a row: a line Markdown would render as a row but this
    parser ignored would hide a problem from the check.
    """
    lines = text.splitlines()
    if "## Entries" not in lines:
        return [], ["docs/ledger.md has no '## Entries' heading"]
    i = lines.index("## Entries") + 1
    while i < len(lines) and not lines[i].strip():
        i += 1
    table = []
    while i < len(lines) and lines[i].strip() and not lines[i].startswith("#"):
        table.append((i + 1, lines[i]))
        i += 1
    if len(table) < 2 or cells(table[0][1]) != COLUMNS:
        return [], [f"docs/ledger.md: the Entries table must have the columns {' | '.join(COLUMNS)}"]
    if not all(re.fullmatch(r":?-+:?", c) for c in cells(table[1][1])):
        return [], [f"docs/ledger.md:{table[1][0]}: the line under the Entries header must be the |---| separator"]
    rows, problems = [], []
    for n, line in table[2:]:
        if not line.lstrip().startswith("|"):
            problems.append(f"docs/ledger.md:{n}: a row must start with |")
            continue
        values = cells(line)
        if len(values) != len(COLUMNS):
            problems.append(f"docs/ledger.md:{n}: {len(values)} cells, expected {len(COLUMNS)}")
            continue
        rows.append((n, dict(zip(COLUMNS, values))))
    for after in lines[i:]:
        if after.startswith("## "):
            break
        if after.lstrip().startswith("|"):
            problems.append("docs/ledger.md: a table line after the Entries table ends (a blank line splits it)")
            break
    return rows, problems


def valid_date(text):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return False
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return False
    return True


def check(rows):
    problems = []
    for n, r in rows:
        where = f"docs/ledger.md:{n}"
        if not valid_date(r["Date"]):
            problems.append(f"{where}: date '{r['Date']}' is not a real YYYY-MM-DD date")
        if not re.fullmatch(r"#\d+", r["PR"]):
            problems.append(f"{where}: PR '{r['PR']}' is not #n")
        if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", r["Pattern"]):
            problems.append(f"{where}: pattern '{r['Pattern']}' is not kebab-case")
        for col in ("Caught by", "Earliest"):
            if r[col] not in STAGES:
                problems.append(f"{where}: {col} '{r[col]}' is not one of {', '.join(STAGES)}")
        if (r["Caught by"] in STAGES and r["Earliest"] in STAGES
                and STAGES.index(r["Earliest"]) > STAGES.index(r["Caught by"])):
            problems.append(f"{where}: Earliest '{r['Earliest']}' is later than Caught by '{r['Caught by']}'")
        if r["Class"] not in CLASSES:
            problems.append(f"{where}: class '{r['Class']}' is not one of {', '.join(sorted(CLASSES))}")
        if not r["What went wrong"]:
            problems.append(f"{where}: empty 'What went wrong'")
        if not is_none(r["Process fix"]) and not re.search(r"#\d+", r["Process fix"]):
            problems.append(f"{where}: a process fix must name the pull request that adds it (#n), or be the word none")
    by_pattern = defaultdict(list)
    for n, r in rows:
        by_pattern[r["Pattern"]].append((n, r))
    for pattern, hits in by_pattern.items():
        if len(hits) >= 2:
            # Newest by date, then by position in the file (rows are appended).
            n, newest = max(hits, key=lambda h: (h[1]["Date"], h[0]))
            if is_none(newest["Process fix"]):
                problems.append(
                    f"docs/ledger.md:{n}: pattern '{pattern}' has come back {len(hits)} times; "
                    "its newest row must name a process fix (a check, script, skill step, role line or rule)"
                )
    return problems


def check_text(text):
    rows, problems = parse(text)
    return problems + check(rows)


# Each bad ledger the check must reject, and the message that proves it was
# rejected for the right reason (another rule failing would hide a regression).
# Every case once slipped past the check.
GOOD_ROWS = """| 2026-12-01 | #1 | some-pattern | first time | verifier | check | wrong | none |
| 2026-12-02 | #2 | some-pattern | second time | ci-build | check | wrong | a check in check.sh (#3) |
"""
FIX = "a check in check.sh (#3)"
LATER = "| 2026-12-03 | #4 | other-pattern | third | check | check | wrong | none |\n"
SELFTEST = {
    "the good ledger passes": (GOOD_ROWS, None),
    "repeat whose newest row names no fix": (GOOD_ROWS.replace(FIX, "none"), "has come back 2 times"),
    "repeat whose fix is `none` in backticks": (GOOD_ROWS.replace(FIX, "`none`"), "has come back 2 times"),
    "empty process fix": (GOOD_ROWS.replace(FIX, ""), "must name the pull request"),
    "fix that names no pull request": (GOOD_ROWS.replace(FIX, "will add later"), "must name the pull request"),
    "impossible date": (GOOD_ROWS.replace("2026-12-02", "2026-02-30"), "is not a real YYYY-MM-DD date"),
    "compact date": (GOOD_ROWS.replace("2026-12-02", "20261202"), "is not a real YYYY-MM-DD date"),
    "week date": (GOOD_ROWS.replace("2026-12-02", "2026-W49-3"), "is not a real YYYY-MM-DD date"),
    "Earliest later than Caught by": (GOOD_ROWS.replace("| verifier | check |", "| verifier | owner |"), "is later than Caught by"),
    "indented row": (GOOD_ROWS + "  " + LATER.replace("other-pattern", "Bad Pattern"), "is not kebab-case"),
    "row without a leading pipe": (GOOD_ROWS + LATER.lstrip("| "), "a row must start with |"),
    "table split by a blank line": (GOOD_ROWS + "\n" + LATER, "after the Entries table ends"),
    "table split by a blank line, then an indented row": (GOOD_ROWS + "\n  " + LATER, "after the Entries table ends"),
    "a heading right after the table ends it": (GOOD_ROWS + "## Next\n", None),
    "escaped pipe in a cell": (GOOD_ROWS.replace("first time", r"a \| b"), None),
    "PR not written #n": (GOOD_ROWS.replace("| #1 |", "| 1 |"), "is not #n"),
    "unknown stage": (GOOD_ROWS.replace("| verifier | check |", "| review | check |"), "Caught by 'review' is not one of"),
    "unknown class": (GOOD_ROWS.replace("| wrong | none |", "| bug | none |"), "class 'bug'"),
    "empty What went wrong": (GOOD_ROWS.replace("first time", ""), "empty 'What went wrong'"),
    "row with seven cells": (GOOD_ROWS.replace("| wrong | none |", "| none |"), "cells, expected 8"),
    "repeat whose newest row by date is not the last line": (
        GOOD_ROWS.replace("2026-12-01", "2026-12-09"), "has come back 2 times"),
}
BAD_HEADER = "| Date | PR | Pattern | What | Caught by | Earliest | Class | Process fix |\n"
BAD_SEPARATOR = "| --- | foo |" + " --- |" * (len(COLUMNS) - 2) + "\n"


def selftest():
    separator = "|" + "---|" * len(COLUMNS) + "\n"
    header = "## Entries\n\n| " + " | ".join(COLUMNS) + " |\n" + separator
    problems = []
    for name, (rows, expected) in SELFTEST.items():
        got = check_text(header + rows)
        if expected is None and got:
            problems.append(f"selftest: {name}: expected no problems, got {got[0]}")
        elif expected is not None and not any(expected in g for g in got):
            problems.append(f"selftest: {name}: expected a problem containing '{expected}', got {got or 'none'}")
    whole_table = {
        "missing separator line": (header.replace(separator, "") + GOOD_ROWS, "separator"),
        "one bad separator cell": (header.replace(separator, BAD_SEPARATOR) + GOOD_ROWS, "separator"),
        "renamed column": ("## Entries\n\n" + BAD_HEADER + separator + GOOD_ROWS, "must have the columns"),
    }
    for name, (text, expected) in whole_table.items():
        if not any(expected in g for g in check_text(text)):
            problems.append(f"selftest: {name}: not rejected with '{expected}'")
    return problems


def fixes(rows):
    """Every pull request a process fix names must be merged. Run it just before
    merging: the pull request being merged is still open, so its own rows show."""
    problems = []
    for n, r in rows:
        if is_none(r["Process fix"]):
            continue
        for pr in sorted(set(re.findall(r"#(\d+)", r["Process fix"]))):
            try:
                out = subprocess.run(["gh", "pr", "view", pr, "--json", "state"], capture_output=True, text=True)
            except FileNotFoundError:
                return ["fixes needs the GitHub CLI (gh), which is not installed"]
            if out.returncode:
                problems.append(f"docs/ledger.md:{n}: cannot read #{pr}: {out.stderr.strip()[:120]}")
            elif json.loads(out.stdout)["state"] != "MERGED":
                problems.append(f"docs/ledger.md:{n}: the process fix #{pr} is {json.loads(out.stdout)['state'].lower()}, not merged")
    return problems


def stats(rows):
    print(f"{len(rows)} entries in {len({r['PR'] for _, r in rows})} pull requests\n")
    print("By pattern (repeats first):")
    for pattern, count in Counter(r["Pattern"] for _, r in rows).most_common():
        fixed = any(not is_none(r["Process fix"]) for _, r in rows if r["Pattern"] == pattern)
        print(f"  {count}  {pattern}{'' if fixed else '  (no process fix yet)'}")
    print("\nCaught by:")
    for stage in STAGES:
        count = sum(r["Caught by"] == stage for _, r in rows)
        if count:
            print(f"  {count}  {stage}")
    late = [r for _, r in rows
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
        rows, problems = parse(LEDGER.read_text(encoding="utf-8"))
        problems += check(rows)
        if sys.argv[1] == "stats" and not problems:
            stats(rows)
        elif sys.argv[1] == "fixes" and not problems:
            problems = fixes(rows)
    for p in problems:
        print(p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Check and summarise docs/ledger.md, the factory ledger.

    scripts/ledger.py check   # rows are well formed; repeated patterns have a process fix
    scripts/ledger.py stats   # counts by pattern, where problems were caught, cost

check prints one problem per line and exits 1 if there are any.
"""
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

LEDGER = Path(__file__).resolve().parent.parent / "docs" / "ledger.md"
COLUMNS = ["Date", "PR", "Pattern", "What went wrong", "Caught by", "Earliest", "Class", "Process fix"]
# In pipeline order: a problem caught later than its "Earliest" cost that many stages.
STAGES = ["check", "preflight", "verifier", "ci-build", "merge-conflict", "owner", "after-merge"]
CLASSES = {"wrong", "unguarded", "observation", "friction"}


def cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def read_rows():
    """The rows of the table under "## Entries", as dicts, with line numbers."""
    lines = LEDGER.read_text(encoding="utf-8").splitlines()
    try:
        start = lines.index("## Entries")
    except ValueError:
        return None, ["docs/ledger.md has no '## Entries' heading"]
    table = []
    for n, line in enumerate(lines[start + 1:], start + 2):
        if line.startswith("## "):
            break
        if line.startswith("|"):
            table.append((n, line))
    if len(table) < 2 or cells(table[0][1]) != COLUMNS:
        return None, [f"docs/ledger.md: the Entries table must have the columns {' | '.join(COLUMNS)}"]
    rows = []
    for n, line in table[2:]:
        values = cells(line)
        if len(values) != len(COLUMNS):
            return None, [f"docs/ledger.md:{n}: {len(values)} cells, expected {len(COLUMNS)}"]
        rows.append((n, dict(zip(COLUMNS, values))))
    return rows, []


def check(rows):
    problems = []
    for n, r in rows:
        where = f"docs/ledger.md:{n}"
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["Date"]):
            problems.append(f"{where}: date '{r['Date']}' is not YYYY-MM-DD")
        if not re.fullmatch(r"#\d+", r["PR"]):
            problems.append(f"{where}: PR '{r['PR']}' is not #n")
        if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", r["Pattern"]):
            problems.append(f"{where}: pattern '{r['Pattern']}' is not kebab-case")
        for col in ("Caught by", "Earliest"):
            if r[col] not in STAGES:
                problems.append(f"{where}: {col} '{r[col]}' is not one of {', '.join(STAGES)}")
        if r["Class"] not in CLASSES:
            problems.append(f"{where}: class '{r['Class']}' is not one of {', '.join(sorted(CLASSES))}")
        if not r["What went wrong"] or not r["Process fix"]:
            problems.append(f"{where}: empty cell (write 'none' for no process fix)")
    by_pattern = defaultdict(list)
    for n, r in rows:
        by_pattern[r["Pattern"]].append((n, r))
    for pattern, hits in by_pattern.items():
        if len(hits) >= 2:
            n, newest = max(hits, key=lambda h: (h[1]["Date"], h[0]))
            if newest["Process fix"].lower() == "none":
                problems.append(
                    f"docs/ledger.md:{n}: pattern '{pattern}' has come back {len(hits)} times; "
                    "its newest row must name a process fix (a check, script, skill step, role line or rule)"
                )
    return problems


def stats(rows):
    print(f"{len(rows)} entries in {len({r['PR'] for _, r in rows})} pull requests\n")
    print("By pattern (repeats first):")
    for pattern, count in Counter(r["Pattern"] for _, r in rows).most_common():
        fixed = any(r["Process fix"].lower() != "none" for _, r in rows if r["Pattern"] == pattern)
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
    if len(sys.argv) != 2 or sys.argv[1] not in ("check", "stats"):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    rows, problems = read_rows()
    if rows is not None:
        problems = check(rows)
    if sys.argv[1] == "check" or problems:
        for p in problems:
            print(p)
        return 1 if problems else 0
    stats(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())

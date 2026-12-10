#!/usr/bin/env python3
"""Every decision date in docs/DECISIONS.md appears in its dated summary.

The summary is line 3 of docs/DECISIONS.md ("Decided on 2026-12-04; ...").
Each decision line records the day the owner chose it as "(chosen
YYYY-MM-DD)". A new decision whose day is missing from the summary left the
summary stale twice (#98, #102); this check fails on it.

  decisions-dates.py check      check docs/DECISIONS.md
  decisions-dates.py selftest   prove the check rejects a missing date
"""
import re
import sys
from pathlib import Path

CHOSEN = re.compile(r"\bchosen (\d{4}-\d{2}-\d{2})\b")
DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
SUMMARY_LINE = 3


def problems(text):
    lines = text.splitlines()
    if len(lines) < SUMMARY_LINE or not lines[SUMMARY_LINE - 1].startswith("Decided on "):
        return [f"line {SUMMARY_LINE} must be the dated summary, starting 'Decided on '"]
    summary_dates = set(DATE.findall(lines[SUMMARY_LINE - 1]))
    out = []
    for n, line in enumerate(lines, 1):
        if n == SUMMARY_LINE:
            continue
        for day in CHOSEN.findall(line):
            if day not in summary_dates:
                out.append(f"line {n} was chosen {day}, but the summary on line {SUMMARY_LINE} does not mention {day}")
    return sorted(set(out))


def check():
    path = Path(__file__).resolve().parent.parent / "docs" / "DECISIONS.md"
    found = problems(path.read_text(encoding="utf-8"))
    for p in found:
        print(f"docs/DECISIONS.md: {p}")
    return 1 if found else 0


def selftest():
    good = "# Decisions\n\nDecided on 2026-12-04; the shield, on 2026-12-09.\n\n- **A:** x (chosen 2026-12-09).\n"
    cases = [
        ("a summary with every date passes", good, False),
        ("a decision whose day the summary lacks fails",
         good + "- **B:** y (chosen 2026-12-10).\n", True),
        ("a missing summary line fails", "# Decisions\n\n\n- **A:** x (chosen 2026-12-09).\n", True),
        ("a date only elsewhere in the file does not count",
         good + "- **B:** y, see 2026-12-10 (chosen 2026-12-10).\n", True),
    ]
    bad = 0
    for name, text, should_fail in cases:
        failed = bool(problems(text))
        if failed != should_fail:
            bad += 1
            print(f"selftest FAIL: {name}")
    if bad:
        return 1
    print(f"selftest: {len(cases)} cases passed")
    return 0


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "check"
    sys.exit(selftest() if mode == "selftest" else check() if mode == "check" else 2)

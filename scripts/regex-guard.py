#!/usr/bin/env python3
"""Refuse `.match(` with a regex anchored `^...$` in scripts/**/*.py.

    scripts/regex-guard.py check      no script uses one
    scripts/regex-guard.py selftest   each form is found, and the forms that
                                      are fine are not

`re.match(r"^...$", s)` and `PATTERN.match(s)` with such a pattern look like
whole-string checks, but `$` also matches before a trailing newline, so
"162.0\n" passes a version check and the newline travels on into a file or a
URL (#52, #66). A whole-string check uses `fullmatch` instead. The guard
finds, in every Python file under scripts/:

- `re.match(P, ...)` where P is a string literal that starts with `^` and
  ends with an unescaped `$`;
- `X.match(...)` where X (a name, or the last part of a dotted name such as
  `self.X`) is assigned `re.compile(P, ...)` with such a P anywhere in the
  same file;
- `re.compile(P, ...).match(...)` with such a P.

A pattern anchored only at the start, or built at run time, is not judged.
Exits 1 on any finding.
"""

import ast
import io
import os
import sys
import tempfile


def anchored(node):
    """True if NODE is a str or bytes literal anchored `^...$`."""
    if not isinstance(node, ast.Constant) or not isinstance(node.value, (str, bytes)):
        return False
    p = node.value if isinstance(node.value, str) else node.value.decode("latin-1")
    if not (p.startswith("^") and p.endswith("$")):
        return False
    # `\$` is a literal dollar, not an anchor; `\\$` is a backslash then one.
    backslashes = len(p[:-1]) - len(p[:-1].rstrip("\\"))
    return backslashes % 2 == 0


def is_re_call(node, name):
    """True if NODE is a call of re.NAME (or NAME imported from re)."""
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    if isinstance(f, ast.Attribute):
        return f.attr == name and isinstance(f.value, ast.Name) and f.value.id == "re"
    return False


def target_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def findings(source, path="<source>"):
    tree = ast.parse(source, path)
    compiled = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            value = node.value
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if value is not None and is_re_call(value, "compile") and value.args and anchored(value.args[0]):
                for t in targets:
                    n = target_name(t)
                    if n:
                        compiled.add(n)
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if is_re_call(node, "match") and node.args and anchored(node.args[0]):
            found.append((node.lineno, "re.match with a pattern anchored ^...$"))
            continue
        f = node.func
        if not (isinstance(f, ast.Attribute) and f.attr == "match"):
            continue
        if is_re_call(f.value, "compile") and f.value.args and anchored(f.value.args[0]):
            found.append((node.lineno, "re.compile(...).match with a pattern anchored ^...$"))
        elif target_name(f.value) in compiled:
            found.append((node.lineno, f"{target_name(f.value)}.match, and {target_name(f.value)} is anchored ^...$"))
    return sorted(found)


def script_files(root):
    for d, _, files in os.walk(os.path.join(root, "scripts")):
        for f in sorted(files):
            if f.endswith(".py"):
                yield os.path.join(d, f)


def check(root):
    bad = []
    for path in script_files(root):
        with open(path, encoding="utf-8") as f:
            source = f.read()
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        for line, what in findings(source, rel):
            bad.append(f"{rel}:{line}: {what}; use fullmatch, since $ also matches before a trailing newline")
    for b in bad:
        print(b, file=sys.stderr)
    return 1 if bad else 0


SELFTEST_FOUND = [
    ('import re\nre.match(r"^[0-9]+$", s)\n', "re.match literal"),
    ("import re\nre.match(rb'^[0-9]+$', s)\n", "re.match bytes literal"),
    ('import re\nV = re.compile(r"^[0-9]+$")\nV.match(s)\n', "compiled name"),
    ('import re\nV: re.Pattern = re.compile(r"^[0-9]+$")\nV.match(s)\n', "annotated compiled name"),
    ('import re\nclass A:\n    def f(self, s):\n        self.V = re.compile("^a$", re.I)\n        return self.V.match(s)\n', "attribute"),
    ('import re\nre.compile(r"^a$").match(s)\n', "inline compile"),
    ('import re\nre.match(r"^a\\\\$", s)\n', "a backslash then the anchor"),
]
SELFTEST_FINE = [
    ('import re\nre.fullmatch(r"^[0-9]+$", s)\n', "fullmatch"),
    ('import re\nV = re.compile(r"^[0-9]+$")\nV.fullmatch(s)\n', "compiled, fullmatch"),
    ('import re\nre.match(r"^[0-9]+", s)\n', "anchored at the start only"),
    ('import re\nre.match(r"^cost \\$", s)\n', "a literal dollar"),
    ('import re\nV = re.compile(r"^[0-9]+$")\nW = re.compile(r"^a")\nW.match(s)\n', "another, unanchored pattern"),
    ('import re\nre.search(r"^a$", s)\n', "search, not match"),
    ('import re\nre.match(p, s)\n', "a pattern built at run time"),
]


def selftest():
    failures = []
    for source, label in SELFTEST_FOUND:
        if not findings(source):
            failures.append(f"not found: {label}")
    for source, label in SELFTEST_FINE:
        got = findings(source)
        if got:
            failures.append(f"wrongly found: {label}: {got}")
    # check() reads the files under scripts/ and fails on one finding.
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "scripts", "sub"))
        with open(os.path.join(tmp, "scripts", "ok.py"), "w", encoding="utf-8") as f:
            f.write(SELFTEST_FINE[0][0])
        if check(tmp) != 0:
            failures.append("check failed a clean tree")
        with open(os.path.join(tmp, "scripts", "sub", "bad.py"), "w", encoding="utf-8") as f:
            f.write(SELFTEST_FOUND[0][0])
        captured = io.StringIO()
        saved, sys.stderr = sys.stderr, captured
        try:
            rc = check(tmp)
        finally:
            sys.stderr = saved
        if rc != 1:
            failures.append("check passed a tree with a finding in scripts/sub/")
        if "scripts/sub/bad.py:2: re.match" not in captured.getvalue():
            failures.append(f"check did not name the finding: {captured.getvalue()!r}")
    for f in failures:
        print("regex-guard selftest: " + f, file=sys.stderr)
    if failures:
        return 1
    print("regex-guard selftest: ok")
    return 0


def main(argv):
    if argv == ["selftest"]:
        return selftest()
    if argv == ["check"]:
        return check(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    print(__doc__.strip().splitlines()[2], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

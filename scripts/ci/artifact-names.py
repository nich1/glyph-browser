#!/usr/bin/env python3
"""Artifact names stay unique across a run that calls other workflows.

    scripts/ci/artifact-names.py check      every workflow in .github/workflows
    scripts/ci/artifact-names.py selftest   the check still finds a clash

A called workflow (`uses: ./.github/workflows/<file>.yml`) uploads its
artifacts into the caller's run, and artifact names are unique within a run:
a second upload of the same name fails the job that makes it. release.yml
calls the three build workflows, test-windows.yml and test-macos.yml in one
run, so the names each of them uploads (test-windows.yml's
firstrun-screens-windows, strict-settings-windows, shield-windows and the
rest, test-macos.yml's -macos and -macos-x86_64 ones) must not appear in another of them or in
release.yml itself (docs/release.md, section 1.2).

The check reads every `actions/upload-artifact` step's `name:` in a caller
and in each workflow it calls, and fails when two different workflows of
that run upload the same name. Uploads of one name inside a single workflow
are allowed: there they are alternatives behind `if:` conditions, like
nightly.yml's sign and sign-test. A name built from an expression (`${{`)
cannot be checked and fails too, so a clash cannot hide behind one.

The one expression it reads is `${{ matrix.KEY }}` in a job whose matrix is
a plain `include:` list, as build-macos.yml's: the name becomes one name per
row, each row must give KEY a value, and two rows that make the same name
fail, in any workflow (the rows run in one run). A plain name in such a
job is made once per row too, so it fails unless the step's `if:` is
`matrix.KEY == 'VALUE'` and only one row has that value (as
build-macos.yml's glyph-macos-settings upload). Any other matrix, or a row
without KEY, leaves the name an expression, which fails.
"""

import os
import re
import sys
import tempfile

import yaml

WORKFLOWS = ".github/workflows"


MATRIX_REF = re.compile(r"\$\{\{\s*matrix\.([A-Za-z0-9_-]+)\s*\}\}")
# A step's `if:` that picks matrix rows: matrix.KEY == 'VALUE'.
ROW_IF = re.compile(r"\s*(?:\$\{\{\s*)?matrix\.([A-Za-z0-9_-]+)\s*==\s*'([^']*)'\s*(?:\}\}\s*)?")


def matrix_rows(job):
    """The rows of a job's matrix when it is only an `include:` list of
    mappings, else None."""
    matrix = (job.get("strategy") or {}).get("matrix")
    if not isinstance(matrix, dict) or set(matrix) != {"include"}:
        return None
    rows = matrix["include"]
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        return None
    return rows


def expand(name, job, step=None):
    """NAME once per matrix row the step runs for (all rows, unless its `if:`
    is matrix.KEY == 'VALUE'), with each ${{ matrix.KEY }} replaced, or
    [NAME] unchanged when it cannot be expanded or the job has no such
    matrix."""
    rows = matrix_rows(job)
    if rows is None:
        return [name]
    picked = ROW_IF.fullmatch(str((step or {}).get("if", "")))
    if picked:
        rows = [r for r in rows if str(r.get(picked.group(1), "")) == picked.group(2)]
    if not MATRIX_REF.search(name):
        return [name] * len(rows)
    out = []
    for row in rows:
        keys = MATRIX_REF.findall(name)
        if not all(isinstance(row.get(k), str) and row.get(k) for k in keys):
            return [name]
        out.append(MATRIX_REF.sub(lambda m: row[m.group(1)], name))
    return out


def uploads(doc):
    """The artifact names a workflow's steps upload."""
    names = []
    for job in (doc.get("jobs") or {}).values():
        for step in job.get("steps") or []:
            uses = str(step.get("uses", ""))
            if uses.startswith("actions/upload-artifact@"):
                names.extend(expand(str((step.get("with") or {}).get("name", "artifact")), job, step))
    return names


def matrix_clashes(doc):
    """Names one upload step makes twice, from two rows of its matrix."""
    found = []
    for job in (doc.get("jobs") or {}).values():
        for step in job.get("steps") or []:
            if str(step.get("uses", "")).startswith("actions/upload-artifact@"):
                made = expand(str((step.get("with") or {}).get("name", "artifact")), job, step)
                found.extend(sorted({n for n in made if made.count(n) > 1}))
    return found


def callees(doc):
    """The local workflows a workflow's jobs call."""
    out = []
    for job in (doc.get("jobs") or {}).values():
        uses = str(job.get("uses", ""))
        if uses.startswith("./" + WORKFLOWS + "/"):
            out.append(uses[2:].split("@", 1)[0])
    return out


def load(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def problems(root):
    """Every clash, as text, for the workflows under root."""
    found = []
    folder = os.path.join(root, WORKFLOWS)
    for name in sorted(os.listdir(folder)):
        if not name.endswith((".yml", ".yaml")):
            continue
        caller = WORKFLOWS + "/" + name
        doc = load(os.path.join(root, caller))
        for art in matrix_clashes(doc):
            found.append(f"{caller} uploads '{art}' from two rows of one matrix")
        called = callees(doc)
        if not called:
            continue
        owner = {}
        for wf in [caller] + sorted(set(called)):
            path = os.path.join(root, wf)
            if not os.path.isfile(path):
                found.append(f"{caller} calls {wf}, which does not exist")
                continue
            for art in sorted(set(uploads(load(path)))):
                if "${{" in art:
                    found.append(f"{wf} uploads '{art}', a name made by an expression, in {caller}'s run")
                elif art in owner and owner[art] != wf:
                    found.append(f"'{art}' is uploaded by both {owner[art]} and {wf} in {caller}'s run")
                else:
                    owner.setdefault(art, wf)
    return found


def check():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    found = problems(root)
    for p in found:
        print(p)
    return 1 if found else 0


def selftest():
    fails = 0

    def wf(uploads_=(), calls=(), alt=False, matrix=None, step_if=None):
        steps = [{"uses": "actions/upload-artifact@v7", "with": {"name": n}} for n in uploads_]
        if step_if is not None:
            for st in steps:
                st["if"] = step_if
        jobs = {"a": {"runs-on": "x", "steps": steps}}
        if matrix is not None:
            jobs["a"]["strategy"] = {"matrix": matrix}
        if alt:
            jobs["b"] = {"runs-on": "x", "steps": steps}
        for i, c in enumerate(calls):
            jobs[f"call{i}"] = {"uses": f"./{WORKFLOWS}/{c}"}
        return jobs

    def case(name, files, want):
        nonlocal fails
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, WORKFLOWS))
            for fn, jobs in files.items():
                with open(os.path.join(t, WORKFLOWS, fn), "w", encoding="utf-8") as f:
                    yaml.safe_dump({"on": "push", "jobs": jobs}, f)
            got = problems(t)
        ok = any(want in g for g in got) if want else not got
        print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {got}"))
        fails += 0 if ok else 1

    test = wf(["firstrun-screens-windows", "shield-windows"])
    case("no clash", {"release.yml": wf(["release-staged"], ["build.yml", "test.yml"]),
                      "build.yml": wf(["glyph-windows-x64"]), "test.yml": test}, None)
    case("caller clashes with a callee", {"release.yml": wf(["shield-windows"], ["test.yml"]), "test.yml": test},
         "'shield-windows' is uploaded by both")
    case("two callees clash", {"release.yml": wf([], ["build.yml", "test.yml"]),
                               "build.yml": wf(["firstrun-screens-windows"]), "test.yml": test},
         "'firstrun-screens-windows' is uploaded by both")
    case("alternatives in one workflow", {"nightly.yml": wf(["nightly-signed"], ["test.yml"], alt=True),
                                          "test.yml": test}, None)
    case("a name from an expression", {"release.yml": wf(["${{ inputs.x }}"], ["test.yml"]), "test.yml": test},
         "a name made by an expression")
    case("a missing callee", {"release.yml": wf([], ["gone.yml"])}, "does not exist")
    rows = {"include": [{"a": "glyph-macos", "b": "x"}, {"a": "glyph-macos-x86_64", "b": "y"}]}
    case("a matrix name, one per row", {"release.yml": wf([], ["mac.yml", "test.yml"]),
                                        "mac.yml": wf(["${{ matrix.a }}", "${{matrix.a}}-update"], matrix=rows),
                                        "test.yml": test}, None)
    case("a matrix row clashes with a callee", {"release.yml": wf([], ["mac.yml", "test.yml"]),
                                                "mac.yml": wf(["${{ matrix.a }}"], matrix=rows),
                                                "test.yml": wf(["glyph-macos-x86_64"])},
         "'glyph-macos-x86_64' is uploaded by both")
    case("two rows make one name", {"mac.yml": wf(["glyph-${{ matrix.c }}"],
                                                  matrix={"include": [{"c": "macos"}, {"c": "macos"}]})},
         "from two rows of one matrix")
    case("a row without the key", {"release.yml": wf([], ["mac.yml"]),
                                    "mac.yml": wf(["${{ matrix.a }}"], matrix={"include": [{"a": "m"}, {"b": "n"}]})},
         "a name made by an expression")
    case("a matrix that is not only include", {"release.yml": wf([], ["mac.yml"]),
                                               "mac.yml": wf(["${{ matrix.a }}"], matrix={"a": ["m", "n"]})},
         "a name made by an expression")
    case("a matrix name and another expression", {"release.yml": wf([], ["mac.yml"]),
                                                  "mac.yml": wf(["${{ matrix.a }}-${{ inputs.x }}"], matrix=rows)},
         "a name made by an expression")
    case("a plain name in a matrix job: one per row", {"mac.yml": wf(["glyph-macos-settings"], matrix=rows)},
         "'glyph-macos-settings' from two rows of one matrix")
    case("a plain name for one row", {"mac.yml": wf(["glyph-macos-settings"], matrix=rows,
                                                    step_if="matrix.a == 'glyph-macos'")}, None)
    case("a plain name behind another if:", {"mac.yml": wf(["glyph-macos-settings"], matrix=rows,
                                                                   step_if="${{ matrix.c == 'z' || true }}")},
         "from two rows of one matrix")
    case("no calls, no check", {"a.yml": wf(["x"]), "b.yml": wf(["x"])}, None)
    print("artifact-names.py selftest: " + (f"{fails} failed" if fails else "all passed"))
    return 1 if fails else 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "check":
        sys.exit(check())
    if cmd == "selftest":
        sys.exit(selftest())
    print(__doc__.strip().splitlines()[2], file=sys.stderr)
    sys.exit(2)

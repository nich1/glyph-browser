#!/usr/bin/env python3
"""Checks scripts/try-version.sh runs on a Firefox source tree.

    scripts/try-checks.py settings SRC   preferences and policies (untouched source)
    scripts/try-checks.py anchors SRC    what scripts/apply.sh needs after the patches

Prints a Markdown section of the report. Exits 1 if a check fails, 2 on a
usage error. Run from anywhere; Glyph's own files are found next to this script.

settings:
  Preferences. Every name in settings/glyph.cfg, and the general.config.* ones
  scripts/apply.sh writes, must have a default in a default-prefs file of the
  new source (modules/libpref/init/, browser/app/profile/, a pref/ or
  defaults/preferences/ directory; new tab prefs in the new tab's lib/, where
  PREFS_CONFIG lists them without their "browser.newtabpage.activity-stream."
  prefix). Test directories don't count. A name that is only read in code
  passes only if it is in READ_ONLY_OK below; anything else fails.

  Policies. Every value in settings/policies.json is walked against Firefox's
  policy schema: Firefox validates with allowAdditionalProperties, so an
  unknown key is dropped without a word, and a wrong type or value rejects the
  policy. Unknown keys, wrong types and values outside an enum all fail.
  "3rdparty" is free-form (extension settings) and is skipped.

anchors:
  The line scripts/apply.sh inserts after in package-manifest.in, the Mac
  branding fallbacks it copies, and the root moz.build it appends to. The
  anchor line and the fallbacks are read from scripts/apply.sh.
"""

import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Prefs Glyph sets that Firefox has no default for, but reads in code.
READ_ONLY_OK = {
    # Read by extensions/pref/autoconfig/src/nsReadConfig.cpp.
    "general.config.filename",
    "general.config.sandbox_enabled",
    # Set at startup from the update channel (modules/libpref/Preferences.cpp).
    "toolkit.telemetry.enabled",
}

DEFS = re.compile(r"^(modules/libpref/init/|browser/app/profile/|.*/pref/[^/]*\.js$|.*/defaults/preferences/[^/]*\.js$)")
NEWTAB = "browser.newtabpage.activity-stream."
NEWTAB_DEFS = re.compile(r"^browser/(extensions|components)/newtab/lib/[^/]*\.m?js$")
# Directories whose mentions of a pref say nothing about Firefox using it.
TEST_DIRS = ["test", "tests", "testing", "gtest", "mochitest", "crashtests", "reftests", "web-platform"]
SCHEMA = "browser/components/enterprisepolicies/schemas/policies-schema.json"


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def pref_names():
    names = set()
    cfg = os.path.join(ROOT, "settings", "glyph.cfg")
    if os.path.isfile(cfg):
        names.update(re.findall(r'\b(?:lockPref|defaultPref|pref|clearPref|unlockPref)\("([^"]+)"', read(cfg)))
    names.update(re.findall(r'^pref\("([^"]+)"', read(os.path.join(ROOT, "scripts", "apply.sh")), re.M))
    return sorted(names)


def grep(src, patterns, paths, extra=()):
    """Lines (path, text) under src naming one of patterns (fixed strings)."""
    if not patterns:
        return []
    args = ["grep", "-rIF", "--exclude-dir=.git", "--exclude-dir=obj-*"]
    args += [f"--exclude-dir={d}" for d in TEST_DIRS]
    args += list(extra)
    paths = [p for p in paths if os.path.exists(os.path.join(src, p))]
    if not paths:
        return []
    # Patterns go through a file: on Windows, quotes inside command-line
    # arguments do not survive the trip to Git Bash's grep.
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as f:
        f.write("".join(p + "\n" for p in patterns))
    try:
        out = subprocess.run(args + ["-f", f.name, "--"] + paths, cwd=src, capture_output=True)
    finally:
        os.unlink(f.name)
    if out.returncode > 1:
        sys.exit(f"try-checks.py: grep failed: {out.stderr.decode(errors='replace')}")
    hits = []
    for line in out.stdout.decode("utf-8", errors="replace").splitlines():
        path, _, text = line.partition(":")
        hits.append((path[2:] if path.startswith("./") else path, text))
    return hits


def check_prefs(src, w):
    names = pref_names()
    defined = {n: set() for n in names}
    referenced = {n: set() for n in names}
    pats = {n: re.compile(r"(?<![\w.\-])" + re.escape(n) + r"(?![\w.\-])") for n in names}
    for path, text in grep(src, names, ["."]):
        for n in names:
            if n in text and pats[n].search(text):
                (defined if DEFS.match(path) else referenced)[n].add(path)
    newtab = {n: f'"{n[len(NEWTAB):]}"' for n in names if n.startswith(NEWTAB)}
    for path, text in grep(src, sorted(newtab.values()), ["browser/extensions/newtab", "browser/components/newtab"],
                           ["--include=*.mjs", "--include=*.js"]):
        if NEWTAB_DEFS.match(path):
            for n, quoted in newtab.items():
                if quoted in text:
                    defined[n].add(path)

    missing = [n for n in names if not defined[n] and not referenced[n]]
    readonly_bad = [n for n in names if not defined[n] and referenced[n] and n not in READ_ONLY_OK]
    readonly_ok = [n for n in names if not defined[n] and referenced[n] and n in READ_ONLY_OK]

    def where(paths):
        ex = sorted(paths)
        more = f" and {len(ex) - 3} more" if len(ex) > 3 else ""
        return ", ".join(f"`{p}`" for p in ex[:3]) + more

    w("## Preferences\n")
    w(f"{len(names)} preference names from `settings/glyph.cfg` and the `general.config.*` lines of `scripts/apply.sh`, "
      "searched for as whole names in the new source before any patch, test directories excluded.\n")
    if missing:
        w(f"**Missing from the new source ({len(missing)})**: setting them now does nothing.\n")
        w("\n".join(f"- `{n}`" for n in missing) + "\n")
    if readonly_bad:
        w(f"**No default any more, only read in code ({len(readonly_bad)})**: the pref may be gone or renamed. "
          "Check it; if Firefox really reads it without a default, add it to `READ_ONLY_OK` in `scripts/try-checks.py`.\n")
        w("\n".join(f"- `{n}`: {where(referenced[n])}" for n in readonly_bad) + "\n")
    if not missing and not readonly_bad:
        w("All of them still have a default in the new source, or are known to be read without one.\n")
    if readonly_ok:
        w(f"Read without a default, as expected ({len(readonly_ok)}): " + ", ".join(f"`{n}`" for n in readonly_ok) + "\n")
    w("<details><summary>Where each preference is defined</summary>\n")
    w("| Preference | Defined in (a default-prefs file; for new tab prefs, the new tab's lib/) |")
    w("|---|---|")
    for n in names:
        d = defined[n]
        w(f"| `{n}` | {where(d) if d else ('(read only)' if referenced[n] else '**missing**')} |")
    w("\n</details>\n")
    return len(missing) + len(readonly_bad)


TYPES = {
    "boolean": lambda v: isinstance(v, bool),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
}


def walk(value, schema, path, defs, problems):
    ref = schema.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/definitions/"):
        schema = {**defs.get(ref[len("#/definitions/"):], {}), **{k: v for k, v in schema.items() if k != "$ref"}}
    types = schema.get("type")
    types = [types] if isinstance(types, str) else (types or [])
    known = [t for t in types if t in TYPES]
    if known and not any(TYPES[t](value) for t in known):
        problems.append(f"`{path}`: is {type(value).__name__}, the schema wants {' or '.join(known)}")
        return
    allowed = None
    if isinstance(schema.get("enum"), list):
        allowed = schema["enum"]
    elif isinstance(schema.get("oneOf"), list) and all(isinstance(o, dict) and "const" in o for o in schema["oneOf"]):
        allowed = [o["const"] for o in schema["oneOf"]]
    if allowed is not None and value not in allowed:
        problems.append(f"`{path}`: {json.dumps(value)} is not one of {', '.join(json.dumps(a) for a in allowed)}")
    if isinstance(value, dict):
        props = schema.get("properties") or {}
        patterns = schema.get("patternProperties") or {}
        extra = schema.get("additionalProperties")
        # An object schema that names no keys at all is free-form.
        free = not props and not patterns and extra is None
        for k, v in value.items():
            sub = props.get(k)
            if sub is None:
                sub = next((s for p, s in patterns.items() if re.search(p, k)), None)
            if sub is None and isinstance(extra, dict):
                sub = extra
            if sub is not None:
                walk(v, sub, f"{path}.{k}", defs, problems)
            elif not free and extra is not True:
                problems.append(f"`{path}.{k}`: not in the schema; Firefox drops it silently")
    elif isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, v in enumerate(value):
            walk(v, schema["items"], f"{path}[{i}]", defs, problems)


def check_policies(src, w):
    w("## Policies\n")
    policies_file = os.path.join(ROOT, "settings", "policies.json")
    schema_file = os.path.join(src, *SCHEMA.split("/"))
    if not os.path.isfile(policies_file):
        w("No `settings/policies.json`.\n")
        return 0
    if not os.path.isfile(schema_file):
        w(f"**Firefox's policy schema `{SCHEMA}` is gone**: check every policy by hand.\n")
        return 1
    policies = json.loads(read(policies_file))["policies"]
    schema = json.loads(read(schema_file))
    known, defs = schema.get("properties", {}), schema.get("definitions", {})
    problems = []
    for name, value in policies.items():
        if name == "3rdparty":
            continue
        if name not in known:
            problems.append(f"`{name}`: no such policy any more")
        else:
            walk(value, known[name], name, defs, problems)
    if problems:
        w(f"**`settings/policies.json` does not match the new policy schema ({len(problems)})**:\n")
        w("\n".join(f"- {p}" for p in problems) + "\n")
    else:
        w(f"All {len(policies)} policies in `settings/policies.json` match Firefox's policy schema, "
          "every key and value (`3rdparty` is free-form and not checked).\n")
    return len(problems)


def check_anchors(src, w):
    apply_sh = read(os.path.join(ROOT, "scripts", "apply.sh"))
    m = re.search(r"^\s*anchor='([^']+)'", apply_sh, re.M)
    f = re.search(r"^mac_fallbacks=\(([^)]*)\)", apply_sh, re.M)
    if not m or not f:
        sys.exit("try-checks.py: could not read the anchor or mac_fallbacks from scripts/apply.sh")
    anchor, fallbacks = m.group(1), f.group(1).split()
    bad = 0
    w("## Anchors\n")
    w("On the tree with all patches applied, as `scripts/apply.sh` finds it.\n")
    manifest = os.path.join(src, "browser", "installer", "package-manifest.in")
    count = 0
    if os.path.isfile(manifest):
        with open(manifest, encoding="utf-8", errors="replace") as fh:
            count = sum(1 for line in fh if line.rstrip("\n") == anchor)
    if count == 1:
        w(f"- OK: `browser/installer/package-manifest.in` has the line `{anchor}` once.")
    else:
        w(f"- **FAIL**: `browser/installer/package-manifest.in` has the line `{anchor}` {count} times; apply.sh needs exactly 1.")
        bad += 1
    for name in fallbacks:
        if os.path.isfile(os.path.join(src, "browser", "branding", "unofficial", name)):
            w(f"- OK: `browser/branding/unofficial/{name}` exists (Mac branding fallback).")
        else:
            w(f"- **FAIL**: `browser/branding/unofficial/{name}` is gone; apply.sh copies it when `branding/glyph/` has none.")
            bad += 1
    if os.path.isfile(os.path.join(src, "moz.build")) and not os.path.exists(os.path.join(src, "glyph")) \
            and not os.path.exists(os.path.join(src, "browser", "branding", "glyph")):
        w("- OK: root `moz.build` exists, and neither `glyph/` nor `browser/branding/glyph/` does.")
    else:
        w("- **FAIL**: apply.sh needs a root `moz.build` and no existing `glyph/` or `browser/branding/glyph/`.")
        bad += 1
    w("")
    return bad


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ("settings", "anchors"):
        sys.stderr.write(__doc__.split("\n\n")[1] + "\n")
        sys.exit(2)
    what, src = sys.argv[1], sys.argv[2]
    out = []
    if what == "settings":
        bad = check_prefs(src, out.append) + check_policies(src, out.append)
    else:
        bad = check_anchors(src, out.append)
    print("\n".join(out))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Checks scripts/try-version.sh runs on a Firefox source tree.

    scripts/try-checks.py settings SRC   preferences and policies (untouched source)
    scripts/try-checks.py anchors SRC    what scripts/apply.sh needs after the patches
    scripts/try-checks.py pings DIR...   no installer source sends a ping, opens the survey
                                         or names Mozilla\\Firefox
    scripts/try-checks.py selftest      each check rejects the input it should

settings, anchors and pings print a Markdown section of the report and exit 1
if a check fails. selftest prints one line per failed case and exits 1 if any
failed. Exit 2 is a usage error.

settings:
  Preferences. settings/glyph.cfg must exist, and each line of it must be a
  // comment, blank, or one pref call in the one form this script reads:
  lockPref("name", value); (also defaultPref, pref, clearPref, unlockPref).
  Anything else fails, so a pref this script cannot read is never skipped.
  The general.config.* prefs scripts/apply.sh writes are read the same way.
  Each pref must have a desktop default in the new source:
    - a "- name: <pref>" entry in modules/libpref/init/StaticPrefList.yaml, or
    - a pref("<pref>", ...) or sticky_pref(...) line in a default-prefs file
      (modules/libpref/init/, browser/app/profile/, a pref/ or
      defaults/preferences/ directory), outside comments, or
    - for browser.newtabpage.activity-stream.* prefs, an entry of the new
      tab's PREFS_CONFIG (or a feed in its FEEDS_DATA) in
      browser/extensions/newtab/lib/ActivityStream.sys.mjs.
  A default only inside an #ifdef for Android does not count. A pref with no
  default passes only if it is in READ_ONLY_OK and is read in code that is
  neither a comment nor in a test directory.

  Policies. Every value in settings/policies.json, 3rdparty included, is
  checked against Firefox's policy schema: unknown keys (Firefox drops them
  silently, because it validates with allowAdditionalProperties), wrong
  types, values outside an enum or const list, anyOf/oneOf with no match,
  missing required keys, pattern, format moz-url, minLength and maxLength.
  A schema keyword this script does not understand fails the check rather
  than being skipped; annotations (title, description, examples, x-*...)
  are ignored.

anchors:
  The line scripts/apply.sh inserts after in package-manifest.in (once), the
  Mac branding fallbacks it copies, the root moz.build it appends to, and
  the two lines of browser/app/firefox.exe.manifest it renames for Glyph's
  glyph.exe.manifest (once each, with no other line naming Firefox). The
  anchor line, the fallbacks and the manifest lines are read from
  scripts/apply.sh. Also the pings check below, on the source's installer
  folders (browser/installer/windows, toolkit/mozapps/installer/windows).

pings:
  No NSIS source (*.nsi, *.nsh, *.nsi.in, *.nsh.in) under the given folders
  contains a way to send telemetry: nsJSON::Set /http (the install ping),
  HttpPostFile::Post (the uninstall ping), TELEMETRY_BASE_URL or the host
  incoming.telemetry.mozilla.org (patches/privacy/
  installer-no-telemetry-pings.patch removes them). Nor the uninstaller's
  survey: URLUninstallSurvey, the host qsurvey.mozilla.com, its checkbox
  (MUI_FINISHPAGE_SHOWREADME, UN_SURVEY_CHECKBOX_LABEL, ShouldOpenSurvey) or
  the Edge launch microsoft-edge: (patches/privacy/uninstaller-no-survey.patch).
  Nor Firefox's registry key or folder, Mozilla\\Firefox, in any source but
  the stub installer's (STUB_ONLY: Firefox builds the stub only for 32-bit
  Windows, and Glyph builds win64), and no other source may !include one of
  those (patches/branding/060-registry-keys-glyph.patch). Comments count too, and
  case and spacing do not matter. Files with a UTF-16 byte-order mark are read
  as UTF-16. A folder that is missing or holds no NSIS source fails, so a
  wrong path cannot pass. CI runs it on the patched source and on the sources
  makensis compiled (the objdir's browser/installer/windows/instgen).
"""

import json
import os
import re
import shutil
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
    # Read with a fallback (toolkit/components/thumbnails/PageThumbs.sys.mjs).
    "browser.pagethumbnails.capturing_disabled",
    # Read with a fallback (browser/themes/BuiltInThemes.sys.mjs).
    "extensions.activeThemeID",
}

DEF_FILES = re.compile(r"^(modules/libpref/init/|browser/app/profile/|(?!mobile/).*/pref/[^/]*\.js$|(?!mobile/).*/defaults/preferences/[^/]*\.js$)")
NEWTAB = "browser.newtabpage.activity-stream."
NEWTAB_FILES = ["browser/extensions/newtab/lib/ActivityStream.sys.mjs", "browser/components/newtab/lib/ActivityStream.sys.mjs"]
# Directories whose mentions of a pref say nothing about Firefox using it.
TEST_DIRS = ["test", "tests", "testing", "gtest", "mochitest", "crashtests", "reftests", "web-platform"]
SCHEMA = "browser/components/enterprisepolicies/schemas/policies-schema.json"
PREF_NAME = r"[A-Za-z0-9_.@:+\-\[\]]+"
PREF_CALL = re.compile(r'^(?:(?:lockPref|defaultPref|pref)\("(' + PREF_NAME + r')", .+\)|(?:clearPref|unlockPref)\("(' + PREF_NAME + r')"\));(?:\s*//.*)?$')
C_LIKE = (".c", ".cc", ".cpp", ".h", ".hh", ".js", ".mjs", ".jsm", ".ts", ".rs", ".java", ".kt", ".idl", ".webidl", ".css", ".jsx", ".tsx")


def read(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


# --- Preference names ---------------------------------------------------------

def parse_pref_lines(text, where, problems):
    """Pref names from lines that must each be blank, a // comment, or a pref call."""
    names = []
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("//"):
            continue
        m = PREF_CALL.match(s)
        if not m:
            problems.append(f"cannot parse {where} line {n}: `{s}` (expected lockPref(\"name\", value); or a // comment)")
            continue
        names.append(m.group(1) or m.group(2))
    return names


def pref_names(glyph, problems):
    names = set()
    cfg = os.path.join(glyph, "settings", "glyph.cfg")
    if not os.path.isfile(cfg):
        problems.append("settings/glyph.cfg is missing: there are no preferences to check")
    else:
        names.update(parse_pref_lines(read(cfg), "settings/glyph.cfg", problems))
    where, m = search_apply(glyph, r"glyph-autoconfig\.js\" <<'EOF'\n(.*?)\nEOF\n", re.S)
    if not m:
        problems.append(f"cannot find the glyph-autoconfig.js lines in {APPLY_WHERE}")
    else:
        names.update(parse_pref_lines(m.group(1), f"{where} glyph-autoconfig.js", problems))
    return sorted(names)


# scripts/apply.sh is a driver; most of the values read here are in its
# stages, scripts/apply.d/*.sh.
APPLY_WHERE = "scripts/apply.sh or scripts/apply.d/"


def apply_sources(glyph):
    """(path, text) of scripts/apply.sh, then of each scripts/apply.d/*.sh in name order."""
    paths = ["scripts/apply.sh"]
    stage_dir = os.path.join(glyph, "scripts", "apply.d")
    if os.path.isdir(stage_dir):
        paths += [f"scripts/apply.d/{n}" for n in sorted(os.listdir(stage_dir)) if n.endswith(".sh")]
    return [(p, read(os.path.join(glyph, *p.split("/")))) for p in paths
            if os.path.isfile(os.path.join(glyph, *p.split("/")))]


def search_apply(glyph, pattern, flags=0):
    """(path, match) for the first of apply_sources that matches pattern, or (None, None)."""
    for path, text in apply_sources(glyph):
        m = re.search(pattern, text, flags)
        if m:
            return path, m
    return None, None


# --- Where a preference is defined -------------------------------------------

ANDROID_NEG = re.compile(r"!\s*(?:defined\s*\(?\s*)?(?:MOZ_WIDGET_)?ANDROID")


def android_branches(lines):
    """For each line, whether it sits in a branch that only Android builds see."""
    stack, out = [], []
    for line in lines:
        m = re.fullmatch(r"^\s*#(ifdef|ifndef|if|elif|else|endif)\b(.*)$", line)
        if m:
            d, cond = m.group(1), m.group(2)
            if d in ("ifdef", "ifndef", "if", "elif"):
                about = "ANDROID" in cond
                neg = about and (d == "ifndef" or bool(ANDROID_NEG.search(cond)))
                entry = [about and not neg, neg, False]
                if d == "elif" and stack:
                    stack[-1] = entry
                else:
                    stack.append(entry)
            elif d == "else" and stack:
                stack[-1][2] = True
            elif d == "endif" and stack:
                stack.pop()
        out.append(any((pos and not inelse) or (neg and inelse) for pos, neg, inelse in stack))
    return out


def strip_block_comments(lines):
    """Lines with /* ... */ comments blanked (JS default-prefs files)."""
    # Strings are skipped, so "*://*/*" in a value opens no comment; a //
    # comment ends the line.
    out, inside = [], False
    for line in lines:
        res, i, quote = "", 0, None
        while i < len(line):
            c = line[i]
            if inside:
                if line.startswith("*/", i):
                    inside, i = False, i + 2
                else:
                    i += 1
            elif quote:
                res += c
                if c == "\\" and i + 1 < len(line):
                    res += line[i + 1]
                    i += 1
                elif c == quote:
                    quote = None
                i += 1
            elif c in "\"'":
                quote, res, i = c, res + c, i + 1
            elif line.startswith("/*", i):
                inside, i = True, i + 2
            elif line.startswith("//", i):
                res += line[i:]
                break
            else:
                res, i = res + c, i + 1
        out.append(res)
    return out


def definitions(path, text, names):
    """{name: 'desktop' | 'android'} for the pref definitions in one default-prefs file."""
    lines = text.splitlines()
    android = android_branches(lines)
    found = {}
    if path.endswith(".yaml"):
        pat = re.compile(r"^- name: (" + PREF_NAME + r")\s*$")
    else:
        lines = strip_block_comments(lines)
        pat = re.compile(r'^\s*(?:pref|sticky_pref)\(\s*"(' + PREF_NAME + r')"\s*,')
    for line, a in zip(lines, android):
        m = pat.match(line)
        if m and m.group(1) in names:
            kind = "android" if a else "desktop"
            if found.get(m.group(1)) != "desktop":
                found[m.group(1)] = kind
    return found


def js_tokens(text, start):
    """(depth, kind, value) for strings and brackets from text[start:], until depth drops below 0."""
    i, depth, n = start, 0, len(text)
    while i < n:
        c = text[i]
        if text.startswith("//", i):
            i = text.find("\n", i)
            i = n if i < 0 else i
            continue
        if text.startswith("/*", i):
            i = text.find("*/", i + 2)
            i = n if i < 0 else i + 2
            continue
        if c in "\"'`":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            yield depth, "str", text[i + 1:j]
            i = j + 1
            continue
        if c in "([{":
            depth += 1
            yield depth, "open", c
        elif c in ")]}":
            depth -= 1
            if depth < 0:
                return
        elif not c.isspace():
            yield depth, "punct", c
        i += 1


def newtab_prefs(text):
    """Pref names (without the activity-stream prefix) defined by ActivityStream.sys.mjs."""
    names = set()
    m = re.search(r"^export const PREFS_CONFIG = new Map\(", text, re.M)
    if m:
        prev = None
        # Map( [ [ "key", {...} ], ... ] ): a key is the first string of an entry, at depth 2.
        for depth, kind, value in js_tokens(text, m.end()):
            if kind == "str" and depth == 2 and prev == ("open", "[", 2):
                names.add(value)
            prev = (kind, value, depth)
    # Each feed in FEEDS_DATA becomes the pref feeds.<name>, but only through
    # the loop that adds it to PREFS_CONFIG.
    m = re.search(r"^const FEEDS_DATA = \[", text, re.M)
    loop = r"for \(const config of FEEDS_DATA\) \{[^}]*const pref = `feeds\.\$\{config\.name\}`;[^}]*PREFS_CONFIG\.set\(pref,"
    if m and re.search(loop, text):
        recent = ""
        # [ { name: "x", ... }, ... ]: the string after "name:" in an entry, at depth 1.
        for depth, kind, value in js_tokens(text, m.end()):
            if kind == "str":
                if depth == 1 and re.search(r"(?:^|[^\w$])name:$", recent):
                    names.add("feeds." + value)
                recent = ""
            else:
                recent = (recent + value)[-16:]
    return names


def is_comment(path, text, name):
    """Whether the mention of name on this line is in a comment."""
    s = text.strip()
    c_like = path.endswith(C_LIKE)
    if s.startswith(("//", "/*", "*", "<!--")) or (not c_like and s.startswith("#")):
        return True
    if c_like:
        # Cut a trailing // comment that is not inside a string.
        cut = re.match(r'^((?:[^"\'/]|"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|/(?!/))*)//', text)
        if cut and name not in cut.group(1):
            return True
    return False


def grep(src, patterns, paths):
    """Lines (path, text) under src naming one of patterns (fixed strings), test dirs excluded."""
    if not patterns:
        return []
    args = ["grep", "-rIF", "--exclude-dir=.git", "--exclude-dir=obj-*"]
    args += [f"--exclude-dir={d}" for d in TEST_DIRS]
    # Patterns go through a file: on Windows, quotes inside command-line
    # arguments do not survive the trip to Git Bash's grep.
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as f:
        f.write("".join(p + "\n" for p in patterns))
    try:
        out = subprocess.run(args + ["-f", f.name, "--"] + paths, cwd=src, capture_output=True)
    finally:
        os.unlink(f.name)
    if out.returncode > 1:
        raise RuntimeError(f"grep failed: {out.stderr.decode(errors='replace')}")
    hits = []
    for line in out.stdout.decode("utf-8", errors="replace").splitlines():
        path, _, text = line.partition(":")
        hits.append((path[2:] if path.startswith("./") else path, text))
    return hits


def check_prefs(src, glyph, w):
    problems = []
    names = pref_names(glyph, problems)
    defined = {n: set() for n in names}
    android_only = {n: set() for n in names}
    referenced = {n: set() for n in names}
    pats = {n: re.compile(r"(?<![\w.\-])" + re.escape(n) + r"(?![\w.\-])") for n in names}
    def_files = set()
    for path, text in grep(src, names, ["."]):
        if DEF_FILES.match(path):
            def_files.add(path)
            continue
        for n in names:
            if n in text and pats[n].search(text) and not is_comment(path, text, n):
                referenced[n].add(path)
    for path in sorted(def_files):
        for n, kind in definitions(path, read(os.path.join(src, path)), set(names)).items():
            (defined if kind == "desktop" else android_only)[n].add(path)
    for rel in NEWTAB_FILES:
        full = os.path.join(src, rel)
        if os.path.isfile(full):
            short = newtab_prefs(read(full))
            for n in names:
                if n.startswith(NEWTAB) and n[len(NEWTAB):] in short:
                    defined[n].add(rel)

    missing = [n for n in names if not defined[n] and not android_only[n] and not referenced[n]]
    android = [n for n in names if not defined[n] and android_only[n]]
    readonly_bad = [n for n in names if not defined[n] and not android_only[n] and referenced[n] and n not in READ_ONLY_OK]
    readonly_ok = [n for n in names if not defined[n] and not android_only[n] and referenced[n] and n in READ_ONLY_OK]

    def where(paths):
        ex = sorted(paths)
        more = f" and {len(ex) - 3} more" if len(ex) > 3 else ""
        return ", ".join(f"`{p}`" for p in ex[:3]) + more

    w("## Preferences\n")
    w(f"{len(names)} preference names from `settings/glyph.cfg` and the `general.config.*` lines of `scripts/apply.sh`. "
      "Each needs a desktop default in the new source, before any patch: a definition line, not a comment or a test.\n")
    if problems:
        w(f"**Cannot read the preferences ({len(problems)})**:\n")
        w("\n".join(f"- {p}" for p in problems) + "\n")
    if missing:
        w(f"**Missing from the new source ({len(missing)})**: setting them now does nothing.\n")
        w("\n".join(f"- `{n}`" for n in missing) + "\n")
    if android:
        w(f"**Only an Android default ({len(android)})**: no desktop default any more.\n")
        w("\n".join(f"- `{n}`: {where(android_only[n])}" for n in android) + "\n")
    if readonly_bad:
        w(f"**No default any more, only read in code ({len(readonly_bad)})**: the pref may be gone or renamed. "
          "Check it; if Firefox really reads it without a default, add it to `READ_ONLY_OK` in `scripts/try-checks.py`.\n")
        w("\n".join(f"- `{n}`: {where(referenced[n])}" for n in readonly_bad) + "\n")
    bad = len(problems) + len(missing) + len(android) + len(readonly_bad)
    if not bad:
        w("All of them have a desktop default in the new source, or are known to be read without one.\n")
    if readonly_ok:
        w(f"Read without a default, as expected ({len(readonly_ok)}): " + ", ".join(f"`{n}`" for n in readonly_ok) + "\n")
    w("<details><summary>Where each preference is defined</summary>\n")
    w("| Preference | Defined in |")
    w("|---|---|")
    for n in names:
        d = defined[n]
        w(f"| `{n}` | {where(d) if d else ('(read only)' if referenced[n] else '**none**')} |")
    w("\n</details>\n")
    return bad


# --- Policies -----------------------------------------------------------------

TYPES = {
    "boolean": lambda v: isinstance(v, bool),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "null": lambda v: v is None,
}
HANDLED = {"type", "properties", "patternProperties", "additionalProperties", "items", "$ref", "enum", "const",
           "oneOf", "anyOf", "required", "pattern", "format", "minLength", "maxLength"}
ANNOTATIONS = {"title", "description", "examples", "$comment", "contentMediaType", "default", "deprecated"}
FORMATS = {
    # Firefox's JsonSchemaValidator: new URL(value) must succeed.
    "moz-url": lambda v: bool(re.fullmatch(r"^[A-Za-z][A-Za-z0-9+.\-]*:\S*$", v)),
}


def walk(value, schema, path, defs, problems):
    if not isinstance(schema, dict):
        problems.append(f"`{path}`: the schema here is not an object")
        return
    ref = schema.get("$ref")
    if ref is not None:
        if not (isinstance(ref, str) and ref.startswith("#/definitions/") and ref[14:] in defs):
            problems.append(f"`{path}`: schema $ref {ref!r} does not resolve")
            return
        rest = {k: v for k, v in schema.items() if k != "$ref"}
        walk(value, defs[ref[14:]], path, defs, problems)
        if any(k not in ANNOTATIONS and not k.startswith("x-") for k in rest):
            walk(value, rest, path, defs, problems)
        return
    for k in schema:
        if k not in HANDLED and k not in ANNOTATIONS and not k.startswith("x-"):
            problems.append(f"`{path}`: schema keyword `{k}` is not understood by scripts/try-checks.py; teach it")
    types = schema.get("type")
    types = [types] if isinstance(types, str) else (types or [])
    unknown = [t for t in types if t not in TYPES]
    if unknown:
        problems.append(f"`{path}`: schema type {', '.join(unknown)} is not understood by scripts/try-checks.py; teach it")
        return
    if types and not any(TYPES[t](value) for t in types):
        problems.append(f"`{path}`: is {type(value).__name__}, the schema wants {' or '.join(types)}")
        return
    if "const" in schema and value != schema["const"]:
        problems.append(f"`{path}`: {json.dumps(value)} is not {json.dumps(schema['const'])}")
    if isinstance(schema.get("enum"), list) and value not in schema["enum"]:
        problems.append(f"`{path}`: {json.dumps(value)} is not one of {', '.join(json.dumps(a) for a in schema['enum'])}")
    for key, need in (("anyOf", "any"), ("oneOf", "one")):
        if key in schema:
            subs = schema[key]
            results = []
            for s in subs:
                p = []
                walk(value, s, path, defs, p)
                results.append(p)
            ok = sum(1 for p in results if not p)
            if need == "any" and ok == 0 or need == "one" and ok != 1:
                consts = [s.get("const") for s in subs if isinstance(s, dict) and "const" in s]
                if consts and len(consts) == len(subs):
                    problems.append(f"`{path}`: {json.dumps(value)} is not one of {', '.join(json.dumps(c) for c in consts)}")
                elif ok == 0:
                    first = next((p[0] for p in results if p), "no alternatives")
                    problems.append(f"`{path}`: matches none of the {key} alternatives (first: {first})")
                else:
                    problems.append(f"`{path}`: matches {ok} of the oneOf alternatives, needs exactly 1")
    if isinstance(value, str):
        if "pattern" in schema:
            try:
                if not re.search(schema["pattern"], value):
                    problems.append(f"`{path}`: {json.dumps(value)} does not match the pattern {schema['pattern']}")
            except re.error as e:
                problems.append(f"`{path}`: cannot check the pattern {schema['pattern']!r}: {e}")
        if "format" in schema:
            f = FORMATS.get(schema["format"])
            if f is None:
                problems.append(f"`{path}`: schema format `{schema['format']}` is not understood by scripts/try-checks.py; teach it")
            elif not f(value):
                problems.append(f"`{path}`: {json.dumps(value)} is not a valid {schema['format']}")
        if "minLength" in schema and len(value) < schema["minLength"]:
            problems.append(f"`{path}`: shorter than {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            problems.append(f"`{path}`: longer than {schema['maxLength']}")
    if isinstance(value, dict):
        for r in schema.get("required") or []:
            if r not in value:
                problems.append(f"`{path}`: missing required key `{r}`")
        props = schema.get("properties") or {}
        patterns = schema.get("patternProperties") or {}
        extra = schema.get("additionalProperties")
        # An object schema that names no keys at all is free-form (extension data).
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
    elif isinstance(value, list) and "items" in schema:
        for i, v in enumerate(value):
            walk(v, schema["items"], f"{path}[{i}]", defs, problems)


def check_policies(src, glyph, w):
    w("## Policies\n")
    policies_file = os.path.join(glyph, "settings", "policies.json")
    schema_file = os.path.join(src, *SCHEMA.split("/"))
    if not os.path.isfile(policies_file):
        w("No `settings/policies.json`.\n")
        return 0
    if not os.path.isfile(schema_file):
        w(f"**Firefox's policy schema `{SCHEMA}` is gone**: check every policy by hand.\n")
        return 1
    problems = []
    try:
        data = json.loads(read(policies_file))
        schema = json.loads(read(schema_file))
    except ValueError as e:
        w(f"**Cannot read the policies or the schema**: {e}\n")
        return 1
    policies = data.get("policies") if isinstance(data, dict) else None
    known = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(policies, dict):
        problems.append('`settings/policies.json` has no "policies" object')
        policies = {}
    if not isinstance(known, dict):
        problems.append("the policy schema has no properties object")
        known = {}
    defs = schema.get("definitions") or {} if isinstance(schema, dict) else {}
    for name, value in policies.items():
        if name not in known:
            problems.append(f"`{name}`: no such policy any more")
        else:
            walk(value, known[name], name, defs, problems)
    if problems:
        w(f"**`settings/policies.json` does not match the new policy schema ({len(problems)})**:\n")
        w("\n".join(f"- {p}" for p in problems) + "\n")
    else:
        w(f"All {len(policies)} policies in `settings/policies.json` match Firefox's policy schema, every key and value.\n")
    return len(problems)


# --- Anchors ------------------------------------------------------------------

def check_anchors(src, glyph, w):
    _, m = search_apply(glyph, r"^\s*anchor='([^']+)'", re.M)
    _, f = search_apply(glyph, r"^mac_fallbacks=\(([^)]*)\)", re.M)
    w("## Anchors\n")
    w("On the tree with all patches applied, as `scripts/apply.sh` finds it.\n")
    if not m or not f or not f.group(1).split():
        w(f"- **FAIL**: could not read the anchor or mac_fallbacks from {APPLY_WHERE}; update scripts/try-checks.py.")
        w("")
        return 1
    anchor, fallbacks = m.group(1), f.group(1).split()
    bad = 0
    manifest = os.path.join(src, "browser", "installer", "package-manifest.in")
    count = 0
    if os.path.isfile(manifest):
        count = sum(1 for line in read(manifest).split("\n") if line == anchor)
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
    bad += check_exe_manifest(src, glyph, w)
    bad += check_installer_pings([os.path.join(src, *d.split("/")) for d in INSTALLER_DIRS], w, src)
    w("")
    return bad


def check_exe_manifest(src, glyph, w):
    """The firefox.exe.manifest lines apply.sh renames: each once, and no other Firefox."""
    lines = []
    for var in ("exe_manifest_name", "exe_manifest_description"):
        _, m = search_apply(glyph, r"^\s*" + var + r"='([^']+)'", re.M)
        if not m:
            w(f"- **FAIL**: could not read `{var}` from {APPLY_WHERE}; update scripts/try-checks.py.")
            return 1
        lines.append(m.group(1))
    path = os.path.join(src, "browser", "app", "firefox.exe.manifest")
    if not os.path.isfile(path):
        w("- **FAIL**: `browser/app/firefox.exe.manifest` is gone; apply.sh makes Glyph's manifest from it.")
        return 1
    text = read(path).split("\n")
    bad = 0
    for line in lines:
        count = sum(1 for l in text if l == line)
        if count == 1:
            w(f"- OK: `browser/app/firefox.exe.manifest` has the line `{line.strip()}` once.")
        else:
            w(f"- **FAIL**: `browser/app/firefox.exe.manifest` has the line `{line.strip()}` {count} times; "
              "apply.sh renames it and needs exactly 1.")
            bad += 1
    others = [l.strip() for l in text if "Firefox" in l and l not in lines]
    if others:
        w(f"- **FAIL**: `browser/app/firefox.exe.manifest` names Firefox in lines apply.sh does not rename: `{others[0]}`.")
        bad += 1
    return bad


# --- Installer pings ----------------------------------------------------------

INSTALLER_DIRS = ("browser/installer/windows", "toolkit/mozapps/installer/windows")
NSIS_SUFFIXES = (".nsi", ".nsh", ".nsi.in", ".nsh.in")
PING_PATTERNS = (
    ("nsJSON::Set /http", re.compile(r"nsJSON\s*::\s*Set\s+/http\b", re.I)),
    ("HttpPostFile::Post", re.compile(r"HttpPostFile\s*::\s*Post\b", re.I)),
    ("TELEMETRY_BASE_URL", re.compile(r"TELEMETRY_BASE_URL", re.I)),
    ("incoming.telemetry.mozilla.org", re.compile(r"incoming\.telemetry\.mozilla\.org", re.I)),
    # The uninstall survey (patches/privacy/uninstaller-no-survey.patch).
    ("URLUninstallSurvey", re.compile(r"URLUninstallSurvey", re.I)),
    ("qsurvey.mozilla.com", re.compile(r"qsurvey\.mozilla\.com", re.I)),
    ("MUI_FINISHPAGE_SHOWREADME", re.compile(r"MUI_FINISHPAGE_SHOWREADME", re.I)),
    ("UN_SURVEY_CHECKBOX_LABEL", re.compile(r"UN_SURVEY_CHECKBOX_LABEL", re.I)),
    ("ShouldOpenSurvey", re.compile(r"ShouldOpenSurvey", re.I)),
    ("microsoft-edge:", re.compile(r"microsoft-edge\s*:", re.I)),
)
# Firefox's registry key and folder (Software\Mozilla\Firefox, %APPDATA%\Mozilla\Firefox):
# the installer must use Glyph's (patches/branding/060-registry-keys-glyph.patch).
FIREFOX_KEY = ("Mozilla\\Firefox", re.compile(r"Mozilla\s*\\+\s*Firefox", re.I))
# Only the stub installer uses these; it is built only for 32-bit Windows
# (browser/moz.configure, requires_stub_installer), and Glyph builds win64.
STUB_ONLY = ("stub.nsi", "stub.nsh", "test_stub.nsi")
INCLUDE = re.compile(r'^\s*!include\s+(?:/\S+\s+)*"?([^"\s]+)', re.I)


def nsis_text(path):
    with open(path, "rb") as f:
        data = f.read()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    return data.decode("utf-8", errors="replace")


def check_installer_pings(dirs, w, base=None):
    """No NSIS source under dirs can send a telemetry ping."""
    bad = 0
    for d in dirs:
        shown = os.path.relpath(d, base).replace(os.sep, "/") if base else d
        files = []
        if os.path.isdir(d):
            for parent, _, names in os.walk(d):
                files += [os.path.join(parent, n) for n in sorted(names) if n.lower().endswith(NSIS_SUFFIXES)]
        if not files:
            w(f"- **FAIL**: `{shown}` has no NSIS sources (*.nsi, *.nsh, *.nsi.in, *.nsh.in) to check for pings.")
            bad += 1
            continue
        hits, firefox, includes = [], [], []
        for path in sorted(files):
            rel = os.path.relpath(path, base if base else d).replace(os.sep, "/")
            stub = os.path.basename(path).lower() in STUB_ONLY
            for number, line in enumerate(nsis_text(path).splitlines(), 1):
                for label, pattern in PING_PATTERNS:
                    if pattern.search(line):
                        hits.append(f"`{rel}:{number}` ({label})")
                if stub:
                    continue
                if FIREFOX_KEY[1].search(line):
                    firefox.append(f"`{rel}:{number}` ({FIREFOX_KEY[0]})")
                m = INCLUDE.match(line)
                if m and m.group(1).replace("\\", "/").split("/")[-1].lower() in STUB_ONLY:
                    includes.append(f"`{rel}:{number}` ({m.group(1)})")
        if hits:
            w(f"- **FAIL**: installer sources in `{shown}` can send a ping or open the survey: " + ", ".join(hits[:10])
              + (f" and {len(hits) - 10} more" if len(hits) > 10 else "") + ".")
            bad += 1
        else:
            w(f"- OK: none of the {len(files)} NSIS sources in `{shown}` contains "
              + ", ".join(label for label, _ in PING_PATTERNS) + ".")
        if firefox:
            w(f"- **FAIL**: installer sources in `{shown}` name Firefox's registry key or folder: " + ", ".join(firefox[:10])
              + (f" and {len(firefox) - 10} more" if len(firefox) > 10 else "") + ".")
            bad += 1
        if includes:
            w(f"- **FAIL**: installer sources in `{shown}` include a stub-only source (" + ", ".join(STUB_ONLY)
              + "), which this check skips: " + ", ".join(includes) + ".")
            bad += 1
        if not firefox and not includes:
            w(f"- OK: no NSIS source in `{shown}` but the stub installer's ({', '.join(STUB_ONLY)}) "
              f"names {FIREFOX_KEY[0]}, and none includes those.")
    return bad


def run(what, src, glyph=ROOT):
    """(failures, markdown) for one check."""
    out = []
    if what == "settings":
        bad = check_prefs(src, glyph, out.append) + check_policies(src, glyph, out.append)
    elif what == "pings":
        out.append("## Installer pings\n")
        bad = check_installer_pings([src], out.append)
        out.append("")
    else:
        bad = check_anchors(src, glyph, out.append)
    return bad, "\n".join(out)


# --- Selftest -----------------------------------------------------------------

GOOD_CFG = """// Glyph autoconfig. Firefox skips this first line.
lockPref("a.locked", false);
defaultPref("b.default", "data:,");  // trailing comment
defaultPref("c.static", 1);
defaultPref("d.else", true);
lockPref("toolkit.telemetry.enabled", false);
defaultPref("browser.newtabpage.activity-stream.telemetry", false);
lockPref("browser.newtabpage.activity-stream.feeds.telemetry", false);
"""
GOOD_APPLY = """mac_fallbacks=(Assets.car dsstore)
  anchor='@RESPATH@/browser/defaults/settings'
  exe_manifest_name='        name="Firefox"'
  exe_manifest_description='<description>Firefox</description>'
    cat > "$src/glyph/glyph-autoconfig.js" <<'EOF'
// Glyph: load glyph.cfg.
pref("general.config.filename", "glyph.cfg");
EOF
"""
MANIFEST = ('<assembly>\n<assemblyIdentity\n        version="1.0.0.0"\n        name="Firefox"\n/>\n'
            '<description>Firefox</description>\n</assembly>\n')
TELEMETRY_NSH = "Function SendTelemetryPing\n  Exch $0\n  Pop $0\nFunctionEnd\n"
NSIS = "browser/installer/windows/nsis/"
GOOD_FILES = {
    "mach": "",
    "moz.build": "",
    "browser/installer/package-manifest.in": "[Default Preferences]\n@RESPATH@/browser/defaults/settings\n",
    "browser/branding/unofficial/Assets.car": "x",
    "browser/branding/unofficial/dsstore": "x",
    "browser/app/firefox.exe.manifest": MANIFEST,
    "browser/installer/windows/nsis/telemetry.nsh": TELEMETRY_NSH,
    "browser/installer/windows/nsis/defines.nsi.in": "# Constants\n!define TELEMETRY_NAMESPACE firefox-installer\n",
    "toolkit/mozapps/installer/windows/nsis/common.nsh": "; https://example.org/ in a comment\n",
    "modules/libpref/init/StaticPrefList.yaml": "# c.static is a pref\n- name: c.static\n  type: int32_t\n  value: 0\n",
    "modules/libpref/init/all.js": ('pref("glob", "/*.example");  // a value that opens no comment\n'
                                    'pref("a.locked", true);\n/* pref("zz", 1); */\n'
                                    '#ifdef MOZ_WIDGET_ANDROID\npref("x.android", 1);\n#else\npref("d.else", false);\n#endif\n'),
    "browser/app/profile/firefox.js": 'pref("b.default",\n     "x");\n',
    "extensions/pref/autoconfig/src/nsReadConfig.cpp": 'GetCharPref("general.config.filename", name);\n',
    "modules/libpref/Preferences.cpp": 'static const char kTelemetryPref[] = "toolkit.telemetry.enabled";\n',
    "browser/extensions/newtab/lib/ActivityStream.sys.mjs": (
        "export const PREFS_CONFIG = new Map([\n  [\n    \"telemetry\",\n    {\n      value: true,\n    },\n  ],\n]);\n"
        "const FEEDS_DATA = [\n  {\n    name: \"telemetry\",\n    value: true,\n  },\n];\n"
        "for (const config of FEEDS_DATA) {\n  const pref = `feeds.${config.name}`;\n  PREFS_CONFIG.set(pref, config);\n}\n"),
    "browser/extensions/newtab/lib/Store.sys.mjs": 'const telemetryKey = "feeds.other";\n',
}
URL_DEFS = {
    "url": {"type": "string", "format": "moz-url"},
    "urlOrEmpty": {"type": "string", "anyOf": [{"format": "moz-url"}, {"maxLength": 0}]},
    "origin": {"type": "string", "format": "moz-url", "pattern": "^([Ff][Ii][Ll][Ee]://.*|[Hh][Tt][Tt][Pp][Ss]?://[^/]+/?)$"},
}
GOOD_SCHEMA = {
    "definitions": URL_DEFS,
    "properties": {
        "3rdparty": {"type": "object", "properties": {"Extensions": {"type": "object", "patternProperties": {
            "^.*$": {"type": ["object", "array"], "contentMediaType": "application/json"}}}}},
        "DisableTelemetry": {"type": "boolean", "x-category": "Misc", "description": "d", "examples": [True]},
        "DisplayBookmarksToolbar": {"anyOf": [{"type": "boolean"}, {"type": "string", "oneOf": [
            {"const": "always", "title": "A"}, {"const": "never", "title": "N"}]}]},
        "PopupBlocking": {"type": "object", "properties": {"Allow": {"type": "array", "items": {"$ref": "#/definitions/origin"}}}},
        "SearchEngines": {"type": "object", "properties": {"Add": {"type": "array", "items": {
            "type": "object", "required": ["Name", "URLTemplate"], "properties": {
                "Name": {"type": "string", "minLength": 1}, "URLTemplate": {"type": "string"}, "IconURL": {"$ref": "#/definitions/urlOrEmpty"}}}}}},
        "FirefoxHome": {"type": "object", "properties": {"SponsoredTopSites": {"type": "boolean"}, "Locked": {"type": "boolean"}}},
        "Cookies": {"type": "object", "properties": {"Behavior": {"type": "string", "enum": ["accept", "reject"]}}},
        "ExtensionSettings": {"type": "object", "properties": {"*": {"type": "object", "properties": {
            "installation_mode": {"type": "string", "oneOf": [{"const": "allowed"}, {"const": "blocked"}]}}}},
            "patternProperties": {"^(?!\\*$).*$": {"type": "object", "properties": {
                "installation_mode": {"type": "string", "oneOf": [{"const": "normal_installed"}, {"const": "blocked"}]}}}}},
    },
}
GOOD_POLICIES = {"policies": {
    "3rdparty": {"Extensions": {"ext@example": {"anything": [1, 2]}}},
    "DisableTelemetry": True,
    "DisplayBookmarksToolbar": "never",
    "PopupBlocking": {"Allow": ["https://example.com"]},
    "SearchEngines": {"Add": [{"Name": "E", "URLTemplate": "https://e.example/?q={searchTerms}", "IconURL": ""}]},
    "FirefoxHome": {"SponsoredTopSites": False, "Locked": True},
    "Cookies": {"Behavior": "reject"},
    "ExtensionSettings": {"*": {"installation_mode": "allowed"}, "ext@example": {"installation_mode": "normal_installed"}},
}}


def _policies(**changes):
    p = json.loads(json.dumps(GOOD_POLICIES))
    p["policies"].update(changes)
    return p


def _schema(edit):
    s = json.loads(json.dumps(GOOD_SCHEMA))
    edit(s)
    return s


# name: (check, files to change in the Firefox tree, files to change in Glyph, expected message or None)
# A value of None deletes the file.
CASES = {
    "good tree: settings": ("settings", {}, {}, None),
    "good tree: anchors": ("anchors", {}, {}, None),
    # Preference names (C).
    "glyph.cfg missing": ("settings", {}, {"settings/glyph.cfg": None}, "settings/glyph.cfg is missing"),
    "single-quoted pref": ("settings", {}, {"settings/glyph.cfg": GOOD_CFG + "lockPref('e.single', true);\n"}, "cannot parse settings/glyph.cfg line 9"),
    "space before the bracket": ("settings", {}, {"settings/glyph.cfg": GOOD_CFG + 'lockPref ("e.space", true);\n'}, "cannot parse settings/glyph.cfg line 9"),
    "block comment in glyph.cfg": ("settings", {}, {"settings/glyph.cfg": GOOD_CFG + "/* lockPref(\"e.block\", true); */\n"}, "cannot parse settings/glyph.cfg line 9"),
    "unparseable apply.sh pref": ("settings", {}, {"scripts/apply.sh": GOOD_APPLY.replace('pref("general', "pref( 'general")}, "cannot parse scripts/apply.sh"),
    # Where a pref is defined (B, and the earlier test-directory fix).
    "default gone, only tests mention it": ("settings", {
        "modules/libpref/init/StaticPrefList.yaml": "- name: other\n",
        "browser/components/x/test/browser_x.js": 'clearUserPref("c.static");\n',
        "testing/profiles/common/user.js": 'user_pref("c.static", 1);\n'}, {}, "Missing from the new source"),
    "default gone, read in code, not allowlisted": ("settings", {
        "modules/libpref/init/StaticPrefList.yaml": "- name: other\n",
        "toolkit/x/X.sys.mjs": 'Services.prefs.getIntPref("c.static");\n'}, {}, "only read in code"),
    "default only in a // comment": ("settings", {
        "browser/app/profile/firefox.js": '// pref("b.default", "x");\n'}, {}, "Missing from the new source"),
    "default only in a /* */ comment": ("settings", {
        "browser/app/profile/firefox.js": '/*\npref("b.default", "x");\n*/\n'}, {}, "Missing from the new source"),
    "only prose in StaticPrefList.yaml": ("settings", {
        "modules/libpref/init/StaticPrefList.yaml": "# c.static used to be here\n"}, {}, "Missing from the new source"),
    "default only for Android": ("settings", {
        "modules/libpref/init/all.js": 'pref("a.locked", true);\n#ifdef MOZ_WIDGET_ANDROID\npref("d.else", false);\n#endif\n'},
        {}, "Only an Android default"),
    "default only in the #else of #ifndef ANDROID": ("settings", {
        "modules/libpref/init/all.js": 'pref("a.locked", true);\n#ifndef MOZ_WIDGET_ANDROID\n#else\npref("d.else", false);\n#endif\n'},
        {}, "Only an Android default"),
    "allowlisted pref only in a comment and a test": ("settings", {
        "modules/libpref/Preferences.cpp": "// toolkit.telemetry.enabled used to be read here\n",
        "toolkit/x/tests/t.js": 'getBoolPref("toolkit.telemetry.enabled");\n'}, {}, "Missing from the new source"),
    "allowlisted pref after a trailing // comment": ("settings", {
        "modules/libpref/Preferences.cpp": 'int x = 1;  // was "toolkit.telemetry.enabled"\n'}, {}, "Missing from the new source"),
    "new tab pref only read outside PREFS_CONFIG": ("settings", {
        "browser/extensions/newtab/lib/ActivityStream.sys.mjs": "export const PREFS_CONFIG = new Map([\n  [\n    \"telemetry\",\n    {},\n  ],\n]);\n",
        "browser/extensions/newtab/lib/Store.sys.mjs": 'const telemetryKey = "feeds.telemetry";\n'}, {}, "Missing from the new source"),
    "new tab pref only as a value inside PREFS_CONFIG": ("settings", {
        "browser/extensions/newtab/lib/ActivityStream.sys.mjs": (
            "export const PREFS_CONFIG = new Map([\n  [\n    \"other\",\n    { value: \"telemetry\" },\n  ],\n]);\n"
            "const FEEDS_DATA = [\n  {\n    name: \"telemetry\",\n  },\n];\n"
            "for (const config of FEEDS_DATA) {\n  const pref = `feeds.${config.name}`;\n  PREFS_CONFIG.set(pref, config);\n}\n")},
        {}, "- `browser.newtabpage.activity-stream.telemetry`\n"),
    # Policies (A, and the earlier sub-key fix).
    "anyOf with no match": ("settings", {}, {"settings/policies.json": _policies(DisplayBookmarksToolbar=5)}, "matches none of the anyOf alternatives"),
    "value outside a const list": ("settings", {}, {"settings/policies.json": _policies(DisplayBookmarksToolbar="sometimes")}, "matches none of the anyOf"),
    "origin that is not one": ("settings", {}, {"settings/policies.json": _policies(PopupBlocking={"Allow": ["not an origin"]})}, "is not a valid moz-url"),
    "URL with the wrong pattern": ("settings", {}, {"settings/policies.json": _policies(PopupBlocking={"Allow": ["https://e.example/path"]})}, "does not match the pattern"),
    "value outside an enum": ("settings", {}, {"settings/policies.json": _policies(Cookies={"Behavior": "sometimes"})}, 'is not one of "accept", "reject"'),
    "empty string under minLength": ("settings", {}, {"settings/policies.json": _policies(SearchEngines={"Add": [{"Name": "", "URLTemplate": "https://e.example/"}]})}, "shorter than 1"),
    "icon neither a URL nor empty": ("settings", {}, {"settings/policies.json": _policies(SearchEngines={"Add": [{"Name": "E", "URLTemplate": "https://e.example/", "IconURL": "icon"}]})}, "matches none of the anyOf"),
    "missing required keys": ("settings", {}, {"settings/policies.json": _policies(SearchEngines={"Add": [{}]})}, "missing required key `Name`"),
    "3rdparty not an object": ("settings", {}, {"settings/policies.json": _policies(**{"3rdparty": "garbage"})}, "`3rdparty`: is str"),
    "sub-key gone from the schema": ("settings", {SCHEMA: _schema(lambda s: s["properties"]["FirefoxHome"]["properties"].pop("SponsoredTopSites"))},
                                     {}, "`FirefoxHome.SponsoredTopSites`: not in the schema"),
    "wrong type": ("settings", {}, {"settings/policies.json": _policies(FirefoxHome={"Locked": "yes"})}, "is str, the schema wants boolean"),
    "enum value gone (pattern properties)": ("settings", {}, {"settings/policies.json": _policies(ExtensionSettings={"ext@example": {"installation_mode": "force"}})},
                                             'is not one of "normal_installed", "blocked"'),
    "policy gone": ("settings", {SCHEMA: _schema(lambda s: s["properties"].pop("DisableTelemetry"))}, {}, "`DisableTelemetry`: no such policy"),
    "schema keyword not understood": ("settings", {SCHEMA: _schema(lambda s: s["properties"]["DisableTelemetry"].update(minimum=1))}, {}, "keyword `minimum` is not understood"),
    "schema format not understood": ("settings", {SCHEMA: _schema(lambda s: s["definitions"]["origin"].update(format="uri"))}, {}, "format `uri` is not understood"),
    "schema type not understood": ("settings", {SCHEMA: _schema(lambda s: s["properties"]["DisableTelemetry"].update(type="JSON"))}, {}, "type JSON is not understood"),
    "dangling $ref": ("settings", {SCHEMA: _schema(lambda s: s["definitions"].pop("origin"))}, {}, "does not resolve"),
    "schema gone": ("settings", {SCHEMA: None}, {}, "policy schema"),
    "policies.json without policies": ("settings", {}, {"settings/policies.json": {"policy": {}}}, 'has no "policies" object'),
    # Anchors.
    "anchor line gone": ("anchors", {"browser/installer/package-manifest.in": "[Default Preferences]\n"}, {}, "0 times"),
    "anchor line twice": ("anchors", {"browser/installer/package-manifest.in": "@RESPATH@/browser/defaults/settings\n" * 2}, {}, "2 times"),
    "anchor line indented": ("anchors", {"browser/installer/package-manifest.in": "  @RESPATH@/browser/defaults/settings\n"}, {}, "0 times"),
    "Mac fallback gone": ("anchors", {"browser/branding/unofficial/dsstore": None}, {}, "`browser/branding/unofficial/dsstore` is gone"),
    "no root moz.build": ("anchors", {"moz.build": None}, {}, "root `moz.build`"),
    "manifest name line indented differently": ("anchors", {
        "browser/app/firefox.exe.manifest": MANIFEST.replace('        name="Firefox"', '  name="Firefox"')},
        {}, 'has the line `name="Firefox"` 0 times'),
    "manifest description twice": ("anchors", {
        "browser/app/firefox.exe.manifest": MANIFEST + "<description>Firefox</description>\n"},
        {}, "`<description>Firefox</description>` 2 times"),
    "manifest names Firefox elsewhere": ("anchors", {
        "browser/app/firefox.exe.manifest": MANIFEST.replace("</assembly>", "<!-- Firefox -->\n</assembly>")},
        {}, "lines apply.sh does not rename"),
    "manifest gone": ("anchors", {"browser/app/firefox.exe.manifest": None}, {}, "`browser/app/firefox.exe.manifest` is gone"),
    "apply.sh without the manifest lines": ("anchors", {}, {
        "scripts/apply.sh": GOOD_APPLY.replace("exe_manifest_name=", "name=")}, "could not read `exe_manifest_name`"),
    # Installer pings (anchors scans the source's installer folders).
    "install ping still sent": ("anchors", {NSIS + "telemetry.nsh": TELEMETRY_NSH.replace(
        "  Exch $0\n", "  nsJSON::Set /http ping\n  Exch $0\n")}, {}, "`browser/installer/windows/nsis/telemetry.nsh:2` (nsJSON::Set /http)"),
    "install ping, other case and spacing": ("anchors", {NSIS + "telemetry.nsh": TELEMETRY_NSH + "  nsjson::set  /HTTP ping\n"},
        {}, "(nsJSON::Set /http)"),
    "install ping only in a comment": ("anchors", {NSIS + "telemetry.nsh": TELEMETRY_NSH + "; nsJSON::Set /http ping\n"},
        {}, "(nsJSON::Set /http)"),
    "base URL still defined": ("anchors", {NSIS + "defines.nsi.in": "!define TELEMETRY_BASE_URL https://example.org/submit\n"},
        {}, "`browser/installer/windows/nsis/defines.nsi.in:1` (TELEMETRY_BASE_URL)"),
    "uninstall ping still posted": ("anchors", {NSIS + "uninstaller.nsi": 'HttpPostFile::Post $6 "" $5\n'},
        {}, "(HttpPostFile::Post)"),
    "endpoint host written out": ("anchors", {"toolkit/mozapps/installer/windows/nsis/common.nsh": "StrCpy $0 https://incoming.telemetry.mozilla.org/x\n"},
        {}, "(incoming.telemetry.mozilla.org)"),
    "ping in a UTF-16 locale file": ("anchors", {NSIS + "baseLocale.nsh": "\ufeffnsJSON::Set /http ping\n".encode("utf-16-le")},
        {}, "baseLocale.nsh:1` (nsJSON::Set /http)"),
    "installer folder gone": ("anchors", {"toolkit/mozapps/installer/windows/nsis/common.nsh": None},
        {}, "`toolkit/mozapps/installer/windows` has no NSIS sources"),
    "pings: folder without NSIS sources": ("pings", {NSIS + "telemetry.nsh": None, NSIS + "defines.nsi.in": None,
        "toolkit/mozapps/installer/windows/nsis/common.nsh": None}, {}, "has no NSIS sources"),
    "pings: staged defines.nsi with the URL": ("pings", {"defines.nsi": "!define TELEMETRY_BASE_URL https://example.org/\n"},
        {}, "`defines.nsi:1` (TELEMETRY_BASE_URL)"),
    "pings: clean folder": ("pings", {}, {}, None),
    "survey URL defined": ("anchors", {NSIS + "uninstaller.nsi": '!define URLUninstallSurvey "https://example.org/s"\n'},
        {}, "`browser/installer/windows/nsis/uninstaller.nsi:1` (URLUninstallSurvey)"),
    "survey host under another name": ("anchors", {NSIS + "uninstaller.nsi": '!define SurveyURL "https://QSURVEY.mozilla.com/s3/x"\n'},
        {}, "(qsurvey.mozilla.com)"),
    "survey checkbox on the finish page": ("anchors", {NSIS + "uninstaller.nsi": "!define  MUI_FINISHPAGE_SHOWREADME\n"},
        {}, "(MUI_FINISHPAGE_SHOWREADME)"),
    "survey label in a staged UTF-16 locale file": ("pings", {"custom.nsh": "\ufeffLangString UN_SURVEY_CHECKBOX_LABEL 0 \"Tell\"\r\n".encode("utf-16-le")},
        {}, "`custom.nsh:1` (UN_SURVEY_CHECKBOX_LABEL)"),
    "survey flag still read": ("anchors", {NSIS + "uninstaller.nsi": '${If} $ShouldOpenSurvey == "1"\n'},
        {}, "(ShouldOpenSurvey)"),
    "Edge launch": ("anchors", {NSIS + "uninstaller.nsi": 'ExecInExplorer::Exec "microsoft-edge :$R1"\n'},
        {}, "(microsoft-edge:)"),
    # Firefox's registry key and folder (patches/branding/060-registry-keys-glyph.patch).
    "Firefox profile folder in common.nsh": ("anchors", {"toolkit/mozapps/installer/windows/nsis/common.nsh":
        '${If} ${FileExists} "$APPDATA\\Mozilla\\Firefox\\installs.ini"\n'},
        {}, "`toolkit/mozapps/installer/windows/nsis/common.nsh:1` (Mozilla\\Firefox)"),
    "Firefox key, other case and doubled backslashes": ("pings", {"shared.nsh": 'WriteRegStr HKCU "software\\\\MOZILLA\\\\firefox" x y\n'},
        {}, "`shared.nsh:1` (Mozilla\\Firefox)"),
    "Firefox key only in a comment": ("anchors", {NSIS + "uninstaller.nsi": "; ex: Software\\Mozilla\\Firefox\\TaskBarIDs\n"},
        {}, "`browser/installer/windows/nsis/uninstaller.nsi:1` (Mozilla\\Firefox)"),
    "Firefox key in a staged UTF-16 file": ("pings", {"defines.nsi": "﻿!define K \"Software\\Mozilla\\Firefox\\Launcher\"\r\n".encode("utf-16-le")},
        {}, "`defines.nsi:1` (Mozilla\\Firefox)"),
    "Firefox folder only in the stub installer": ("anchors", {NSIS + "stub.nsh": 'ReadINIStr $1 "$APPDATA\\Mozilla\\Firefox\\profiles.ini" a b\n',
        NSIS + "test_stub.nsi": 'CreateDirectory "$0\\Mozilla\\Firefox"\n', NSIS + "stub.nsi": '!include "stub.nsh"\n'}, {}, None),
    "full installer includes a stub-only source": ("anchors", {NSIS + "installer.nsi": '!include "stub.nsh"\n'},
        {}, "include a stub-only source"),
    "full installer includes a stub-only source by path": ("pings", {"installer.nsi": "  !include /NONFATAL nsis\\Test_Stub.nsi\n"},
        {}, "(nsis\\Test_Stub.nsi)"),
    "apply.sh without an anchor":("anchors", {}, {"scripts/apply.sh": GOOD_APPLY.replace("anchor=", "anchr=")}, "could not read the anchor"),
    # The values may sit in apply.sh's stages, scripts/apply.d/*.sh.
    "values in a stage": ("anchors", {}, {"scripts/apply.sh": "", "scripts/apply.d/40-x.sh": GOOD_APPLY}, None),
    "prefs in a stage": ("settings", {}, {"scripts/apply.sh": "", "scripts/apply.d/60-x.sh": GOOD_APPLY}, None),
    "unparseable stage pref": ("settings", {}, {"scripts/apply.sh": "", "scripts/apply.d/60-x.sh": GOOD_APPLY.replace(
        'pref("general', "pref( 'general")}, "cannot parse scripts/apply.d/60-x.sh"),
    "a stage that is not .sh": ("anchors", {}, {"scripts/apply.sh": "", "scripts/apply.d/40-x.txt": GOOD_APPLY},
                                "could not read the anchor"),
}


def write_tree(base, files):
    for rel, content in files.items():
        path = os.path.join(base, *rel.split("/"))
        if content is None:
            if os.path.exists(path):
                os.remove(path)
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if isinstance(content, bytes):
            with open(path, "wb") as f:
                f.write(content)
            continue
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(content if isinstance(content, str) else json.dumps(content))


def selftest():
    failures = []
    # The repository's own settings must parse.
    problems = []
    pref_names(ROOT, problems)
    failures += [f"selftest: the repository's settings: {p}" for p in problems]
    # And the values the anchors check reads must be where it looks.
    for what, pattern in (("the anchor", r"^\s*anchor='([^']+)'"), ("mac_fallbacks", r"^mac_fallbacks=\(([^)]*)\)"),
                          ("exe_manifest_name", r"^\s*exe_manifest_name='([^']+)'"),
                          ("exe_manifest_description", r"^\s*exe_manifest_description='([^']+)'")):
        if search_apply(ROOT, pattern, re.M)[1] is None:
            failures.append(f"selftest: the repository's {APPLY_WHERE} has no {what} for the anchors check")
    for name, (what, src_files, glyph_files, expected) in CASES.items():
        tmp = tempfile.mkdtemp(prefix="glyph-try-checks-")
        try:
            src, glyph = os.path.join(tmp, "src"), os.path.join(tmp, "glyph")
            write_tree(src, {**GOOD_FILES, SCHEMA: GOOD_SCHEMA})
            write_tree(src, src_files)
            write_tree(glyph, {"settings/glyph.cfg": GOOD_CFG, "settings/policies.json": GOOD_POLICIES, "scripts/apply.sh": GOOD_APPLY})
            write_tree(glyph, glyph_files)
            try:
                bad, md = run(what, src, glyph)
            except Exception as e:  # a crash is a failed case, not a pass
                failures.append(f"selftest: {name}: crashed: {e!r}")
                continue
            if expected is None and bad:
                failures.append(f"selftest: {name}: expected no problems, got: " + " | ".join(
                    l for l in md.splitlines() if l.startswith(("- **", "- `", "**"))))
            elif expected is not None and (not bad or expected not in md):
                failures.append(f"selftest: {name}: expected a failure containing '{expected}', got "
                                + ("a pass" if not bad else "other problems: " + " | ".join(
                                    l for l in md.splitlines() if l.startswith(("- **", "- `", "- ", "**")))))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return failures


def main():
    if len(sys.argv) == 2 and sys.argv[1] == "selftest":
        failures = selftest()
        for f in failures:
            print(f)
        if not failures:
            print(f"selftest: all {len(CASES)} cases behave")
        sys.exit(1 if failures else 0)
    if len(sys.argv) >= 3 and sys.argv[1] == "pings":
        out = ["## Installer pings\n"]
        bad = check_installer_pings(sys.argv[2:], out.append)
        print("\n".join(out))
        sys.exit(1 if bad else 0)
    if len(sys.argv) != 3 or sys.argv[1] not in ("settings", "anchors"):
        sys.stderr.write(__doc__.split("\n\n")[1] + "\n")
        sys.exit(2)
    bad, md = run(sys.argv[1], sys.argv[2])
    print(md)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()

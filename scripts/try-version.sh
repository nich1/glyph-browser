#!/usr/bin/env bash
# Try Glyph's patch set against another Firefox release, without building.
#
#   scripts/try-version.sh <firefox-version> [--work DIR] [--report FILE]
#
# In a scratch directory (never ./firefox-src), downloads and verifies the
# release's source with scripts/fetch.sh, then checks every step of
# scripts/apply.sh against it:
#
#   - each patches/**/*.patch, in apply.sh's order, alone against the
#     untouched source and then cumulatively, as apply.sh would apply them;
#     a patch that applies only at an offset is noted, one that git apply
#     rejects is retried with `patch --dry-run` to tell "applies with fuzz"
#     from "fails", and each failing hunk is quoted;
#   - scripts/apply-fixups.py on the patched tree;
#   - the anchors apply.sh relies on: the package-manifest.in line, the
#     unofficial branding's Mac files, the root moz.build;
#   - every preference in settings/glyph.cfg (and the general.config.* ones
#     apply.sh writes) still appears in the new source, and every top-level
#     policy in settings/policies.json is still in Firefox's policy schema.
#
# Writes a Markdown report (default <work>/report-<version>.md) and prints it.
#
# Exit codes:
#   0  everything applies; the report may still note offsets
#   1  something fails: a patch, a fix-up, an anchor, a preference or a policy
#   2  usage error, or the source could not be fetched and verified
#
# --work DIR (or GLYPH_TRY_WORK) is the scratch directory; the default is
# ${RUNNER_TEMP:-${TMPDIR:-/tmp}}/glyph-try. The tarball is kept in
# DIR/downloads between runs; the source is unpacked fresh into
# DIR/firefox-<version>. Needs curl, gpg, tar, git, patch, grep, python3 and
# about 6 GB of disk per version.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

usage() {
  sed -n '3,4p' "$0" | sed 's/^# \{0,1\}//' >&2
  exit 2
}
die() { echo "try-version.sh: $*" >&2; exit 2; }

version=""
work="${GLYPH_TRY_WORK:-${RUNNER_TEMP:-${TMPDIR:-/tmp}}/glyph-try}"
report=""
while (($#)); do
  case "$1" in
    --work) [[ $# -ge 2 ]] || usage; work="$2"; shift 2 ;;
    --report) [[ $# -ge 2 ]] || usage; report="$2"; shift 2 ;;
    -h|--help) usage ;;
    -*) usage ;;
    *) [[ -z "$version" ]] || usage; version="$1"; shift ;;
  esac
done
[[ -n "$version" ]] || usage
[[ "$version" =~ ^[0-9]+\.[0-9]+(\.[0-9]+)?$ ]] || die "not a Firefox release version: '$version'"

for tool in curl gpg tar git patch grep; do
  command -v "$tool" > /dev/null || die "$tool is required"
done
# On Windows, python3 can be a Store placeholder that does not run.
py=""
for cand in python3 python; do
  if command -v "$cand" > /dev/null && "$cand" -c 'import sys; sys.exit(sys.version_info[0] != 3)' > /dev/null 2>&1; then
    py="$cand"; break
  fi
done
[[ -n "$py" ]] || die "python3 is required"

mkdir -p "$work"
work="$(cd "$work" && pwd)"
src="$work/firefox-$version"
[[ "$src" != "$root/firefox-src" ]] || die "refusing to use ./firefox-src"
report="${report:-$work/report-$version.md}"
logs="$work/logs-$version"
rm -rf "$logs"
mkdir -p "$logs"
pinned="$(tr -d '[:space:]' < version)"

# --- Fetch and verify, the same way the build does --------------------------

echo "Fetching Firefox $version into $src"
if ! GLYPH_FETCH_VERSION="$version" GLYPH_FETCH_DOWNLOADS="$work/downloads" GLYPH_FETCH_DEST="$src" \
     scripts/fetch.sh > "$logs/fetch.log" 2>&1; then
  cat "$logs/fetch.log" >&2
  die "could not fetch and verify Firefox $version"
fi
[[ -f "$src/mach" ]] || die "$src has no mach after unpacking"

# git apply must treat the scratch tree as a plain directory, as apply.sh does.
export GIT_CEILING_DIRECTORIES="$work"
gitapply() { (cd "$src" && git -c core.autocrlf=false apply -p1 "$@"); }

patches=()
if [[ -d patches ]]; then
  while IFS= read -r -d '' p; do
    patches+=("$p")
  done < <(find patches -type f -name '*.patch' -print0 | LC_ALL=C sort -z)
fi

failures=0
offsets=0
declare -A alone=() inorder=() notes=()

# Prints the hunk of $1 that git reported as failing (file $2, old line $3).
quote_hunk() {
  "$py" -I - "$@" <<'PY'
import re, sys
patch, path, line = sys.argv[1], sys.argv[2], sys.argv[3]
text = open(patch, encoding="utf-8").read()
out, cur, keep = [], None, False
for l in text.splitlines():
    if l.startswith("diff --git "):
        cur = None; keep = False; continue
    m = re.match(r"^\+\+\+ b/(\S+)", l)
    if m:
        cur = m.group(1); continue
    m = re.match(r"^@@ -(\d+)", l)
    if m:
        keep = cur == path and (line == "" or m.group(1) == line)
    elif not re.match(r"^[ +\-\\]", l):
        keep = False
    if keep:
        out.append(l)
print("\n".join(out) if out else "(hunk not found in the patch)")
PY
}

# --- 1. Each patch alone, against the untouched source -----------------------

for p in ${patches[@]+"${patches[@]}"}; do
  log="$logs/$(echo "$p" | tr '/' '_').alone"
  if gitapply --check -v "$root/$p" > "$log" 2>&1; then
    if grep -q 'offset' "$log"; then
      alone[$p]="applies, with offset"
      offsets=$((offsets + 1))
      notes[$p]="$(grep -o 'Hunk #[0-9]* succeeded at [0-9]* (offset [-0-9]* lines\{0,1\})' "$log" | paste -sd ';' - | sed 's/;/; /g')"
    else
      alone[$p]="applies cleanly"
    fi
    continue
  fi
  failures=$((failures + 1))
  # git apply never fuzzes; GNU patch tells whether fuzz would carry it.
  (cd "$src" && patch -p1 -N --dry-run -F3 -i "$root/$p") > "$log.patch" 2>&1 || true
  if grep -q 'FAILED\|can.t find file\|Reversed (or previously applied)' "$log.patch"; then
    alone[$p]="**fails**"
  else
    alone[$p]="**applies only with fuzz** (git apply rejects it)"
  fi
done

# --- 2. Preferences and policies, in the untouched source -------------------

prefs="$logs/prefs.txt"
{
  grep -oE '(lockPref|defaultPref|pref|clearPref|unlockPref)\("[^"]+"' settings/glyph.cfg 2> /dev/null || true
  # The prefs apply.sh writes into glyph-autoconfig.js.
  grep -oE '^pref\("[^"]+"' scripts/apply.sh || true
} | sed -E 's/^[A-Za-z]+\("//; s/"$//' | LC_ALL=C sort -u > "$prefs"
# Every line of the source naming one of them; the Python below checks the
# exact name (grep -F would also match a longer pref with the same prefix).
(cd "$src" && grep -rIF --exclude-dir=.git --exclude-dir='obj-*' -f "$prefs" . 2> /dev/null || true) > "$logs/pref-hits.txt"
# New tab prefs are defined in its PREFS_CONFIG without the
# "browser.newtabpage.activity-stream." prefix; look for the quoted rest there.
newtab_prefix='browser.newtabpage.activity-stream.'
while IFS= read -r name; do
  if [[ "$name" == "$newtab_prefix"* ]]; then printf '"%s"\n' "${name#"$newtab_prefix"}"; fi
done < "$prefs" > "$logs/newtab-prefs.txt" || true
(cd "$src" && for d in browser/extensions/newtab browser/components/newtab; do
   [[ -d "$d" && -s "$logs/newtab-prefs.txt" ]] && grep -rIF --include='*.mjs' --include='*.js' -f "$logs/newtab-prefs.txt" "$d"
 done 2> /dev/null || true) >> "$logs/pref-hits.txt"

settings_md="$logs/settings.md"
if ! "$py" -I - "$prefs" "$logs/pref-hits.txt" "$root/settings/policies.json" \
     "$src/browser/components/enterprisepolicies/schemas/policies-schema.json" > "$settings_md" <<'PY'
import json, os, re, sys
prefs_file, hits_file, policies_file, schema_file = sys.argv[1:5]
names = [l.strip() for l in open(prefs_file, encoding="utf-8") if l.strip()]
# Files that give a preference its default value.
DEFS = re.compile(r"^(modules/libpref/init/|browser/app/profile/|.*/pref/[^/]*\.js$|.*/defaults/preferences/[^/]*\.js$)")
# New tab prefs: "browser.newtabpage.activity-stream." + a name in the new
# tab's PREFS_CONFIG (lib/ActivityStream.sys.mjs).
NEWTAB = "browser.newtabpage.activity-stream."
NEWTAB_DEFS = re.compile(r"^browser/(extensions|components)/newtab/lib/[^/]*\.m?js$")
defined, referenced = {n: set() for n in names}, {n: set() for n in names}
pats = {n: re.compile(r"(?<![\w.\-])" + re.escape(n) + r"(?![\w.\-])") for n in names}
with open(hits_file, encoding="utf-8", errors="replace") as f:
    for line in f:
        path, _, text = line.partition(":")
        path = path[2:] if path.startswith("./") else path
        for n in names:
            if n in text and pats[n].search(text):
                (defined if DEFS.match(path) else referenced)[n].add(path)
            elif n.startswith(NEWTAB) and NEWTAB_DEFS.match(path) and f'"{n[len(NEWTAB):]}"' in text:
                defined[n].add(path)
missing = [n for n in names if not defined[n] and not referenced[n]]
refonly = [n for n in names if not defined[n] and referenced[n]]
out = []
w = out.append
w("## Preferences\n")
w(f"{len(names)} preference names from `settings/glyph.cfg` and the `general.config.*` lines of `scripts/apply.sh`, "
  "searched for as whole names in the new source (before any patch).\n")
if missing:
    w(f"**Missing from the new source ({len(missing)})**: setting them now does nothing.\n")
    for n in missing:
        w(f"- `{n}`")
    w("")
else:
    w("All of them still appear in the new source.\n")
if refonly:
    w(f"Read in code but with no default in a prefs file ({len(refonly)}); check they are still used:\n")
    for n in refonly:
        ex = sorted(referenced[n])
        w(f"- `{n}`: {', '.join('`'+p+'`' for p in ex[:3])}{' and %d more' % (len(ex)-3) if len(ex) > 3 else ''}")
    w("")
w("<details><summary>Where each preference is defined</summary>\n")
w("| Preference | Defined in (a default-prefs file; for new tab prefs, the new tab's lib/) |")
w("|---|---|")
for n in names:
    d = sorted(defined[n])
    where = ", ".join(f"`{p}`" for p in d[:3]) if d else ("(referenced only)" if referenced[n] else "**missing**")
    w(f"| `{n}` | {where} |")
w("\n</details>\n")
bad = len(missing)

w("## Policies\n")
if not os.path.isfile(policies_file):
    w("No `settings/policies.json`.\n")
elif not os.path.isfile(schema_file):
    w("**Firefox's policy schema `browser/components/enterprisepolicies/schemas/policies-schema.json` is gone**: check every policy by hand.\n")
    bad += 1
else:
    used = sorted(json.load(open(policies_file, encoding="utf-8"))["policies"])
    known = json.load(open(schema_file, encoding="utf-8")).get("properties", {})
    gone = [p for p in used if p not in known]
    if gone:
        w(f"**Not in the new policy schema ({len(gone)})**: " + ", ".join(f"`{p}`" for p in gone) + "\n")
        bad += len(gone)
    else:
        w(f"All {len(used)} top-level policies in `settings/policies.json` are still in Firefox's policy schema.\n")
print("\n".join(out))
sys.exit(1 if bad else 0)
PY
then
  failures=$((failures + 1))
fi

# --- 3. The other anchors apply.sh relies on --------------------------------

anchors_md="$logs/anchors.md"
: > "$anchors_md"
anchor='@RESPATH@/browser/defaults/settings'
count="$(grep -cxF "$anchor" "$src/browser/installer/package-manifest.in" 2> /dev/null || true)"
if [[ "$count" == 1 ]]; then
  echo "- OK: \`browser/installer/package-manifest.in\` has the line \`$anchor\` once." >> "$anchors_md"
else
  echo "- **FAIL**: \`browser/installer/package-manifest.in\` has the line \`$anchor\` ${count:-0} times, apply.sh needs exactly 1." >> "$anchors_md"
  failures=$((failures + 1))
fi
for f in Assets.car dsstore; do
  if [[ -f "$src/browser/branding/unofficial/$f" ]]; then
    echo "- OK: \`browser/branding/unofficial/$f\` exists (Mac branding fallback)." >> "$anchors_md"
  else
    echo "- **FAIL**: \`browser/branding/unofficial/$f\` is gone; apply.sh copies it when \`branding/glyph/\` has none." >> "$anchors_md"
    failures=$((failures + 1))
  fi
done
if [[ -f "$src/moz.build" && ! -e "$src/glyph" && ! -e "$src/browser/branding/glyph" ]]; then
  echo "- OK: root \`moz.build\` exists, and neither \`glyph/\` nor \`browser/branding/glyph/\` does." >> "$anchors_md"
else
  echo "- **FAIL**: apply.sh needs a root \`moz.build\` and no existing \`glyph/\` or \`browser/branding/glyph/\`." >> "$anchors_md"
  failures=$((failures + 1))
fi

# --- 4. All patches in order, as apply.sh applies them, then the fix-ups ----

applied=()
for p in ${patches[@]+"${patches[@]}"}; do
  log="$logs/$(echo "$p" | tr '/' '_').inorder"
  if gitapply --check "$root/$p" > "$log" 2>&1 && gitapply "$root/$p" >> "$log" 2>&1; then
    inorder[$p]="applies"
    applied+=("$p")
  else
    inorder[$p]="**fails**"
    [[ "${alone[$p]}" == "**"* ]] || failures=$((failures + 1))
  fi
done
if "$py" scripts/apply-fixups.py "$src" ${applied[@]+"${applied[@]}"} > "$logs/fixups.log" 2>&1; then
  fixups="OK"
else
  fixups="FAIL"
  failures=$((failures + 1))
fi

# --- Report -----------------------------------------------------------------

n_clean=0 n_offset=0 n_fail=0
for p in ${patches[@]+"${patches[@]}"}; do
  case "${alone[$p]}" in
    "applies cleanly") n_clean=$((n_clean + 1)) ;;
    "applies, with offset") n_offset=$((n_offset + 1)) ;;
    *) n_fail=$((n_fail + 1)) ;;
  esac
done
if ((failures)); then verdict="FAIL"; else verdict="PASS"; fi

{
  echo "# Glyph patch trial: Firefox $version"
  echo ""
  echo "**$verdict**: of ${#patches[@]} patches, $n_clean apply cleanly, $n_offset with an offset, $n_fail fail."
  echo "Glyph is pinned to Firefox $pinned. Source: \`firefox-$version.source.tar.xz\`, signature verified against \`keys/\`."
  echo ""
  echo "## Patches"
  echo ""
  echo "In \`scripts/apply.sh\`'s order. \"Alone\" is against the untouched source; \"in order\" is after the patches above it."
  echo ""
  echo "| # | Patch | Alone | In order | Notes |"
  echo "|---|---|---|---|---|"
  i=0
  for p in ${patches[@]+"${patches[@]}"}; do
    i=$((i + 1))
    echo "| $i | \`$p\` | ${alone[$p]} | ${inorder[$p]} | ${notes[$p]:-} |"
  done
  echo ""
  for p in ${patches[@]+"${patches[@]}"}; do
    [[ "${alone[$p]}" == "**"* || "${inorder[$p]}" == "**"* ]] || continue
    log="$logs/$(echo "$p" | tr '/' '_').alone"
    echo "### \`$p\`"
    echo ""
    echo "git apply:"
    echo ""
    echo '```'
    if [[ "${alone[$p]}" == "**"* ]]; then grep -v '^Checking patch' "$log" || true; else grep -v '^Checking patch' "${log%.alone}.inorder" || true; fi
    echo '```'
    if [[ -f "$log.patch" ]]; then
      echo ""
      echo "patch --dry-run -F3:"
      echo ""
      echo '```'
      cat "$log.patch"
      echo '```'
    fi
    # Quote each hunk git reported as failing.
    while IFS= read -r loc; do
      file="${loc%:*}"; line="${loc##*:}"
      echo ""
      echo "Failing hunk in \`$file\` (line $line of the old file):"
      echo ""
      echo '```diff'
      quote_hunk "$root/$p" "$file" "$line"
      echo '```'
    done < <(sed -n 's/^error: patch failed: //p' "$log" | sort -u)
    echo ""
  done
  echo "## Fix-ups"
  echo ""
  echo "\`scripts/apply-fixups.py\` on the patched tree: $fixups"
  echo ""
  echo '```'
  cat "$logs/fixups.log"
  echo '```'
  echo ""
  echo "## Anchors"
  echo ""
  cat "$anchors_md"
  echo ""
  cat "$settings_md"
  echo "---"
  echo "Made by \`scripts/try-version.sh $version\`. It does not build; a release still needs the full build and smoke test."
} > "$report"

cat "$report"
echo ""
echo "Report: $report"
echo "Verdict: $verdict"
((failures == 0)) || exit 1

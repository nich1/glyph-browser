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
#   - on that patched tree, the anchors apply.sh relies on: the
#     package-manifest.in line, the unofficial branding's Mac files, the root
#     moz.build (scripts/try-checks.py anchors);
#   - in the untouched source, every preference in settings/glyph.cfg (and
#     the general.config.* ones apply.sh writes) still has a default, and
#     every key and value in settings/policies.json still matches Firefox's
#     policy schema (scripts/try-checks.py settings).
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

settings_md="$logs/settings.md"
if ! "$py" -I scripts/try-checks.py settings "$src" > "$settings_md" 2> "$logs/settings.err"; then
  failures=$((failures + 1))
  if [[ ! -s "$settings_md" ]]; then
    { echo "## Preferences and policies"; echo ""; echo "**FAIL**: scripts/try-checks.py stopped:"; echo ""
      echo '```'; cat "$logs/settings.err"; echo '```'; echo ""; } > "$settings_md"
  fi
fi

# --- 3. All patches in order, as apply.sh applies them, then the fix-ups ----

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

# --- 4. The anchors apply.sh relies on, on the patched tree as it sees it ---

anchors_md="$logs/anchors.md"
if ! "$py" -I scripts/try-checks.py anchors "$src" > "$anchors_md" 2> "$logs/anchors.err"; then
  failures=$((failures + 1))
  if [[ ! -s "$anchors_md" ]]; then
    { echo "## Anchors"; echo ""; echo "**FAIL**: scripts/try-checks.py stopped:"; echo ""
      echo '```'; cat "$logs/anchors.err"; echo '```'; echo ""; } > "$anchors_md"
  fi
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
  cat "$anchors_md"
  cat "$settings_md"
  echo "---"
  echo "Made by \`scripts/try-version.sh $version\`. It does not build; a release still needs the full build and smoke test."
} > "$report"

cat "$report"
echo ""
echo "Report: $report"
echo "Verdict: $verdict"
((failures == 0)) || exit 1

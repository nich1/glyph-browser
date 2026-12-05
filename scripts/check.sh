#!/usr/bin/env bash
# The one verification command for Glyph. Fast repository checks that need no
# Firefox build: run it before every commit and pull request.
#
#   scripts/check.sh
#
# Prints one PASS, FAIL or SKIP line per check, then a verdict line.
# Exits 0 when nothing failed, 1 otherwise. Runs on Linux and in Git Bash.
# A check whose tool is missing prints SKIP; set GLYPH_CHECK_STRICT=1 to make
# that a failure instead.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

failures=0
pass() { echo "PASS  $1"; }
fail() { echo "FAIL  $1"; shift; for line in "$@"; do echo "      $line"; done; failures=$((failures + 1)); }
# With GLYPH_CHECK_STRICT set (CI sets it), a check that cannot run fails.
skip() {
  if [[ -n "${GLYPH_CHECK_STRICT:-}" ]]; then fail "$1" "cannot run, and GLYPH_CHECK_STRICT is set"; else echo "SKIP  $1"; fi
}

# Files git would commit: tracked plus untracked, minus what .gitignore excludes.
repo_files() { git ls-files -z --cached --others --exclude-standard; }

# A Python that really runs. On Windows, python3 can be a Store placeholder.
python=""
for candidate in python3 python; do
  if command -v "$candidate" > /dev/null 2>&1 && "$candidate" -c 'import sys' > /dev/null 2>&1; then
    python="$candidate"
    break
  fi
done

# 1. Workflows parse as YAML.
check_workflows() {
  local name="workflows parse as YAML"
  if [[ -z "$python" ]]; then
    skip "$name: no working python3 or python found"
    return
  fi
  if ! "$python" -c 'import yaml' > /dev/null 2>&1; then
    skip "$name: PyYAML is not installed (pip install pyyaml)"
    return
  fi
  local out workflows
  shopt -s nullglob
  workflows=(.github/workflows/*.yml .github/workflows/*.yaml)
  shopt -u nullglob
  if ((${#workflows[@]} == 0)); then
    fail "$name" "no workflow files in .github/workflows/"
    return
  fi
  if out="$("$python" - "${workflows[@]}" 2>&1 <<'PY'
import sys, yaml
bad = []
for path in sys.argv[1:]:
    try:
        with open(path, encoding="utf-8") as f:
            yaml.safe_load(f)
    except Exception as e:
        bad.append(f"{path}: {str(e).splitlines()[0]}")
print("\n".join(bad))
sys.exit(1 if bad else 0)
PY
)"; then
    pass "$name"
  else
    local lines=()
    mapfile -t lines <<<"$out"
    fail "$name" "${lines[@]}"
  fi
}

# 2. Shell scripts have valid syntax.
check_scripts() {
  local name="bash -n on scripts/*.sh" bad=() f err
  for f in scripts/*.sh; do
    if ! err="$(bash -n "$f" 2>&1)"; then
      bad+=("$f: ${err%%$'\n'*}")
    fi
  done
  if ((${#bad[@]})); then fail "$name" "${bad[@]}"; else pass "$name"; fi
}

# 3. version holds one Firefox release version.
check_version() {
  local name="version is a single Firefox release version"
  if [[ ! -f version ]]; then
    fail "$name" "the version file is missing"
    return
  fi
  # fetch.sh reads the file with whitespace stripped, so judge the same text.
  local v nonempty
  v="$(tr -d '[:space:]' < version)"
  nonempty="$(grep -c . version || true)"
  if [[ "$nonempty" == 1 ]] && grep -qxE '[0-9]+\.[0-9]+(\.[0-9]+)?' <<<"$v"; then
    pass "$name ($v)"
  else
    fail "$name" "version must be one line like 161.0.1, found: $(head -c 80 version | tr '\n' '|')"
  fi
}

# 4. The committed key has the fingerprint scripts/fetch.sh expects.
check_key() {
  local name="keys/ key matches the fingerprint in scripts/fetch.sh"
  local expected actual home
  expected="$(sed -nE 's/^expected_fpr="([0-9A-F]{40})"$/\1/p' scripts/fetch.sh 2>/dev/null || true)"
  if [[ -z "$expected" ]]; then
    fail "$name" "no expected_fpr=\"<40 hex digits>\" line in scripts/fetch.sh"
    return
  fi
  if ! command -v gpg > /dev/null 2>&1; then
    skip "$name: gpg is not installed"
    return
  fi
  home="$(mktemp -d)"
  GNUPGHOME="$home" gpg --batch --quiet --import keys/mozilla-software-releases.asc > /dev/null 2>&1 || true
  actual="$(GNUPGHOME="$home" gpg --batch --with-colons --fingerprint 2>/dev/null | awk -F: '/^fpr:/ {print $10; exit}' || true)"
  GNUPGHOME="$home" gpgconf --kill gpg-agent > /dev/null 2>&1 || true
  rm -rf "$home"
  if [[ "$actual" == "$expected" ]]; then
    pass "$name ($expected)"
  else
    fail "$name" "expected $expected" "found    ${actual:-no key}"
  fi
}

# 5. settings/*.json parse as JSON.
check_json() {
  local name="settings/*.json and extensions/*.json parse as JSON"
  shopt -s nullglob
  local files=(settings/*.json extensions/*.json)
  shopt -u nullglob
  if ((${#files[@]} == 0)); then
    pass "$name (no files yet)"
    return
  fi
  if [[ -z "$python" ]]; then
    fail "$name" "no working python3 or python found to parse them"
    return
  fi
  local out
  if out="$("$python" - "${files[@]}" 2>&1 <<'PY'
import json, sys
bad = []
for path in sys.argv[1:]:
    try:
        with open(path, encoding="utf-8") as f:
            json.load(f)
    except Exception as e:
        bad.append(f"{path}: {e}")
print("\n".join(bad))
sys.exit(1 if bad else 0)
PY
)"; then
    pass "$name (${#files[@]} files)"
  else
    local lines=()
    mapfile -t lines <<<"$out"
    fail "$name" "${lines[@]}"
  fi
}

# 6. Text files use LF line endings. tr counts carriage returns itself:
#    Git Bash drops a literal $'\r' from the script, and its grep hides them.
#    grep -I treats binary files as not matching, so they are skipped.
check_lf() {
  local name="text files use LF line endings" bad=() f
  while IFS= read -r -d '' f; do
    [[ -f "$f" ]] || continue
    grep -qI '' "$f" 2>/dev/null || continue
    if [[ "$(tr -cd '\r' < "$f" | wc -c | tr -d '[:space:]')" != 0 ]]; then
      bad+=("$f: has CRLF line endings")
    fi
  done < <(repo_files)
  if ((${#bad[@]})); then fail "$name" "${bad[@]}"; else pass "$name"; fi
}

# 7. No file credits an AI tool. This script is excluded: it holds the patterns.
check_attribution() {
  local name="no AI attribution lines" bad
  # Trailer and footer forms only, so ordinary mentions (claude.ai in a list
  # of sites to test, "generated by geckodriver") don't trip it.
  local pattern='^[[:space:]]*co-authored-by:.*(claude|anthropic|copilot|chatgpt|openai|gemini|cursor)|generated with \[?claude code|noreply@anthropic\.com'
  bad="$(git grep -I -n -i -E --untracked "$pattern" -- . ':!scripts/check.sh' || true)"
  if [[ -z "$bad" ]]; then
    pass "$name"
  else
    local lines=()
    mapfile -t lines <<<"$bad"
    fail "$name" "${lines[@]}"
  fi
}

# 8. The feature map has a row for every top-level folder, and every path it
#    names exists unless its row says planned.
check_map() {
  local name="docs/map.md matches the repository"
  if [[ ! -f docs/map.md ]]; then
    fail "$name" "docs/map.md is missing"
    return
  fi
  local bad=() row path top desc cell cells=() all_files
  # Every file and folder git would commit, for the name check below.
  all_files="$(repo_files | tr '\0' '\n' | awk -F/ '{p=""; for (i=1;i<=NF;i++) {p=(i==1?$i:p"/"$i); print p}}' | sort -u)"
  while IFS= read -r row; do
    [[ "$row" =~ ^[[:space:]]*\| ]] || continue
    # Split the row into trimmed cells; the map has no escaped pipes.
    cells=()
    while IFS= read -r cell; do
      cell="${cell#"${cell%%[![:space:]]*}"}"; cell="${cell%"${cell##*[![:space:]]}"}"
      cells+=("$cell")
    done < <(tr '|' '\n' <<<"$row")
    # Drop the empty cells before the first pipe and after the last.
    [[ -z "${cells[0]-}" ]] && cells=("${cells[@]:1}")
    ((${#cells[@]})) && [[ -z "${cells[-1]}" ]] && unset 'cells[-1]'
    [[ "${cells[0]-}" =~ ^\`([^\`]+)\`$ ]] || continue
    path="${BASH_REMATCH[1]}"
    if ((${#cells[@]} != 3)); then
      bad+=("$path: row has ${#cells[@]} cells, expected 3 (path, what it holds, status)")
      continue
    fi
    # A row lists a folder's entry points, not its files (docs/map.md says why).
    desc="${cells[1]}"
    if ((${#desc} > 300)); then
      bad+=("$path: row description is ${#desc} characters, over 300 (describe the folder and its entry points, not each file)")
    fi
    # Every file name the description names in backticks exists somewhere.
    local name_ re_
    while IFS= read -r name_; do
      [[ "$name_" =~ [.] && ! "$name_" =~ [[:space:]\<\>*] ]] || continue
      re_="(^|/)${name_//./\\.}/?$"
      grep -qE "$re_" <<<"$all_files" || bad+=("$path: row names \`$name_\`, which is not in the repository")
    done < <(grep -oE '`[^`]+`' <<<"$desc" | tr -d '`')
    if [[ ! -e "$path" ]] && ! grep -qiE '\|[[:space:]]*planned[^|]*\|[[:space:]]*$' <<<"$row"; then
      bad+=("$path: listed in docs/map.md but does not exist (mark the row planned?)")
    fi
  done < docs/map.md
  while IFS= read -r top; do
    if ! grep -qE "^\| \`${top//./\\.}/?\`" docs/map.md; then
      bad+=("$top/: folder in the repository with no row in docs/map.md")
    fi
  done < <(repo_files | tr '\0' '\n' | grep / | sed -E 's#/.*##' | sort -u)
  if ((${#bad[@]})); then fail "$name" "${bad[@]}"; else pass "$name"; fi
}

# 11. The factory ledger is well formed, and every pattern that came back twice
#     names a process fix (docs/ledger.md, "The rule"). The selftest first
#     proves the check still rejects each kind of bad ledger it once missed.
check_ledger() {
  local name="docs/ledger.md is well formed and repeats have a process fix"
  if [[ -z "$python" ]]; then
    skip "$name"
    return
  fi
  local out
  if out="$("$python" scripts/ledger.py selftest 2>&1 && "$python" scripts/ledger.py check 2>&1)"; then
    pass "$name"
  else
    local lines=()
    mapfile -t lines <<<"$out"
    fail "$name" "${lines[@]}"
  fi
}

check_workflows
check_scripts
check_version
check_key
check_json
check_lf
check_attribution
check_map
check_ledger

if ((failures)); then
  echo "check FAILED: $failures check(s) failed"
  exit 1
fi
echo "check passed"

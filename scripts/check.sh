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
#
# Checks have names, not numbers: documents cite a check by the name it
# prints. A new check is a new function and one call at the end, so pull
# requests that each add one do not renumber each other's. The check "checks
# are cited by name, not number" keeps it so.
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

# Workflows parse as YAML.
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

# Shell scripts have valid syntax.
check_scripts() {
  local name="bash -n on scripts/*.sh and scripts/*/*.sh" bad=() f err
  shopt -s nullglob
  local files=(scripts/*.sh scripts/*/*.sh)
  shopt -u nullglob
  for f in "${files[@]}"; do
    if ! err="$(bash -n "$f" 2>&1)"; then
      bad+=("$f: ${err%%$'\n'*}")
    fi
  done
  if ((${#bad[@]})); then fail "$name" "${bad[@]}"; else pass "$name"; fi
}

# version holds one Firefox release version.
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

# The committed key has the fingerprint scripts/fetch.sh expects.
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

# settings/*.json parse as JSON.
# docs/DEFAULTS.md's "Totals:" line matches settings/glyph.cfg and
# settings/policies.json, so a pref change cannot leave the count stale (#73).
check_defaults_totals() {
  local name="docs/DEFAULTS.md totals match glyph.cfg and policies.json"
  if [[ -z "$python" ]]; then skip "$name: no python"; return; fi
  local out
  if out="$("$python" - <<'PY' 2>&1
import json, re, sys
cfg = open("settings/glyph.cfg", encoding="utf-8").read().splitlines()
lock = sum(1 for l in cfg if l.startswith("lockPref("))
default = sum(1 for l in cfg if l.startswith("defaultPref("))
pol = len(json.load(open("settings/policies.json", encoding="utf-8"))["policies"])
want = (f"Totals: {lock + default} preferences ({lock} `lockPref`, "
        f"{default} `defaultPref`) and {pol} top-level policies.")
lines = [l for l in open("docs/DEFAULTS.md", encoding="utf-8").read().splitlines()
         if l.startswith("Totals:")]
if lines != [want]:
    sys.exit(f"expected exactly one line: {want}\nfound: {lines}")
PY
  )"; then pass "$name"; else fail "$name" "$out"; fi
}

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

# Text files use LF line endings. tr counts carriage returns itself:
# Git Bash drops a literal $'\r' from the script, and its grep hides them.
# grep -I treats binary files as not matching, so they are skipped.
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

# No file credits an AI tool. This script is excluded: it holds the patterns.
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

# The feature map has a row for every top-level folder, and every path it
# names exists unless its row says planned.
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

# The build workflows (and preflight.yml, if present) agree on what every
# one of them must get right: they went out of step once, and main's builds
# were cancelled on two platforms after Linux had been fixed.
# - pull_request and push (whichever the file has) ignore the same paths,
#   the list in build-linux.yml (or the first file, without it);
# - concurrency cancels only pull-request runs, so builds on main finish;
# - every actions/checkout sets persist-credentials: false;
# - MOZ_NOSPAM is set for the whole workflow, so mach sends no desktop
#   notification (it hung a macOS build for 3.5 hours).
check_build_workflows() {
  local name="build workflows agree on paths-ignore, cancel-in-progress, persist-credentials, MOZ_NOSPAM"
  shopt -s nullglob
  local files=(.github/workflows/build-*.yml .github/workflows/build-*.yaml .github/workflows/preflight.y*ml)
  shopt -u nullglob
  if ((${#files[@]} == 0)); then
    pass "$name (no build workflows)"
    return
  fi
  if [[ -z "$python" ]] || ! "$python" -c 'import yaml' > /dev/null 2>&1; then
    skip "$name: needs python with PyYAML"
    return
  fi
  local out
  if out="$("$python" - "${files[@]}" 2>&1 <<'PY'
import sys, yaml

WANT_CANCEL = "${{ github.event_name == 'pull_request' }}"
bad = []
docs = {}
for path in sys.argv[1:]:
    try:
        with open(path, encoding="utf-8") as f:
            docs[path] = yaml.safe_load(f) or {}
    except Exception as e:
        bad.append(f"{path}: does not parse: {str(e).splitlines()[0]}")

def triggers(doc):
    # YAML 1.1 reads a bare `on` key as the boolean true.
    on = doc.get("on", doc.get(True))
    if isinstance(on, str):
        on = {on: None}
    elif isinstance(on, list):
        on = {name: None for name in on}
    return on if isinstance(on, dict) else {}

ref_path = next((p for p in docs if p.endswith("/build-linux.yml")), next(iter(docs), None))
ref = None
if ref_path:
    pr = triggers(docs[ref_path]).get("pull_request") or {}
    ref = pr.get("paths-ignore") if isinstance(pr, dict) else None
    if not isinstance(ref, list):
        bad.append(f"{ref_path}: pull_request has no paths-ignore list to compare the others with")
        ref = None

for path, doc in docs.items():
    on = triggers(doc)
    for event in ("pull_request", "push"):
        if event not in on:
            continue
        cfg = on[event] if isinstance(on[event], dict) else {}
        ignore = cfg.get("paths-ignore")
        if not isinstance(ignore, list):
            bad.append(f"{path}: on.{event} has no paths-ignore list")
        elif ref is not None and ignore != ref:
            bad.append(f"{path}: on.{event}.paths-ignore is {ignore}, {ref_path} has {ref}")

    if str((doc.get("env") or {}).get("MOZ_NOSPAM", "")) != "1":
        bad.append(f"{path}: no workflow-level env MOZ_NOSPAM: \"1\" (mach's build notification hangs on macOS runners)")

    blocks = [("concurrency", doc.get("concurrency"))]
    for job_id, job in (doc.get("jobs") or {}).items():
        if isinstance(job, dict) and "concurrency" in job:
            blocks.append((f"jobs.{job_id}.concurrency", job["concurrency"]))
    if doc.get("concurrency") is None:
        bad.append(f"{path}: no top-level concurrency block")
    for where, block in blocks:
        if block is None:
            continue
        value = block.get("cancel-in-progress") if isinstance(block, dict) else None
        if " ".join(str(value).split()) != WANT_CANCEL:
            bad.append(f"{path}: {where}.cancel-in-progress is {value!r}, want {WANT_CANCEL}")

    for job_id, job in (doc.get("jobs") or {}).items():
        for i, step in enumerate((job or {}).get("steps") or []):
            uses = str((step or {}).get("uses", ""))
            if uses.split("@")[0] != "actions/checkout":
                continue
            persist = ((step.get("with") or {}).get("persist-credentials"))
            if persist is not False and str(persist).strip().lower() != "false":
                label = step.get("name") or uses
                bad.append(f"{path}: jobs.{job_id} step {i + 1} ({label}) lacks persist-credentials: false")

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

# Scripts are executable in the git index, so they run on a fresh checkout
# on Linux and macOS: every scripts/**/*.sh and every tracked file that
# starts with #!, and new ones not yet staged fail too. Git on Windows does
# not track the bit from the disk; set it with: git update-index --chmod=+x
# <file>, or git add --chmod=+x <file> for a new file.
check_exec_bits() {
  local name="scripts and #! files are mode 100755 in git" bad=() mode path first entry
  while IFS= read -r -d '' entry; do
    mode="${entry%% *}"
    path="${entry#*$'\t'}"
    [[ "$mode" == 100644 ]] || continue
    first=""
    if [[ "$path" == scripts/*.sh ]]; then
      bad+=("$path: is $mode; run git update-index --chmod=+x $path")
    elif [[ -f "$path" ]] && IFS= read -r -n 2 first < "$path" 2>/dev/null && [[ "$first" == '#!' ]]; then
      bad+=("$path: starts with #! but is $mode; run git update-index --chmod=+x $path")
    fi
  done < <(git ls-files -s -z)
  # A new script that is not staged yet has no mode in git, so the loop above
  # cannot see it; running this check before `git add` used to pass (#41,
  # #65). Fail until it is staged with its bit.
  while IFS= read -r -d '' path; do
    first=""
    if [[ "$path" == scripts/*.sh ]] || { IFS= read -r -n 2 first < "$path" 2>/dev/null && [[ "$first" == '#!' ]]; }; then
      bad+=("$path: not staged; run git add --chmod=+x $path")
    fi
  done < <(git ls-files -o --exclude-standard -z)
  if ((${#bad[@]})); then fail "$name" "${bad[@]}"; else pass "$name"; fi
}

# An executable .sh or .py file starts with #!. Without it, running the file
# directly hands it to sh: scripts/check-package.py lost its #! line once, and
# sh then ran the backticks in its docstring, `./mach package` among them
# (#86). A file only sourced or imported is mode 100644, or carries #! too
# (the stages in scripts/apply.d/).
check_shebangs() {
  local name="executable .sh and .py files start with #!" bad=() mode path first entry
  while IFS= read -r -d '' entry; do
    mode="${entry%% *}"
    path="${entry#*$'\t'}"
    [[ "$mode" == 100755 ]] || continue
    [[ "$path" == *.sh || "$path" == *.py ]] || continue
    first=""
    [[ -f "$path" ]] && IFS= read -r -n 2 first < "$path" 2>/dev/null
    [[ "$first" == '#!' ]] || bad+=("$path: is mode 100755 but does not start with #!")
  done < <(git ls-files -s -z)
  if ((${#bad[@]})); then fail "$name" "${bad[@]}"; else pass "$name"; fi
}

# scripts/check-package.py fails, rather than passes, when the check modules
# in scripts/checks/ are missing, and runs them when they are there.
check_check_package() {
  run_selftest scripts/check-package.py
}

# scripts/fetch-extensions.py refuses an extensions.json that lists an add-on
# ID twice, which apply.sh would otherwise find only half-way through (#86).
check_fetch_extensions() { run_selftest scripts/fetch-extensions.py; }

# Every "(chosen YYYY-MM-DD)" day in docs/DECISIONS.md appears in its dated
# summary on line 3, which went stale twice (#98, #102). The selftest first
# proves the check rejects a missing day.
check_decisions_dates() {
  local name="docs/DECISIONS.md's dated summary names every decision day"
  if [[ -z "$python" ]]; then
    skip "$name"
    return
  fi
  local out
  if out="$("$python" -I scripts/decisions-dates.py selftest 2>&1 && "$python" -I scripts/decisions-dates.py check 2>&1)"; then
    pass "$name"
  else
    local lines=()
    mapfile -t lines <<<"$out"
    fail "$name" "${lines[@]}"
  fi
}

# The factory ledger, one file per pull request in docs/ledger/, is well
# formed, and every pattern that came back twice names a process fix in its
# newest row (docs/ledger.md, "The rule"). The selftest first proves the
# check still rejects each kind of bad ledger it once missed. On GitHub
# Actions a file still named after its branch fails (docs/ledger.md, "Where
# rows go").
check_ledger() {
  local name="the factory ledger (docs/ledger/) is well formed and repeats have a process fix"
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

# The upstream trial's checks (scripts/try-checks.py) still reject every
# kind of bad input they should, on small trees they build themselves, and
# settings/glyph.cfg is in the one form they can read.
check_try_checks() {
  local name="scripts/try-checks.py selftest"
  if [[ -z "$python" ]]; then
    skip "$name: no working python3 or python found"
    return
  fi
  local out
  if out="$("$python" -I scripts/try-checks.py selftest 2>&1)"; then
    pass "$name"
  else
    local lines=()
    mapfile -t lines <<<"$out"
    fail "$name" "${lines[@]}"
  fi
}

# scripts/winversion.py, which renames the installer self-extractor's
# version strings, still reads both length units Windows resource
# compilers write and refuses each kind of unexpected file.
check_winversion() {
  run_selftest scripts/winversion.py
}

# scripts/winicon.py, which writes Glyph's icon over the installer
# self-extractor's, still round-trips a small executable and refuses each
# kind of unexpected file or icon.
check_winicon() {
  run_selftest scripts/winicon.py
}

# scripts/macos-sdk.py, which installs the macOS SDK from a package Apple
# still serves (#159), still refuses each change to Firefox's SDK pin or
# minimum, a failed download and a wrong SDK.
check_macos_sdk() {
  run_selftest scripts/macos-sdk.py
}

# scripts/bench/bench.py, the Windows benchmark, still computes its
# statistics and summary table, serves only files inside Speedometer's
# folder, injects its result hook, and finds a browser's process tree.
check_bench() {
  run_selftest scripts/bench/bench.py
}

# scripts/bench/size.py, the benchmark's size report, still sums folders,
# reads omni.ja by directory, finds the differences from Firefox and merges
# into results.json.
check_bench_size() {
  run_selftest scripts/bench/size.py
}

# scripts/bench/profile.py, the startup and idle profiler, still sums each
# sample's CPU time in its window and walks nested process profiles.
check_bench_profile() {
  run_selftest scripts/bench/profile.py
}

# scripts/bench/fetch-librewolf.sh, which downloads LibreWolf for the
# benchmark, still refuses a file that does not match the pinned SHA-256,
# the release's published .sha256sum, or a signature by the pinned key. Its
# selftest uses throwaway keys.
check_fetch_librewolf() { run_bash_selftest scripts/bench/fetch-librewolf.sh; }

# PowerShell scripts (scripts/bench/run-on-pc.ps1, run on the owner's own PC)
# are written in syntax Windows PowerShell 5.1 reads:
#   - they parse;
#   - they use no syntax added in PowerShell 7 (??, ??=, ?., ?[], &&, ||,
#     the ternary operator, clean blocks). CI parses with pwsh 7, whose
#     grammar accepts those, so the tokens and syntax tree are scanned for
#     them rather than trusting the parse alone;
#   - it checks syntax only: not cmdlets or parameters that only PowerShell 7
#     has, nor the `e and `u{} string escapes, which 5.1 does not know;
#   - they are ASCII, unless they start with a UTF-8 byte-order mark:
#     Windows PowerShell 5.1 reads a file without one in the system's code
#     page, so any other character would be read as something else.
# Uses pwsh (on CI's Ubuntu runner) or Windows PowerShell. First proves, on
# that host, that it reports a syntax error, each PowerShell 7 construct and a
# non-ASCII character, and accepts non-ASCII text after a byte-order mark
# (the clean block only on pwsh: in 5.1 `clean { }` is a valid command call).
check_powershell() {
  local name="PowerShell scripts: syntax Windows PowerShell 5.1 parses (not cmdlets or escapes), ASCII" ps="" files=() f out tmp case want
  if command -v pwsh > /dev/null 2>&1; then ps=pwsh
  elif command -v powershell.exe > /dev/null 2>&1; then ps=powershell.exe
  else skip "$name: neither pwsh nor powershell.exe found"; return; fi
  while IFS= read -r -d '' f; do
    [[ "$f" == *.ps1 && -f "$f" ]] && files+=("$f")
  done < <(repo_files)
  tmp="$(mktemp -d)"
  cat > "$tmp/scan.ps1" <<'PS'
foreach ($f in $args) {
    $tokens = $null
    $errors = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseFile($f, [ref]$tokens, [ref]$errors)
    foreach ($e in $errors) { Write-Output ($f + ':' + $e.Extent.StartLineNumber + ': ' + $e.Message) }
    $ps7 = @('QuestionQuestion', 'QuestionQuestionEquals', 'QuestionDot', 'QuestionLBracket', 'AndAnd', 'OrOr')
    foreach ($t in $tokens) {
        if ($ps7 -contains $t.Kind.ToString()) {
            Write-Output ($f + ':' + $t.Extent.StartLineNumber + ': ' + $t.Text + ' needs PowerShell 7')
        }
    }
    $nodes = $ast.FindAll({ param($n)
        @('TernaryExpressionAst', 'PipelineChainAst') -contains $n.GetType().Name -or
        ($n.GetType().Name -eq 'NamedBlockAst' -and $n.BlockKind.ToString() -eq 'Clean') }, $true)
    foreach ($n in $nodes) {
        Write-Output ($f + ':' + $n.Extent.StartLineNumber + ': ' + $n.GetType().Name + ' needs PowerShell 7')
    }
}
PS
  # ps_problems FILE...: one line per problem.
  ps_problems() {
    local f p bad=() paths=() scan="$tmp/scan.ps1" bom
    # Windows (Git Bash): any PowerShell there reads Windows paths, not /tmp/...
    if command -v cygpath > /dev/null 2>&1; then scan="$(cygpath -w "$scan")"; fi
    for f in "$@"; do
      bom="$(head -c 3 "$f" | od -An -tx1 | tr -d ' \n')"
      if [[ "$bom" != efbbbf ]] && LC_ALL=C grep -q $'[^\t\r -~]' "$f"; then
        bad+=("$f: a character that is not printable ASCII, and no UTF-8 byte-order mark")
      fi
      p="$f"
      if command -v cygpath > /dev/null 2>&1; then p="$(cygpath -w "$f")"; fi
      paths+=("$p")
    done
    # MSYS_NO_PATHCONV: Git Bash would otherwise convert /tmp/... arguments
    # itself, so the selftest could not tell whether the cygpath lines above
    # work. With it, only they do (Linux ignores the variable).
    out="$(MSYS_NO_PATHCONV=1 "$ps" -NoProfile -NonInteractive -File "$scan" "${paths[@]}" 2>&1 | tr -d '\r')" || bad+=("$ps failed: $out")
    [[ -z "$out" ]] || bad+=("$out")
    if ((${#bad[@]})); then printf '%s\n' "${bad[@]}"; fi
  }
  printf 'function f {\n' > "$tmp/syntax.ps1"
  printf '$a = $b ?? 1\n' > "$tmp/coalesce.ps1"
  printf '$a ??= 1\n' > "$tmp/coalesce-assign.ps1"
  printf '$a = ${b}?.c\n' > "$tmp/null-member.ps1"
  printf '$a = ${b}?[0]\n' > "$tmp/null-index.ps1"
  printf 'git status && git log\n' > "$tmp/chain.ps1"
  printf 'git status || git log\n' > "$tmp/chain-or.ps1"
  printf '$a = $b ? 1 : 2\n' > "$tmp/ternary.ps1"
  printf 'function f { clean { 1 } }\n' > "$tmp/clean.ps1"
  printf 'Write-Host "caf\xc3\xa9"\n' > "$tmp/accent.ps1"
  printf '\xef\xbb\xbfWrite-Host "caf\xc3\xa9"\n' > "$tmp/bom.ps1"
  out="$(ps_problems "$tmp"/syntax.ps1 "$tmp"/coalesce.ps1 "$tmp"/coalesce-assign.ps1 "$tmp"/null-member.ps1 \
    "$tmp"/null-index.ps1 "$tmp"/chain.ps1 "$tmp"/chain-or.ps1 "$tmp"/ternary.ps1 "$tmp"/clean.ps1 "$tmp"/accent.ps1 "$tmp"/bom.ps1)"
  local missed=()
  # Line 1 is the parser's or the scan's own report; a file PowerShell could
  # not read says line 0.
  for case in syntax coalesce coalesce-assign null-member null-index chain chain-or ternary clean; do
    # In Windows PowerShell 5.1 `clean { }` is a call to a command named
    # clean, which is valid there; only pwsh's grammar has the clean block.
    [[ "$case" == clean && "$ps" != pwsh ]] && continue
    [[ "$out" == *"$case.ps1:1: "* ]] || missed+=("$case.ps1 was not reported")
  done
  [[ "$out" == *"accent.ps1: a character"* ]] || missed+=("accent.ps1 (non-ASCII, no byte-order mark) was not reported")
  [[ "$out" != *bom.ps1* ]] || missed+=("bom.ps1 (UTF-8 with a byte-order mark) was reported")
  if ((${#missed[@]})); then
    rm -rf "$tmp"
    local lines=()
    mapfile -t lines <<<"$out"
    fail "$name" "selftest on $ps:" "${missed[@]}" "${lines[@]}"
    return
  fi
  if ((${#files[@]} == 0)); then rm -rf "$tmp"; pass "$name (none)"; return; fi
  out="$(ps_problems "${files[@]}")"
  rm -rf "$tmp"
  if [[ -n "$out" ]]; then
    local lines=()
    mapfile -t lines <<<"$out"
    fail "$name" "${lines[@]}"
  else
    pass "$name (${#files[@]}, $ps)"
  fi
}

# tests/runtime/canvas_noise_check.py, run against each build, still decodes
# the PNGs it reads back and fails on each kind of wrong readback: no noise,
# unstable or shared noise, noise over the bound, an exit that leaves noise,
# toDataURL noised twice.
check_canvas_noise() {
  run_selftest tests/runtime/canvas_noise_check.py
}

# Every runtime check in tests/runtime loads: its module-level code (the
# chrome scripts it builds, often f-strings) runs without error. They run
# only against a build on CI, an hour after a push; an f-string that names a
# JavaScript object in single braces failed there (#120).
check_runtime_load() {
  local name="tests/runtime/*.py load without error"
  if [[ -z "$python" ]]; then skip "$name: no python"; return; fi
  local out
  if out="$("$python" - <<'PY' 2>&1
import importlib.util, pathlib, sys, traceback
bad = []
files = sorted(pathlib.Path("tests/runtime").glob("*.py"))
if not files:
    sys.exit("no tests/runtime/*.py found")
for f in files:
    spec = importlib.util.spec_from_file_location("glyph_runtime_" + f.stem, f)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except BaseException:
        bad.append(f"{f}: " + traceback.format_exc(limit=1).strip().splitlines()[-1])
if bad:
    sys.exit("\n".join(bad))
PY
  )"; then pass "$name"; else fail "$name" "$out"; fi
}

# scripts/ci/net_guard.py, which the network runtime checks run under on
# Linux CI, still parses DNS queries, answers REFUSED, reads iptables'
# counters and the kernel log, and fails on each kind of leak (issue #115).
# Its live test needs root and runs on CI (build-linux.yml).
check_net_guard() {
  run_selftest scripts/ci/net_guard.py
}

# scripts/ci/pgo-profile.py, the training run of the profile-guided builds,
# still reads Firefox's sparse profile and refuses a bad entry, fails on a
# missing or empty profile or jar log, and build/mozconfig still turns
# GLYPH_PGO into the right options and refuses a missing path or another
# value. The run itself needs an instrumented build and runs on CI.
check_pgo_profile() {
  run_selftest scripts/ci/pgo-profile.py
}

# scripts/ci/omnija.py reads omni.ja in the optimized layout a PGO build
# packages, which Python's zipfile cannot; check-package.py and nightly.yml
# read omni.ja through it.
check_omnija() {
  run_selftest scripts/ci/omnija.py
}

# No private key material: no PEM private key, PKCS#12 bundle, NSS
# database or oversized file in keys/ (docs/keys.md). The selftest first
# proves each rule still refuses what it should.
check_private_keys() {
  local name="no private key material (scripts/key-guard.py)"
  if [[ -z "$python" ]]; then
    skip "$name: no working python3 or python found"
    return
  fi
  local out
  if out="$("$python" -I scripts/key-guard.py selftest 2>&1 && "$python" -I scripts/key-guard.py check 2>&1)"; then
    pass "$name"
  else
    local lines=()
    mapfile -t lines <<<"$out"
    fail "$name" "${lines[@]}"
  fi
}

# scripts/patch-issues.py, which opens an issue for each patch the upstream
# trial says does not apply, still writes the agreed title, reuses an open
# issue instead of opening a duplicate, and rejects each kind of bad input.
check_patch_issues() {
  run_selftest scripts/patch-issues.py
}

# scripts/release/feed.py, which writes the update feed's update.xml files,
# still writes exactly the attributes Firefox's update client reads, for
# every target of both channels, keeps macOS empty, and refuses each kind of
# bad input.
check_feed() {
  run_selftest scripts/release/feed.py
}

# scripts/release/sign-mars.sh, which signs release MARs with the signing
# key, still refuses each bad input, keeps the key and passphrase off command
# lines and out of the trace, and keeps both secrets out of the environment
# of every program it starts (its own /proc/self/environ still holds the
# values it started with). It also checks the key files are 600 in a 700
# folder, gone before signing, that core files are off, and that the folder
# is shredded and deleted on every exit, TERM included. Its selftest uses
# stand-ins for the NSS tools; updater-proof.yml runs the real ones.
check_sign_mars() {
  local name="scripts/release/sign-mars.sh selftest" out
  if out="$(bash scripts/release/sign-mars.sh selftest 2>&1)"; then
    pass "$name"
  else
    local lines=()
    mapfile -t lines <<<"$out"
    fail "$name" "${lines[@]}"
  fi
}

# scripts/release/push-feed.sh, which publishes a channel's update.xml files
# to the feed repository with its deploy key, replaces only that channel,
# commits as the given author, refuses a feed folder missing a target or
# holding more, a repository that is not the seeded feed, a missing key or
# author, and fails when the served files never match what it pushed. When
# another publish pushed first it retries on top of it, keeping the other
# channel's files, and never forces. Its selftest uses local repositories
# (one bare, raced by a second publish) and file:// in place of GitHub and
# Pages.
check_push_feed() {
  local name="scripts/release/push-feed.sh selftest" out
  if out="$(bash scripts/release/push-feed.sh selftest 2>&1)"; then
    pass "$name"
  else
    local lines=()
    mapfile -t lines <<<"$out"
    fail "$name" "${lines[@]}"
  fi
}

# scripts/release/check-feed-urls.sh, which the nightly's feed job runs before
# it publishes: every MAR a feed names answers with the size it states, and a
# feed that offers nothing passes (#85: grep's exit 1 on an empty feed had
# failed the job). Its selftest uses file:// in place of GitHub.
check_feed_urls() {
  local name="scripts/release/check-feed-urls.sh selftest" out
  if out="$(bash scripts/release/check-feed-urls.sh selftest 2>&1)"; then
    pass "$name"
  else
    local lines=()
    mapfile -t lines <<<"$out"
    fail "$name" "${lines[@]}"
  fi
}

# No script checks a whole string with .match( and a regex anchored ^...$,
# which also accepts a trailing newline (#52, #66): it uses fullmatch. The
# selftest first proves each form is still found.
check_regex_guard() {
  local name="whole-string regex checks use fullmatch (scripts/regex-guard.py)"
  if [[ -z "$python" ]]; then
    skip "$name: no working python3 or python found"
    return
  fi
  local out
  if out="$("$python" -I scripts/regex-guard.py selftest 2>&1 && "$python" -I scripts/regex-guard.py check 2>&1)"; then
    pass "$name"
  else
    local lines=()
    mapfile -t lines <<<"$out"
    fail "$name" "${lines[@]}"
  fi
}

# Checks are not numbered (see the top of this file): pull requests that each
# added "check 16" conflicted with one another. A comment that opens with a
# number, or a document under docs/, .claude/ or AGENTS.md that cites
# "check <n>" of this script, brings the numbers back.
check_unnumbered() {
  local name="checks are cited by name, not number" bad
  bad="$( { grep -n -E '^# [0-9]+\. ' scripts/check.sh | sed 's|^|scripts/check.sh:|'
           git grep -n -I -i -E --untracked '\bchecks? [0-9]+\b' -- docs .claude AGENTS.md || true; } )"
  if [[ -z "$bad" ]]; then
    pass "$name"
  else
    local lines=()
    mapfile -t lines <<<"$bad"
    fail "$name" "${lines[@]}" "name the check by the line it prints instead"
  fi
}

# Runs SCRIPT's selftest, as check_winversion, check_winicon, check_macos_sdk, check_bench, check_bench_size, check_canvas_noise, check_net_guard, check_pgo_profile, check_omnija, check_patch_issues and check_feed do.
run_selftest() {
  local name="$1 selftest"
  if [[ -z "$python" ]]; then
    skip "$name: no working python3 or python found"
    return
  fi
  local out
  if out="$("$python" -I "$1" selftest 2>&1)"; then
    pass "$name"
  else
    local lines=()
    mapfile -t lines <<<"$out"
    fail "$name" "${lines[@]}"
  fi
}

# The updater gate (scripts/updater.sh) still keeps the updater off
#     without Glyph's certificates, puts both into all six slots with them,
#     and refuses each kind of bad certificate or half-done setup. Also says
#     which way the gate stands for this checkout.
# README.md's "Installing for all users" command, exactly as
# test-windows.yml extracts and runs it on main. That test never runs on a
# pull request and a README-only change starts no build, so this check is
# what stops a pull request from changing the line's shape (#70). The
# selftest first proves the matcher refuses a changed line.
ALLUSERS_LINE='Start-Process .\glyph-setup.exe -ArgumentList '"'"'/InstallDirectoryPath="C:\Program Files\Glyph"'"'"
# Counts lines equal to ALLUSERS_LINE, ignoring trailing blanks. ENVIRON, not
# awk -v, so awk does not read the backslashes as escapes.
allusers_line() {
  ALLUSERS_LINE="$ALLUSERS_LINE" awk '{ sub(/[ \t\r]+$/, "") } $0 == ENVIRON["ALLUSERS_LINE"] { n++ } END { print n + 0 }'
}
check_allusers_readme() {
  local name="README's all-users install command matches what test-windows.yml runs"
  local good="$ALLUSERS_LINE"
  local bad1='Start-Process .\glyph-setup.exe -ArgumentList /InstallDirectoryPath="C:\Program Files\Glyph"'
  local bad2='Start-Process .\glyph-setup.exe -ArgumentList '"'"'/InstallDirectoryPath="C:\Program Files\Glyph2"'"'"
  if [[ "$(printf '%s\n' "$good" | allusers_line)" != 1 || "$(printf '%s\n' "$bad1" | allusers_line)" != 0 || "$(printf '%s\n' "$bad2" | allusers_line)" != 0 ]]; then
    fail "$name" "selftest: the matcher no longer tells the documented line from a changed one"
    return
  fi
  local n
  n="$(allusers_line < README.md)"
  if [[ "$n" == 1 ]]; then pass "$name"; else
    fail "$name" "README.md has $n copies of the line; test-windows.yml needs exactly one:" "$good"
  fi
}

# The build jobs' MAR step (scripts/ci/make-mar.sh): both names, the gate off,
# and each refusal, with a fake mach and mar.
check_make_mar() {
  local name="scripts/ci/make-mar.sh selftest" out
  if out="$(bash scripts/ci/make-mar.sh selftest 2>&1)"; then
    if [[ "$out" == SKIP* ]]; then skip "$name: ${out#SKIP: }"; else pass "$name"; fi
  else
    local lines=()
    mapfile -t lines <<<"$out"
    fail "$name" "${lines[@]}"
  fi
}

check_updater_gate() {
  local name="scripts/updater.sh selftest"
  if ! command -v openssl > /dev/null 2>&1; then
    skip "$name: no openssl"
    return
  fi
  local out state
  if ! out="$(bash scripts/updater.sh selftest 2>&1)"; then
    local lines=()
    mapfile -t lines <<<"$out"
    fail "$name" "${lines[@]}"
    return
  fi
  if ! state="$(bash scripts/updater.sh state 2>&1)"; then
    fail "$name" "keys/update/ is not usable: $state"
    return
  fi
  pass "$name; this checkout: $state"
}

# Runs a bash script's selftest, as check_sign_mars does.
run_bash_selftest() {
  local name="$1 selftest" out
  if out="$(bash "$1" selftest 2>&1)"; then
    pass "$name"
  else
    local lines=()
    mapfile -t lines <<<"$out"
    fail "$name" "${lines[@]}"
  fi
}

# scripts/release/stage.sh, which nightly.yml and release.yml run on the
# builds' artifacts: it renames the packages to the stem, takes only the MAR
# each build named for that stem, requires every platform for a release, and
# refuses a bad stem, a second installer, a missing update version or MAR
# tools.
check_stage() { run_bash_selftest scripts/release/stage.sh; }

# scripts/release/nightly-macos.sh, nightly.yml's pick of the macOS build: a
# successful build of main of the nightly's commit whose macOS runtime test
# passed, the nightly's kind of build first, or none, also when gh fails.
# Its selftest uses a stand-in gh.
check_nightly_macos() { run_bash_selftest scripts/release/nightly-macos.sh; }

# scripts/release/nightly-download.sh, nightly.yml's download of the builds:
# Windows and Linux are required, a macOS build that fails to download is
# left out whole. Its selftest uses a stand-in gh.
check_nightly_download() { run_bash_selftest scripts/release/nightly-download.sh; }

# scripts/ci/macos-build-needed.sh, build-macos.yml's `changed` job: a
# scheduled run builds main's head unless another push or scheduled build of
# it succeeded, is running, or is a scheduled run whose build job failed. Its
# selftest uses a stand-in gh.
check_macos_build_needed() { run_bash_selftest scripts/ci/macos-build-needed.sh; }

# scripts/release/write-feed.sh, the feed-files job of nightly.yml and
# release.yml: it offers only a MAR with one signature, its channel and its
# build's update version, keeps macOS empty, and on the release channel
# refuses a platform without a signed MAR. Its selftest uses a stand-in mar.
check_write_feed() { run_bash_selftest scripts/release/write-feed.sh; }

# scripts/release/dry-run-builds.sh, the nightly dry run's choice of builds:
# it offers main's newest tested build, push or scheduled, and installs an
# older build of main when the published nightly is not older, so the proof
# is always an update to a newer build (2026-12-19: a push build older than
# the nightly was offered to it). Its selftest uses a local repository.
check_dry_run_builds() { run_bash_selftest scripts/release/dry-run-builds.sh; }

# scripts/release/publish.sh, release.yml's notes and GitHub release: the
# title, the notes' changes since the previous tag and filled placeholders,
# a release of exactly the seven files with SHA256SUMS, made as a draft then
# published, and refusals for a released tag, a tag at another commit and a
# failed draft. Its selftest uses a stand-in gh.
check_publish() { run_bash_selftest scripts/release/publish.sh; }

# scripts/ci/flatpak.sh, which builds the Linux Flatpak bundle, still names
# the bundle and its branch from the stem, writes the tarball's SHA-256 and
# the metainfo's version into the build, refuses a bad stem, and refuses a
# Flathub .flatpakrepo file, a pins line or an installed commit that is not
# the pinned one; the pins name the manifest's runtime, SDK and base app.
# Its selftest uses stand-ins for flatpak, flatpak-builder and curl.
check_flatpak() { run_bash_selftest scripts/ci/flatpak.sh; }

# flatpak/disable-updates.py, which turns Glyph's own updater off in the
# Flatpak, still writes is-packaged-app and the DisableAppUpdate policy,
# removes the updater, and refuses a folder that is not a Glyph package.
check_flatpak_updates() { run_selftest flatpak/disable-updates.py; }
# tests/runtime/flatpak_check.py's verdict with updates off: it fails with no
# traffic through the proxy, a request to the feed, or a short watch.
check_flatpak_verdict() { run_selftest tests/runtime/flatpak_check.py; }

# Artifact names are unique in a run that calls other workflows: release.yml
# calls the builds, test-windows.yml and test-macos.yml, all uploading into one run
# (scripts/ci/artifact-names.py). The selftest first proves a clash is found.
check_artifact_names() {
  local name="artifact names are unique in a run (scripts/ci/artifact-names.py)"
  if [[ -z "$python" ]]; then
    skip "$name: no working python3 or python found"
    return
  fi
  if ! "$python" -c 'import yaml' > /dev/null 2>&1; then
    skip "$name: PyYAML is not installed (pip install pyyaml)"
    return
  fi
  local out
  if out="$("$python" scripts/ci/artifact-names.py selftest 2>&1 && "$python" scripts/ci/artifact-names.py check 2>&1)"; then
    pass "$name"
  else
    local lines=()
    mapfile -t lines <<<"$out"
    fail "$name" "${lines[@]}"
  fi
}

# Secrets go to GitHub environments, never the repository level: a
# repository secret reaches any workflow on any branch, while an environment
# gives its secrets only to jobs on the refs it allows (docs/release.md,
# section 4). Every `gh secret set` in a script or workflow must name --env
# (or -e) in its own arguments: lines continued with \ are joined, comments
# are dropped, and only the text up to the next ; | & < > or # counts, so an
# --env in a comment or a later command does not. gh may be gh, gh.exe, a
# path to either, or "$GH". Any `gh api` call on actions/secrets (the
# repository-level secrets API) is flagged too. Prints "<line>: <text>".
secret_set_without_env() {
  awk '
  function check(line, n,   rest, seg) {
    sub(/(^|[ \t])#.*$/, "", line)
    if (line ~ /(^|[^A-Za-z0-9_-])api([ \t]|$)/ && line ~ /actions\/secrets/) { print n ": " line; return }
    rest = line
    while (match(rest, /(^|[^A-Za-z0-9_-])("?\$[{]?GH[}]?"?|gh(\.exe)?)[ \t]+secret[ \t]+set([ \t]|$)/)) {
      seg = substr(rest, RSTART + RLENGTH)
      rest = seg
      if (match(seg, /[;|&<>#]/)) seg = substr(seg, 1, RSTART - 1)
      if (seg !~ /(^|[ \t])(--env|-e)([ \t=]|$)/) { print n ": " line; return }
    }
  }
  {
    sub(/\r$/, "")
    if (buf == "") start = NR
    if ($0 ~ /\\$/) { buf = buf substr($0, 1, length($0) - 1) " "; next }
    check(buf $0, start)
    buf = ""
  }
  END { if (buf != "") check(buf, start) }'
}
check_secret_envs() {
  local name="secrets are set per environment (gh secret set --env)"
  # Each case: what the matcher must say (flag or pass), then the text.
  local cases=(
    'flag|gh secret set NAME --repo "$repo" < f'
    'flag|gh secret \
  set NAME --repo "$repo" < f'
    'flag|gh secret set NAME --repo "$repo" < f   # not --env'
    'flag|gh secret set NAME --repo "$repo" < f; gh secret list --env release'
    'flag|gh secret set NAME < f && echo -e done'
    'flag|gh.exe secret set NAME --repo "$repo" < f'
    'flag|/usr/bin/gh secret set NAME < f'
    'flag|"$GH" secret set NAME --repo "$repo" < f'
    'flag|gh api -X PUT "repos/$repo/actions/secrets/NAME" -f encrypted_value=x'
    'pass|gh secret set NAME --env "$env" --repo "$repo" < f'
    'pass|gh secret set NAME -e release < f'
    'pass|gh secret set NAME --env=release < f'
    'pass|gh secret set NAME \
  --env "$env" --repo "$repo" < f'
    'pass|"$GH" secret set NAME --env "$env" < f'
    'pass|say "with gh secret set --env <environment>."'
    'pass|gh secret list --env release'
    'pass|# gh secret set NAME --repo "$repo"'
  )
  local c want text got wrong=()
  for c in "${cases[@]}"; do
    want="${c%%|*}" text="${c#*|}"
    got="$(printf '%s\n' "$text" | secret_set_without_env)"
    if [[ "$want" == flag && -z "$got" ]] || [[ "$want" == pass && -n "$got" ]]; then
      wrong+=("selftest: should $want: $text")
    fi
  done
  if ((${#wrong[@]})); then
    fail "$name" "${wrong[@]}"
    return
  fi
  local found=() f hits
  while IFS= read -r -d '' f; do
    [[ "$f" == scripts/check.sh ]] && continue
    case "$f" in scripts/*|.github/*) ;; *) continue ;; esac
    [[ -f "$f" ]] || continue
    hits="$(secret_set_without_env < "$f")"
    [[ -z "$hits" ]] && continue
    while IFS= read -r line; do found+=("$f:$line"); done <<<"$hits"
  done < <(repo_files)
  if ((${#found[@]})); then
    fail "$name" "${found[@]}"
  else
    pass "$name"
  fi
}

check_workflows
check_scripts
check_version
check_key
check_json
check_defaults_totals
check_lf
check_attribution
check_map
check_build_workflows
check_exec_bits
check_shebangs
check_ledger
check_try_checks
check_winversion
check_winicon
check_macos_sdk
check_check_package
check_fetch_extensions
check_bench
check_bench_size
check_bench_profile
check_fetch_librewolf
check_powershell
check_canvas_noise
check_runtime_load
check_net_guard
check_pgo_profile
check_omnija
check_patch_issues
check_feed
check_sign_mars
check_push_feed
check_feed_urls
check_stage
check_nightly_macos
check_nightly_download
check_macos_build_needed
check_write_feed
check_dry_run_builds
check_publish
check_flatpak
check_flatpak_updates
check_flatpak_verdict
check_artifact_names
check_decisions_dates
check_regex_guard
check_unnumbered
check_private_keys
check_updater_gate
check_make_mar
check_allusers_readme
check_secret_envs

if ((failures)); then
  echo "check FAILED: $failures check(s) failed"
  exit 1
fi
echo "check passed"

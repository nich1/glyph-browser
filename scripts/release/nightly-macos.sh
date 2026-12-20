#!/usr/bin/env bash
# Picks the macOS build a nightly publishes (docs/release.md, section 2), or
# none: nightly.yml runs it in its pick job, after it has chosen the commit.
#
#   scripts/release/nightly-macos.sh --sha SHA --event schedule|push [--repo OWNER/REPO]
#   scripts/release/nightly-macos.sh selftest
#
# Prints, alone on stdout, the run id of a successful Build (macOS) run of main that
# built SHA, and whose macOS runtime test (test-macos.yml, titled "macOS
# runtime test of build <run id>", run from main and not for a pull request)
# passed (a test run succeeds only if both its rows, the Apple-silicon and
# the Intel disk image, passed); or prints nothing, with a
# ::warning:: on stderr saying why, when there is no such build. EVENT is the kind of
# build the nightly takes for Windows and Linux: schedule for the nightly,
# push for nightly.yml's dry run. A macOS build of that kind is preferred,
# the other kind is taken otherwise (build-macos.yml's scheduled run skips
# itself when a push build of the commit exists). Of several builds of one
# kind, the newest that passed its test is taken.
#
# macOS is never required: a nightly without it still publishes Windows and
# Linux (docs/BUILDING.md: macOS results do not gate merges). Exits 0 with
# or without a build, also when gh fails (with a warning, and no build);
# exits 1 only on bad arguments.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
die() { echo "nightly-macos.sh: $*" >&2; exit 1; }
# A failure that leaves macOS out of this nightly, not the nightly out.
skip() { echo "::warning::No macOS build in this nightly: $*" >&2; exit 0; }

pick() {
  local sha="" event="" repo="${GITHUB_REPOSITORY:-}"
  while (($#)); do
    case "$1" in
      --sha) sha="${2:-}"; shift 2 ;;
      --event) event="${2:-}"; shift 2 ;;
      --repo) repo="${2:-}"; shift 2 ;;
      *) die "unknown argument '$1'." ;;
    esac
  done
  [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || die "--sha must be a full 40-character commit id, got '$sha'."
  [[ "$event" == schedule || "$event" == push ]] || die "--event must be schedule or push, got '$event'."
  [[ "$repo" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die "--repo must be OWNER/REPO, got '$repo'."

  local other=push
  [[ "$event" == schedule ]] || other=schedule
  # Titles of the passing macOS runtime tests run from main: a test run
  # from another branch (by hand, or for a pull request, whose branch may
  # also be called main in a fork) runs that branch's version of the test.
  local listed passed="" branch tevent title
  listed="$(gh run list --repo "$repo" --workflow test-macos.yml --status success --limit 200 \
    --json displayTitle,headBranch,event --jq '.[] | "\(.headBranch)|\(.event)|\(.displayTitle)"')" \
    || skip "gh could not list the macOS runtime tests."
  while IFS='|' read -r branch tevent title; do
    [[ "$branch" == main && "$tevent" != pull_request* ]] || continue
    passed="$passed$title"$'\n'
  done <<<"$listed"
  local kind runs run untested=""
  for kind in "$event" "$other"; do
    runs="$(gh run list --repo "$repo" --workflow build-macos.yml --branch main --event "$kind" \
      --status success --commit "$sha" --limit 20 --json databaseId --jq '.[].databaseId')" \
      || skip "gh could not list the macOS builds."
    for run in $runs; do
      [[ "$run" =~ ^[0-9]+$ ]] || skip "gh gave a run id '$run'."
      if grep -qxF "macOS runtime test of build $run" <<<"$passed"; then
        echo "macOS: build $run ($kind) of $sha passed its runtime test." >&2
        printf '%s\n' "$run"
        return 0
      fi
      untested="$untested $run"
    done
  done
  if [[ -n "$untested" ]]; then
    echo "::warning::No macOS build in this nightly: the macOS build(s)$untested of $sha have no passing macOS runtime test." >&2
  else
    echo "::warning::No macOS build in this nightly: no successful macOS build of $sha on main." >&2
  fi
}

selftest() {
  local t fails=0
  t="$(mktemp -d)"
  # shellcheck disable=SC2064
  trap "rm -rf '$t'" EXIT
  mkdir -p "$t/bin"
  # A stand-in gh: answers from files under $GH_DATA, logs its calls.
  cat > "$t/bin/gh" <<'EOF'
#!/usr/bin/env bash
echo "gh $*" >> "$GH_DATA/log"
args="$*"
case "$args" in
  *"--workflow test-macos.yml"*)
    # $GH_DATA/tests: one "title|branch|event" per line (branch main and
    # event workflow_run when left out), printed as the script's --jq does.
    [ -f "$GH_DATA/tests" ] && while IFS='|' read -r title branch event; do
      printf '%s|%s|%s\n' "${branch:-main}" "${event:-workflow_run}" "$title"
    done < "$GH_DATA/tests" ;;
  *"--workflow build-macos.yml"*"--event schedule"*) cat "$GH_DATA/schedule" 2> /dev/null ;;
  *"--workflow build-macos.yml"*"--event push"*) cat "$GH_DATA/push" 2> /dev/null ;;
  *) echo "unexpected gh call: $args" >&2; exit 2 ;;
esac
# $GH_DATA/fail names the workflow whose listing fails.
if [ -f "$GH_DATA/fail" ] && [[ "$args" == *"--workflow $(cat "$GH_DATA/fail")"* ]]; then exit 1; fi
EOF
  chmod +x "$t/bin/gh"
  local sha=0123456789abcdef0123456789abcdef01234567
  setup() { rm -rf "$t/d"; mkdir -p "$t/d"; : > "$t/d/log"; }
  run() { # name want_stdout want_text expect args...
    local name="$1" want="$2" text="$3" expect="$4" out err rc=0
    shift 4
    out="$(env PATH="$t/bin:$PATH" GH_DATA="$t/d" bash "$here/nightly-macos.sh" "$@" 2> "$t/err")" || rc=$?
    err="$(cat "$t/err")"
    if [[ "$expect" == ok && $rc -ne 0 ]] || [[ "$expect" == fail && $rc -eq 0 ]]; then
      echo "FAIL $name: exit $rc"; printf '%s\n%s\n' "$out" "$err" | sed 's/^/  /'; fails=$((fails + 1)); return
    fi
    if [[ "$out" != "$want" ]]; then
      echo "FAIL $name: printed '$out', want '$want'"; fails=$((fails + 1)); return
    fi
    if [[ -n "$text" ]] && ! grep -qF -- "$text" <<<"$out$err"; then
      echo "FAIL $name: no '$text' in:"; printf '%s\n%s\n' "$out" "$err" | sed 's/^/  /'; fails=$((fails + 1)); return
    fi
    echo "ok   $name"
  }
  local args=(--sha "$sha" --event schedule --repo nich1/glyph-browser)

  setup
  echo 111 > "$t/d/schedule"
  printf '%s\n' "macOS runtime test of build 111" > "$t/d/tests"
  run "scheduled build, tested" 111 "build 111 (schedule)" ok "${args[@]}"
  local builds tests
  builds="$(grep -F -- "--workflow build-macos.yml" "$t/d/log")"
  tests="$(grep -F -- "--workflow test-macos.yml" "$t/d/log")"
  if grep -qF -- "--commit $sha" <<<"$builds" && grep -qF -- "--branch main" <<<"$builds" \
      && grep -qF -- "--status success" <<<"$builds" && grep -qF -- "--status success" <<<"$tests" \
      && grep -qF -- "displayTitle,headBranch,event" <<<"$tests"; then
    echo "ok   builds asked for by commit, branch main and success; tests by success, with branch and event"
  else
    echo "FAIL builds not asked for by commit, main and success, or tests by success:"; sed 's/^/  /' "$t/d/log"; fails=$((fails + 1))
  fi

  setup
  echo 111 > "$t/d/schedule"
  printf '%s\n' "macOS runtime test of build 1111" "macOS runtime test of build 11" "macOS runtime test of build 111 again" > "$t/d/tests"
  run "test titles of other builds do not count" "" "have no passing macOS runtime test" ok "${args[@]}"

  setup
  echo 111 > "$t/d/schedule"
  printf '%s\n' "Windows runtime test of build 111" > "$t/d/tests"
  run "a Windows test does not count" "" "build(s) 111 of $sha have no passing" ok "${args[@]}"

  setup
  echo 222 > "$t/d/push"
  printf '%s\n' "macOS runtime test of build 222" > "$t/d/tests"
  run "push build when there is no scheduled one" 222 "build 222 (push)" ok "${args[@]}"

  setup
  echo 111 > "$t/d/schedule"
  echo 222 > "$t/d/push"
  printf '%s\n' "macOS runtime test of build 111" "macOS runtime test of build 222" > "$t/d/tests"
  run "scheduled build first for the nightly" 111 "" ok "${args[@]}"
  run "push build first for the dry run" 222 "" ok --sha "$sha" --event push --repo nich1/glyph-browser

  setup
  echo 111 > "$t/d/schedule"
  echo 222 > "$t/d/push"
  printf '%s\n' "macOS runtime test of build 222" > "$t/d/tests"
  run "untested scheduled build, tested push build" 222 "" ok "${args[@]}"

  setup
  printf '%s\n' 333 111 > "$t/d/schedule"
  printf '%s\n' "macOS runtime test of build 111" > "$t/d/tests"
  run "the newest build that passed" 111 "" ok "${args[@]}"

  setup
  run "no macOS build" "" "no successful macOS build of $sha" ok "${args[@]}"

  setup
  echo 111 > "$t/d/schedule"
  printf '%s\n' "macOS runtime test of build 111|ci/other|workflow_dispatch" > "$t/d/tests"
  run "a test run from another branch does not count" "" "have no passing macOS runtime test" ok "${args[@]}"
  setup
  echo 111 > "$t/d/schedule"
  printf '%s\n' "macOS runtime test of build 111|main|pull_request" > "$t/d/tests"
  run "a test run for a pull request does not count" "" "have no passing macOS runtime test" ok "${args[@]}"
  setup
  echo 111 > "$t/d/schedule"
  printf '%s\n' "macOS runtime test of build 111|main|workflow_dispatch" > "$t/d/tests"
  run "a test run by hand from main counts" 111 "" ok "${args[@]}"

  setup
  echo "1x1" > "$t/d/schedule"
  run "a run id that is not a number" "" "gave a run id" ok "${args[@]}"

  setup
  echo test-macos.yml > "$t/d/fail"
  run "gh fails to list the tests: no macOS, no failure" "" "::warning::No macOS build in this nightly: gh could not list the macOS runtime tests" ok "${args[@]}"
  setup
  echo build-macos.yml > "$t/d/fail"
  echo "macOS runtime test of build 111" > "$t/d/tests"
  echo 111 > "$t/d/schedule"
  run "gh fails to list the builds: no macOS, no failure" "" "::warning::No macOS build in this nightly: gh could not list the macOS builds" ok "${args[@]}"

  setup
  run "short sha" "" "full 40-character" fail --sha 0123456 --event schedule --repo nich1/glyph-browser
  run "bad event" "" "schedule or push" fail --sha "$sha" --event pull_request --repo nich1/glyph-browser
  run "no repo" "" "OWNER/REPO" fail --sha "$sha" --event schedule --repo ""

  if ((fails)); then echo "nightly-macos.sh selftest: $fails failed"; return 1; fi
  echo "nightly-macos.sh selftest: all passed"
}

case "${1:-}" in
  selftest) selftest ;;
  *) pick "$@" ;;
esac

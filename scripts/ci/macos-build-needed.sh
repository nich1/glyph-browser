#!/usr/bin/env bash
# Says whether build-macos.yml's daily scheduled run should build main's
# head: its `changed` job runs it.
#
#   scripts/ci/macos-build-needed.sh --sha SHA --run-id ID [--repo OWNER/REPO]
#   scripts/ci/macos-build-needed.sh selftest
#
# Prints "true" or "false" on stdout, and why on stderr. False when another
# push or scheduled run of build-macos.yml on main built SHA and succeeded,
# has not finished, or is a scheduled run one of whose build jobs (arm64,
# x86_64) failed: a head
# whose scheduled build failed is not built again every day, while a new
# commit, a push build that failed, or a scheduled run that failed only in
# its `changed` job (a gh error, a cancel that did not happen) still gets a
# scheduled build. Run ID, this
# run, is left out. Exits 1 on bad arguments or when gh fails.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
die() { echo "macos-build-needed.sh: $*" >&2; exit 1; }

needed() {
  local sha="" self="" repo="${GITHUB_REPOSITORY:-}"
  while (($#)); do
    case "$1" in
      --sha) sha="${2:-}"; shift 2 ;;
      --run-id) self="${2:-}"; shift 2 ;;
      --repo) repo="${2:-}"; shift 2 ;;
      *) die "unknown argument '$1'." ;;
    esac
  done
  [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || die "--sha must be a full 40-character commit id, got '$sha'."
  [[ "$self" =~ ^[0-9]+$ ]] || die "--run-id must be a run id, got '$self'."
  [[ "$repo" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die "--repo must be OWNER/REPO, got '$repo'."
  local runs id event status conclusion found=""
  runs="$(gh api "repos/$repo/actions/workflows/build-macos.yml/runs?branch=main&head_sha=$sha&per_page=100" \
    --jq '.workflow_runs[] | "\(.id) \(.event) \(.status) \(.conclusion)"')" || die "gh could not list the macOS builds."
  while read -r id event status conclusion; do
    [[ -n "$id" && "$id" != "$self" ]] || continue
    [[ "$event" == push || "$event" == schedule ]] || continue
    if [[ "$status" != completed || "$conclusion" == success ]]; then
      found="$found $id ($event, $status, $conclusion)"
    elif [[ "$event" == schedule && "$conclusion" == failure ]]; then
      # The build jobs are the matrix rows "build (macos-arm64)" and
      # "build (macos-x86_64)"; one conclusion per line. Any of them failing
      # counts; smoke-intel failing alone does not.
      local build
      build="$(gh api "repos/$repo/actions/runs/$id/jobs?per_page=100" \
        --jq '.jobs[] | select(.name | startswith("build (")) | .conclusion')" || die "gh could not list the jobs of run $id."
      if grep -qx failure <<<"$build"; then
        found="$found $id ($event, its build failed)"
      fi
    fi
  done <<<"$runs"
  if [[ -n "$found" ]]; then
    echo "main's head $sha already has a macOS build:$found." >&2
    echo false
  else
    echo "No macOS build of $sha on main yet." >&2
    echo true
  fi
}

selftest() {
  local t fails=0
  t="$(mktemp -d)"
  # shellcheck disable=SC2064
  trap "rm -rf '$t'" EXIT
  mkdir -p "$t/bin"
  # A stand-in gh: prints $GH_DATA/runs, or for a run's jobs
  # $GH_DATA/jobs-<id> (the build jobs' conclusions, "," for a new line), as the script's --jq
  # does; fails if $GH_DATA/fail exists, or for jobs if $GH_DATA/failjobs.
  # With $GH_DATA/jobs-<id>.json it runs the script's own --jq on that JSON
  # instead, with jq, so the filter itself is tested.
  cat > "$t/bin/gh" <<'GH'
#!/usr/bin/env bash
echo "gh $*" >> "$GH_DATA/log"
[ -f "$GH_DATA/fail" ] && exit 1
case "$2" in
  */actions/runs/*/jobs*)
    [ -f "$GH_DATA/failjobs" ] && exit 1
    id="${2#*/actions/runs/}"; id="${id%%/*}"
    if [ -f "$GH_DATA/jobs-$id.json" ]; then
      [ "$3" = --jq ] || exit 1
      jq -r "$4" "$GH_DATA/jobs-$id.json"; exit
    fi
    cat "$GH_DATA/jobs-$id" 2> /dev/null ;;
  *) cat "$GH_DATA/runs" 2> /dev/null ;;
esac
exit 0
GH
  chmod +x "$t/bin/gh"
  local sha=0123456789abcdef0123456789abcdef01234567
  run() { # name expect(ok|fail) want runs...
    local name="$1" expect="$2" want="$3" out rc=0
    shift 3
    rm -rf "$t/d"; mkdir -p "$t/d"; : > "$t/d/log"
    if [[ "${1:-}" == FAIL ]]; then : > "$t/d/fail"; shift; fi
    if [[ "${1:-}" == FAILJOBS ]]; then : > "$t/d/failjobs"; shift; fi
    while [[ "${1:-}" == jobs-* ]]; do echo "${1#*=}" | tr , '\n' > "$t/d/${1%%=*}"; shift; done
    if [[ "${1:-}" == JOBSJSON=* ]]; then cp "${1#*=}" "$t/d/jobs-4.json"; shift; fi
    printf '%s\n' "$@" > "$t/d/runs"
    out="$(env PATH="$t/bin:$PATH" GH_DATA="$t/d" bash "$here/macos-build-needed.sh" --sha "$sha" --run-id 9 --repo nich1/glyph-browser 2> "$t/err")" || rc=$?
    if [[ "$expect" == ok && $rc -ne 0 ]] || [[ "$expect" == fail && $rc -eq 0 ]]; then
      echo "FAIL $name: exit $rc"; sed 's/^/  /' "$t/err"; fails=$((fails + 1)); return
    fi
    if [[ "$out" != "$want" ]]; then
      echo "FAIL $name: printed '$out', want '$want'"; sed 's/^/  /' "$t/err"; fails=$((fails + 1)); return
    fi
    echo "ok   $name"
  }
  run "no other run" ok true "9 schedule in_progress null"
  run "a push build succeeded" ok false "9 schedule in_progress null" "5 push completed success"
  run "a push build is running" ok false "5 push in_progress null"
  run "a scheduled build succeeded" ok false "4 schedule completed success"
  run "a scheduled build failed: not again" ok false jobs-4=success,failure "4 schedule completed failure"
  if grep -qF "actions/runs/4/jobs" "$t/d/log" && grep -qF 'select(.name | startswith("build ("))' "$t/d/log"; then
    echo "ok   the failed run's build jobs are read by name"
  else
    echo "FAIL the failed run's build jobs not read by name:"; sed 's/^/  /' "$t/d/log"; fails=$((fails + 1))
  fi
  run "only the arm64 build failed: not again" ok false jobs-4=failure,success "4 schedule completed failure"
  run "both builds passed, smoke-intel failed: build" ok true jobs-4=success,success "4 schedule completed failure"
  run "a scheduled run failed only in changed: build" ok true jobs-4=skipped "4 schedule completed failure"
  run "a scheduled run whose build job was cancelled: build" ok true jobs-4=cancelled "4 schedule completed failure"
  run "only a push build failed: build" ok true jobs-5=failure "5 push completed failure"
  run "a scheduled build was cancelled: build" ok true "4 schedule completed cancelled"
  run "a pull request's build does not count" ok true "6 pull_request completed success"
  run "a build by hand does not count" ok true "7 workflow_dispatch completed success"
  if grep -qF "head_sha=$sha" "$t/d/log" && grep -qF "branch=main" "$t/d/log"; then
    echo "ok   builds asked for by commit and branch main"
  else
    echo "FAIL builds not asked for by commit and main:"; sed 's/^/  /' "$t/d/log"; fails=$((fails + 1))
  fi
  run "gh fails" fail "" FAIL "5 push completed success"
  run "gh fails to list a run's jobs" fail "" FAILJOBS jobs-4=failure "4 schedule completed failure"
  run "this run is left out" ok true jobs-9=failure "9 schedule completed failure"

  # The --jq filter run on a real jobs listing's shape (GitHub's "List jobs
  # for a workflow run"): it must pick the matrix rows "build (...)" by name
  # and leave `changed` and the Intel smoke test out. Needs jq, which the
  # Checks workflow's runner has; required there ($CI), skipped elsewhere.
  if command -v jq > /dev/null; then
    jobs() { # arm64 x86_64 smoke changed
      printf '{"total_count":4,"jobs":[{"name":"changed","conclusion":"%s"},{"name":"build (macos-arm64)","conclusion":"%s"},{"name":"build (macos-x86_64)","conclusion":"%s"},{"name":"smoke test (macos-x86_64 on Intel)","conclusion":"%s"}]}' "$4" "$1" "$2" "$3"
    }
    jrun() { # name want arm64 x86_64 smoke changed
      local name="$1" want="$2"; shift 2
      jobs "$@" > "$t/jobs.json"
      run "$name" ok "$want" "JOBSJSON=$t/jobs.json" "4 schedule completed failure"
    }
    jrun "jq: the x86_64 build failed: not again" false success failure skipped success
    jrun "jq: the arm64 build failed: not again" false failure success skipped success
    jrun "jq: only the Intel smoke test failed: build" true success success failure success
    jrun "jq: only changed failed: build" true skipped skipped skipped failure
  elif [[ -n "${CI:-}" ]]; then
    echo "FAIL jq is not installed, so the --jq filter was not tested"; fails=$((fails + 1))
  else
    echo "skip the --jq filter test: jq is not installed (it runs in CI)"
  fi

  if ((fails)); then echo "macos-build-needed.sh selftest: $fails failed"; return 1; fi
  echo "macos-build-needed.sh selftest: all passed"
}

case "${1:-}" in
  selftest) selftest ;;
  *) needed "$@" ;;
esac

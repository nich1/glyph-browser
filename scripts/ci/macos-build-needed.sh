#!/usr/bin/env bash
# Says whether build-macos.yml's daily scheduled run should build main's
# head: its `changed` job runs it.
#
#   scripts/ci/macos-build-needed.sh --sha SHA --run-id ID [--repo OWNER/REPO]
#   scripts/ci/macos-build-needed.sh selftest
#
# Prints "true" or "false" on stdout, and why on stderr. False when another
# push or scheduled run of build-macos.yml on main built SHA and succeeded,
# has not finished, or is a scheduled run that failed: a head whose
# scheduled build failed is not built again every day, while a new commit,
# or a push build that failed, still gets a scheduled build. Run ID, this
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
    if [[ "$status" != completed || "$conclusion" == success ]] \
        || [[ "$event" == schedule && "$conclusion" == failure ]]; then
      found="$found $id ($event, $status, $conclusion)"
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
  # A stand-in gh: prints $GH_DATA/runs as the script's --jq does, or fails.
  cat > "$t/bin/gh" <<'GH'
#!/usr/bin/env bash
echo "gh $*" >> "$GH_DATA/log"
[ -f "$GH_DATA/fail" ] && exit 1
cat "$GH_DATA/runs" 2> /dev/null
exit 0
GH
  chmod +x "$t/bin/gh"
  local sha=0123456789abcdef0123456789abcdef01234567
  run() { # name expect(ok|fail) want runs...
    local name="$1" expect="$2" want="$3" out rc=0
    shift 3
    rm -rf "$t/d"; mkdir -p "$t/d"; : > "$t/d/log"
    if [[ "${1:-}" == FAIL ]]; then : > "$t/d/fail"; shift; fi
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
  run "a scheduled build failed: not again" ok false "4 schedule completed failure"
  run "only a push build failed: build" ok true "5 push completed failure"
  run "a scheduled build was cancelled: build" ok true "4 schedule completed cancelled"
  run "a pull request's build does not count" ok true "6 pull_request completed success"
  run "a build by hand does not count" ok true "7 workflow_dispatch completed success"
  if grep -qF "head_sha=$sha" "$t/d/log" && grep -qF "branch=main" "$t/d/log"; then
    echo "ok   builds asked for by commit and branch main"
  else
    echo "FAIL builds not asked for by commit and main:"; sed 's/^/  /' "$t/d/log"; fails=$((fails + 1))
  fi
  run "gh fails" fail "" FAIL "5 push completed success"
  run "this run is left out" ok true "9 schedule completed failure"

  if ((fails)); then echo "macos-build-needed.sh selftest: $fails failed"; return 1; fi
  echo "macos-build-needed.sh selftest: all passed"
}

case "${1:-}" in
  selftest) selftest ;;
  *) needed "$@" ;;
esac

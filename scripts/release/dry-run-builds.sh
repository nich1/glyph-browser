#!/usr/bin/env bash
# Chooses the two builds the nightly's dry run (nightly.yml on a pull
# request) proves an update between: the build it offers, and the build its
# `proof` job installs, which must be older, so that choosing and downloading
# the offered build means the updater works (docs/release.md, section 2).
#
#   scripts/release/dry-run-builds.sh      (in a checkout of this repository,
#                                           with GH_TOKEN and GITHUB_REPOSITORY)
#   scripts/release/dry-run-builds.sh selftest
#
# It prints one line, `RUN SHA EVENT [BASE]`:
#
# - RUN, SHA, EVENT: the build it offers, the successful Build (Windows x64)
#   run of main, push or scheduled, that passed the Windows runtime test and
#   built the newest commit. An update version's build number is the commit
#   count (scripts/updater.sh), so the newest commit is the highest update
#   version. Push and scheduled builds both count: a docs-only commit gets no
#   push build but does get a scheduled one, so main's newest push build can
#   be older than the published nightly (2026-12-19: push build of fd58113,
#   update version .118, offered to the nightly of 8695111, .119, which
#   rightly refused it).
# - BASE, when present: a run whose Windows installer proof installs in
#   place of the published nightly, because the nightly is not older than the
#   offered build (it usually is that build, once it has been published). It
#   is the newest successful build of an older commit of main whose installer
#   artifact has not expired. Without BASE, proof installs the published
#   nightly, the build testers have.
#
# When there is no such pair it fails with a message and the dry run fails.
set -euo pipefail

die() { echo "$*" >&2; exit 1; }

# What GitHub knows, one function each so the selftest can stand in for it.

# Successful Windows builds of main, newest first: "RUN SHA EVENT".
builds() {
  gh run list --repo "$GITHUB_REPOSITORY" --workflow build-windows.yml --branch main \
    --status success --limit 40 --json databaseId,headSha,event \
    --jq '.[] | select(.event == "push" or .event == "schedule") | "\(.databaseId) \(.headSha) \(.event)"'
}

# Build runs whose Windows runtime test passed. test-windows.yml names each
# run after the build run it tested (its run-name).
tested_runs() {
  gh run list --repo "$GITHUB_REPOSITORY" --workflow test-windows.yml \
    --status success --limit 100 --json displayTitle \
    --jq '.[].displayTitle | capture("^Windows runtime test of build (?<r>[0-9]+)$").r'
}

# The published nightly's commit, or nothing.
nightly_commit() {
  gh release view nightly --repo "$GITHUB_REPOSITORY" --json targetCommitish --jq .targetCommitish 2> /dev/null || true
}

# Whether the run's Windows installer artifact is still there (7 days).
has_installer() { # run
  local n
  n="$(gh api "repos/$GITHUB_REPOSITORY/actions/runs/$1/artifacts" \
    --jq '[.artifacts[] | select(.name == "glyph-windows-x64-installer" and (.expired | not))] | length')" || return 1
  [[ "$n" != 0 ]]
}

# The commit's build number, or nothing when it is not a commit of main
# ($MAIN, main's newest commit) in this checkout.
count() { # sha
  git merge-base --is-ancestor "$1" "$MAIN" 2> /dev/null || return 0
  git rev-list --count "$1" 2> /dev/null || true
}

choose() {
  local prev all tested run sha event n best=-1 orun="" osha="" oevent="" base="" base_n=-1
  prev="$(nightly_commit)"
  all="$(builds)"
  tested="$(tested_runs)"
  while read -r run sha event; do
    [[ "$run" =~ ^[0-9]+$ && "$sha" =~ ^[0-9a-f]{40}$ ]] || continue
    grep -qx "$run" <<<"$tested" || continue
    n="$(count "$sha")"
    [[ -n "$n" ]] || continue
    # The first listed, the newest run, wins a tie.
    if (( n > best )); then best=$n orun=$run osha=$sha oevent=$event; fi
  done <<<"$all"
  [[ -n "$orun" ]] || die "No successful push or scheduled Build (Windows x64) run of main has passed the Windows runtime test; the dry run needs one to offer."
  if [[ "$prev" != "$osha" ]] && git merge-base --is-ancestor "$prev" "$osha" 2> /dev/null; then
    echo "Offering $oevent build $orun of $osha (build number $best) to the published nightly, $prev ($(count "$prev"))." >&2
    echo "$orun $osha $oevent"
    return 0
  fi
  while read -r run sha event; do
    [[ "$run" =~ ^[0-9]+$ && "$sha" =~ ^[0-9a-f]{40}$ ]] || continue
    n="$(count "$sha")"
    [[ -n "$n" ]] && (( n < best && n > base_n )) || continue
    git merge-base --is-ancestor "$sha" "$osha" 2> /dev/null || continue
    has_installer "$run" || continue
    base=$run base_n=$n
  done <<<"$all"
  [[ -n "$base" ]] || die "The published nightly (${prev:-none}) is not older than main's newest tested build, $osha, and no successful Windows build of an older commit of main still has its installer (artifacts last 7 days); the dry run has no older build to update from."
  echo "Offering $oevent build $orun of $osha (build number $best) to build $base (build number $base_n), installed in place of the published nightly, ${prev:-none}, which is not older." >&2
  echo "$orun $osha $oevent $base"
}

selftest() {
  local tmp problems=0 i
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' RETURN
  git init -q "$tmp/repo"
  local c=()
  for i in 1 2 3 4 5; do
    git -C "$tmp/repo" -c user.name=t -c user.email=t@example.invalid \
      commit -q --allow-empty -m "c$i"
    c[i]="$(git -C "$tmp/repo" rev-parse HEAD)"
  done
  local g=(git -C "$tmp/repo" -c user.name=t -c user.email=t@example.invalid)
  # A branch merged into main after c5: its commit is main's but older than
  # c5 by count, and not c5's ancestor.
  "${g[@]}" checkout -q -b merged "${c[3]}"
  "${g[@]}" commit -q --allow-empty -m merged1
  local merged MAIN
  merged="$("${g[@]}" rev-parse HEAD)"
  "${g[@]}" checkout -q -
  "${g[@]}" merge -q --no-ff -m merge merged
  MAIN="$("${g[@]}" rev-parse HEAD)"
  # Commits off main's line: side1 older than c5 by count, side the newest.
  local side side1
  "${g[@]}" checkout -q -b side "${c[2]}"
  for i in 1 2 3 4 5 6; do
    "${g[@]}" commit -q --allow-empty -m "side$i"
    [[ $i != 1 ]] || side1="$("${g[@]}" rev-parse HEAD)"
  done
  side="$("${g[@]}" rev-parse HEAD)"
  local missing=0123456789abcdef0123456789abcdef01234567

  # The stand-ins read these.
  local BUILDS TESTED PREV INSTALLERS
  builds() { printf '%s\n' "$BUILDS"; }
  tested_runs() { printf '%s\n' "$TESTED"; }
  nightly_commit() { printf '%s\n' "$PREV"; }
  has_installer() { grep -qx "$1" <<<"$INSTALLERS"; }

  expect() { # label want-exit want-stdout-or-stderr-text
    local out rc=0
    out="$(cd "$tmp/repo" && choose 2>&1)" || rc=$?
    if [[ ( "$2" == 0 && $rc -ne 0 ) || ( "$2" != 0 && $rc -eq 0 ) ]] || ! grep -qxF -- "$3" <<<"$out"; then
      echo "selftest: $1: want exit $2 and the line '$3', got exit $rc: $out" >&2
      problems=$((problems + 1))
    fi
  }

  # 2026-12-19: the nightly is the scheduled build of a docs-only commit,
  # which had no push build; main's newest push build is older. The
  # nightly's own build is offered, to an older build.
  BUILDS="426 ${c[5]} schedule
425 ${c[4]} schedule
424 ${c[4]} push
421 ${c[3]} schedule"
  TESTED=$'426\n425\n424\n421'
  PREV="${c[5]}"
  INSTALLERS=$'425\n424\n421'
  expect "the nightly is the newest build, of a docs-only commit" 0 "426 ${c[5]} schedule 425"

  # The usual case: a newer push build than the nightly.
  BUILDS="424 ${c[4]} push
421 ${c[3]} schedule"
  TESTED=$'424\n421'
  PREV="${c[3]}"
  INSTALLERS=$'424\n421'
  expect "a newer push build is offered to the published nightly" 0 "424 ${c[4]} push"

  # A scheduled build newer than any push build is offered too.
  BUILDS="430 ${c[5]} schedule
424 ${c[4]} push"
  TESTED=$'430\n424'
  expect "a newer scheduled build is offered to the published nightly" 0 "430 ${c[5]} schedule"

  # Of two builds of the newest commit, the newer run is offered.
  BUILDS="427 ${c[5]} push
426 ${c[5]} schedule"
  TESTED=$'427\n426'
  expect "the newer run of a commit is offered" 0 "427 ${c[5]} push"

  # A line that is not a run and a commit is never offered.
  BUILDS="42x ${c[5]} push
424 ${c[4]} push
425 ${c[5]:0:39} push"
  TESTED=$'42x\n424\n425'
  expect "a malformed line is not offered" 0 "424 ${c[4]} push"

  # A build of a commit missing from the checkout is never offered.
  BUILDS="600 $missing push"
  TESTED=$'600'
  expect "a missing commit is not offered" 1 "No successful push or scheduled Build (Windows x64) run of main has passed the Windows runtime test; the dry run needs one to offer."

  # A nightly off main's line, even of a lower count, is not taken for
  # older: an older build of main is installed.
  BUILDS="426 ${c[5]} schedule
421 ${c[3]} schedule"
  TESTED=$'426\n421'
  PREV="$side1"
  INSTALLERS=$'421'
  expect "a nightly off main's line is not installed" 0 "426 ${c[5]} schedule 421"

  # An untested build is never offered.
  BUILDS="500 ${c[5]} push
424 ${c[4]} push"
  TESTED=$'424'
  PREV="${c[3]}"
  expect "an untested build is not offered" 0 "424 ${c[4]} push"

  # The nightly is the newest build; an older build without its installer
  # is passed over for the next one.
  BUILDS="426 ${c[5]} schedule
425 ${c[4]} schedule
421 ${c[3]} schedule"
  TESTED=$'426\n425\n421'
  PREV="${c[5]}"
  INSTALLERS=$'421'
  expect "an expired installer is passed over" 0 "426 ${c[5]} schedule 421"

  # Neither a run of a commit missing from the checkout nor one off main's
  # line is offered or installed.
  BUILDS="600 $missing push
601 $side push
426 ${c[5]} schedule
421 ${c[3]} schedule"
  TESTED=$'600\n601\n426\n421'
  INSTALLERS=$'601\n421'
  expect "commits off main's line are left out" 0 "426 ${c[5]} schedule 421"

  # Neither a malformed line nor a commit merged into main after the offered
  # one, though older by count, is installed.
  BUILDS="426 ${c[5]} schedule
42x ${c[4]} push
425 $merged push"
  TESTED=$'426'
  PREV="${c[5]}"
  INSTALLERS=$'42x\n425'
  expect "a build that is not the offered one's ancestor is not installed" 1 "The published nightly (${c[5]}) is not older than main's newest tested build, ${c[5]}, and no successful Windows build of an older commit of main still has its installer (artifacts last 7 days); the dry run has no older build to update from."

  # No older build to install: fail, saying why.
  BUILDS="426 ${c[5]} schedule
425 ${c[4]} schedule"
  TESTED=$'426\n425'
  INSTALLERS=""
  expect "no older installer fails" 1 "The published nightly (${c[5]}) is not older than main's newest tested build, ${c[5]}, and no successful Windows build of an older commit of main still has its installer (artifacts last 7 days); the dry run has no older build to update from."

  # The same build twice (equal update versions) is never a pair.
  BUILDS="426 ${c[5]} schedule
427 ${c[5]} push"
  TESTED=$'426\n427'
  INSTALLERS=$'426\n427'
  expect "a build of the same commit is not installed" 1 "The published nightly (${c[5]}) is not older than main's newest tested build, ${c[5]}, and no successful Windows build of an older commit of main still has its installer (artifacts last 7 days); the dry run has no older build to update from."

  # No nightly published yet: an older build is installed.
  BUILDS="424 ${c[4]} push
421 ${c[3]} schedule"
  TESTED=$'424'
  PREV=""
  INSTALLERS=$'421'
  expect "without a nightly an older build is installed" 0 "424 ${c[4]} push 421"

  # Nothing tested: fail.
  TESTED=""
  expect "no tested build fails" 1 "No successful push or scheduled Build (Windows x64) run of main has passed the Windows runtime test; the dry run needs one to offer."

  if (( problems )); then return 1; fi
  echo "dry-run-builds.sh selftest passed"
}

case "${1:-}" in
  selftest) selftest ;;
  "")
    : "${GITHUB_REPOSITORY:?}"
    # A pull request's checkout may predate main's newest commits.
    git fetch -q --no-tags origin main
    MAIN="$(git rev-parse FETCH_HEAD)"
    choose
    ;;
  *) echo "usage: $0 [selftest]" >&2; exit 2 ;;
esac

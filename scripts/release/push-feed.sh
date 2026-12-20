#!/usr/bin/env bash
# Publishes one channel's update.xml files to the feed repository,
# nich1/glyph-updates, which GitHub Pages serves at
# https://nich1.github.io/glyph-updates/ (docs/DECISIONS.md, Updates;
# docs/release.md, sections 1.7, 2 and 5). Every Glyph build with the updater
# asks that address (patches/updater/010-update-url.patch).
#
#   scripts/release/push-feed.sh --channel C --empty --message MSG
#   scripts/release/push-feed.sh --channel C --from DIR --message MSG
#   scripts/release/push-feed.sh selftest
#
# --empty     every target of channel C offers nothing (scripts/release/feed.py
#             --empty): how the nightly empties its feed before it replaces
#             the release that holds the MARs (docs/release.md, section 2).
# --from DIR  DIR holds update/C/<target>/update.xml for every target of C,
#             as scripts/release/feed.py wrote them, and nothing else.
#
# It clones the feed repository's main branch, replaces update/C/ only,
# commits as GLYPH_FEED_AUTHOR ("Name <email>") with MSG, pushes, then waits
# until GitHub Pages serves every file of channel C it wrote, byte for byte.
# Nothing is committed when the files are already the same; the wait still
# runs. When another publish pushed first (the push is rejected and main has
# moved), it fetches the new main, puts channel C's files on top of it again,
# leaving every other file as that main has it, and retries: 5 attempts in
# all, pausing FEED_BACKOFF x 1, 2, 4, 8 seconds (plus up to FEED_BACKOFF
# more at random) before each retry. It never force-pushes.
#
# Environment:
#   GLYPH_FEED_DEPLOY_KEY  the feed repository's deploy key (an OpenSSH
#                          private key with write access to that repository
#                          only), from the `feed` environment's secret. Moved
#                          into a shell variable and removed from the
#                          environment before any other command runs; written
#                          only to a private temporary folder deleted on exit.
#   GLYPH_FEED_AUTHOR      the commit's author and committer.
#   FEED_REPO              default git@github.com:nich1/glyph-updates.git
#   FEED_BASE              default https://nich1.github.io/glyph-updates
#   FEED_WAIT              seconds to wait for Pages, default 900
#   FEED_BACKOFF           seconds of the first pause before a retried push,
#                          default 5
#
# SSH trusts only github.com's published Ed25519 host key (below; the same
# key `gh api meta --jq .ssh_keys` lists), never a key learnt on first use.
#
# Refuses (exit 1) when: an argument or variable is missing; DIR lacks a
# target's file or holds anything else; the clone is not the seeded feed
# repository (no .nojekyll, docs/release.md, section 5); the push fails with
# main where it was; the push is still rejected after 5 attempts; or Pages
# does not serve this run's files within FEED_WAIT seconds.
set -euo pipefail
set +x # Never trace: the steps below handle the deploy key.
set +a
key="${GLYPH_FEED_DEPLOY_KEY:-}"
unset GLYPH_FEED_DEPLOY_KEY

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "$here/../.." && pwd)"
GITHUB_HOST_KEY='github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl'

die() { echo "push-feed.sh: $*" >&2; exit 1; }

python=""
for candidate in python3 python; do
  if command -v "$candidate" > /dev/null 2>&1 && "$candidate" -c 'import sys' > /dev/null 2>&1; then
    python="$candidate"
    break
  fi
done

# The paths of one channel, as feed.py lists them.
targets() { # channel
  "$python" -I "$root/scripts/release/feed.py" targets | sed 's/  (always empty)$//' | grep "^update/$1/"
}

push_feed() {
  local channel="" mode="" from="" message=""
  while (($#)); do
    case "$1" in
      --channel) channel="${2:-}"; shift 2 ;;
      --empty) mode=empty; shift ;;
      --from) mode=from; from="${2:-}"; shift 2 ;;
      --message) message="${2:-}"; shift 2 ;;
      *) die "unknown argument '$1'." ;;
    esac
  done
  [[ "$channel" == release || "$channel" == nightly ]] || die "--channel must be release or nightly."
  [[ -n "$mode" ]] || die "give --empty or --from DIR."
  [[ -n "$message" ]] || die "give --message."
  [[ -n "$python" ]] || die "needs python3 for scripts/release/feed.py."
  [[ -n "$key" ]] || die "GLYPH_FEED_DEPLOY_KEY is empty: the job is not in the feed environment, or the owner has not added the deploy key (docs/release.md, section 5)."
  local author="${GLYPH_FEED_AUTHOR:-}"
  [[ "$author" =~ ^([^<>]+)\ \<([^<>@\ ]+@[^<>\ ]+)\>$ ]] || die "GLYPH_FEED_AUTHOR is '$author', not 'Name <email>'."
  local name="${BASH_REMATCH[1]}" email="${BASH_REMATCH[2]}"
  local repo="${FEED_REPO:-git@github.com:nich1/glyph-updates.git}"
  local base="${FEED_BASE:-https://nich1.github.io/glyph-updates}"
  local wait="${FEED_WAIT:-900}"

  local paths
  paths="$(targets "$channel")"
  if [[ "$mode" == from ]]; then
    [[ -d "$from" ]] || die "no folder $from."
    local have
    have="$(cd "$from" && find . -type f | sed 's|^\./||' | LC_ALL=C sort)"
    [[ "$have" == "$(LC_ALL=C sort <<<"$paths")" ]] \
      || die "$from must hold exactly the $channel channel's files:
$paths
It holds:
$have"
  fi

  tmp="$(mktemp -d)"
  chmod 700 "$tmp"
  # shellcheck disable=SC2064
  trap "rm -rf '$tmp'" EXIT
  ( umask 077; printf '%s\n' "$key" > "$tmp/key" )
  key=""
  printf '%s\n' "$GITHUB_HOST_KEY" > "$tmp/known_hosts"
  export GIT_SSH_COMMAND="ssh -i '$tmp/key' -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile='$tmp/known_hosts'"
  export GIT_TERMINAL_PROMPT=0

  # This run's files, kept apart from the clone: every push attempt puts
  # these on top of main, and the Pages wait compares with these.
  if [[ "$mode" == empty ]]; then
    "$python" -I "$root/scripts/release/feed.py" --channel "$channel" --out "$tmp/want" --empty > /dev/null \
      || die "feed.py --empty failed."
  else
    mkdir -p "$tmp/want/update"
    cp -R "$from/update/$channel" "$tmp/want/update/$channel"
  fi

  git -c core.autocrlf=false clone -q --depth 1 --branch main "$repo" "$tmp/feed" || die "could not clone $repo."
  local g=(git -C "$tmp/feed" -c core.autocrlf=false -c "user.name=$name" -c "user.email=$email" -c commit.gpgsign=false)

  # Another publish can push between the clone and the push: the release
  # workflow and the nightly are in different concurrency groups, and the
  # owner can run this script by hand (docs/release.md, section 1.7, "Two
  # publishes at once"). Its push makes ours non-fast-forward, so on a
  # rejected push this fetches the new main, keeps every file it holds,
  # replaces update/$channel/ only, commits again and retries, up to 5
  # attempts with a growing pause. It never forces a push. A push rejected
  # while main has not moved is not a race, and fails at once.
  local tries=5 backoff="${FEED_BACKOFF:-5}" attempt=1 before pause
  # No leading zero: bash would read 08 as octal, and fail only on a retry.
  [[ "$backoff" =~ ^(0|[1-9][0-9]*)$ ]] || die "FEED_BACKOFF is '$backoff', not whole seconds."
  while :; do
    [[ -f "$tmp/feed/.nojekyll" ]] || die "$repo has no .nojekyll: it is not the seeded feed repository (docs/release.md, section 5)."
    rm -rf "$tmp/feed/update/$channel"
    mkdir -p "$tmp/feed/update"
    cp -R "$tmp/want/update/$channel" "$tmp/feed/update/$channel"
    "${g[@]}" add -A "update/$channel"
    if "${g[@]}" diff --cached --quiet; then
      echo "The $channel feed already serves these files; nothing to commit."
      break
    fi
    before="$("${g[@]}" rev-parse HEAD)"
    "${g[@]}" commit -q -m "$message"
    if "${g[@]}" push -q origin HEAD:main; then
      echo "Pushed $("${g[@]}" rev-parse --short HEAD) to $repo: $message"
      break
    fi
    "${g[@]}" fetch -q --depth 1 origin main || die "the push to $repo failed, and so did fetching its main."
    [[ "$("${g[@]}" rev-parse FETCH_HEAD)" != "$before" ]] || die "the push to $repo failed."
    if [[ "$("${g[@]}" rev-parse FETCH_HEAD)" == "$("${g[@]}" rev-parse HEAD)" ]]; then
      echo "Pushed $("${g[@]}" rev-parse --short HEAD) to $repo: $message (the push reported a failure, but main is this commit)"
      break
    fi
    ((attempt < tries)) || die "the push to $repo was still rejected after $tries attempts: other publishes kept moving its main."
    pause=$((backoff * (1 << (attempt - 1)) + RANDOM % (backoff + 1)))
    echo "The push to $repo was rejected: its main moved (another publish). Retrying on the new main in ${pause}s (attempt $((attempt + 1)) of $tries)."
    sleep "$pause"
    "${g[@]}" fetch -q --depth 1 origin main || die "could not fetch $repo's main."
    # A publish of this same channel landed meanwhile (say a rollback run by
    # hand): replacing its files would silently undo it, so stop instead.
    "${g[@]}" diff --quiet "$before" FETCH_HEAD -- "update/$channel" \
      || die "another publish changed update/$channel/ on $repo meanwhile; not overwriting it. Check which feed should win, then run again."
    "${g[@]}" reset -q --hard FETCH_HEAD
    attempt=$((attempt + 1))
  done
  local commit
  commit="$("${g[@]}" rev-parse HEAD)"

  # Pages serves the commit once its build finishes; its CDN may keep an
  # older copy for a while (max-age), so each poll asks with a new query.
  local deadline=$((SECONDS + wait)) p pending n=0 query=""
  while :; do
    pending=()
    n=$((n + 1))
    [[ "$base" == http* ]] && query="?check=$commit-$n"
    while read -r p; do
      if ! curl -fsSL --max-time 30 "$base/$p$query" -o "$tmp/served" 2> /dev/null \
        || ! cmp -s "$tmp/served" "$tmp/want/$p"; then
        pending+=("$p")
      fi
    done <<<"$paths"
    ((${#pending[@]} == 0)) && break
    ((SECONDS < deadline)) || die "after ${wait}s, $base does not serve the pushed ${pending[*]}."
    sleep 15
  done
  echo "$base serves the $channel feed of $commit ($(wc -l <<<"$paths" | tr -d ' ') files)."
  if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    echo "Feed: \`$base\` serves the $channel channel at feed commit \`${commit:0:7}\` ($message)." >> "$GITHUB_STEP_SUMMARY"
  fi
}

# --- selftest -------------------------------------------------------------------
# A local feed repository stands in for nich1/glyph-updates. It accepts pushes
# into its checked-out main (receive.denyCurrentBranch=updateInstead), and
# FEED_BASE reads its working tree through file://, standing in for Pages.
selftest() {
  [[ -n "$python" ]] || { echo "SKIP: no python3"; return 0; }
  local t fails=0
  t="$(mktemp -d)"
  # shellcheck disable=SC2064
  trap "rm -rf '$t'" EXIT
  local g=(git -c core.autocrlf=false -c user.name=seed -c user.email=seed@invalid -c commit.gpgsign=false)
  # file:// addresses of $t, which on Git for Windows is C:/... (pwd -W).
  local url
  url="file://$(cd "$t" && { pwd -W 2> /dev/null || pwd; })"
  [[ "$url" == file:///* ]] || url="file:///${url#file://}"
  seed() { # with_nojekyll
    rm -rf "$t/remote"
    mkdir -p "$t/tmpdir"
    "${g[@]}" init -q -b main "$t/remote"
    "${g[@]}" -C "$t/remote" config receive.denyCurrentBranch updateInstead
    "${g[@]}" -C "$t/remote" config core.autocrlf false
    [[ "$1" == yes ]] && : > "$t/remote/.nojekyll"
    "$python" -I "$root/scripts/release/feed.py" --channel release --channel nightly --out "$t/remote" --empty > /dev/null
    "${g[@]}" -C "$t/remote" add -A
    "${g[@]}" -C "$t/remote" commit -q -m seed
  }
  # No case may run for a minute: a wait that never ends fails instead.
  local limit=()
  command -v timeout > /dev/null 2>&1 && limit=(timeout 60)
  local last="" # what the last run printed
  run() { # expect name want-substring args...
    local expect="$1" name="$2" want="$3" out rc=0
    shift 3
    out="$(env TMPDIR="$t/tmpdir" GLYPH_FEED_DEPLOY_KEY="${KEY-not-a-real-key}" GLYPH_FEED_AUTHOR="${AUTHOR-Owner <owner@example.invalid>}" \
      FEED_REPO="${REPO:-$url/remote}" FEED_BASE="$url/${BASE:-remote}" FEED_WAIT="${WAIT:-0}" FEED_BACKOFF="${BACKOFF:-0}" \
      ${limit[@]+"${limit[@]}"} bash "$here/push-feed.sh" "$@" 2>&1)" || rc=$?
    last="$out"
    if [[ "$expect" == pass && $rc -ne 0 ]] || [[ "$expect" == fail && $rc -eq 0 ]] || ! grep -qF -- "$want" <<<"$out"; then
      echo "FAIL  $name: expected $expect with '$want', got exit $rc:"
      sed 's/^/        /' <<<"$out"
      fails=$((fails + 1))
    else
      echo "ok    $name"
    fi
  }
  expect_true() { # name command...
    local name="$1"
    shift
    if "$@"; then echo "ok    $name"; else echo "FAIL  $name"; fails=$((fails + 1)); fi
  }

  # A nightly feed as feed.py writes it, offering a made-up MAR.
  local feed="$t/new" ini="$t/application.ini" mar="$t/glyph-nightly-20261209-abcdef1-win64.complete.mar"
  printf '[App]\nVersion=161.0.1\nBuildID=20261209000000\n[Gecko]\nMaxVersion=161.0.1\n' > "$ini"
  printf 'MAR1' > "$mar"
  "$python" -I "$root/scripts/release/feed.py" --channel nightly --out "$feed" --platform win64 \
    --application-ini "$ini" --app-version 161.0.1.90 --mar "$mar" --tag nightly > /dev/null
  "$python" -I "$root/scripts/release/feed.py" --channel nightly --out "$feed" --empty \
    --platform linux-x86_64 --platform macos-arm64 --platform macos-x86_64 > /dev/null
  local x64=update/nightly/WINNT_x86_64-msvc-x64/update.xml

  seed yes
  run pass "write the nightly feed" "serves the nightly feed" --channel nightly --from "$feed" --message "nightly: test"
  expect_true "the feed repository has the new file" cmp -s "$feed/$x64" "$t/remote/$x64"
  expect_true "the commit's author is GLYPH_FEED_AUTHOR" \
    test "$(git -C "$t/remote" log -1 --format='%an <%ae>|%cn <%ce>|%s')" = "Owner <owner@example.invalid>|Owner <owner@example.invalid>|nightly: test"
  expect_true "the release channel is untouched" \
    test -z "$(git -C "$t/remote" diff --name-only HEAD~1 HEAD -- update/release)"
  run pass "the same files again: no commit" "nothing to commit" --channel nightly --from "$feed" --message "nightly: again"
  expect_true "no second commit" test "$(git -C "$t/remote" rev-list --count HEAD)" = 2
  run pass "empty the nightly feed" "serves the nightly feed" --channel nightly --empty --message "nightly: empty"
  expect_true "the x64 file offers nothing again" grep -q '<updates></updates>' "$t/remote/$x64"

  seed yes
  rm "$feed/update/nightly/Linux_x86_64-gcc3/update.xml"
  run fail "a target missing" "must hold exactly" --channel nightly --from "$feed" --message m
  "$python" -I "$root/scripts/release/feed.py" --channel nightly --out "$feed" --empty --platform linux-x86_64 > /dev/null
  : > "$feed/update/nightly/extra.xml"
  run fail "an extra file" "must hold exactly" --channel nightly --from "$feed" --message m
  rm "$feed/update/nightly/extra.xml"
  expect_true "nothing was pushed" test "$(git -C "$t/remote" rev-list --count HEAD)" = 1

  seed no
  run fail "not the seeded feed repository" "no .nojekyll" --channel nightly --empty --message m
  seed yes
  KEY="" run fail "no deploy key" "GLYPH_FEED_DEPLOY_KEY is empty" --channel nightly --empty --message m
  AUTHOR="owner" run fail "author without an email" "not 'Name <email>'" --channel nightly --empty --message m
  run fail "a third channel" "release or nightly" --channel beta --empty --message m
  run fail "no message" "give --message" --channel nightly --empty
  run fail "neither --empty nor --from" "give --empty or --from" --channel nightly --message m
  BACKOFF=soon run fail "FEED_BACKOFF not a number" "not whole seconds" --channel nightly --empty --message m
  BACKOFF=08 run fail "FEED_BACKOFF with a leading zero" "not whole seconds" --channel nightly --empty --message m
  run fail "--from a folder that does not exist" "no folder $t/nowhere" --channel nightly --from "$t/nowhere" --message m
  # Pages never serves the pushed files: it gives up after FEED_WAIT (2 s),
  # well inside the 60 s this case allows.
  local began=$SECONDS
  BASE=elsewhere WAIT=2 run fail "Pages never serves the files" "after 2s" --channel nightly --from "$feed" --message m
  expect_true "  and it gave up within 60 s" test $((SECONDS - began)) -lt 60
  # Pages still serves the old files.
  seed yes
  cp -R "$t/remote" "$t/stale"
  BASE=stale WAIT=2 run fail "Pages still serves the old files" "after 2s" --channel nightly --from "$feed" --message m
  # The feed repository refuses the push while its main stays put: not a
  # race, so no retry and no pause (a retry would wait at least 20 s here).
  "${g[@]}" -C "$t/remote" config receive.denyCurrentBranch refuse
  began=$SECONDS
  BACKOFF=20 run fail "a refused push" "the push to" --channel nightly --empty --message "nightly: refused"
  expect_true "  and it did not retry" eval '! grep -q "Retrying" <<<"$last" && test $((SECONDS - began)) -lt 20'
  expect_true "  and nothing reached the feed repository" \
    test "$(git -C "$t/remote" log -1 --format=%s)" != "nightly: refused"

  # Two publishes at once (docs/release.md, section 1.7). The feed repository
  # is bare, like GitHub's, and refuses non-fast-forward pushes, so a forced
  # push would fail; its post-receive hook checks main out into pages/, the
  # stand-in for Pages. A pre-push hook, given to this run's git only
  # (core.hooksPath through GIT_CONFIG_*), runs race.sh just before the
  # nightly's first push: race.sh is the other publisher, and it lands first.
  local tw
  tw="$(cd "$t" && { pwd -W 2> /dev/null || pwd; })"
  rm -rf "$t/bare.git" "$t/pages" "$t/seedwt" "$t/hooks"
  "${g[@]}" init -q --bare -b main "$t/bare.git"
  "${g[@]}" -C "$t/bare.git" config receive.denyNonFastForwards true
  printf '#!/bin/sh\nexec git -c core.autocrlf=false --work-tree="%s/pages" checkout -q -f main\n' "$tw" > "$t/bare.git/hooks/post-receive"
  chmod +x "$t/bare.git/hooks/post-receive"
  mkdir -p "$t/pages" "$t/hooks"
  # A local push runs the receiving side with the pusher's environment, so
  # core.hooksPath reaches it too: the stand-in for Pages must be there also.
  cp "$t/bare.git/hooks/post-receive" "$t/hooks/post-receive"
  "${g[@]}" init -q -b main "$t/seedwt"
  : > "$t/seedwt/.nojekyll"
  "$python" -I "$root/scripts/release/feed.py" --channel release --channel nightly --out "$t/seedwt" --empty > /dev/null
  "${g[@]}" -C "$t/seedwt" add -A
  "${g[@]}" -C "$t/seedwt" commit -q -m seed
  "${g[@]}" -C "$t/seedwt" push -q "$tw/bare.git" main
  cat > "$t/hooks/pre-push" <<'HOOK'
#!/usr/bin/env bash
cat > /dev/null
n="$(cat "$RACE_DIR/count" 2> /dev/null || echo 0)"
echo $((n + 1)) > "$RACE_DIR/count"
if [[ "$n" == 0 || -n "${RACE_EVERY:-}" ]]; then
  (
    # shellcheck disable=SC2046
    unset $(git rev-parse --local-env-vars) GIT_CONFIG_COUNT GIT_CONFIG_KEY_0 GIT_CONFIG_VALUE_0
    bash "$RACE_DIR/race.sh" >> "$RACE_DIR/log" 2>&1
  ) || exit 1
fi
date +%s >> "$RACE_DIR/times"
HOOK
  chmod +x "$t/hooks/pre-push"
  # The other publisher: the release channel's own run of this script.
  local rel="$t/relfeed" relmar="$t/glyph-0.1.1-161.0.1-win64.complete.mar"
  printf 'MAR2' > "$relmar"
  "$python" -I "$root/scripts/release/feed.py" --channel release --out "$rel" --platform win64 \
    --application-ini "$ini" --app-version 161.0.1.90 --mar "$relmar" --tag v0.1.1-161.0.1 --display-version 0.1.1-161.0.1 > /dev/null
  "$python" -I "$root/scripts/release/feed.py" --channel release --out "$rel" --empty \
    --platform linux-x86_64 --platform macos-arm64 --platform macos-x86_64 > /dev/null
  printf 'GLYPH_FEED_DEPLOY_KEY=not-a-real-key exec bash "%s/push-feed.sh" --channel release --from "%s" --message "release: other"\n' \
    "$here" "$rel" > "$t/race.sh"
  local rx64=update/release/WINNT_x86_64-msvc-x64/update.xml
  rm -f "$t/count" "$t/log" "$t/times"
  RACE_DIR="$t" GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0="$tw/hooks" \
    REPO="$url/bare.git" BASE=pages BACKOFF=2 run pass "two publishes at once: both land" \
    "serves the nightly feed" --channel nightly --from "$feed" --message "nightly: raced"
  expect_true "  the nightly's first push was rejected, then it retried" grep -q "rejected: its main moved" <<<"$last"
  # times holds when each push attempt left the hook: the retry came at
  # least FEED_BACKOFF (2 s) after the rejected one.
  expect_true "  after a pause of at least FEED_BACKOFF" test $(($(sed -n 2p "$t/times") - $(sed -n 1p "$t/times"))) -ge 2
  expect_true "  the release publish landed while the nightly's waited" grep -q "serves the release feed" "$t/log"
  expect_true "  main holds the nightly's files" cmp -s "$feed/$x64" "$t/pages/$x64"
  expect_true "  and still the release's" cmp -s "$rel/$rx64" "$t/pages/$rx64"
  expect_true "  main is seed, release, nightly, in that order" \
    test "$(git -C "$t/bare.git" log --format=%s main | tr '\n' '|')" = "nightly: raced|release: other|seed|"
  expect_true "  the nightly's commit touches only update/nightly" \
    test "$(git -C "$t/bare.git" diff --name-only main~1 main | grep -vc '^update/nightly/')" = 0
  # Another publish of the same channel lands first: the retry must not
  # overwrite it.
  printf 'set -e\nrm -rf "%s/other"\ngit clone -q "%s/bare.git" "%s/other"\nmkdir -p "%s/other/update/nightly"\necho rollback > "%s/other/update/nightly/marker"\ngit -C "%s/other" add -A\ngit -C "%s/other" -c user.name=o -c user.email=o@invalid commit -q -m "nightly: by hand"\ngit -C "%s/other" push -q origin HEAD:main\n' \
    "$tw" "$tw" "$tw" "$tw" "$tw" "$tw" "$tw" "$tw" > "$t/race.sh"
  rm -f "$t/count" "$t/log"
  RACE_DIR="$t" GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0="$tw/hooks" \
    REPO="$url/bare.git" BASE=pages BACKOFF=0 run fail "the same channel published meanwhile" "not overwriting it" \
    --channel nightly --empty --message "nightly: second"
  expect_true "  and the other publish is still on main" \
    test "$(git -C "$t/bare.git" log -1 --format=%s main)" = "nightly: by hand"
  # Another publisher pushes before every attempt: 5 attempts, then it fails,
  # and its commit never lands.
  printf 'set -e\nrm -rf "%s/other"\ngit clone -q "%s/bare.git" "%s/other"\ngit -C "%s/other" -c user.name=o -c user.email=o@invalid commit -q --allow-empty -m other\ngit -C "%s/other" push -q origin HEAD:main\n' \
    "$tw" "$tw" "$tw" "$tw" "$tw" > "$t/race.sh"
  rm -f "$t/count" "$t/log"
  RACE_DIR="$t" RACE_EVERY=1 GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0="$tw/hooks" \
    REPO="$url/bare.git" BASE=pages run fail "main moves before every attempt" "still rejected after 5 attempts" \
    --channel nightly --empty --message "nightly: never"
  expect_true "  it pushed 5 times" test "$(cat "$t/count")" = 5
  expect_true "  and its commit never landed" eval '! git -C "$t/bare.git" log --format=%s main | grep -q "nightly: never"'
  expect_true "every run deleted its temporary folder, and the key with it" test -z "$(ls -A "$t/tmpdir")"

  # Over SSH: a stand-in ssh, first on PATH (GIT_SSH_COMMAND names plain
  # ssh), records how it was started and the key and host files it was
  # given, then refuses the connection.
  mkdir -p "$t/bin"
  cat > "$t/bin/ssh" <<'STUB'
#!/usr/bin/env bash
seen="$*" key="" hosts=""
for a in "$@"; do
  case "$a" in UserKnownHostsFile=*) hosts="${a#UserKnownHostsFile=}" ;; esac
done
while (($#)); do
  [[ "$1" == -i ]] && key="$2"
  shift
done
{
  echo "args: $seen"
  echo "key: $(stat -c %a "$key") $(cat "$key")"
  echo "dir: $(stat -c %a "$(dirname "$key")")"
  echo "hosts: $(cat "$hosts")"
  echo "env: ${GLYPH_FEED_DEPLOY_KEY-not set}"
} > "$STUB_LOG"
exit 255
STUB
  chmod +x "$t/bin/ssh"
  if stat -c %a "$t/bin/ssh" > /dev/null 2>&1; then
    seed yes
    PATH="$t/bin:$PATH" STUB_LOG="$t/ssh.log" REPO="git@github.com:nich1/glyph-updates.git" \
      run fail "over SSH: a refused connection fails" "could not clone git@github.com:nich1/glyph-updates.git" \
      --channel nightly --empty --message m
    : > "$t/mode"
    chmod 600 "$t/mode"
    if [[ "$(stat -c %a "$t/mode")" == 600 ]]; then
      expect_true "over SSH: the key file is 600 and holds the key" grep -qx 'key: 600 not-a-real-key' "$t/ssh.log"
      expect_true "over SSH: its folder is 700" grep -qx 'dir: 700' "$t/ssh.log"
    else
      # Git for Windows: chmod does not change what stat reports.
      echo "SKIP  over SSH: file modes (this file system has no Unix modes)"
      expect_true "over SSH: the key file holds the key" grep -q ' not-a-real-key$' "$t/ssh.log"
    fi
    expect_true "over SSH: only the given key, and the host key must match" \
      grep -qF -- '-o IdentitiesOnly=yes -o StrictHostKeyChecking=yes' "$t/ssh.log"
    expect_true "over SSH: the only known host is github.com's Ed25519 key" \
      grep -qxF "hosts: $GITHUB_HOST_KEY" "$t/ssh.log"
    expect_true "over SSH: ssh does not inherit GLYPH_FEED_DEPLOY_KEY" grep -qx 'env: not set' "$t/ssh.log"
    expect_true "over SSH: the temporary folder is gone after the failure" test -z "$(ls -A "$t/tmpdir")"
  else
    echo "SKIP  over SSH: no GNU stat"
  fi

  if ((fails)); then
    echo "push-feed.sh selftest FAILED: $fails"
    return 1
  fi
  echo "push-feed.sh selftest passed"
}

if [[ "${1:-}" == selftest ]]; then
  selftest
else
  push_feed "$@"
fi

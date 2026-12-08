#!/usr/bin/env bash
# Makes this build's unsigned complete MAR (docs/release.md, sections 1.4 and
# 2), for a build job to upload beside the package. Run from the repository
# root after `mach package`.
#
#   scripts/ci/make-mar.sh PLATFORM PACKAGE APPLICATION_INI OUT
#   scripts/ci/make-mar.sh selftest
#
# PLATFORM         win64, linux-x86_64 or macos-arm64: the platform in the
#                  release's asset names (docs/release.md, section 1.6), the
#                  keys of TARGETS in scripts/release/feed.py.
# PACKAGE          what `mach repackage mar` accepts, a .zip or a .tar with a
#                  single top-level folder (python/mozbuild/mozbuild/repackaging/
#                  mar.py:29-58): the glyph-*.tar.xz (Linux), the
#                  glyph-*.win64.zip (Windows), a .tar of Glyph.app (macOS).
# APPLICATION_INI  the package's application.ini.
# OUT              the folder to write to. It gets application.ini always, and
#                  with the updater on the MAR and update-version.txt.
#
# Environment:
#   GLYPH_UPDATE_CHANNEL  release or nightly, the channel scripts/apply.sh
#                         built with (scripts/updater.sh).
#   GLYPH_VERSION         a release only: Glyph's version, 0.1.1-161.0.1
#                         (docs/DECISIONS.md, Versions). It names the MAR.
#   OBJDIR                the build's object directory; its dist/host/bin/mar
#                         is the host `mar` tool.
#   MOZCONFIG             the build's mozconfig, for mach.
#
# With the updater gate off (firefox-src/.glyph-updater says updater=off),
# there is no MAR: Firefox builds the mar tool only with the updater
# (toolkit/toolkit.mozbuild:43-45), and a build without an updater cannot
# apply one. OUT then holds only application.ini.
#
# With it on, the MAR is
#   release  glyph-<GLYPH_VERSION>-<PLATFORM>.complete.mar
#   nightly  glyph-nightly-<YYYYMMDD>-<want>-<PLATFORM>.complete.mar
#            (today's UTC date and the checked-out commit)
# the names scripts/release/feed.py requires. It is stamped with channel
# glyph-<channel> by `mach repackage mar`, then with the build's update
# version (update_version= in firefox-src/.glyph-updater) by `mar -H -V -i`
# (modules/libmar/tool/mar.c:262-277, which rewrites an unsigned MAR's product
# information): mar.py stamps application.ini's Version, Firefox's (mar.py:65),
# and the updater refuses a MAR that is not newer than its own update version
# (patches/updater/030-update-version.patch). The script reads the MAR back
# with `mar -T`, and for Windows and Linux runs feed.py on it, so a name or
# version the feed would refuse fails the build, not the release. feed.py
# refuses any macOS update while the macOS feed stays empty (docs/DECISIONS.md,
# Releases), so the macOS MAR is checked by `mar -T` only.
#
# Bash 3.2 and BSD tools (macOS runs it).
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"

die() {
  echo "make-mar.sh: $*" >&2
  exit 1
}

# python3, or python where python3 is only a stub (Windows).
python=""
for candidate in python3 python; do
  if command -v "$candidate" > /dev/null 2>&1 && "$candidate" -c 'import sys' > /dev/null 2>&1; then
    python="$candidate"
    break
  fi
done

uv_re='^[0-9]+\.[0-9]+\.[0-9]+\.[1-9][0-9]*$'
glyph_re='^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)-([0-9]+\.[0-9]+(\.[0-9]+)?)$'

make_mar() {
  local platform="$1" package="$2" ini="$3" out="$4" arch channel marker gate marker_channel uv
  case "$platform" in
    win64 | linux-x86_64) arch=x86_64 ;;
    macos-arm64) arch=aarch64 ;;
    *) die "platform '$platform' is not win64, linux-x86_64 or macos-arm64." ;;
  esac
  channel="${GLYPH_UPDATE_CHANNEL:-}"
  case "$channel" in
    release | nightly) ;;
    *) die "GLYPH_UPDATE_CHANNEL is '$channel'; it must be release or nightly." ;;
  esac
  [[ -f "$package" ]] || die "no package at $package."
  [[ -f "$ini" ]] || die "no application.ini at $ini."
  mkdir -p "$out"
  out="$(cd "$out" && pwd)"
  package="$(cd "$(dirname "$package")" && pwd)/$(basename "$package")"
  cp "$ini" "$out/application.ini"
  ini="$out/application.ini"

  marker="$root/firefox-src/.glyph-updater"
  [[ -f "$marker" ]] || die "no $marker: run scripts/apply.sh first."
  gate="$(sed -n 's/^updater=//p' "$marker")"
  if [[ "$gate" == off ]]; then
    echo "No MAR: the updater gate is off (firefox-src/.glyph-updater), so this build has no updater and no mar tool."
    return 0
  fi
  [[ "$gate" == on ]] || die "firefox-src/.glyph-updater says updater='$gate', not on or off."
  marker_channel="$(sed -n 's/^channel=//p' "$marker")"
  [[ "$marker_channel" == "$channel" ]] \
    || die "the build is for channel '$marker_channel' (firefox-src/.glyph-updater), not GLYPH_UPDATE_CHANNEL '$channel'."
  uv="$(sed -n 's/^update_version=//p' "$marker")"
  [[ "$uv" =~ $uv_re ]] || die "firefox-src/.glyph-updater has update_version='$uv', not Firefox's version and a build number like 161.0.1.812."

  local name sha firefox
  if [[ "$channel" == release ]]; then
    [[ -n "${GLYPH_VERSION:-}" ]] || die "a release build needs GLYPH_VERSION, Glyph's version like 0.1.1-161.0.1."
    [[ "$GLYPH_VERSION" =~ $glyph_re ]] \
      || die "GLYPH_VERSION is '$GLYPH_VERSION', not Glyph's number then the Firefox base, like 0.1.1-161.0.1."
    firefox="$(tr -d '[:space:]' < "$root/version")"
    [[ "${BASH_REMATCH[4]}" == "$firefox" ]] \
      || die "GLYPH_VERSION '$GLYPH_VERSION' names Firefox ${BASH_REMATCH[4]}; this build is Firefox $firefox (version)."
    name="glyph-$GLYPH_VERSION-$platform.complete.mar"
  else
    sha="$(cd "$root" && git rev-parse HEAD)" || die "git rev-parse HEAD failed in $root."
    name="glyph-nightly-$(date -u +%Y%m%d)-$(printf '%s' "$sha" | cut -c1-7)-$platform.complete.mar"
  fi

  local mar="${OBJDIR:?OBJDIR is not set}/dist/host/bin/mar"
  [[ "$mar" == /* ]] || mar="$root/$mar"
  [[ -x "$mar" ]] || die "no host mar tool at $mar, though the updater is on."

  echo "Making $name: channel glyph-$channel, update version $uv, from $package"
  (cd "$root/firefox-src" && ./mach repackage mar --input "$package" --mar "$mar" --arch "$arch" \
    --mar-channel-id "glyph-$channel" --output "$out/$name") || die "mach repackage mar failed."
  "$mar" -H "glyph-$channel" -V "$uv" -i "$out/$name" || die "mar -i could not stamp $name."

  local info
  info="$("$mar" -T "$out/$name" 2>&1)" || die "mar -T cannot read $name: $info"
  echo "$info" | sed -n 1,6p
  grep -qxF "    - MAR channel name: glyph-$channel" <<<"$info" \
    || die "$name's channel is not glyph-$channel."
  grep -qxF "    - Product version: $uv" <<<"$info" \
    || die "$name's version is not the build's update version $uv."
  # mar -T prints a signature count only when the MAR has a signature block.
  ! grep -qE "Signature block found with [1-9]" <<<"$info" || die "$name is signed; the build makes it unsigned."
  printf '%s\n' "$uv" > "$out/update-version.txt"

  if [[ "$platform" != macos-arm64 ]]; then
    local tag=nightly feed
    local display=()
    if [[ "$channel" == release ]]; then
      tag="v$GLYPH_VERSION"
      display=(--display-version "$GLYPH_VERSION")
    fi
    feed="$(mktemp -d)"
    [[ -n "$python" ]] || die "checking the MAR with scripts/release/feed.py needs python3."
    "$python" -I "$root/scripts/release/feed.py" --channel "$channel" --out "$feed" --platform "$platform" \
      --application-ini "$ini" --app-version "$uv" --mar "$out/$name" --tag "$tag" ${display[@]+"${display[@]}"} \
      > /dev/null || { rm -rf "$feed"; die "scripts/release/feed.py refuses $name (above)."; }
    rm -rf "$feed"
    echo "scripts/release/feed.py accepts it for the $channel channel."
  fi

  local size
  size="$(wc -c < "$out/$name" | tr -d ' ')"
  echo "MAR: $out/$name ($size bytes), update version $uv"
  if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    echo "Unsigned MAR \`$name\`: $size bytes, channel \`glyph-$channel\`, update version \`$uv\`." >> "$GITHUB_STEP_SUMMARY"
  fi
}

# --- selftest -------------------------------------------------------------------

# A fake checkout (this script, feed.py, `version`, a git history), a fake
# mach that writes a MAR and a fake mar that stamps and reads it, so every
# refusal and both names are tried in seconds.
cmd_selftest() {
  [[ -n "$python" ]] || { echo "SKIP: no python3"; return 0; }
  local failures=0
  tmp="$(mktemp -d)"
  trap 'cd /; rm -rf "$tmp"' EXIT
  cd "$tmp"
  local today
  today="$(date -u +%Y%m%d)"

  fresh() { # gate channel update_version
    rm -rf repo out
    mkdir -p repo/scripts/ci repo/scripts/release repo/firefox-src repo/obj/dist/host/bin
    cp "$root/scripts/ci/make-mar.sh" repo/scripts/ci/
    cp "$root/scripts/release/feed.py" repo/scripts/release/
    printf '161.0.1\n' > repo/version
    git -C repo init -q
    git -C repo -c user.name=selftest -c user.email=selftest@invalid -c commit.gpgsign=false \
      commit -q --allow-empty -m one
    if [[ "$1" == on ]]; then
      printf 'updater=on\nchannel=%s\nupdate_version=%s\n' "$2" "$3" > repo/firefox-src/.glyph-updater
    else
      printf 'updater=off\n' > repo/firefox-src/.glyph-updater
    fi
    # mach repackage mar: writes a MAR with channel and Firefox's version.
    cat > repo/firefox-src/mach <<'EOF'
#!/usr/bin/env bash
out="" ch=""
while [ $# -gt 0 ]; do
  case "$1" in --output) out="$2"; shift ;; --mar-channel-id) ch="$2"; shift ;; esac
  shift
done
printf 'channel=%s\nversion=161.0.1\nsigned=0\n' "$ch" > "$out"
EOF
    # mar -i rewrites channel and version; mar -T prints them as mar.c does.
    cat > repo/obj/dist/host/bin/mar <<'EOF'
#!/usr/bin/env bash
if [ "$1" = -T ]; then
  . "$2"
  echo "Signature block found with $signed signatures"
  echo "    - MAR channel name: $channel"
  echo "    - Product version: $version"
  exit 0
fi
[ -n "${FAKE_MAR_BROKEN:-}" ] && exit 0
printf 'channel=%s\nversion=%s\nsigned=%s\n' "$2" "$4" "${FAKE_MAR_SIGNED:-0}" > "$6"
EOF
    chmod +x repo/firefox-src/mach repo/obj/dist/host/bin/mar
    printf 'glyph/\n' > pkg.tar
    printf '[App]\nVersion=161.0.1\nBuildID=20261207120000\n[Gecko]\nMaxVersion=161.0.1\n' > application.ini
  }
  run() { # expect(pass|fail) name message-substring platform [env...]
    local expect="$1" name="$2" want="$3" platform="$4" out rc=0
    shift 4
    out="$(env OBJDIR=obj "$@" bash repo/scripts/ci/make-mar.sh "$platform" pkg.tar application.ini out 2>&1)" || rc=$?
    if [[ "$expect" == pass && $rc -ne 0 ]] || [[ "$expect" == fail && $rc -eq 0 ]] || ! grep -qF -- "$want" <<<"$out"; then
      echo "FAIL  $name: expected $expect with '$want', got exit $rc:"
      sed 's/^/        /' <<<"$out"
      failures=$((failures + 1))
      return 0
    fi
    echo "ok    $name"
  }
  expect_true() { # name command...
    local name="$1"
    shift
    if "$@"; then echo "ok    $name"; else echo "FAIL  $name"; failures=$((failures + 1)); fi
  }
  only_ini() { [[ "$(ls out)" == application.ini ]]; }
  local want
  nightly_name() { echo "glyph-nightly-$today-$(git -C repo rev-parse HEAD | cut -c1-7)-$1.complete.mar"; }

  fresh off
  run pass "gate off: no MAR" "No MAR: the updater gate is off" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly
  expect_true "gate off: only application.ini" only_ini
  fresh off
  run fail "gate off: the channel is still checked" "must be release or nightly" linux-x86_64 GLYPH_UPDATE_CHANNEL=beta
  fresh off
  rm repo/firefox-src/.glyph-updater
  run fail "no marker" "run scripts/apply.sh first" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly
  fresh off
  printf 'updater=maybe\n' > repo/firefox-src/.glyph-updater
  run fail "marker neither on nor off" "not on or off" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly

  fresh on nightly 161.0.1.812
  want="$(nightly_name linux-x86_64)"
  run pass "nightly, Linux" "accepts it for the nightly channel" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly
  expect_true "nightly, Linux: named $want" test -f "out/$want"
  expect_true "nightly, Linux: stamped with the update version" grep -qx 'version=161.0.1.812' "out/$want"
  expect_true "nightly, Linux: stamped glyph-nightly" grep -qx 'channel=glyph-nightly' "out/$want"
  expect_true "nightly, Linux: update-version.txt" grep -qx '161.0.1.812' out/update-version.txt
  expect_true "nightly, Linux: application.ini" test -f out/application.ini
  fresh on nightly 161.0.1.812
  run pass "nightly, macOS: no feed check" "update version 161.0.1.812" macos-arm64 GLYPH_UPDATE_CHANNEL=nightly
  expect_true "nightly, macOS: named for macos-arm64" test -f "out/$(nightly_name macos-arm64)"

  fresh on release 161.0.1.812
  run pass "release, Windows" "accepts it for the release channel" win64 GLYPH_UPDATE_CHANNEL=release GLYPH_VERSION=0.1.1-161.0.1
  expect_true "release, Windows: named glyph-0.1.1-161.0.1-win64.complete.mar" test -f out/glyph-0.1.1-161.0.1-win64.complete.mar
  fresh on release 161.0.1.812
  run fail "release without GLYPH_VERSION" "needs GLYPH_VERSION" win64 GLYPH_UPDATE_CHANNEL=release
  fresh on release 161.0.1.812
  run fail "release, old version format" "not Glyph's number then the Firefox base" win64 GLYPH_UPDATE_CHANNEL=release GLYPH_VERSION=0.1.0-beta.2
  fresh on release 161.0.1.812
  run fail "release, GLYPH_VERSION with a v" "not Glyph's number" win64 GLYPH_UPDATE_CHANNEL=release GLYPH_VERSION=v0.1.1-161.0.1
  fresh on release 161.0.1.812
  run fail "release, another Firefox base" "names Firefox 162.0" win64 GLYPH_UPDATE_CHANNEL=release GLYPH_VERSION=0.1.1-162.0

  fresh on release 161.0.1.812
  run fail "built for release, asked for nightly" "is for channel 'release'" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly
  fresh on nightly 161.0.1
  run fail "update version without a build number" "not Firefox's version and a build number" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly
  fresh on nightly ""
  run fail "no update version" "update_version=''" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly
  fresh on nightly 161.0.1.812
  rm pkg.tar
  run fail "no package" "no package at pkg.tar" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly
  fresh on nightly 161.0.1.812
  rm application.ini
  run fail "no application.ini" "no application.ini at application.ini" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly
  fresh on nightly 161.0.1.812
  run fail "unknown platform" "is not win64" linux-x64 GLYPH_UPDATE_CHANNEL=nightly
  fresh on nightly 161.0.1.812
  rm repo/obj/dist/host/bin/mar
  run fail "no mar tool" "no host mar tool" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly
  fresh on nightly 161.0.1.812
  run fail "mar -i did not stamp" "not the build's update version" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly FAKE_MAR_BROKEN=1
  fresh on nightly 161.0.1.812
  run fail "a signed MAR" "is signed" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly FAKE_MAR_SIGNED=1
  fresh on nightly 162.0.0.812
  run fail "feed.py refuses an update version on another Firefox" "feed.py refuses" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly

  if ((failures)); then
    echo "make-mar.sh selftest FAILED: $failures"
    return 1
  fi
  echo "make-mar.sh selftest passed"
}

if [[ "${1:-}" == selftest ]]; then
  cmd_selftest
elif [[ $# -eq 4 ]]; then
  make_mar "$@"
else
  die "usage: scripts/ci/make-mar.sh PLATFORM PACKAGE APPLICATION_INI OUT | selftest"
fi

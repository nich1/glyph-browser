#!/usr/bin/env bash
# Makes this build's unsigned complete MAR (docs/release.md, sections 1.4 and
# 2), for a build job to upload beside the package. Run from the repository
# root after `mach package`.
#
#   scripts/ci/make-mar.sh PLATFORM PACKAGE APPLICATION_INI OUT
#   scripts/ci/make-mar.sh check-inputs     the inputs alone, before a build
#   scripts/ci/make-mar.sh nightly-stem [REV]
#   scripts/ci/make-mar.sh selftest
#
# PLATFORM         win64, linux-x86_64, macos-arm64 or macos-x86_64: the
#                  platform in the release's asset names (docs/release.md,
#                  section 1.6), the keys of TARGETS in scripts/release/feed.py.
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
# check-inputs checks GLYPH_UPDATE_CHANNEL and, for a release, GLYPH_VERSION
# (its form, and that its Firefox base is `version`), so a build job can fail
# in its first minute instead of after the build. Making the MAR checks them
# again.
#
# nightly-stem prints nightly-<YYYYMMDD>-<sha7> for REV (default HEAD): the
# UTC date of the commit and its first seven hex digits. The nightly MAR and
# .github/workflows/nightly.yml's installer both take their names from it, so
# the nightly's assets share one stem (docs/release.md, section 2).
#
# With the updater gate off (firefox-src/.glyph-updater says updater=off),
# there is no MAR: Firefox builds the mar tool only with the updater
# (toolkit/toolkit.mozbuild:43-45), and a build without an updater cannot
# apply one. OUT then holds only application.ini.
#
# With it on, the MAR is
#   release  glyph-<GLYPH_VERSION>-<PLATFORM>.complete.mar
#   nightly  glyph-<nightly-stem>-<PLATFORM>.complete.mar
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
# Releases), so the macOS MARs (arm64 and x86_64) are checked by `mar -T` only.
#
# --arch picks the xz branch filter for the MAR's files: x86_64 gets --x86,
# aarch64 none (python/mozbuild/mozbuild/repackaging/mar.py:20-26 at 162.0.1);
# the updater's xz decoder accepts both on every platform
# (modules/xz-embedded/moz.build:22-25).
#
# It also reads the package's own update channel, the default of
# app.update.channel that picks the feed (toolkit/modules/UpdateUtils.sys.mjs:
# 36-41), and fails unless it is GLYPH_UPDATE_CHANNEL: a build whose updater
# takes only glyph-nightly MARs but asks the release feed would never update.
# Windows and Linux ship it in defaults/pref/channel-prefs.js; macOS compiles
# it into Contents/Frameworks/ChannelPrefs.framework/ChannelPrefs
# (modules/libpref/Preferences.cpp:6175-6194, browser/app/moz.build:98),
# where it is looked for as a C string.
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
# glyph_re, Glyph's version form, shared with the release scripts.
# shellcheck source=scripts/release/glyph-version.sh
. "$root/scripts/release/glyph-version.sh"

# Sets channel; for a release, checks GLYPH_VERSION against `version`.
check_inputs() {
  local firefox
  channel="${GLYPH_UPDATE_CHANNEL:-}"
  case "$channel" in
    release | nightly) ;;
    *) die "GLYPH_UPDATE_CHANNEL is '$channel'; it must be release or nightly." ;;
  esac
  [[ "$channel" == release ]] || return 0
  [[ -n "${GLYPH_VERSION:-}" ]] || die "a release build needs GLYPH_VERSION, Glyph's version like 0.1.1-161.0.1."
  [[ "$GLYPH_VERSION" =~ $glyph_re ]] \
    || die "GLYPH_VERSION is '$GLYPH_VERSION', not Glyph's number then the Firefox base, like 0.1.1-161.0.1."
  firefox="$(tr -d '[:space:]' < "$root/version")"
  [[ "${BASH_REMATCH[4]}" == "$firefox" ]] \
    || die "GLYPH_VERSION '$GLYPH_VERSION' is based on Firefox ${BASH_REMATCH[4]}, but this checkout's version is $firefox."
}

nightly_stem() {
  local rev="${1:-HEAD}" sha day
  sha="$(cd "$root" && git rev-parse --verify "$rev^{commit}" 2> /dev/null)" || die "no commit '$rev' in $root."
  day="$(cd "$root" && TZ=UTC git log -1 --format=%cd --date=format-local:%Y%m%d "$sha")" \
    || die "git log failed for $sha."
  [[ "$day" =~ ^[0-9]{8}$ ]] || die "the commit date of $sha is '$day', not YYYYMMDD."
  printf 'nightly-%s-%s\n' "$day" "$(printf '%s' "$sha" | cut -c1-7)"
}

# check_package_channel PACKAGE PLATFORM CHANNEL: the package's own update
# channel is CHANNEL (see the header).
check_package_channel() {
  [[ -n "$python" ]] || die "reading the package's update channel needs python3."
  "$python" -I - "$@" <<'PY' || die "the package's update channel is not $3 (above)."
import re, sys, tarfile, zipfile

pkg, platform, channel = sys.argv[1:]
other = {"release": "nightly", "nightly": "release"}[channel]
if platform.startswith("macos-"):
    suffix = ".app/Contents/Frameworks/ChannelPrefs.framework/ChannelPrefs"
else:
    suffix = "/defaults/pref/channel-prefs.js"


def found():
    if zipfile.is_zipfile(pkg):
        with zipfile.ZipFile(pkg) as z:
            return [z.read(n) for n in z.namelist() if n.endswith(suffix)]
    with tarfile.open(pkg) as t:
        return [t.extractfile(m).read() for m in t if m.isfile() and m.name.endswith(suffix)]


files = found()
if len(files) != 1:
    sys.exit(f"expected one *{suffix} in {pkg}, found {len(files)}")
data = files[0]
if platform.startswith("macos-"):
    def has(c):
        return re.search(rb"(?<![\x20-\x7e])" + c.encode() + rb"\x00", data) is not None
    if not has(channel) or has(other):
        sys.exit(f"ChannelPrefs holds {channel!r}: {has(channel)}, {other!r}: {has(other)}")
else:
    line = f'pref("app.update.channel", "{channel}");'
    lines = data.decode("utf-8").replace("\r", "").split("\n")
    if lines.count(line) != 1 or any("app.update.channel" in l and l != line for l in lines):
        sys.exit(f"channel-prefs.js does not set {line}")
print(f"The package's update channel is {channel}.")
PY
}

make_mar() {
  local platform="$1" package="$2" ini="$3" out="$4" arch marker gate marker_channel uv
  case "$platform" in
    win64 | linux-x86_64 | macos-x86_64) arch=x86_64 ;;
    macos-arm64) arch=aarch64 ;;
    *) die "platform '$platform' is not win64, linux-x86_64, macos-arm64 or macos-x86_64." ;;
  esac
  check_inputs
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
  check_package_channel "$package" "$platform" "$channel"

  local name
  if [[ "$channel" == release ]]; then
    name="glyph-$GLYPH_VERSION-$platform.complete.mar"
  else
    name="glyph-$(nightly_stem HEAD)-$platform.complete.mar"
  fi

  local mar="${OBJDIR:?OBJDIR is not set}/dist/host/bin/mar"
  [[ "$mar" == /* ]] || mar="$root/$mar"
  [[ -x "$mar" ]] || die "no host mar tool at $mar, though the updater is on."

  echo "Making $name: channel glyph-$channel, update version $uv, arch $arch, from $package"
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

  if [[ "$platform" != macos-* ]]; then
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
# mach that writes a MAR and a fake mar that stamps and reads it, and small
# real packages, so every refusal and both names are tried in seconds.
cmd_selftest() {
  [[ -n "$python" ]] || { echo "SKIP: no python3"; return 0; }
  local failures=0
  tmp="$(mktemp -d)"
  trap 'cd /; rm -rf "$tmp"' EXIT
  cd "$tmp"
  # The commit's date, UTC, which the nightly stem carries; 23:30 in UTC-5
  # is the next day in UTC, so a stem in local time would differ.
  local commit_date='2026-12-07T23:30:00-05:00' day=20261208

  # pkg KIND CHANNEL: a small package holding the update channel where the
  # real one does. KIND is tar (Linux), zip (Windows) or mac (a .tar of
  # Glyph.app). CHANNEL "two" puts the file in twice; "both" names nightly
  # and release in it.
  pkg() {
    "$python" -I - "$1" "$2" <<'PY'
import io, sys, tarfile, zipfile
kind, channel = sys.argv[1:]
if kind == "mac":
    path = "Glyph.app/Contents/Frameworks/ChannelPrefs.framework/ChannelPrefs"
    names = ["nightly", "release"] if channel == "both" else [channel]
    body = b"\xcf\xfa\xed\xfe\x00\x00" + b"\x00".join(n.encode() for n in names) + b"\x00\x00\x01"
else:
    path = "glyph/defaults/pref/channel-prefs.js"
    names = ["nightly", "release"] if channel == "both" else [channel]
    body = ("// channel prefs\n" + "".join('pref("app.update.channel", "%s");\n' % n for n in names)).encode()
paths = [path, path] if channel == "two" else [path]
if kind == "zip":
    with zipfile.ZipFile("pkg.zip", "w") as z:
        for i, p in enumerate(paths):
            z.writestr(p if i == 0 else p.replace("glyph/", "glyph/x/"), body)
else:
    with tarfile.open("pkg.tar", "w") as t:
        for i, p in enumerate(paths):
            info = tarfile.TarInfo(p if i == 0 else p.replace("/Contents/", "/Contents/x/"))
            info.size = len(body)
            t.addfile(info, io.BytesIO(body))
PY
  }
  fresh() { # gate channel update_version
    rm -rf repo out pkg.tar pkg.zip
    mkdir -p repo/scripts/ci repo/scripts/release repo/firefox-src repo/obj/dist/host/bin
    cp "$root/scripts/ci/make-mar.sh" repo/scripts/ci/
    cp "$root/scripts/release/feed.py" repo/scripts/release/
    cp "$root/scripts/release/glyph-version.sh" repo/scripts/release/
    printf '161.0.1\n' > repo/version
    git -C repo init -q
    GIT_COMMITTER_DATE="$commit_date" git -C repo -c user.name=selftest -c user.email=selftest@invalid \
      -c commit.gpgsign=false commit -q --allow-empty -m one
    if [[ "$1" == on ]]; then
      printf 'updater=on\nchannel=%s\nupdate_version=%s\n' "$2" "$3" > repo/firefox-src/.glyph-updater
    else
      printf 'updater=off\n' > repo/firefox-src/.glyph-updater
    fi
    # mach repackage mar: writes a MAR with channel, Firefox's version and the arch.
    cat > repo/firefox-src/mach <<'EOF'
#!/usr/bin/env bash
out="" ch="" arch=""
while [ $# -gt 0 ]; do
  case "$1" in --output) out="$2"; shift ;; --mar-channel-id) ch="$2"; shift ;; --arch) arch="$2"; shift ;; esac
  shift
done
printf 'channel=%s\nversion=161.0.1\nsigned=0\narch=%s\n' "$ch" "$arch" > "$out"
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
. "$6"
printf 'channel=%s\nversion=%s\nsigned=%s\narch=%s\n' "${FAKE_MAR_CHANNEL:-$2}" "$4" "${FAKE_MAR_SIGNED:-0}" "$arch" > "$6"
EOF
    chmod +x repo/firefox-src/mach repo/obj/dist/host/bin/mar
    pkg tar "${2:-nightly}"
    printf '[App]\nVersion=161.0.1\nBuildID=20261207120000\n[Gecko]\nMaxVersion=161.0.1\n' > application.ini
  }
  run() { # expect(pass|fail) name message-substring platform [env...]; PKG names the package
    local expect="$1" name="$2" want="$3" platform="$4" out rc=0
    shift 4
    out="$(env OBJDIR=obj "$@" bash repo/scripts/ci/make-mar.sh "$platform" "${PKG:-pkg.tar}" application.ini out 2>&1)" || rc=$?
    check_result "$expect" "$name" "$want" "$rc" "$out"
  }
  run_cmd() { # expect name message-substring command [env...]: a subcommand
    local expect="$1" name="$2" want="$3" cmd="$4" out rc=0
    shift 4
    out="$(env "$@" bash repo/scripts/ci/make-mar.sh $cmd 2>&1)" || rc=$?
    check_result "$expect" "$name" "$want" "$rc" "$out"
  }
  check_result() {
    if [[ "$1" == pass && $4 -ne 0 ]] || [[ "$1" == fail && $4 -eq 0 ]] || ! grep -qF -- "$3" <<<"$5"; then
      echo "FAIL  $2: expected $1 with '$3', got exit $4:"
      sed 's/^/        /' <<<"$5"
      failures=$((failures + 1))
      return 0
    fi
    echo "ok    $2"
  }
  expect_true() { # name command...
    local name="$1"
    shift
    if "$@"; then echo "ok    $name"; else echo "FAIL  $name"; failures=$((failures + 1)); fi
  }
  only_ini() { [[ "$(ls out)" == application.ini ]]; }
  no_out() { [[ ! -e out ]]; }
  local want
  nightly_name() { echo "glyph-nightly-$day-$(git -C repo rev-parse HEAD | cut -c1-7)-$1.complete.mar"; }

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
  expect_true "nightly, Linux: named $want (the commit's UTC date)" test -f "out/$want"
  expect_true "nightly, Linux: stamped with the update version" grep -qx 'version=161.0.1.812' "out/$want"
  expect_true "nightly, Linux: stamped glyph-nightly" grep -qx 'channel=glyph-nightly' "out/$want"
  expect_true "nightly, Linux: arch x86_64" grep -qx 'arch=x86_64' "out/$want"
  expect_true "nightly, Linux: update-version.txt" grep -qx '161.0.1.812' out/update-version.txt
  expect_true "nightly, Linux: application.ini" test -f out/application.ini
  fresh on nightly 161.0.1.812
  pkg mac nightly
  PKG=pkg.tar run pass "nightly, macOS: no feed check" "update version 161.0.1.812" macos-arm64 GLYPH_UPDATE_CHANNEL=nightly
  expect_true "nightly, macOS: named for macos-arm64" test -f "out/$(nightly_name macos-arm64)"
  expect_true "nightly, macOS: arch aarch64" grep -qx 'arch=aarch64' "out/$(nightly_name macos-arm64)"
  fresh on nightly 161.0.1.812
  pkg mac nightly
  PKG=pkg.tar run pass "nightly, Intel Mac: no feed check" "update version 161.0.1.812" macos-x86_64 GLYPH_UPDATE_CHANNEL=nightly
  expect_true "nightly, Intel Mac: named for macos-x86_64" test -f "out/$(nightly_name macos-x86_64)"
  expect_true "nightly, Intel Mac: arch x86_64" grep -qx 'arch=x86_64' "out/$(nightly_name macos-x86_64)"
  fresh on release 161.0.1.812
  pkg mac release
  PKG=pkg.tar run pass "release, Intel Mac" "update channel is release" macos-x86_64 GLYPH_UPDATE_CHANNEL=release GLYPH_VERSION=0.1.1-161.0.1
  expect_true "release, Intel Mac: named glyph-0.1.1-161.0.1-macos-x86_64.complete.mar" test -f out/glyph-0.1.1-161.0.1-macos-x86_64.complete.mar

  fresh on release 161.0.1.812
  rm pkg.tar
  pkg zip release
  PKG=pkg.zip run pass "release, Windows" "accepts it for the release channel" win64 GLYPH_UPDATE_CHANNEL=release GLYPH_VERSION=0.1.1-161.0.1
  expect_true "release, Windows: named glyph-0.1.1-161.0.1-win64.complete.mar" test -f out/glyph-0.1.1-161.0.1-win64.complete.mar
  expect_true "release, Windows: arch x86_64" grep -qx 'arch=x86_64' out/glyph-0.1.1-161.0.1-win64.complete.mar
  fresh on release 161.0.1.812
  run fail "release without GLYPH_VERSION" "needs GLYPH_VERSION" win64 GLYPH_UPDATE_CHANNEL=release
  fresh on release 161.0.1.812
  run fail "release, old version format" "not Glyph's number then the Firefox base" win64 GLYPH_UPDATE_CHANNEL=release GLYPH_VERSION=0.1.0-beta.2
  fresh on release 161.0.1.812
  run fail "release, GLYPH_VERSION with a v" "not Glyph's number" win64 GLYPH_UPDATE_CHANNEL=release GLYPH_VERSION=v0.1.1-161.0.1
  # macOS has no feed.py check, so only check_inputs refuses this one there.
  fresh on release 161.0.1.812
  pkg mac release
  PKG=pkg.tar run fail "release, another Firefox base (macOS)" "this checkout's version is 161.0.1" macos-arm64 GLYPH_UPDATE_CHANNEL=release GLYPH_VERSION=0.1.1-162.0

  # The package's own update channel.
  fresh on nightly 161.0.1.812
  pkg tar release
  run fail "Linux package on the release channel, built for nightly" "does not set pref(\"app.update.channel\", \"nightly\")" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly
  fresh on nightly 161.0.1.812
  pkg tar two
  run fail "two channel-prefs.js" "found 2" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly
  fresh on nightly 161.0.1.812
  pkg mac release
  run fail "macOS ChannelPrefs says release, built for nightly" "ChannelPrefs holds 'nightly': False" macos-arm64 GLYPH_UPDATE_CHANNEL=nightly
  fresh on nightly 161.0.1.812
  pkg mac both
  run fail "macOS ChannelPrefs names both channels" "'release': True" macos-arm64 GLYPH_UPDATE_CHANNEL=nightly
  fresh on nightly 161.0.1.812
  pkg mac release
  run fail "Intel Mac ChannelPrefs says release, built for nightly" "ChannelPrefs holds 'nightly': False" macos-x86_64 GLYPH_UPDATE_CHANNEL=nightly
  fresh on nightly 161.0.1.812
  pkg tar both
  run fail "channel-prefs.js sets the channel twice" "does not set" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly
  fresh on nightly 161.0.1.812
  pkg zip nightly
  PKG=pkg.zip run pass "Windows zip on the nightly channel" "update channel is nightly" win64 GLYPH_UPDATE_CHANNEL=nightly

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
  expect_true "unknown platform: nothing written" no_out
  fresh on nightly 161.0.1.812
  rm repo/obj/dist/host/bin/mar
  run fail "no mar tool" "no host mar tool" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly
  fresh on nightly 161.0.1.812
  printf '#!/usr/bin/env bash\nexit 1\n' > repo/firefox-src/mach
  run fail "mach repackage mar fails" "mach repackage mar failed" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly
  fresh on nightly 161.0.1.812
  run fail "mar -i did not stamp" "not the build's update version" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly FAKE_MAR_BROKEN=1
  fresh on nightly 161.0.1.812
  run fail "mar -i stamped another channel" "channel is not glyph-nightly" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly FAKE_MAR_CHANNEL=glyph-release
  fresh on nightly 161.0.1.812
  run fail "a signed MAR" "is signed" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly FAKE_MAR_SIGNED=1
  fresh on nightly 162.0.0.812
  run fail "feed.py refuses an update version on another Firefox" "feed.py refuses" linux-x86_64 GLYPH_UPDATE_CHANNEL=nightly

  # check-inputs, before any build.
  fresh off
  run_cmd pass "check-inputs: nightly" "" check-inputs GLYPH_UPDATE_CHANNEL=nightly
  run_cmd pass "check-inputs: release with a version" "" check-inputs GLYPH_UPDATE_CHANNEL=release GLYPH_VERSION=0.1.1-161.0.1
  run_cmd fail "check-inputs: release without a version" "needs GLYPH_VERSION" check-inputs GLYPH_UPDATE_CHANNEL=release GLYPH_VERSION=
  run_cmd fail "check-inputs: release, old version format" "not Glyph's number" check-inputs GLYPH_UPDATE_CHANNEL=release GLYPH_VERSION=0.1.0-beta.2
  run_cmd fail "check-inputs: another Firefox base" "this checkout's version is 161.0.1" check-inputs GLYPH_UPDATE_CHANNEL=release GLYPH_VERSION=0.1.1-161.0.2
  run_cmd fail "check-inputs: no channel" "must be release or nightly" check-inputs GLYPH_UPDATE_CHANNEL=

  # nightly-stem: the commit's UTC date, not the local one.
  run_cmd pass "nightly-stem: HEAD" "nightly-$day-$(git -C repo rev-parse HEAD | cut -c1-7)" nightly-stem TZ=America/Chicago
  run_cmd pass "nightly-stem: a named commit" "nightly-$day-" "nightly-stem $(git -C repo rev-parse HEAD)"
  run_cmd fail "nightly-stem: no such commit" "no commit 'deadbeef'" "nightly-stem deadbeef"

  if ((failures)); then
    echo "make-mar.sh selftest FAILED: $failures"
    return 1
  fi
  echo "make-mar.sh selftest passed"
}

case "${1:-}" in
  selftest) cmd_selftest ;;
  check-inputs) check_inputs; echo "Inputs: channel $channel${GLYPH_VERSION:+, Glyph $GLYPH_VERSION}" ;;
  nightly-stem) nightly_stem "${2:-HEAD}" ;;
  *)
    [[ $# -eq 4 ]] || die "usage: scripts/ci/make-mar.sh PLATFORM PACKAGE APPLICATION_INI OUT | check-inputs | nightly-stem [REV] | selftest"
    make_mar "$@"
    ;;
esac

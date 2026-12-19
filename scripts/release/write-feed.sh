#!/usr/bin/env bash
# Writes one channel's update.xml files from a staged and signed release or
# nightly (docs/release.md, sections 1.7 and 2), for nightly.yml's and
# release.yml's feed-files jobs.
#
#   scripts/release/write-feed.sh --channel C --stem STEM --stage DIR --signed DIR --out DIR
#   scripts/release/write-feed.sh selftest
#
# --stage   scripts/release/stage.sh's output: mars/<platform>/ with each
#           build's application.ini and update-version.txt, and mar-tools/
#           with the host `mar` tool.
# --signed  the signed MARs, glyph-<STEM>-<platform>.complete.mar, as
#           scripts/release/sign-mars.sh wrote them.
#
# For each platform it checks that the signed MAR is still that build's
# (`mar -T`: one signature, channel glyph-C, the build's update version),
# then runs scripts/release/feed.py on it. The nightly's tag is `nightly`; a
# release's is v<STEM> and its display version STEM (feed.py, docstring).
# macOS, the Apple-silicon and the Intel build alike, always offers nothing
# (docs/DECISIONS.md, Releases; feed.py refuses it), even with a signed MAR. A Windows or Linux platform without a signed MAR offers nothing on
# the nightly channel (a night whose build failed); on the release channel it
# is an error, because a release ships every platform.
# MAR names the `mar` tool (default: DIR/mar-tools/mar of --stage).
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/release/glyph-version.sh
. "$here/glyph-version.sh"

die() { echo "write-feed.sh: $*" >&2; exit 1; }

python=""
for candidate in python3 python; do
  if command -v "$candidate" > /dev/null 2>&1 && "$candidate" -c 'import sys' > /dev/null 2>&1; then
    python="$candidate"
    break
  fi
done

write_feed() {
  local channel="" stem="" stage="" signed="" out=""
  while (($#)); do
    case "$1" in
      --channel) channel="${2:-}"; shift 2 ;;
      --stem) stem="${2:-}"; shift 2 ;;
      --stage) stage="${2:-}"; shift 2 ;;
      --signed) signed="${2:-}"; shift 2 ;;
      --out) out="${2:-}"; shift 2 ;;
      *) die "unknown argument '$1'." ;;
    esac
  done
  [[ -n "$python" ]] || die "needs python3 for scripts/release/feed.py."
  local tag display=()
  case "$channel" in
    nightly)
      [[ "$stem" =~ ^nightly-[0-9]{8}-[0-9a-f]{7}$ ]] || die "bad nightly stem '$stem'."
      tag=nightly ;;
    release)
      [[ "$stem" =~ $glyph_re ]] || die "bad release version '$stem'."
      tag="v$stem"
      display=(--display-version "$stem") ;;
    *) die "--channel must be release or nightly." ;;
  esac
  [[ -d "$stage/mars" ]] || die "no folder $stage/mars."
  [[ -n "$out" ]] || die "give --out."
  local mar="${MAR:-$stage/mar-tools/mar}"
  mkdir -p "$out"

  local platform name uv info
  for platform in win64 linux-x86_64 macos-arm64 macos-x86_64; do
    name="glyph-$stem-$platform.complete.mar"
    if [[ "$platform" == macos-* ]] || [[ ! -f "$signed/$name" ]]; then
      if [[ "$platform" != macos-* && "$channel" == release ]]; then
        die "no signed $name: a release offers every platform but macOS."
      fi
      # macOS offers nothing until the owner has tested a real update on a
      # Mac (docs/DECISIONS.md, Releases); feed.py refuses it.
      echo "$platform: offers nothing."
      "$python" -I "$here/feed.py" --channel "$channel" --out "$out" --empty --platform "$platform" > /dev/null \
        || die "feed.py --empty failed for $platform."
      continue
    fi
    [[ -f "$stage/mars/$platform/update-version.txt" && -f "$stage/mars/$platform/application.ini" ]] \
      || die "no update-version.txt or application.ini in $stage/mars/$platform."
    uv="$(tr -d '[:space:]' < "$stage/mars/$platform/update-version.txt")"
    [[ -x "$mar" ]] || chmod +x "$mar" 2> /dev/null || true
    info="$("$mar" -T "$signed/$name" 2>&1)" || die "mar -T cannot read $name: $info"
    echo "$info" | sed -n 1,4p
    grep -qx 'Signature block found with 1 signature' <<<"$info" || die "$name does not have exactly one signature."
    grep -qxF "    - MAR channel name: glyph-$channel" <<<"$info" || die "$name's channel is not glyph-$channel."
    grep -qxF "    - Product version: $uv" <<<"$info" || die "$name's version is not the build's update version $uv."
    "$python" -I "$here/feed.py" --channel "$channel" --out "$out" --platform "$platform" \
      --application-ini "$stage/mars/$platform/application.ini" --app-version "$uv" \
      --mar "$signed/$name" --tag "$tag" ${display[@]+"${display[@]}"} > /dev/null \
      || die "feed.py refuses $name (above)."
    echo "$platform: offers $name, update version $uv."
  done
  (cd "$out" && find . -type f | sort)
}

selftest() {
  [[ -n "$python" ]] || { echo "SKIP: no python3"; return 0; }
  local t fails=0
  t="$(mktemp -d)"
  # shellcheck disable=SC2064
  trap "rm -rf '$t'" EXIT
  # A stand-in `mar -T`: prints what the file says it is (FAKE lines).
  mkdir -p "$t/bin"
  cat > "$t/bin/mar" <<'EOF'
#!/usr/bin/env bash
[ "$1" = -T ] || exit 2
sigs="$(sed -n 's/^sigs=//p' "$2")"; chan="$(sed -n 's/^chan=//p' "$2")"; ver="$(sed -n 's/^ver=//p' "$2")"
[ -n "$sigs" ] && echo "Signature block found with $sigs signature"
echo "Product info block found"
echo "    - MAR channel name: $chan"
echo "    - Product version: $ver"
EOF
  chmod +x "$t/bin/mar"
  # application.ini as the build packs it (feed.py reads BuildID and MaxVersion).
  ini() { printf '[App]\nVersion=161.0.1\nBuildID=20261210010203\n\n[Gecko]\nMaxVersion=161.0.1\n'; }
  setup() { # channel stem platforms...
    local c="$1" s="$2" p
    shift 2
    rm -rf "$t/stage" "$t/signed" "$t/out"
    mkdir -p "$t/signed"
    for p in "$@"; do
      mkdir -p "$t/stage/mars/$p"
      ini > "$t/stage/mars/$p/application.ini"
      echo 161.0.1.91 > "$t/stage/mars/$p/update-version.txt"
      printf 'sigs=1\nchan=glyph-%s\nver=161.0.1.91\n' "$c" > "$t/signed/glyph-$s-$p.complete.mar"
    done
  }
  run() { # expect name want args...
    local expect="$1" name="$2" want="$3" out rc=0
    shift 3
    out="$(MAR="$t/bin/mar" bash "$here/write-feed.sh" --stage "$t/stage" --signed "$t/signed" --out "$t/out" "$@" 2>&1)" || rc=$?
    if [[ "$expect" == pass && $rc -ne 0 ]]; then
      echo "FAIL $name: exit $rc"; echo "$out" | sed 's/^/  /'; fails=$((fails + 1)); return
    fi
    if [[ "$expect" == fail && $rc -eq 0 ]]; then
      echo "FAIL $name: accepted"; fails=$((fails + 1)); return
    fi
    if [[ -n "$want" ]] && ! grep -qF -- "$want" <<<"$out"; then
      echo "FAIL $name: no '$want' in:"; echo "$out" | sed 's/^/  /'; fails=$((fails + 1)); return
    fi
    echo "ok   $name"
  }
  file_has() { # name path want
    if grep -qF -- "$3" "$t/out/$2" 2> /dev/null; then echo "ok   $1"; else echo "FAIL $1: no '$3' in $2"; fails=$((fails + 1)); fi
  }
  local v=0.1.1-161.0.1 n=nightly-20261210-29e9985

  setup release "$v" win64 linux-x86_64 macos-arm64 macos-x86_64
  run pass "release, every platform: Apple silicon offers nothing" "macos-arm64: offers nothing" --channel release --stem "$v"
  run pass "release, every platform: Intel Mac offers nothing" "macos-x86_64: offers nothing" --channel release --stem "$v"
  file_has "release: Windows offers the release's MAR" update/release/WINNT_x86_64-msvc-x64/update.xml \
    "releases/download/v$v/glyph-$v-win64.complete.mar"
  file_has "release: display version" update/release/Linux_x86_64-gcc3/update.xml "displayVersion=\"$v\""
  file_has "release: macOS empty" update/release/Darwin_aarch64-gcc3/update.xml "<updates></updates>"
  file_has "release: Intel macOS empty, though its MAR is signed" update/release/Darwin_x86_64-gcc3/update.xml "<updates></updates>"
  setup nightly "$n" win64 linux-x86_64 macos-arm64 macos-x86_64
  run pass "nightly, every platform" "macos-x86_64: offers nothing" --channel nightly --stem "$n"
  file_has "nightly: Intel macOS empty" update/nightly/Darwin_x86_64-gcc3/update.xml "<updates></updates>"
  setup release "$v" win64
  run fail "release without a Linux MAR" "a release offers every platform" --channel release --stem "$v"
  setup nightly "$n" win64
  run pass "nightly without a Linux MAR" "linux-x86_64: offers nothing" --channel nightly --stem "$n"
  file_has "nightly: Linux empty" update/nightly/Linux_x86_64-gcc3/update.xml "<updates></updates>"
  file_has "nightly: Windows offers" update/nightly/WINNT_x86_64-msvc-aarch64/update.xml "releases/download/nightly/glyph-$n-win64.complete.mar"
  setup nightly "$v" win64 linux-x86_64
  run fail "a nightly MAR on the release channel" "channel is not glyph-release" --channel release --stem "$v"
  setup release "$v" win64 linux-x86_64
  sed -i 's/^sigs=1/sigs=/' "$t/signed/glyph-$v-win64.complete.mar"
  run fail "an unsigned MAR" "exactly one signature" --channel release --stem "$v"
  setup release "$v" win64 linux-x86_64
  sed -i 's/^sigs=1/sigs=2/' "$t/signed/glyph-$v-linux-x86_64.complete.mar"
  run fail "two signatures" "exactly one signature" --channel release --stem "$v"
  setup release "$v" win64 linux-x86_64
  echo 161.0.1.92 > "$t/stage/mars/win64/update-version.txt"
  run fail "another build's MAR" "not the build's update version" --channel release --stem "$v"
  setup release "$v" win64 linux-x86_64
  run fail "old version format" "bad release version" --channel release --stem 0.1.0-beta.2
  local bad
  for bad in 01.1.1-161.0.1 0.01.1-161.0.1 0.1.01-161.0.1 0.1.1-161 0.1.1-161.0.1.2; do
    run fail "version $bad (glyph-version.sh)" "bad release version" --channel release --stem "$bad"
  done
  run fail "a nightly stem on the release channel" "bad release version" --channel release --stem "$n"
  run fail "no channel" "must be release or nightly" --stem "$v"

  if ((fails)); then echo "write-feed.sh selftest: $fails failed"; return 1; fi
  echo "write-feed.sh selftest: all passed"
}

case "${1:-}" in
  selftest) selftest ;;
  *) write_feed "$@" ;;
esac

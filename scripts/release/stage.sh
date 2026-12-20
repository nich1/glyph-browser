#!/usr/bin/env bash
# Stages a release's or a nightly's files from the build artifacts, under one
# name stem (docs/release.md, sections 1.6 and 2): the packages renamed to
# the published asset names, each platform's unsigned MAR with its
# application.ini and update-version.txt, and the Linux build's MAR tools.
# nightly.yml and release.yml both run it, on artifacts they downloaded.
#
#   scripts/release/stage.sh --stem STEM --from DL --out OUT [--all]
#   scripts/release/stage.sh selftest
#
# STEM  nightly-<YYYYMMDD>-<sha7> for a nightly (scripts/ci/make-mar.sh
#       nightly-stem), or Glyph's version for a release, 0.1.1-161.0.1
#       (docs/DECISIONS.md, Versions). The builds named their MARs
#       glyph-<STEM>-<platform>.complete.mar, so a MAR of another commit or
#       version is refused.
# DL    the downloaded artifacts, one folder each:
#         win64/                 glyph-windows-x64-installer
#         win64-update/          glyph-windows-x64-update
#         linux/                 glyph-linux-x64
#         linux-x86_64-update/   glyph-linux-x64-update
#         mar-tools/             glyph-linux-x64-mar-tools
#         macos/                 glyph-macos
#         macos-arm64-update/    glyph-macos-update
#         macos-x86_64/          glyph-macos-x86_64
#         macos-x86_64-update/   glyph-macos-x86_64-update
#       Windows is required. Linux and each macOS build are optional (a
#       nightly publishes without a platform whose build failed) unless
#       --all is given, as a release does: it ships every platform. Without
#       --all, a macOS folder (Apple silicon or Intel) that cannot be staged
#       is left out with a warning, so macOS never stops a nightly.
# OUT   gets
#         assets/glyph-<STEM>-win64-setup.exe, -linux-x86_64.tar.xz,
#                -macos-arm64.dmg, -macos-x86_64.dmg
#         mars/<platform>/glyph-<STEM>-<platform>.complete.mar,
#                application.ini, update-version.txt
#         mar-tools/   (with the Linux build)
#
# Refuses (exit 1) on a bad stem, a missing required folder, or a folder
# that does not hold exactly one of the file it should (for macOS, only with
# --all).
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/release/glyph-version.sh
. "$here/glyph-version.sh"

die() { echo "stage.sh: $*" >&2; exit 1; }

# Prints the single file matching GLOB, or fails naming DESCRIPTION.
one() { # glob description
  local found=()
  # The glob is meant to expand here.
  # shellcheck disable=SC2206
  found=($1)
  if [[ "${#found[@]}" -ne 1 || ! -f "${found[0]}" ]]; then
    echo "stage.sh: expected one $2, found ${#found[@]}: ${found[*]:-none}" >&2
    return 1
  fi
  printf '%s\n' "${found[0]}"
}

stage() {
  local stem="" from="" out="" all=0
  while (($#)); do
    case "$1" in
      --stem) stem="${2:-}"; shift 2 ;;
      --from) from="${2:-}"; shift 2 ;;
      --out) out="${2:-}"; shift 2 ;;
      --all) all=1; shift ;;
      *) die "unknown argument '$1'." ;;
    esac
  done
  [[ "$stem" =~ ^nightly-[0-9]{8}-[0-9a-f]{7}$ || "$stem" =~ $glyph_re ]] \
    || die "bad stem '$stem': nightly-YYYYMMDD-sha7, or Glyph's version like 0.1.1-161.0.1."
  [[ -d "$from" ]] || die "no folder $from."
  [[ -n "$out" ]] || die "give --out."
  shopt -s nullglob
  mkdir -p "$out/assets" "$out/mars"

  # mars/<platform>: the MAR the build named for this stem, beside the
  # package's application.ini and the build's update version.
  mar() { # platform
    local d="$from/$1-update" m
    m="$(one "$d/glyph-$stem-$1.complete.mar" "glyph-$stem-$1.complete.mar in $d")" || exit 1
    one "$d/application.ini" "application.ini in $d" > /dev/null || exit 1
    one "$d/update-version.txt" "update-version.txt in $d" > /dev/null || exit 1
    mkdir -p "$out/mars/$1"
    cp "$m" "$d/application.ini" "$d/update-version.txt" "$out/mars/$1/"
  }
  present() { [[ -d "$from/$1" ]]; }
  needed() { # platform folder
    if ((all)); then die "a release ships every platform, and $from has no $2/."; fi
  }

  present win64 || die "$from has no win64/: Windows is always published."
  cp "$(one "$from/win64/glyph-*.win64.installer.exe" "Windows installer")" "$out/assets/glyph-$stem-win64-setup.exe" || exit 1
  mar win64

  if present linux; then
    cp "$(one "$from/linux/glyph-*.tar.xz" "Linux tarball")" "$out/assets/glyph-$stem-linux-x86_64.tar.xz" || exit 1
    mar linux-x86_64
    present mar-tools || die "$from has the Linux build but no mar-tools/."
    rm -rf "$out/mar-tools"
    cp -R "$from/mar-tools" "$out/mar-tools"
  else
    needed linux-x86_64 linux
    echo "::warning::No Linux build: no Linux tarball, and no MAR tools, so no MAR is signed and the feed offers nothing."
  fi
  macos() { # folder platform what
    cp "$(one "$from/$1/*.dmg" "$3 disk image")" "$out/assets/glyph-$stem-$2.dmg" || exit 1
    mar "$2"
  }
  # A nightly publishes without a macOS build it cannot stage, rather than
  # not at all: macOS never stops the Windows and Linux nightly.
  stage_macos() { # folder platform what
    if ! present "$1"; then
      needed "$2" "$1"
    elif ((all)); then
      macos "$@"
    elif ! (macos "$@"); then
      rm -rf "$out/assets/glyph-$stem-$2.dmg" "$out/mars/$2"
      echo "::warning::The $3 build could not be staged (above): this nightly has no $3 disk image or MAR."
    fi
  }
  stage_macos macos macos-arm64 macOS
  stage_macos macos-x86_64 macos-x86_64 "Intel macOS"
  (cd "$out" && find . -type f -printf '%10s  %P\n' | sort -k2)
}

selftest() {
  local t fails=0
  t="$(mktemp -d)"
  # shellcheck disable=SC2064
  trap "rm -rf '$t'" EXIT
  local v=0.1.1-161.0.1 n=nightly-20261210-29e9985
  mkdl() { # dir stem platforms...
    local d="$1" s="$2" p
    shift 2
    rm -rf "$d"
    for p in "$@"; do
      case "$p" in
        win64) mkdir -p "$d/win64"; echo exe > "$d/win64/glyph-161.0.1.en-US.win64.installer.exe" ;;
        linux-x86_64) mkdir -p "$d/linux" "$d/mar-tools"; echo tar > "$d/linux/glyph-161.0.1.en-US.linux-x86_64.tar.xz"; echo tool > "$d/mar-tools/signmar" ;;
        macos-arm64) mkdir -p "$d/macos"; echo dmg > "$d/macos/glyph-161.0.1.en-US.mac.dmg" ;;
        macos-x86_64) mkdir -p "$d/macos-x86_64"; echo intel-dmg > "$d/macos-x86_64/glyph-161.0.1.en-US.mac.dmg" ;;
      esac
      mkdir -p "$d/$p-update"
      echo mar > "$d/$p-update/glyph-$s-$p.complete.mar"
      echo ini > "$d/$p-update/application.ini"
      echo 161.0.1.91 > "$d/$p-update/update-version.txt"
    done
  }
  run() { # expect name want args...
    local expect="$1" name="$2" want="$3" out rc=0
    shift 3
    rm -rf "$t/out"
    out="$(bash "$here/stage.sh" --from "$t/dl" --out "$t/out" "$@" 2>&1)" || rc=$?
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
  has() { # name file...
    local name="$1" f
    shift
    for f in "$@"; do
      [[ -f "$t/out/$f" ]] || { echo "FAIL $name: no $f"; fails=$((fails + 1)); return; }
    done
    echo "ok   $name: files"
  }

  local all="win64 linux-x86_64 macos-arm64 macos-x86_64"
  # shellcheck disable=SC2086
  mkdl "$t/dl" "$v" $all
  run pass "release, every platform" "" --stem "$v" --all
  has "release, every platform" "assets/glyph-$v-win64-setup.exe" "assets/glyph-$v-linux-x86_64.tar.xz" \
    "assets/glyph-$v-macos-arm64.dmg" "assets/glyph-$v-macos-x86_64.dmg" "mars/win64/glyph-$v-win64.complete.mar" \
    "mars/win64/application.ini" "mars/win64/update-version.txt" "mars/linux-x86_64/glyph-$v-linux-x86_64.complete.mar" \
    "mars/macos-arm64/glyph-$v-macos-arm64.complete.mar" "mars/macos-x86_64/glyph-$v-macos-x86_64.complete.mar" \
    "mars/macos-x86_64/application.ini" "mars/macos-x86_64/update-version.txt" mar-tools/signmar
  if grep -qx intel-dmg "$t/out/assets/glyph-$v-macos-x86_64.dmg" && grep -qx dmg "$t/out/assets/glyph-$v-macos-arm64.dmg"; then
    echo "ok   release, every platform: each disk image under its own architecture's name"
  else
    echo "FAIL release, every platform: the disk images are swapped or missing"; fails=$((fails + 1))
  fi
  mkdl "$t/dl" "$v" win64 linux-x86_64 macos-x86_64
  run fail "release without Apple-silicon macOS" "has no macos/" --stem "$v" --all
  mkdl "$t/dl" "$v" win64 linux-x86_64 macos-arm64
  run fail "release without Intel macOS" "has no macos-x86_64/" --stem "$v" --all
  mkdl "$t/dl" "$v" win64 macos-arm64 macos-x86_64
  run fail "release without Linux" "every platform" --stem "$v" --all
  mkdl "$t/dl" "$v" win64 linux-x86_64 macos-arm64 macos-x86_64
  rm "$t/dl/macos-x86_64-update/glyph-$v-macos-x86_64.complete.mar"
  run fail "release without the Intel macOS MAR" "glyph-$v-macos-x86_64.complete.mar" --stem "$v" --all
  mkdl "$t/dl" "$n" win64 macos-arm64
  run pass "nightly without the Intel macOS build" "" --stem "$n"
  mkdl "$t/dl" "$n" win64
  run pass "nightly, Windows only" "No Linux build" --stem "$n"
  has "nightly, Windows only" "assets/glyph-$n-win64-setup.exe" "mars/win64/glyph-$n-win64.complete.mar"
  mkdl "$t/dl" "$n" win64 linux-x86_64
  run pass "nightly, Windows and Linux" "" --stem "$n"
  has "nightly, Windows and Linux" "assets/glyph-$n-win64-setup.exe" "assets/glyph-$n-linux-x86_64.tar.xz" mar-tools/signmar
  mkdl "$t/dl" "$n" win64 linux-x86_64 macos-arm64
  run pass "nightly, all three" "" --stem "$n"
  has "nightly, all three" "assets/glyph-$n-macos-arm64.dmg" "mars/macos-arm64/glyph-$n-macos-arm64.complete.mar" \
    "mars/macos-arm64/application.ini" "mars/macos-arm64/update-version.txt"
  mkdl "$t/dl" "$n" win64 linux-x86_64 macos-arm64
  rm "$t/dl/macos-arm64-update/glyph-$n-macos-arm64.complete.mar"
  run pass "nightly, macOS without its MAR" "this nightly has no macOS disk image" --stem "$n"
  if [[ -e "$t/out/assets/glyph-$n-macos-arm64.dmg" || -e "$t/out/mars/macos-arm64" ]]; then
    echo "FAIL nightly, macOS without its MAR: macOS files left in the stage"; fails=$((fails + 1))
  else
    echo "ok   nightly, macOS without its MAR: no macOS files"
  fi
  has "nightly, macOS without its MAR" "assets/glyph-$n-win64-setup.exe" "assets/glyph-$n-linux-x86_64.tar.xz"
  mkdl "$t/dl" "$n" win64 linux-x86_64 macos-arm64
  echo dmg > "$t/dl/macos/second.dmg"
  run pass "nightly, two macOS disk images" "expected one macOS disk image" --stem "$n"
  mkdl "$t/dl" "$n" win64 linux-x86_64 macos-arm64 macos-x86_64
  rm "$t/dl/macos-x86_64-update/glyph-$n-macos-x86_64.complete.mar"
  run pass "nightly, Intel macOS without its MAR" "this nightly has no Intel macOS disk image" --stem "$n"
  if [[ -e "$t/out/assets/glyph-$n-macos-x86_64.dmg" || -e "$t/out/mars/macos-x86_64" ]]; then
    echo "FAIL nightly, Intel macOS without its MAR: Intel files left in the stage"; fails=$((fails + 1))
  else
    echo "ok   nightly, Intel macOS without its MAR: no Intel files"
  fi
  has "nightly, Intel macOS without its MAR" "assets/glyph-$n-macos-arm64.dmg" "mars/macos-arm64/glyph-$n-macos-arm64.complete.mar"
  mkdl "$t/dl" "$v" win64 linux-x86_64 macos-arm64
  rm "$t/dl/macos-arm64-update/glyph-$v-macos-arm64.complete.mar"
  run fail "release, macOS without its MAR" "expected one glyph-$v-macos-arm64.complete.mar" --stem "$v" --all
  mkdl "$t/dl" "$n" linux-x86_64
  run fail "no Windows build" "Windows is always published" --stem "$n"
  mkdl "$t/dl" "0.1.0-161.0.1" win64 linux-x86_64 macos-arm64 macos-x86_64
  run fail "a MAR of another version" "expected one glyph-$v-win64.complete.mar" --stem "$v" --all
  mkdl "$t/dl" "$v" win64 linux-x86_64 macos-arm64 macos-x86_64
  echo exe > "$t/dl/win64/glyph-other.win64.installer.exe"
  run fail "two installers" "expected one Windows installer" --stem "$v" --all
  mkdl "$t/dl" "$v" win64 linux-x86_64 macos-arm64 macos-x86_64
  rm "$t/dl/linux-x86_64-update/update-version.txt"
  run fail "no update version" "update-version.txt" --stem "$v" --all
  mkdl "$t/dl" "$v" win64 linux-x86_64 macos-arm64 macos-x86_64
  rm -r "$t/dl/mar-tools"
  run fail "no MAR tools" "no mar-tools" --stem "$v" --all
  mkdl "$t/dl" "$v" win64 linux-x86_64 macos-arm64 macos-x86_64
  run fail "old version format" "bad stem" --stem 0.1.0-beta.2 --all
  run fail "a tag, not a version" "bad stem" --stem "v$v" --all
  local bad
  for bad in 01.1.1-161.0.1 0.01.1-161.0.1 0.1.01-161.0.1 0.1.1-161 0.1.1-161.0.1.2; do
    run fail "version $bad (glyph-version.sh)" "bad stem" --stem "$bad" --all
  done
  run fail "a stem with a newline" "bad stem" --stem "$v
x" --all

  if ((fails)); then echo "stage.sh selftest: $fails failed"; return 1; fi
  echo "stage.sh selftest: all passed"
}

case "${1:-}" in
  selftest) selftest ;;
  *) stage "$@" ;;
esac

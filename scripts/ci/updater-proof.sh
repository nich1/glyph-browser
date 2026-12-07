#!/usr/bin/env bash
# The updater proof: after a Linux build made with throwaway TEST certificates
# in keys/update/ (.github/workflows/updater-proof.yml), checks that the
# updater trusts exactly those keys and the glyph-release channel, by making
# complete MARs, signing them, and letting the built updater apply each one
# to a fresh copy of the package. docs/spikes/updater.md, sections 2 and 6.
#
#   scripts/ci/updater-proof.sh KEYS
#
# KEYS holds glyph-TEST-{primary,secondary,unrelated}.{key.pem,crt.pem,der},
# primary and secondary being the ones in keys/update/'s primary and
# secondary slots. Run from the
# repository root after `./mach build` and `./mach package`, with MOZCONFIG
# set. Linux only. Needs certutil and pk12util (libnss3-tools) and xvfb-run.
#
# Cases (the expected update.status; error codes are
# toolkit/mozapps/update/common/updatererrors.h):
#   good       signed with the primary key, glyph-release          succeeded
#   recovery   signed with the secondary (recovery) key            succeeded
#   unsigned   no signature                                         failed: 19
#   wrongkey   signed with an unrelated key                         failed: 19
#   channel    signed, but stamped firefox-mozilla-release          failed: 22
#   downgrade  signed, but an older version (161.0.0)               failed: 23
#   mozilla    Mozilla's own signed 161.0.1 MAR (if downloadable)   failed: 19
# A good update adds a marker file and the browser still starts; a failed one
# leaves the install as it was.
set -euo pipefail

keys="${1:?usage: scripts/ci/updater-proof.sh KEYS}"
keys="$(cd "$keys" && pwd)"
root="$(pwd)"
src="$root/firefox-src"
obj="$src/obj-glyph"
work="${RUNNER_TEMP:-/tmp}/updater-proof"
summary="${GITHUB_STEP_SUMMARY:-/dev/null}"
version="$(tr -d '[:space:]' < version)"
url='https://nich1.github.io/glyph-updates/update/%CHANNEL%/%BUILD_TARGET%/update.xml'

failures=0
results=()
pass() { echo "PASS  $1"; results+=("| $1 | pass |"); }
fail() { echo "FAIL  $1"; results+=("| $1 | **FAIL** |"); failures=$((failures + 1)); }
check() { # name command...
  local name="$1"
  shift
  if "$@"; then pass "$name"; else fail "$name"; fi
}

rm -rf "$work"
mkdir -p "$work"

# --- The build ----------------------------------------------------------------

check "the gate is on, on the release channel" \
  grep -qx 'channel=release' "$src/.glyph-updater"
grep -qx 'updater=on' "$src/.glyph-updater" || { echo "The updater gate is off; nothing to prove." >&2; exit 1; }
check "configure built the updater as build/mozconfig asks" \
  python3 "$root/scripts/ci/check-updater-config.py" "$obj" release

# primaryCert.h and secondaryCert.h hold the bytes of the certificates the
# updater compiles in (toolkit/mozapps/update/updater/gen_cert_header.py).
header_is() { # header der
  python3 - "$1" "$2" <<'EOF'
import re, sys
header = open(sys.argv[1]).read()
data = bytes(int(b, 16) for b in re.findall(r"0x([0-9a-f]{2})", header))
sys.exit(0 if data == open(sys.argv[2], "rb").read() else 1)
EOF
}
certdir="$obj/toolkit/mozapps/update/updater"
check "the updater compiles in the TEST primary certificate" \
  header_is "$certdir/primaryCert.h" "$keys/glyph-TEST-primary.der"
check "the updater compiles in the TEST secondary certificate" \
  header_is "$certdir/secondaryCert.h" "$keys/glyph-TEST-secondary.der"

pkg="$("$root/scripts/ci/one-file.sh" "$obj/dist/glyph-*.tar.*")"
mkdir "$work/base"
tar -xf "$pkg" -C "$work/base"
base="$work/base/glyph"
check "the package has the updater" test -x "$base/updater"
check "update-settings.ini accepts only glyph-release" \
  grep -qx 'ACCEPTED_MAR_CHANNEL_IDS=glyph-release' "$base/update-settings.ini"
check "application.ini's update URL is Glyph's feed" \
  grep -qxF "URL=$url" "$base/application.ini"
check "application.ini names no Mozilla update host" \
  bash -c '! grep -qi "aus5.mozilla.org" "$1"' _ "$base/application.ini"
check "channel-prefs.js says release" \
  grep -qF 'pref("app.update.channel", "release");' "$base/defaults/pref/channel-prefs.js"
appversion="$(sed -n 's/^Version=//p' "$base/application.ini" | head -1)"
check "application.ini's Version is $version" test "$appversion" = "$version"

# --- MARs ---------------------------------------------------------------------

hostmar="$obj/dist/host/bin/mar"
signmar="$obj/dist/bin/signmar"
export LD_LIBRARY_PATH="$obj/dist/bin"

# The "new" build: the package plus a marker file, repackaged the way a
# release does it (docs/spikes/updater.md, 1.4).
mkdir -p "$work/new"
cp -a "$base" "$work/new/glyph"
echo "Glyph updater proof: this file arrived in an update." > "$work/new/glyph/glyph-update-proof.txt"
(cd "$work/new" && tar -cf "$work/new.tar" glyph)
mkmar() { # output channel-id
  (cd "$src" && ./mach repackage mar --input "$work/new.tar" --mar "$hostmar" --arch x86_64 \
    --mar-channel-id "$2" --output "$1") > "$work/repackage-$(basename "$1").log" 2>&1 \
    || { tail -40 "$work/repackage-$(basename "$1").log"; return 1; }
}
mkmar "$work/unsigned.mar" glyph-release
mkmar "$work/channel-unsigned.mar" firefox-mozilla-release
cp "$work/unsigned.mar" "$work/downgrade-unsigned.mar"
# Rewrites the product information of an unsigned MAR (modules/libmar/tool/mar.c, -i).
"$hostmar" -H glyph-release -V 161.0.0 -i "$work/downgrade-unsigned.mar"

info="$("$hostmar" -T "$work/unsigned.mar" 2>&1 || true)"
sed -n 1,8p <<<"$info"
check "the MAR's channel is glyph-release" \
  grep -qF "MAR channel name: glyph-release" <<<"$info"
check "the MAR's version is $version" \
  grep -qxF "    - Product version: $version" <<<"$info"
# mar -T prints a signature count only when the MAR has a signature block.
check "the unsigned MAR has no signature" \
  bash -c '! grep -qE "Signature block found with [1-9]" <<<"$1"' _ "$info"

# NSS database with the three TEST keys (docs/spikes/updater.md, 2.4).
db="$work/nssdb"
mkdir "$db"
certutil -N -d "$db" --empty-password
for n in primary secondary unrelated; do
  openssl pkcs12 -export -inkey "$keys/glyph-TEST-$n.key.pem" -in "$keys/glyph-TEST-$n.crt.pem" \
    -name "glyph-TEST-$n" -passout pass:test -out "$work/$n.p12"
  pk12util -i "$work/$n.p12" -d "$db" -W test > /dev/null
done
sign() { # key in out
  "$signmar" -d "$db" -n "glyph-TEST-$1" -s "$2" "$3"
}
sign primary "$work/unsigned.mar" "$work/good.mar"
sign secondary "$work/unsigned.mar" "$work/recovery.mar"
sign unrelated "$work/unsigned.mar" "$work/wrongkey.mar"
sign primary "$work/channel-unsigned.mar" "$work/channel.mar"
sign primary "$work/downgrade-unsigned.mar" "$work/downgrade.mar"
cp "$work/unsigned.mar" "$work/nosig.mar"

check "signmar verifies the good MAR with the primary key" \
  "$signmar" -d "$db" -n glyph-TEST-primary -v "$work/good.mar"
check "signmar rejects the good MAR with the secondary key" \
  bash -c '! "$1" -d "$2" -n glyph-TEST-secondary -v "$3"' _ "$signmar" "$db" "$work/good.mar"
info="$("$hostmar" -T "$work/good.mar" 2>&1 || true)"
check "the signed MAR has exactly one signature" \
  grep -qi "signature block found with 1 signature" <<<"$info"

# Mozilla's own complete MAR of the same version, signed with Mozilla's key.
mozmar="https://archive.mozilla.org/pub/firefox/releases/$version/update/linux-x86_64/en-US/firefox-$version.complete.mar"
have_mozilla=0
if curl -fsSL --retry 3 -o "$work/mozilla.mar" "$mozmar"; then
  have_mozilla=1
else
  echo "SKIP  could not download $mozmar"
  results+=("| Mozilla's own MAR is rejected | skipped: download failed |")
fi

# --- Applying each MAR with the built updater -----------------------------------

# The updater's version 3 argument format, as Firefox's own tests run it
# (toolkit/mozapps/update/tests/data/xpcshellUtilsAUS.js, runUpdate):
#   updater 3 patch-dir install-dir apply-to-dir first [wait-pid]
apply_case() { # name expected-status
  local name="$1" want="$2" dir="$work/case-$1" status
  mkdir -p "$dir/updates/0"
  cp -a "$base" "$dir/glyph"
  cp "$work/$name.mar" "$dir/updates/0/update.mar"
  echo pending > "$dir/updates/0/update.status"
  (cd "$dir" && xvfb-run -a "$dir/glyph/updater" 3 "$dir/updates/0" "$dir/glyph" "$dir/glyph" first 0) \
    > "$dir/updater.out" 2>&1 || true
  status="$(cat "$dir/updates/0/update.status" 2>/dev/null || echo "no update.status")"
  echo "$name: update.status is '$status'"
  if [[ "$status" == "$want" ]]; then
    pass "$name MAR: update.status '$want'"
  else
    fail "$name MAR: update.status '$status', expected '$want'"
    tail -30 "$dir/updates/0/update.log" 2>/dev/null || true
    cat "$dir/updater.out"
  fi
  if [[ "$want" == succeeded ]]; then
    check "$name MAR: the update's new file is installed" test -f "$dir/glyph/glyph-update-proof.txt"
  else
    check "$name MAR: the install is unchanged" test ! -e "$dir/glyph/glyph-update-proof.txt"
  fi
  check "$name MAR: the browser still starts" \
    timeout 120 "$dir/glyph/glyph" --headless --screenshot "$dir/shot.png" about:blank
}

apply_case good succeeded
apply_case recovery succeeded
apply_case nosig "failed: 19"
apply_case wrongkey "failed: 19"
apply_case channel "failed: 22"
apply_case downgrade "failed: 23"
if ((have_mozilla)); then
  apply_case mozilla "failed: 19"
fi

# The updated install still has Glyph's settings in effect.
check "the updated install passes check-package.py --run" \
  python3 "$root/scripts/check-package.py" "$work/case-good/glyph" --run

{
  echo "## Updater proof (TEST keys)"
  echo ""
  echo "| Check | Result |"
  echo "|---|---|"
  printf '%s\n' "${results[@]}"
} >> "$summary"

if ((failures)); then
  echo "updater proof FAILED: $failures check(s)"
  exit 1
fi
echo "updater proof passed"

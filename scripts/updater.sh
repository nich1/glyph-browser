#!/usr/bin/env bash
# The updater gate: decides whether this build has Firefox's updater, and if
# so puts Glyph's certificates into it.
#
#   scripts/updater.sh apply SRC    scripts/apply.sh runs this on firefox-src/
#   scripts/updater.sh state        prints what apply would decide, changes nothing
#   scripts/updater.sh selftest     proves the gate on small throwaway trees
#
# The updater is on only when keys/update/ holds Glyph's public certificates
# under the names of Firefox's six non-test updater certificates
# (keys/update/README.md; scripts/keys/new-update-keys.sh writes them):
#   primary slots    release_primary.der nightly_aurora_level3_primary.der dep1.der
#   secondary slots  release_secondary.der nightly_aurora_level3_secondary.der dep2.der
# None of them: off, as Glyph always built. Anything in between, a file that
# is not a 4096-bit RSA certificate, primary slots that differ from each other
# (or secondary slots), or the same key in both, stops the build: a build must
# never quietly trust the wrong key or quietly lose its updater.
#
# When on, apply:
#   - copies each of the six over its namesake in
#     toolkit/mozapps/update/updater/. Which pair the updater compiles in
#     depends on the update channel (toolkit/mozapps/update/updater/moz.build:
#     110-128); replacing all six means no channel falls back to a Mozilla
#     key. xpcshellCertificate.der feeds only the test updater, which
#     --disable-tests doesn't build.
#   - for the nightly channel, sets the default of app.update.channel in
#     browser/app/profile/channel-prefs.js to "nightly". The build itself stays
#     on Firefox's release channel (build/mozconfig), so a nightly has the
#     same Firefox defaults as a release; only its feed differs. The update
#     URL's %CHANNEL% is that pref (toolkit/modules/UpdateUtils.sys.mjs:36-41).
#
# Either way, apply writes the decision to SRC/.glyph-updater, which
# build/mozconfig reads:
#   updater=on|off
#   channel=release|nightly      (only when on)
#
# The channel is GLYPH_UPDATE_CHANNEL: release (the default) or nightly. Its
# MAR channel ID is glyph-<channel> (build/mozconfig).
#
# Needs openssl when the certificates are present. Bash 3.2 and BSD tools
# (apply.sh runs on macOS).
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"

# Git for Windows rewrites arguments that look like paths ("/CN=..."); every
# openssl call here uses relative paths, so turn that off.
export MSYS_NO_PATHCONV=1

die() {
  echo "updater.sh: $*" >&2
  exit 1
}

# The six certificate slots, primary then secondary for each channel group,
# and the one test certificate left alone.
primary_slots="release_primary.der nightly_aurora_level3_primary.der dep1.der"
secondary_slots="release_secondary.der nightly_aurora_level3_secondary.der dep2.der"
test_slot="xpcshellCertificate.der"
updater_dir="toolkit/mozapps/update/updater"
channel_prefs="browser/app/profile/channel-prefs.js"
channel_line='pref("app.update.channel", "@MOZ_UPDATE_CHANNEL@");'

have_openssl() {
  command -v openssl > /dev/null 2>&1
}

# Prints the certificate's modulus, or fails if FILE is not a DER X.509
# certificate for a 4096-bit RSA key.
check_cert() {
  local file="$1" label="$2" dir base text
  dir="$(cd "$(dirname "$file")" && pwd)"
  base="$(basename "$file")"
  text="$(cd "$dir" && openssl x509 -inform DER -in "$base" -noout -text 2>/dev/null)" \
    || die "$label is not an X.509 certificate in DER form. Convert a PEM certificate with:
  openssl x509 -in cert.pem -outform DER -out $base"
  grep -q 'Public Key Algorithm: rsaEncryption' <<<"$text" \
    || die "$label is not for an RSA key. The updater verifies RSA signatures only."
  grep -q 'Public-Key: (4096 bit)' <<<"$text" \
    || die "$label is not for a 4096-bit key. Only a 4096-bit key gives the SHA-384 signatures the updater accepts."
  # Test certificates name themselves TEST in the subject (updater-proof.yml);
  # only a job that sets GLYPH_ALLOW_TEST_KEYS=1 may build with one.
  local subject
  subject="$(cd "$dir" && openssl x509 -inform DER -in "$base" -noout -subject)"
  if grep -q 'TEST' <<<"$subject" && [[ "${GLYPH_ALLOW_TEST_KEYS:-}" != 1 ]]; then
    die "$label is a TEST certificate ($subject). Only the updater proof (GLYPH_ALLOW_TEST_KEYS=1) builds with test keys."
  fi
  (cd "$dir" && openssl x509 -inform DER -in "$base" -noout -modulus)
}

fingerprint() {
  local dir base
  dir="$(cd "$(dirname "$1")" && pwd)"
  base="$(basename "$1")"
  (cd "$dir" && openssl x509 -inform DER -in "$base" -noout -fingerprint -sha256) | sed 's/^.*=//'
}

# decide KEYDIR: sets gate (on|off) and why. Validates only what needs no
# Firefox source.
decide() {
  local keys="$1" f present="" missing=""
  for f in $primary_slots $secondary_slots; do
    if [[ -e "$keys/$f" ]]; then present="$present $f"; else missing="$missing $f"; fi
  done
  if [[ -z "$present" ]]; then
    gate=off
    why="keys/update/ has no Glyph certificates (the six updater .der files)"
    return
  fi
  [[ -z "$missing" ]] || die "keys/update/ has${present} but not${missing}. Add all six certificates, or none."
  have_openssl || die "keys/update/ has certificates, and checking them needs openssl, which is not installed."
  local first_p="" first_s="" m
  for f in $primary_slots; do
    [[ -f "$keys/$f" ]] || die "keys/update/$f is not a file."
    m="$(check_cert "$keys/$f" "keys/update/$f")"
    if [[ -z "$first_p" ]]; then
      first_p="$f"
      primary_modulus="$m"
    else
      cmp -s "$keys/$first_p" "$keys/$f" \
        || die "keys/update/$f differs from $first_p. The three primary slots hold the same certificate."
    fi
  done
  for f in $secondary_slots; do
    [[ -f "$keys/$f" ]] || die "keys/update/$f is not a file."
    m="$(check_cert "$keys/$f" "keys/update/$f")"
    if [[ -z "$first_s" ]]; then
      first_s="$f"
      secondary_modulus="$m"
    else
      cmp -s "$keys/$first_s" "$keys/$f" \
        || die "keys/update/$f differs from $first_s. The three secondary slots hold the same certificate."
    fi
  done
  [[ "$primary_modulus" != "$secondary_modulus" ]] \
    || die "keys/update/$first_p and $first_s are for the same key. The secondary slots hold a separate recovery key."
  gate=on
  why="keys/update/ has all six Glyph certificates"
}

decide_channel() {
  channel="${GLYPH_UPDATE_CHANNEL:-release}"
  case "$channel" in
    release | nightly) ;;
    *) die "GLYPH_UPDATE_CHANNEL is '$channel'; it must be release or nightly." ;;
  esac
}

cmd_state() {
  decide "$root/keys/update"
  if [[ "$gate" == on ]]; then
    decide_channel
    echo "updater=on channel=$channel ($why)"
  else
    echo "updater=off ($why)"
  fi
}

cmd_apply() {
  local src="${1:-}"
  [[ -n "$src" && -d "$src/$updater_dir" ]] || die "apply needs the Firefox source directory (no $updater_dir in '${src}')."
  decide "$root/keys/update"
  local marker="$src/.glyph-updater"
  if [[ "$gate" == off ]]; then
    printf 'updater=off\n' > "$marker"
    echo "Updater: OFF, because $why. The build keeps --disable-updater."
    return
  fi
  decide_channel

  # Firefox's certificates are exactly the seven this script knows, so a new
  # or renamed slot can't be left trusting a Mozilla key.
  local found expected f
  found="$(cd "$src/$updater_dir" && { ls -1 ./*.der 2> /dev/null || true; } | sed 's#^\./##' | LC_ALL=C sort | tr '\n' ' ')"
  expected="$(printf '%s\n' $primary_slots $secondary_slots $test_slot | LC_ALL=C sort | tr '\n' ' ')"
  [[ "$found" == "$expected" ]] || die "$updater_dir/ holds the certificates [${found% }], expected [${expected% }].
Firefox changed its updater certificates: update the slot lists in scripts/updater.sh."

  # Neither of Glyph's keys may be one Firefox already ships.
  for f in $primary_slots $secondary_slots $test_slot; do
    local m
    m="$(cd "$src/$updater_dir" && openssl x509 -inform DER -in "$f" -noout -modulus 2>/dev/null)" \
      || die "could not read Firefox's $updater_dir/$f."
    [[ "$m" != "$primary_modulus" && "$m" != "$secondary_modulus" ]] \
      || die "a certificate in keys/update/ has the same key as Firefox's own $f. Glyph's keys must be Glyph's."
  done

  if [[ "$channel" == nightly ]]; then
    local prefs="$src/$channel_prefs" count
    count="$(grep -cxF "$channel_line" "$prefs" || true)"
    [[ "$count" == 1 ]] || die "expected the line '$channel_line' once in $channel_prefs, found it $count times.
Firefox's channel-prefs.js changed: update scripts/updater.sh."
    awk -v line="$channel_line" '$0 == line { sub(/@MOZ_UPDATE_CHANNEL@/, "nightly") } { print }' \
      "$prefs" > "$prefs.glyph-tmp"
    mv "$prefs.glyph-tmp" "$prefs"
    grep -qxF 'pref("app.update.channel", "nightly");' "$prefs" || die "could not set the nightly channel in $channel_prefs."
  fi

  for f in $primary_slots $secondary_slots; do
    cp "$root/keys/update/$f" "$src/$updater_dir/$f"
    cmp -s "$root/keys/update/$f" "$src/$updater_dir/$f" || die "copying $f failed."
  done

  printf 'updater=on\nchannel=%s\n' "$channel" > "$marker"
  echo "Updater: ON, because $why. Channel $channel (MAR channel ID glyph-$channel)."
  echo "  primary   SHA-256 $(fingerprint "$root/keys/update/release_primary.der")"
  echo "            $primary_slots"
  echo "  secondary SHA-256 $(fingerprint "$root/keys/update/release_secondary.der")"
  echo "            $secondary_slots"
}

# --- selftest -----------------------------------------------------------------

cmd_selftest() {
  have_openssl || { echo "SKIP: no openssl"; return 0; }
  local failures=0
  # Global, so the EXIT trap still sees it after this function returns.
  tmp="$(mktemp -d)"
  trap 'cd /; rm -rf "$tmp"' EXIT
  cd "$tmp"

  # Throwaway certificates; their private keys are deleted at once.
  mk() { # name bits
    openssl req -x509 -newkey "rsa:$2" -nodes -keyout "$1.key" -subj "/CN=Glyph updater selftest $1" \
      -days 1 -outform DER -out "$1.der" > /dev/null 2>&1 || die "selftest: openssl could not make a certificate."
    rm -f "$1.key"
  }
  mk a 4096; mk b 4096; mk short 2048
  # 4096 bits but not rsaEncryption: an RSA-PSS key.
  openssl req -x509 -newkey rsa-pss -pkeyopt rsa_keygen_bits:4096 -nodes -keyout pss.key \
    -subj "/CN=Glyph updater selftest pss" -days 1 -outform DER -out pss.der > /dev/null 2>&1 \
    || die "selftest: openssl could not make an RSA-PSS certificate."
  rm -f pss.key
  openssl req -x509 -newkey rsa:4096 -nodes -keyout t.key -subj "/CN=Glyph TEST update key, not for release" \
    -days 1 -outform DER -out testkey.der > /dev/null 2>&1 || die "selftest: openssl could not make a certificate."
  rm -f t.key
  local i
  for i in 1 2 3 4 5 6 7; do mk "moz$i" 2048; done
  openssl x509 -inform DER -in a.der -out a.pem

  # A fake Glyph checkout (just this script) and a fake Firefox tree.
  fresh() { # [primary-file secondary-file]: put in keys/update/ under the six slot names
    rm -rf repo src
    mkdir -p repo/scripts repo/keys/update "src/$updater_dir" src/browser/app/profile
    cp "$root/scripts/updater.sh" repo/scripts/
    local n=1 f
    for f in $primary_slots $secondary_slots $test_slot; do cp "moz$n.der" "src/$updater_dir/$f"; n=$((n + 1)); done
    printf '%s\n%s\n' '// channel prefs' "$channel_line" > "src/$channel_prefs"
    if [[ -n "${1:-}" ]]; then for f in $primary_slots; do cp "$1" "repo/keys/update/$f"; done; fi
    if [[ -n "${2:-}" ]]; then for f in $secondary_slots; do cp "$2" "repo/keys/update/$f"; done; fi
  }
  run() { # expect(pass|fail) name message-substring [env...]
    local expect="$1" name="$2" want="$3" out rc=0
    shift 3
    out="$(env "$@" bash repo/scripts/updater.sh apply "$tmp/src" 2>&1)" || rc=$?
    if [[ "$expect" == pass && $rc -ne 0 ]] || [[ "$expect" == fail && $rc -eq 0 ]] || ! grep -qF -- "$want" <<<"$out"; then
      echo "FAIL  $name: expected $expect with '$want', got exit $rc:"
      sed 's/^/        /' <<<"$out"
      failures=$((failures + 1))
      return 1
    fi
    echo "ok    $name"
  }
  slots_are() { # primary-file secondary-file
    local f
    for f in $primary_slots; do cmp -s "$1" "src/$updater_dir/$f" || return 1; done
    for f in $secondary_slots; do cmp -s "$2" "src/$updater_dir/$f" || return 1; done
    cmp -s moz7.der "src/$updater_dir/$test_slot"
  }
  untouched() { # each slot still holds the fake Firefox certificate fresh put there
    local n=1 f
    for f in $primary_slots $secondary_slots $test_slot; do
      cmp -s "moz$n.der" "src/$updater_dir/$f" || return 1
      n=$((n + 1))
    done
  }
  expect_true() { # name command...
    local name="$1"
    shift
    if "$@"; then echo "ok    $name"; else echo "FAIL  $name"; failures=$((failures + 1)); fi
  }

  fresh
  run pass "no certificates: off" "Updater: OFF" GLYPH_UPDATE_CHANNEL=
  expect_true "no certificates: marker says off" grep -qx 'updater=off' src/.glyph-updater
  expect_true "no certificates: Firefox's slots untouched" untouched

  fresh a.der b.der
  run pass "both certificates: on" "Updater: ON" GLYPH_UPDATE_CHANNEL=
  expect_true "both certificates: six slots replaced, test slot kept" slots_are a.der b.der
  expect_true "both certificates: marker says on, release" grep -qx 'channel=release' src/.glyph-updater
  expect_true "release channel: channel-prefs.js untouched" grep -qxF "$channel_line" "src/$channel_prefs"

  fresh a.der b.der
  run pass "nightly channel: on" "Channel nightly" GLYPH_UPDATE_CHANNEL=nightly
  expect_true "nightly channel: marker" grep -qx 'channel=nightly' src/.glyph-updater
  expect_true "nightly channel: channel-prefs.js" grep -qxF 'pref("app.update.channel", "nightly");' "src/$channel_prefs"

  fresh a.der b.der
  run fail "unknown channel" "must be release or nightly" GLYPH_UPDATE_CHANNEL=beta
  fresh a.der
  run fail "primary slots only" "but not release_secondary.der" GLYPH_UPDATE_CHANNEL=
  fresh "" b.der
  run fail "secondary slots only" "but not release_primary.der" GLYPH_UPDATE_CHANNEL=
  expect_true "secondary slots only: Firefox's slots untouched" untouched
  fresh a.der b.der
  rm repo/keys/update/dep2.der
  run fail "one slot missing" "but not dep2.der" GLYPH_UPDATE_CHANNEL=
  fresh a.der b.der
  cp b.der repo/keys/update/dep1.der
  run fail "primary slots differ" "dep1.der differs from release_primary.der" GLYPH_UPDATE_CHANNEL=
  fresh a.der b.der
  cp a.der repo/keys/update/nightly_aurora_level3_secondary.der
  run fail "secondary slots differ" "nightly_aurora_level3_secondary.der differs" GLYPH_UPDATE_CHANNEL=
  fresh a.pem b.der
  run fail "PEM instead of DER" "not an X.509 certificate in DER form" GLYPH_UPDATE_CHANNEL=
  printf 'not a certificate' > junk.der
  fresh a.der junk.der
  run fail "not a certificate" "release_secondary.der is not an X.509" GLYPH_UPDATE_CHANNEL=
  : > empty.der
  fresh empty.der b.der
  run fail "empty file" "release_primary.der is not an X.509" GLYPH_UPDATE_CHANNEL=
  fresh short.der b.der
  run fail "2048-bit key" "not for a 4096-bit key" GLYPH_UPDATE_CHANNEL=
  fresh a.der a.der
  run fail "same key in both" "same key" GLYPH_UPDATE_CHANNEL=
  expect_true "same key in both: Firefox's slots untouched" untouched
  fresh a.der b.der
  cp a.der "src/$updater_dir/release_primary.der"
  run fail "a key Firefox ships" "same key as Firefox's own release_primary.der" GLYPH_UPDATE_CHANNEL=
  fresh a.der b.der
  cp b.der "src/$updater_dir/dep2.der"
  run fail "a recovery key Firefox ships" "same key as Firefox's own dep2.der" GLYPH_UPDATE_CHANNEL=
  fresh pss.der b.der
  run fail "4096-bit key, not RSA" "not for an RSA key" GLYPH_UPDATE_CHANNEL=
  fresh testkey.der b.der
  run fail "TEST certificate, not allowed" "is a TEST certificate" GLYPH_UPDATE_CHANNEL= GLYPH_ALLOW_TEST_KEYS=
  fresh a.der testkey.der
  run fail "TEST recovery certificate, not allowed" "release_secondary.der is a TEST certificate" GLYPH_UPDATE_CHANNEL= GLYPH_ALLOW_TEST_KEYS=
  fresh testkey.der b.der
  run pass "TEST certificate, GLYPH_ALLOW_TEST_KEYS=1" "Updater: ON" GLYPH_UPDATE_CHANNEL= GLYPH_ALLOW_TEST_KEYS=1
  fresh a.der b.der
  cp moz1.der "src/$updater_dir/release_tertiary.der"
  run fail "Firefox added a certificate" "Firefox changed its updater certificates" GLYPH_UPDATE_CHANNEL=
  expect_true "Firefox added a certificate: slots untouched" untouched
  fresh a.der b.der
  rm "src/$updater_dir/dep2.der"
  run fail "Firefox removed a certificate" "Firefox changed its updater certificates" GLYPH_UPDATE_CHANNEL=
  fresh a.der b.der
  printf '%s\n' 'pref("app.update.channel",  "@MOZ_UPDATE_CHANNEL@");' > "src/$channel_prefs"
  run fail "channel-prefs.js changed" "Firefox's channel-prefs.js changed" GLYPH_UPDATE_CHANNEL=nightly

  if ((failures)); then
    echo "updater.sh selftest FAILED: $failures"
    return 1
  fi
  echo "updater.sh selftest passed"
}

case "${1:-}" in
  apply) cmd_apply "${2:-}" ;;
  state) cmd_state ;;
  selftest) cmd_selftest ;;
  *) die "usage: scripts/updater.sh apply SRC | state | selftest" ;;
esac

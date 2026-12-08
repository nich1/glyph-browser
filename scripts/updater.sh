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
#   - writes this build's update version over the @GLYPH_UPDATE_VERSION@
#     placeholder that patches/updater/030-update-version.patch puts in the
#     updater (updater.cpp) and the update service (UpdateService.sys.mjs).
#     It is Firefox's version as three numbers, then the build number:
#     161.0.1.812. The build number is the count of commits up to the
#     checked-out one (git rev-list --count HEAD), which grows with every
#     commit on main, so a build of a later commit has a higher update
#     version, and the updater refuses a MAR of the same or an older one
#     (docs/DECISIONS.md, Security > Updates). It needs the full history: in
#     a shallow clone the count is wrong, so apply stops. With the updater
#     off, the placeholder becomes empty, which keeps Firefox's comparison.
#   - for the nightly channel, makes the default of app.update.channel
#     "nightly". The build itself stays on Firefox's release channel
#     (build/mozconfig), so a nightly has the same Firefox defaults as a
#     release; only its feed differs. The update URL's %CHANNEL% is that pref
#     (toolkit/modules/UpdateUtils.sys.mjs:36-41). Outside macOS the build
#     writes the pref from the template browser/app/profile/channel-prefs.js
#     with browser/app/generate_channel_prefs.py (browser/app/moz.build:37-43),
#     which substitutes @MOZ_UPDATE_CHANNEL@ with MOZ_UPDATE_CHANNEL
#     (generate_channel_prefs.py:35). apply changes that one line of the
#     generator to "nightly" and leaves the template alone: a template without
#     the placeholder has nothing to substitute, and Firefox's preprocessor
#     then stops the build with "no preprocessor directives found"
#     (python/mozbuild/mozbuild/preprocessor.py:358-374, :485-487). macOS
#     ships no channel-prefs.js: it sets the pref, locked, from the
#     ChannelPrefs framework (modules/libpref/Preferences.cpp:6175-6194),
#     whose ChannelPrefsGetChannel returns CHANNEL, defined as
#     MOZ_UPDATE_CHANNEL (toolkit/mozapps/macos-frameworks/ChannelPrefs/
#     ChannelPrefs.mm:9-18). apply defines CHANNEL as nightly there too.
#     Both lines are checked before either file is written.
#
# Either way, apply writes the decision to SRC/.glyph-updater, which
# build/mozconfig reads:
#   updater=on|off
#   channel=release|nightly      (only when on)
#   update_version=161.0.1.812   (only when on: the version to stamp on this
#                                 build's MAR with `mar -V`, and the feed's
#                                 appVersion for it)
#
# The channel is GLYPH_UPDATE_CHANNEL: release (the default) or nightly. Its
# MAR channel ID is glyph-<channel> (build/mozconfig).
#
# Needs openssl and git when the certificates are present. Bash 3.2 and BSD
# tools (apply.sh runs on macOS).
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
channel_gen="browser/app/generate_channel_prefs.py"
channel_gen_line='    pp.context["MOZ_UPDATE_CHANNEL"] = buildconfig.substs["MOZ_UPDATE_CHANNEL"]'
channel_gen_nightly='    pp.context["MOZ_UPDATE_CHANNEL"] = "nightly"'
channel_mac="toolkit/mozapps/macos-frameworks/ChannelPrefs/ChannelPrefs.mm"
channel_mac_line='#  define CHANNEL MOZ_UPDATE_CHANNEL'
channel_mac_nightly='#  define CHANNEL nightly'
# Where patches/updater/030-update-version.patch puts the placeholder.
version_placeholder="@GLYPH_UPDATE_VERSION@"
version_files="toolkit/mozapps/update/updater/updater.cpp toolkit/mozapps/update/UpdateService.sys.mjs"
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

# Sets update_version: Firefox's version in `version` as major.minor.patch,
# then the build number, the count of commits up to HEAD. Each part is 0 or
# has no leading zero, the form of DISPLAY_RE in scripts/release/feed.py.
# Only the file's last line ending (LF, CRLF or CR) is removed: any other
# space or line in it is refused, never joined into a version.
decide_update_version() {
  local v part='(0|[1-9][0-9]*)' re base count shallow
  re="^$part\.$part(\.$part)?\$"
  [[ -f "$root/version" ]] || die "no version file in $root."
  # The x keeps $( ) from removing trailing newlines itself.
  v="$(cat "$root/version" && printf x)" || die "could not read $root/version."
  v="${v%x}"
  v="${v%$'\n'}"
  v="${v%$'\r'}"
  [[ "$v" =~ $re ]] || die "version is '$v', not a Firefox release version like 161.0.1 or 162.0, which the update version needs."
  base="${BASH_REMATCH[1]}.${BASH_REMATCH[2]}.${BASH_REMATCH[4]:-0}"
  command -v git > /dev/null 2>&1 || die "the update version's build number needs git, which is not installed."
  # Plain git in $root, not git -C: MSYS_NO_PATHCONV (above) would hand Git for
  # Windows a path it cannot read.
  shallow="$(cd "$root" && git rev-parse --is-shallow-repository 2> /dev/null)" \
    || die "$root is not a git checkout; the update version's build number is its commit count."
  [[ "$shallow" == false ]] || die "$root is a shallow clone, so its commit count is not the build number.
Fetch the full history (actions/checkout with fetch-depth: 0, or git fetch --unshallow)."
  count="$(cd "$root" && git rev-list --count HEAD)" || die "git rev-list --count HEAD failed in $root."
  [[ "$count" =~ ^[1-9][0-9]*$ ]] || die "git rev-list --count HEAD printed '$count'."
  update_version="$base.$count"
}

# put_version SRC VALUE: writes VALUE over the quoted placeholder, which must
# be in each file exactly once.
put_version() {
  local src="$1" value="$2" f count
  for f in $version_files; do
    [[ -f "$src/$f" ]] || die "$f is missing from the Firefox source."
    count="$({ grep -oF "\"$version_placeholder\"" "$src/$f" || true; } | wc -l | tr -d ' ')"
    [[ "$count" == 1 ]] || die "expected \"$version_placeholder\" once in $f, found it $count times.
Is patches/updater/030-update-version.patch applied?"
  done
  for f in $version_files; do
    awk -v from="\"$version_placeholder\"" -v to="\"$value\"" \
      '{ i = index($0, from); if (i) $0 = substr($0, 1, i - 1) to substr($0, i + length(from)) } { print }' \
      "$src/$f" > "$src/$f.glyph-tmp"
    mv "$src/$f.glyph-tmp" "$src/$f"
    if ! grep -qF "\"$value\"" "$src/$f" || grep -qF "$version_placeholder" "$src/$f"; then
      die "could not write the update version into $f."
    fi
  done
}

cmd_state() {
  decide "$root/keys/update"
  if [[ "$gate" == on ]]; then
    decide_channel
    decide_update_version
    echo "updater=on channel=$channel update_version=$update_version ($why)"
  else
    echo "updater=off ($why)"
  fi
}

# expect_line FILE LINE: LINE is in FILE exactly once.
expect_line() {
  local count rel="${1#"$src/"}"
  [[ -f "$1" ]] || die "$rel is missing from the Firefox source."
  count="$(grep -cxF "$2" "$1" || true)"
  [[ "$count" == 1 ]] || die "expected the line '$2' once in $rel, found it $count times.
Firefox's $(basename "$1") changed: update scripts/updater.sh."
}

# replace_line FILE FROM TO: the one line FROM becomes TO.
replace_line() {
  awk -v line="$2" -v to="$3" '$0 == line { $0 = to } { print }' "$1" > "$1.glyph-tmp"
  mv "$1.glyph-tmp" "$1"
  grep -qxF "$3" "$1" || die "could not set the nightly channel in ${1#"$src/"}."
}

cmd_apply() {
  local src="${1:-}"
  [[ -n "$src" && -d "$src/$updater_dir" ]] || die "apply needs the Firefox source directory (no $updater_dir in '${src}')."
  decide "$root/keys/update"
  local marker="$src/.glyph-updater"
  if [[ "$gate" == off ]]; then
    put_version "$src" ""
    printf 'updater=off\n' > "$marker"
    echo "Updater: OFF, because $why. The build keeps --disable-updater."
    return
  fi
  decide_channel
  decide_update_version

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

  # The first change to the tree. put_version checks both files before writing either.
  put_version "$src" "$update_version"

  if [[ "$channel" == nightly ]]; then
    local prefs="$src/$channel_prefs" count
    count="$(grep -cxF "$channel_line" "$prefs" || true)"
    [[ "$count" == 1 ]] || die "expected the line '$channel_line' once in $channel_prefs, found it $count times.
Firefox's channel-prefs.js changed: update scripts/updater.sh."
    expect_line "$src/$channel_gen" "$channel_gen_line"
    expect_line "$src/$channel_mac" "$channel_mac_line"
    replace_line "$src/$channel_gen" "$channel_gen_line" "$channel_gen_nightly"
    replace_line "$src/$channel_mac" "$channel_mac_line" "$channel_mac_nightly"
  fi

  for f in $primary_slots $secondary_slots; do
    cp "$root/keys/update/$f" "$src/$updater_dir/$f"
    cmp -s "$root/keys/update/$f" "$src/$updater_dir/$f" || die "copying $f failed."
  done

  printf 'updater=on\nchannel=%s\nupdate_version=%s\n' "$channel" "$update_version" > "$marker"
  echo "Updater: ON, because $why. Channel $channel (MAR channel ID glyph-$channel)."
  echo "  update version $update_version"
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

  # A fake Glyph checkout (this script and `version`, in a git repository of
  # three commits) and a fake Firefox tree.
  git_q() { git -c user.name=selftest -c user.email=selftest@invalid -c commit.gpgsign=false "$@" > /dev/null; }
  fresh() { # [primary-file secondary-file]: put in keys/update/ under the six slot names
    rm -rf repo src
    mkdir -p repo/scripts repo/keys/update "src/$updater_dir" src/browser/app/profile src/toolkit/mozapps/update
    cp "$root/scripts/updater.sh" repo/scripts/
    printf '161.0.1\n' > repo/version
    git_q -C repo init -q
    local n=1 f
    for n in 1 2 3; do git_q -C repo commit -q --allow-empty -m "commit $n"; done
    n=1
    for f in $primary_slots $secondary_slots $test_slot; do cp "moz$n.der" "src/$updater_dir/$f"; n=$((n + 1)); done
    printf '%s\n%s\n' '// channel prefs' "$channel_line" > "src/$channel_prefs"
    printf '%s\n%s\n%s\n' 'def main(output, input_path):' "$channel_gen_line" '    pp.processFile(fh, result)' > "src/$channel_gen"
    mkdir -p "src/$(dirname "$channel_mac")"
    printf '%s\n%s\n%s\n' '#ifdef MOZ_UPDATE_CHANNEL_OVERRIDE' "$channel_mac_line" '#endif' > "src/$channel_mac"
    for f in $version_files; do
      printf '%s\n%s\n' '// fake' "const V = \"$version_placeholder\";" > "src/$f"
    done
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
  version_is() { # value: each placeholder file now holds "value", once
    local f
    for f in $version_files; do
      grep -qF "const V = \"$1\";" "src/$f" || return 1
      ! grep -qF '@GLYPH_UPDATE_VERSION@";' "src/$f" || return 1
    done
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
  expect_true "no certificates: the update version is empty" version_is ""
  expect_true "no certificates: no update_version in the marker" bash -c '! grep -q update_version src/.glyph-updater'

  fresh a.der b.der
  run pass "both certificates: on" "Updater: ON" GLYPH_UPDATE_CHANNEL=
  expect_true "both certificates: six slots replaced, test slot kept" slots_are a.der b.der
  expect_true "both certificates: marker says on, release" grep -qx 'channel=release' src/.glyph-updater
  expect_true "release channel: channel-prefs.js untouched" grep -qxF "$channel_line" "src/$channel_prefs"
  expect_true "release channel: generate_channel_prefs.py untouched" grep -qxF "$channel_gen_line" "src/$channel_gen"
  expect_true "release channel: ChannelPrefs.mm untouched" grep -qxF "$channel_mac_line" "src/$channel_mac"
  expect_true "update version: 161.0.1 and 3 commits" version_is 161.0.1.3
  expect_true "update version: in the marker" grep -qx 'update_version=161.0.1.3' src/.glyph-updater
  expect_true "update version: state prints it" bash -c 'bash repo/scripts/updater.sh state | grep -qF "update_version=161.0.1.3"'

  fresh a.der b.der
  git_q -C repo commit -q --allow-empty -m "commit 4"
  run pass "update version: one more commit" "update version 161.0.1.4" GLYPH_UPDATE_CHANNEL=
  expect_true "update version: one more commit, in the files" version_is 161.0.1.4
  fresh a.der b.der
  printf '162.0\n' > repo/version
  run pass "update version: a two-number Firefox version" "update version 162.0.0.3" GLYPH_UPDATE_CHANNEL=
  fresh a.der b.der
  printf '162.0b3\n' > repo/version
  run fail "update version: a beta version" "not a Firefox release version" GLYPH_UPDATE_CHANNEL=
  expect_true "update version: a beta version, Firefox's slots untouched" untouched
  fresh a.der b.der
  printf '161.0.1.5\n' > repo/version
  run fail "update version: four numbers" "not a Firefox release version" GLYPH_UPDATE_CHANNEL=
  fresh a.der b.der
  : > repo/version
  run fail "update version: empty version file" "not a Firefox release version" GLYPH_UPDATE_CHANNEL=
  fresh a.der b.der
  printf '0161.00.01\n' > repo/version
  run fail "update version: leading zeros" "not a Firefox release version" GLYPH_UPDATE_CHANNEL=
  expect_true "update version: leading zeros, Firefox's slots untouched" untouched
  fresh a.der b.der
  printf '0161.0.1\n' > repo/version
  run fail "update version: leading zero, major" "not a Firefox release version" GLYPH_UPDATE_CHANNEL=
  fresh a.der b.der
  printf '161.00.1\n' > repo/version
  run fail "update version: leading zero, minor" "not a Firefox release version" GLYPH_UPDATE_CHANNEL=
  fresh a.der b.der
  printf '161.0.01\n' > repo/version
  run fail "update version: leading zero, patch" "not a Firefox release version" GLYPH_UPDATE_CHANNEL=
  fresh a.der b.der
  printf '16 1.0.1\n' > repo/version
  run fail "update version: a space inside" "not a Firefox release version" GLYPH_UPDATE_CHANNEL=
  expect_true "update version: a space inside, Firefox's slots untouched" untouched
  fresh a.der b.der
  printf ' 161.0.1\n' > repo/version
  run fail "update version: a leading space" "not a Firefox release version" GLYPH_UPDATE_CHANNEL=
  fresh a.der b.der
  printf '161.0.1 \n' > repo/version
  run fail "update version: a trailing space" "not a Firefox release version" GLYPH_UPDATE_CHANNEL=
  fresh a.der b.der
  printf '161.0.1\n\n' > repo/version
  run fail "update version: a blank second line" "not a Firefox release version" GLYPH_UPDATE_CHANNEL=
  fresh a.der b.der
  printf '161.0.1\n162.0\n' > repo/version
  run fail "update version: two lines" "not a Firefox release version" GLYPH_UPDATE_CHANNEL=
  fresh a.der b.der
  printf '161.0.1\r\n' > repo/version
  run pass "update version: a CRLF line ending" "update version 161.0.1.3" GLYPH_UPDATE_CHANNEL=
  fresh a.der b.der
  printf '161.0.1' > repo/version
  run pass "update version: no line ending" "update version 161.0.1.3" GLYPH_UPDATE_CHANNEL=
  fresh a.der b.der
  printf '161.0.0\n' > repo/version
  run pass "update version: zero parts" "update version 161.0.0.3" GLYPH_UPDATE_CHANNEL=
  fresh a.der b.der
  rm -rf repo/.git
  run fail "update version: not a git checkout" "not a git checkout" GLYPH_UPDATE_CHANNEL=
  expect_true "update version: not a git checkout, Firefox's slots untouched" untouched
  fresh a.der b.der
  git_q -C repo add -A
  git_q -C repo commit -q -m "files"
  mv repo full
  git_q clone -q --no-local --depth 1 full repo
  run fail "update version: a shallow clone" "is a shallow clone" GLYPH_UPDATE_CHANNEL=
  rm -rf full
  fresh a.der b.der
  printf '%s\n' '// no placeholder' > "src/toolkit/mozapps/update/UpdateService.sys.mjs"
  run fail "update version: placeholder missing" "found it 0 times" GLYPH_UPDATE_CHANNEL=
  expect_true "update version: placeholder missing, Firefox's slots untouched" untouched
  fresh
  printf '%s\n' '"@GLYPH_UPDATE_VERSION@" "@GLYPH_UPDATE_VERSION@"' > "src/toolkit/mozapps/update/updater/updater.cpp"
  run fail "updater off: placeholder twice" "found it 2 times" GLYPH_UPDATE_CHANNEL=

  fresh a.der b.der
  run pass "nightly channel: on" "Channel nightly" GLYPH_UPDATE_CHANNEL=nightly
  expect_true "nightly channel: marker" grep -qx 'channel=nightly' src/.glyph-updater
  expect_true "nightly channel: generate_channel_prefs.py substitutes nightly" grep -qxF "$channel_gen_nightly" "src/$channel_gen"
  expect_true "nightly channel: generate_channel_prefs.py's other lines kept" grep -qxF '    pp.processFile(fh, result)' "src/$channel_gen"
  # The template keeps its placeholder: without it the build's preprocessor
  # finds nothing to do and stops (run 47977302087).
  expect_true "nightly channel: channel-prefs.js keeps its placeholder" grep -qxF "$channel_line" "src/$channel_prefs"
  expect_true "nightly channel: ChannelPrefs.mm defines nightly (macOS)" grep -qxF "$channel_mac_nightly" "src/$channel_mac"
  expect_true "nightly channel: ChannelPrefs.mm's other lines kept" grep -qxF '#ifdef MOZ_UPDATE_CHANNEL_OVERRIDE' "src/$channel_mac"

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
  fresh a.der b.der
  printf '%s\n' '    pp.context["MOZ_UPDATE_CHANNEL"] = buildconfig.substs.get("MOZ_UPDATE_CHANNEL")' > "src/$channel_gen"
  run fail "generate_channel_prefs.py changed" "Firefox's generate_channel_prefs.py changed" GLYPH_UPDATE_CHANNEL=nightly
  expect_true "generate_channel_prefs.py changed: ChannelPrefs.mm untouched" grep -qxF "$channel_mac_line" "src/$channel_mac"
  fresh a.der b.der
  printf '%s\n' '#  define CHANNEL  MOZ_UPDATE_CHANNEL' > "src/$channel_mac"
  run fail "ChannelPrefs.mm changed" "Firefox's ChannelPrefs.mm changed" GLYPH_UPDATE_CHANNEL=nightly
  expect_true "ChannelPrefs.mm changed: generate_channel_prefs.py untouched" grep -qxF "$channel_gen_line" "src/$channel_gen"
  fresh a.der b.der
  rm "src/$channel_mac"
  run fail "ChannelPrefs.mm missing" "ChannelPrefs.mm is missing" GLYPH_UPDATE_CHANNEL=nightly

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

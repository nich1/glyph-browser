#!/usr/bin/env bash
# Builds Glyph's Flatpak bundle from the Linux tarball (flatpak/; docs/release.md,
# section 1.8; docs/DECISIONS.md, chosen 2026-12-19). flatpak.yml runs it on CI.
#
#   scripts/ci/flatpak.sh deps
#   scripts/ci/flatpak.sh build --tarball FILE --stem STEM --out DIR
#   scripts/ci/flatpak.sh pins | pins-current
#   scripts/ci/flatpak.sh selftest
#
# deps    adds Flathub to the user's flatpak installation from its
#         .flatpakrepo file, after checking that file's SHA-256, then installs
#         the runtime, SDK and base app at the commits in
#         flatpak/flathub-pins.txt and fails unless each installed commit is
#         the pinned one. flatpak checks each commit against Flathub's GPG key.
# build   copies flatpak/ into a work folder with the tarball (as
#         glyph.tar.xz, its SHA-256 written into the manifest) and the icons of
#         branding/glyph, fills in the metainfo's version (STEM) and date
#         (today, UTC), runs flatpak-builder with the pinned dependencies already
#         installed (it downloads nothing), and writes the bundle
#         DIR/glyph-STEM-linux-x86_64.flatpak, on branch "nightly" for a
#         nightly stem and "stable" otherwise. Installing the bundle offers
#         the runtime from Flathub (build-bundle --runtime-repo).
#         STEM is nightly-YYYYMMDD-sha7 or Glyph's version, as
#         scripts/release/stage.sh takes it.
# pins    prints the pins file's entries, after checking every line.
# pins-current
#         prints Flathub's current commit of each pinned ref, to move the pins.
#
# FLATPAK and FLATPAK_BUILDER name the programs (default flatpak and
# flatpak-builder); the selftest uses stand-ins, and GLYPH_FLATPAK_PINS and
# GLYPH_FLATPAK_SRC point it at changed copies of the pins and of flatpak/.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "$here/../.." && pwd)"
# shellcheck source=scripts/release/glyph-version.sh
. "$root/scripts/release/glyph-version.sh"

APP_ID=io.github.nich1.Glyph
FLATHUB_REPO_URL=https://dl.flathub.org/repo/flathub.flatpakrepo
PINS="${GLYPH_FLATPAK_PINS:-$root/flatpak/flathub-pins.txt}"
# The manifest's folder; the selftest points it at a changed copy.
SRC="${GLYPH_FLATPAK_SRC:-$root/flatpak}"
FLATPAK="${FLATPAK:-flatpak}"
FLATPAK_BUILDER="${FLATPAK_BUILDER:-flatpak-builder}"
ICON_SIZES="16 22 24 32 48 64 128 256"

die() { echo "flatpak.sh: $*" >&2; exit 1; }

sha256() { if command -v sha256sum > /dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi; }

# Prints "flatpakrepo SHA" and "REF COMMIT" lines from the pins file, after
# checking every line: one flatpakrepo line, then refs of the form
# (runtime|app)/<id>/x86_64/<branch>, each with a 64-hex commit.
read_pins() {
  [[ -f "$PINS" ]] || die "no pins file $PINS."
  local line n=0 key value extra repo=0 refs=0
  while IFS= read -r line || [[ -n "$line" ]]; do
    n=$((n + 1))
    line="${line%$'\r'}"
    [[ -z "$line" || "$line" == \#* ]] && continue
    read -r key value extra <<<"$line"
    [[ -z "${extra:-}" ]] || die "$PINS:$n: more than two fields: $line"
    [[ "${value:-}" =~ ^[0-9a-f]{64}$ ]] || die "$PINS:$n: not a 64-character lowercase hex checksum: ${value:-none}"
    if [[ "$key" == flatpakrepo ]]; then
      repo=$((repo + 1))
    elif [[ "$key" =~ ^(runtime|app)/[A-Za-z0-9_.-]+/x86_64/[A-Za-z0-9_.-]+$ ]]; then
      refs=$((refs + 1))
    else
      die "$PINS:$n: not flatpakrepo or a runtime/ or app/ ref for x86_64: $key"
    fi
    printf '%s %s\n' "$key" "$value"
  done < "$PINS"
  ((repo == 1)) || die "$PINS: needs exactly one flatpakrepo line, found $repo."
  ((refs >= 1)) || die "$PINS: no refs."
}

deps() {
  local pins tmp want got key value
  pins="$(read_pins)"
  tmp="$(mktemp -d)"
  # shellcheck disable=SC2064
  trap "rm -rf '$tmp'" RETURN
  want="$(awk '$1 == "flatpakrepo" {print $2}' <<<"$pins")"
  curl -fsSL --retry 3 -o "$tmp/flathub.flatpakrepo" "$FLATHUB_REPO_URL"
  got="$(sha256 "$tmp/flathub.flatpakrepo")"
  [[ "$got" == "$want" ]] || die "$FLATHUB_REPO_URL has SHA-256 $got, not the pinned $want."
  "$FLATPAK" remote-add --user --if-not-exists flathub "$tmp/flathub.flatpakrepo"
  while read -r key value; do
    [[ "$key" == flatpakrepo ]] && continue
    echo "Installing $key at $value"
    "$FLATPAK" install --user --noninteractive -y flathub "$key"
    got="$("$FLATPAK" info --user --show-commit "$key")"
    if [[ "$got" != "$value" ]]; then
      "$FLATPAK" update --user --noninteractive -y --commit="$value" "$key"
      got="$("$FLATPAK" info --user --show-commit "$key")"
    fi
    [[ "$got" == "$value" ]] || die "$key is installed at $got, not the pinned $value."
    echo "$key: $got (pinned)"
  done <<<"$pins"
}

pins_current() {
  local pins key value
  pins="$(read_pins)"
  while read -r key value; do
    [[ "$key" == flatpakrepo ]] && continue
    printf '%s %s\n' "$key" "$(curl -fsSL --retry 3 "https://dl.flathub.org/repo/refs/heads/$key" | tr -d '[:space:]')"
  done <<<"$pins"
}

build() {
  local tarball="" stem="" out=""
  while (($#)); do
    case "$1" in
      --tarball) tarball="${2:-}"; shift 2 ;;
      --stem) stem="${2:-}"; shift 2 ;;
      --out) out="${2:-}"; shift 2 ;;
      *) die "unknown argument '$1'." ;;
    esac
  done
  local branch
  if [[ "$stem" =~ ^nightly-[0-9]{8}-[0-9a-f]{7}$ ]]; then
    branch=nightly
  elif [[ "$stem" =~ $glyph_re ]]; then
    branch=stable
  else
    die "bad stem '$stem': nightly-YYYYMMDD-sha7, or Glyph's version like 0.1.1-161.0.1."
  fi
  [[ -f "$tarball" ]] || die "no tarball '$tarball'."
  [[ "$tarball" == *.tar.xz ]] || die "the tarball must be a .tar.xz: $tarball"
  [[ -n "$out" ]] || die "give --out."

  local work date sum s
  mkdir -p "$out"
  out="$(cd "$out" && pwd)"
  work="$(mktemp -d)"
  # shellcheck disable=SC2064
  trap "rm -rf '$work'" RETURN
  cp "$SRC"/* "$work/"
  cp "$tarball" "$work/glyph.tar.xz"
  mkdir "$work/icons"
  for s in $ICON_SIZES; do
    cp "$root/branding/glyph/default$s.png" "$work/icons/" || die "no branding/glyph/default$s.png."
  done
  sum="$(sha256 "$work/glyph.tar.xz")"
  date="$(date -u +%Y-%m-%d)"
  sed -i.bak "s/@TARBALL_SHA256@/$sum/" "$work/$APP_ID.yml"
  sed -i.bak -e "s/@VERSION@/$stem/" -e "s/@DATE@/$date/" "$work/$APP_ID.metainfo.xml"
  rm -f "$work"/*.bak
  if grep -l '@[A-Z_0-9]*@' "$work/$APP_ID.yml" "$work/$APP_ID.metainfo.xml"; then
    die "a placeholder is left in the files above."
  fi
  echo "Building $APP_ID $stem (branch $branch) from $(basename "$tarball"), SHA-256 $sum"
  (cd "$work" && "$FLATPAK_BUILDER" --user --disable-rofiles-fuse --force-clean \
    --default-branch="$branch" --repo=repo build "$APP_ID.yml")
  local bundle="$out/glyph-$stem-linux-x86_64.flatpak"
  "$FLATPAK" build-bundle --runtime-repo="$FLATHUB_REPO_URL" "$work/repo" "$bundle" "$APP_ID" "$branch"
  [[ -s "$bundle" ]] || die "no bundle written at $bundle."
  ls -l "$bundle"
}

selftest() {
  local t fails=0
  t="$(mktemp -d)"
  # shellcheck disable=SC2064
  trap "rm -rf '$t'" EXIT
  ok() { echo "ok   $1"; }
  bad() { echo "FAIL $1"; [[ -z "${2:-}" ]] || echo "$2" | sed 's/^/  /'; fails=$((fails + 1)); }
  # expect NAME WANT pass|fail CMD...
  expect() {
    local name="$1" want="$2" how="$3" out rc=0
    shift 3
    out="$("$@" 2>&1)" || rc=$?
    if [[ "$how" == pass && $rc -ne 0 ]]; then bad "$name: exit $rc" "$out"; return; fi
    if [[ "$how" == fail && $rc -eq 0 ]]; then bad "$name: accepted" "$out"; return; fi
    if [[ -n "$want" ]] && ! grep -qF -- "$want" <<<"$out"; then bad "$name: no '$want'" "$out"; return; fi
    ok "$name"
  }

  # Stand-ins: flatpak-builder records its arguments and copies the work
  # folder's filled-in files out, then makes a repo; flatpak build-bundle
  # writes the bundle; flatpak info reports a commit from FAKE_COMMIT.
  mkdir -p "$t/bin"
  cat > "$t/bin/flatpak-builder" <<'EOF'
#!/usr/bin/env bash
echo "flatpak-builder $*" >> "$LOG"
cp io.github.nich1.Glyph.yml io.github.nich1.Glyph.metainfo.xml "$SEEN/"
ls icons > "$SEEN/icons.txt"
mkdir -p repo
EOF
  cat > "$t/bin/flatpak" <<'EOF'
#!/usr/bin/env bash
echo "flatpak $*" >> "$LOG"
case "$1" in
  build-bundle) echo bundle > "$4" ;;
  info) echo "${FAKE_COMMIT:-}" ;;
esac
exit 0
EOF
  chmod +x "$t/bin/flatpak-builder" "$t/bin/flatpak"
  export LOG="$t/log" SEEN="$t/seen" FLATPAK="$t/bin/flatpak" FLATPAK_BUILDER="$t/bin/flatpak-builder"
  mkdir -p "$SEEN"
  echo tarball > "$t/glyph-162.0.en-US.linux-x86_64.tar.xz"
  local tb="$t/glyph-162.0.en-US.linux-x86_64.tar.xz" me="$here/flatpak.sh"
  local v=1.0.1-162.0.1 n=nightly-20261219-8695111

  : > "$LOG"
  expect "release build" "" pass bash "$me" build --tarball "$tb" --stem "$v" --out "$t/out"
  if [[ -s "$t/out/glyph-$v-linux-x86_64.flatpak" ]]; then ok "release build: bundle named glyph-$v-linux-x86_64.flatpak"; else bad "release build: no bundle" "$(ls -R "$t/out")"; fi
  if grep -q -- "--default-branch=stable --repo=repo build io.github.nich1.Glyph.yml" "$LOG" \
    && grep -qF "flatpak build-bundle --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo" "$LOG" \
    && grep -q "io.github.nich1.Glyph stable$" "$LOG"; then
    ok "release build: branch stable, Flathub as the runtime's source"
  else
    bad "release build: commands" "$(cat "$LOG")"
  fi
  if grep -qF "sha256: \"$(sha256 "$tb")\"" "$SEEN/io.github.nich1.Glyph.yml"; then ok "release build: the tarball's SHA-256 is in the manifest"; else bad "release build: SHA-256" "$(grep -n sha256 "$SEEN/io.github.nich1.Glyph.yml")"; fi
  if grep -qF "<release version=\"$v\" date=\"$(date -u +%Y-%m-%d)\"/>" "$SEEN/io.github.nich1.Glyph.metainfo.xml"; then ok "release build: metainfo version and date"; else bad "release build: metainfo" "$(grep -n release "$SEEN/io.github.nich1.Glyph.metainfo.xml")"; fi
  if [[ "$(tr '\n' ' ' < "$SEEN/icons.txt")" == "default128.png default16.png default22.png default24.png default256.png default32.png default48.png default64.png " ]]; then ok "release build: the eight icons"; else bad "release build: icons" "$(cat "$SEEN/icons.txt")"; fi

  : > "$LOG"
  expect "nightly build" "" pass bash "$me" build --tarball "$tb" --stem "$n" --out "$t/out"
  if [[ -s "$t/out/glyph-$n-linux-x86_64.flatpak" ]] && grep -q "io.github.nich1.Glyph nightly$" "$LOG" \
    && grep -qF "<release version=\"$n\"" "$SEEN/io.github.nich1.Glyph.metainfo.xml"; then ok "nightly build: its name, branch nightly, metainfo version"; else bad "nightly build" "$(cat "$LOG")"; fi

  cp -R "$root/flatpak" "$t/src"
  echo '<!-- @UNFILLED@ -->' >> "$t/src/io.github.nich1.Glyph.metainfo.xml"
  expect "a placeholder left unfilled" "placeholder is left" fail env GLYPH_FLATPAK_SRC="$t/src" bash "$me" build --tarball "$tb" --stem "$v" --out "$t/out2"
  expect "bad stem" "bad stem" fail bash "$me" build --tarball "$tb" --stem "v$v" --out "$t/out"
  expect "stem with a newline" "bad stem" fail bash "$me" build --tarball "$tb" --stem "$v
x" --out "$t/out"
  expect "no tarball" "no tarball" fail bash "$me" build --tarball "$t/missing.tar.xz" --stem "$v" --out "$t/out"
  echo zip > "$t/glyph.zip"
  expect "not a .tar.xz" "must be a .tar.xz" fail bash "$me" build --tarball "$t/glyph.zip" --stem "$v" --out "$t/out"
  expect "no --out" "give --out" fail bash "$me" build --tarball "$tb" --stem "$v"
  expect "unknown argument" "unknown argument" fail bash "$me" build --tarball "$tb" --stem "$v" --out "$t/out" --x

  # The pins file. deps runs against the stand-in flatpak with a stand-in
  # curl that serves a known .flatpakrepo.
  cat > "$t/bin/curl" <<'EOF'
#!/usr/bin/env bash
while (($#)); do case "$1" in -o) out="$2"; shift 2 ;; *) shift ;; esac; done
printf 'repo file\n' > "$out"
EOF
  chmod +x "$t/bin/curl"
  local repo_sum c1 c2
  printf 'repo file\n' > "$t/repo"
  repo_sum="$(sha256 "$t/repo")"
  c1="$(printf 'a%.0s' {1..64})" c2="$(printf 'b%.0s' {1..64})"
  pins() { printf '%s\n' "# comment" "" "$@" > "$t/pins"; }
  dep() { env PATH="$t/bin:$PATH" GLYPH_FLATPAK_PINS="$t/pins" "$@" bash "$me" deps; }
  pins "flatpakrepo $repo_sum" "runtime/org.freedesktop.Platform/x86_64/25.08 $c1"
  : > "$LOG"
  expect "deps: the pinned commit" "(pinned)" pass dep FAKE_COMMIT="$c1"
  if grep -qF "flatpak remote-add --user --if-not-exists flathub" "$LOG" && grep -qF "flatpak install --user --noninteractive -y flathub runtime/org.freedesktop.Platform/x86_64/25.08" "$LOG"; then ok "deps: Flathub added, the ref installed"; else bad "deps: commands" "$(cat "$LOG")"; fi
  expect "deps: another commit installed" "not the pinned" fail dep FAKE_COMMIT="$c2"
  pins "flatpakrepo $c2" "runtime/org.freedesktop.Platform/x86_64/25.08 $c1"
  : > "$LOG"
  expect "deps: the .flatpakrepo changed" "not the pinned $c2" fail dep FAKE_COMMIT="$c1"
  if grep -q "remote-add" "$LOG"; then bad "deps: Flathub added from an unpinned .flatpakrepo" "$(cat "$LOG")"; else ok "deps: nothing added from an unpinned .flatpakrepo"; fi
  pins "runtime/org.freedesktop.Platform/x86_64/25.08 $c1"
  expect "pins: no flatpakrepo line" "exactly one flatpakrepo" fail dep FAKE_COMMIT="$c1"
  pins "flatpakrepo $repo_sum" "flatpakrepo $repo_sum" "runtime/org.freedesktop.Platform/x86_64/25.08 $c1"
  expect "pins: two flatpakrepo lines" "exactly one flatpakrepo" fail dep FAKE_COMMIT="$c1"
  pins "flatpakrepo $repo_sum"
  expect "pins: no refs" "no refs" fail dep FAKE_COMMIT="$c1"
  pins "flatpakrepo $repo_sum" "runtime/org.freedesktop.Platform/x86_64/25.08 ${c1:0:40}"
  expect "pins: a short commit" "64-character" fail dep FAKE_COMMIT="$c1"
  pins "flatpakrepo $repo_sum" "runtime/org.freedesktop.Platform/x86_64/25.08 ${c1^^}"
  expect "pins: an upper-case commit" "64-character" fail dep FAKE_COMMIT="$c1"
  pins "flatpakrepo $repo_sum" "runtime/org.freedesktop.Platform/x86_64/25.08"
  expect "pins: no commit" "64-character" fail dep FAKE_COMMIT="$c1"
  pins "flatpakrepo $repo_sum" "runtime/org.freedesktop.Platform/x86_64/25.08 $c1 extra"
  expect "pins: an extra field" "more than two fields" fail dep FAKE_COMMIT="$c1"
  pins "flatpakrepo $repo_sum" "runtime/org.freedesktop.Platform/aarch64/25.08 $c1"
  expect "pins: another architecture" "for x86_64" fail dep FAKE_COMMIT="$c1"
  pins "flatpakrepo $repo_sum" "org.freedesktop.Platform $c1"
  expect "pins: not a ref" "for x86_64" fail dep FAKE_COMMIT="$c1"
  pins "flatpakrepo $repo_sum" "  runtime/org.freedesktop.Platform/x86_64/25.08 $c1"
  expect "pins: indented" "(pinned)" pass dep FAKE_COMMIT="$c1"

  # The pins file in the repository parses, and names the runtime, SDK
  # and base app versions the manifest uses.
  local real
  real="$(GLYPH_FLATPAK_PINS="$root/flatpak/flathub-pins.txt" bash "$me" pins 2>&1)" || bad "pins: flatpak/flathub-pins.txt does not parse" "$real"
  local mf="$root/flatpak/$APP_ID.yml" rv bv
  rv="$(sed -n 's/^runtime-version: "\(.*\)"$/\1/p' "$mf")"
  bv="$(sed -n 's/^base-version: "\(.*\)"$/\1/p' "$mf")"
  for want in "runtime/$(sed -n 's/^runtime: //p' "$mf")/x86_64/$rv" "runtime/$(sed -n 's/^sdk: //p' "$mf")/x86_64/$rv" \
    "app/$(sed -n 's/^base: //p' "$mf")/x86_64/$bv"; do
    if grep -q "^$want [0-9a-f]\{64\}$" <<<"$real"; then ok "pins: $want"; else bad "pins: no $want in flatpak/flathub-pins.txt" "$real"; fi
  done

  if ((fails)); then echo "flatpak.sh selftest: $fails failed"; return 1; fi
  echo "flatpak.sh selftest: all passed"
}

case "${1:-}" in
  pins) read_pins ;;
  deps) deps ;;
  build) shift; build "$@" ;;
  pins-current) pins_current ;;
  selftest) selftest ;;
  *) sed -n '2,8p' "$0" >&2; exit 2 ;;
esac

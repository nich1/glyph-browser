#!/usr/bin/env bash
# Downloads LibreWolf's official Windows x64 portable build, at the release
# pinned below, from LibreWolf's release host (dl.librewolf.net, which the
# assets of codeberg.org/librewolf/bsys6's releases link to), verifies it, and
# unpacks it for the benchmark (scripts/bench/bench.py) to compare Glyph with.
#
#   scripts/bench/fetch-librewolf.sh <dest>
#   scripts/bench/fetch-librewolf.sh selftest
#
# LibreWolf publishes, beside each file of a release, <file>.sha256sum (the
# bare SHA-256) and <file>.sig (a detached OpenPGP signature made with a
# signing subkey of "LibreWolf Maintainers <gpg@librewolf.net>", primary key
# 662E 3CDD 6FE3 2900 2D0C A5BB 4033 9DD8 2B12 EF16, the fingerprint
# LibreWolf's FAQ gives). The download must match all three of:
#   1. the SHA-256 pinned below, in this repository;
#   2. the release's published .sha256sum, which must equal the pin;
#   3. the .sig, checked with keys/librewolf-maintainers.asc, whose primary
#      key must have the fingerprint pinned below.
# The .sha256sum is not signed, so it only catches a release changed after
# it was pinned; the signature and the pin are what prove the file is
# LibreWolf's.
#
# The portable zip holds librewolf-<release>/LibreWolf/, the browser, beside
# LibreWolf's portable launcher and updater, which are not used. Only
# LibreWolf/ is kept, as <dest>/librewolf/. Nothing is installed.
# <dest>/download.json records the file, its size and its address for the
# size report (scripts/bench/size.py).
# Prints the path of librewolf.exe on its last line.
# Needs curl, gpg, sha256sum and 7z (all on GitHub's Windows runners).
#
# To move to a new release: set release and sha256 from the release's
# <file>.sha256sum, after checking its signature by hand the same way.
set -euo pipefail

release="161.0.1-1"
sha256="ce829b951a0852af7f8697944ab3180b184309822c7c6dde3359463bb0d8a845"
expected_fpr="662E3CDD6FE329002D0CA5BB40339DD82B12EF16"

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
die() { echo "fetch-librewolf.sh: $*" >&2; exit 1; }

# verify DIR FILE KEYFILE FPR PINNED
# Checks DIR/FILE against PINNED, DIR/FILE.sha256sum and DIR/FILE.sig (made
# by a key in KEYFILE whose primary fingerprint is FPR). Exits 1 on any
# mismatch, naming it.
verify() {
  local dir="$1" file="$2" keyfile="$3" fpr="$4" pinned="$5" published actual status home
  [[ "$pinned" =~ ^[0-9a-f]{64}$ ]] || die "the pinned SHA-256 is not 64 lowercase hex digits: '$pinned'"
  [[ -f "$dir/$file.sha256sum" ]] || die "no $file.sha256sum"
  # The whole file must be the hash, optionally followed by one newline.
  published="$(tr -d '\n' < "$dir/$file.sha256sum")"
  [[ "$published" =~ ^[0-9a-f]{64}$ ]] || die "$file.sha256sum is not one SHA-256: '$(head -c 100 "$dir/$file.sha256sum")'"
  [[ "$published" == "$pinned" ]] || die "$file.sha256sum says $published, but the pinned SHA-256 is $pinned"
  actual="$(sha256sum < "$dir/$file" | awk '{print $1}')"
  [[ "$actual" == "$pinned" ]] || die "$file has SHA-256 $actual, expected $pinned"
  echo "Checksum OK: $file matches the pinned and the published SHA-256"

  home="$(mktemp -d)"
  # Runs once per process: fetch calls verify once, selftest in a subshell.
  # shellcheck disable=SC2064 # expand now: home is local
  trap "GNUPGHOME='$home' gpgconf --kill gpg-agent > /dev/null 2>&1 || true; rm -rf '$home'" EXIT
  GNUPGHOME="$home" gpg --batch --quiet --import "$keyfile" 2> /dev/null || die "cannot import $keyfile"
  actual="$(GNUPGHOME="$home" gpg --batch --with-colons --fingerprint | awk -F: '/^fpr:/ {print $10; exit}')"
  [[ "$actual" == "$fpr" ]] || die "the key in $keyfile has fingerprint ${actual:-none}, expected $fpr"
  status="$(GNUPGHOME="$home" gpg --batch --status-fd 1 --verify "$dir/$file.sig" "$dir/$file" 2> /dev/null || true)"
  # VALIDSIG's last field is the primary key's fingerprint, also when a
  # subkey signed.
  grep -q "^\[GNUPG:\] VALIDSIG .* ${fpr}\$" <<<"$status" || die "signature check failed for $file: $status"
  echo "Signature OK: $file is signed by the key $fpr"
}

fetch() {
  local dest="${1:?usage: fetch-librewolf.sh <dest>}" file url bytes top
  file="librewolf-${release}-windows-x86_64-portable.zip"
  url="https://dl.librewolf.net/librewolf/${release}/${file}"
  mkdir -p "$dest"
  cd "$dest"
  curl -fsSL --retry 3 -o "$file" "$url"
  curl -fsSL --retry 3 -o "$file.sha256sum" "$url.sha256sum"
  curl -fsSL --retry 3 -o "$file.sig" "$url.sig"
  verify . "$file" "$root/keys/librewolf-maintainers.asc" "$expected_fpr" "$sha256"

  bytes="$(wc -c < "$file" | tr -d ' ')"
  printf '{"file": "%s", "bytes": %s, "url": "%s", "sha256": "%s"}\n' "$file" "$bytes" "$url" "$sha256" > download.json
  rm -rf extract librewolf
  7z x -y -bd -oextract "$file" > /dev/null
  top="extract/librewolf-${release}/LibreWolf"
  [[ -f "$top/librewolf.exe" ]] || { ls -la extract extract/* >&2 || true; die "no librewolf-${release}/LibreWolf/librewolf.exe in $file"; }
  mv "$top" librewolf
  rm -rf extract "$file" "$file.sha256sum" "$file.sig"
  echo "$(pwd)/librewolf/librewolf.exe"
}

# Each refusal in verify, against a throwaway key and a stand-in file.
selftest() {
  local t fails=0 good other fpr sum out
  t="$(mktemp -d)"
  # shellcheck disable=SC2064 # expand now
  trap "GNUPGHOME='$t/g1' gpgconf --kill gpg-agent > /dev/null 2>&1 || true; GNUPGHOME='$t/g2' gpgconf --kill gpg-agent > /dev/null 2>&1 || true; rm -rf '$t'" EXIT
  mkdir -p "$t/g1" "$t/g2" "$t/d"
  chmod 700 "$t/g1" "$t/g2"
  for g in g1 g2; do
    GNUPGHOME="$t/$g" gpg --batch --quiet --passphrase '' --quick-gen-key "Selftest $g <$g@example.invalid>" ed25519 sign never 2> /dev/null
    GNUPGHOME="$t/$g" gpg --batch --quiet --passphrase '' --quick-add-key "$(GNUPGHOME="$t/$g" gpg --batch --with-colons --fingerprint 2> /dev/null | awk -F: '/^fpr:/ {print $10; exit}')" ed25519 sign never 2> /dev/null
    GNUPGHOME="$t/$g" gpg --batch --armor --export > "$t/$g.asc" 2> /dev/null
  done
  fpr="$(GNUPGHOME="$t/g1" gpg --batch --with-colons --fingerprint 2> /dev/null | awk -F: '/^fpr:/ {print $10; exit}')"
  other="$(GNUPGHOME="$t/g2" gpg --batch --with-colons --fingerprint 2> /dev/null | awk -F: '/^fpr:/ {print $10; exit}')"

  # mk CONTENT SIGNER: d/f.zip, its .sha256sum and its .sig (by SIGNER's
  # newest subkey, as LibreWolf signs).
  mk() {
    local sub
    printf '%s' "$1" > "$t/d/f.zip"
    sha256sum < "$t/d/f.zip" | awk '{print $1}' > "$t/d/f.zip.sha256sum"
    sub="$(GNUPGHOME="$t/$2" gpg --batch --with-colons --fingerprint --with-subkey-fingerprints 2> /dev/null | awk -F: '/^fpr:/ {f=$10} END {print f}')"
    rm -f "$t/d/f.zip.sig"
    GNUPGHOME="$t/$2" gpg --batch --quiet --local-user "$sub!" --detach-sign -o "$t/d/f.zip.sig" "$t/d/f.zip" 2> /dev/null
  }
  # case NAME WANT [ARGS for verify]: WANT is "ok" or a piece of the error.
  case_() {
    local name="$1" want="$2"
    shift 2
    if out="$( (verify "$@") 2>&1)"; then
      [[ "$want" == ok ]] || { echo "FAIL  $name: accepted"; fails=$((fails + 1)); return; }
    else
      [[ "$want" != ok && "$out" == *"$want"* ]] || { echo "FAIL  $name: $out"; fails=$((fails + 1)); return; }
    fi
    echo "ok    $name"
  }

  mk "browser" g1
  good="$(cat "$t/d/f.zip.sha256sum")"
  case_ "a good file, signed by a subkey" ok "$t/d" f.zip "$t/g1.asc" "$fpr" "$good"
  case_ "a pin that is not a SHA-256" "pinned SHA-256 is not" "$t/d" f.zip "$t/g1.asc" "$fpr" "${good^^}"
  case_ "an empty pin" "pinned SHA-256 is not" "$t/d" f.zip "$t/g1.asc" "$fpr" ""
  sum="$(printf '%064d' 0)"
  case_ "a pin the release does not publish" "but the pinned SHA-256 is" "$t/d" f.zip "$t/g1.asc" "$fpr" "$sum"
  printf '%s  f.zip\n' "$good" > "$t/d/f.zip.sha256sum"
  case_ "a .sha256sum with a file name" "is not one SHA-256" "$t/d" f.zip "$t/g1.asc" "$fpr" "$good"
  printf '%s\n%s\n' "$good" "$good" > "$t/d/f.zip.sha256sum"
  case_ "a .sha256sum with two lines" "is not one SHA-256" "$t/d" f.zip "$t/g1.asc" "$fpr" "$good"
  : > "$t/d/f.zip.sha256sum"
  case_ "an empty .sha256sum" "is not one SHA-256" "$t/d" f.zip "$t/g1.asc" "$fpr" "$good"
  rm "$t/d/f.zip.sha256sum"
  case_ "no .sha256sum" "no f.zip.sha256sum" "$t/d" f.zip "$t/g1.asc" "$fpr" "$good"
  mk "browser" g1
  printf 'browsex' > "$t/d/f.zip"
  printf '%s\n' "$good" > "$t/d/f.zip.sha256sum"
  case_ "a changed file with the old checksums" "has SHA-256" "$t/d" f.zip "$t/g1.asc" "$fpr" "$good"
  mk "browser" g1
  printf 'not a key\n' > "$t/nokey.asc"
  case_ "a key file that holds no key" "cannot import" "$t/d" f.zip "$t/nokey.asc" "$fpr" "$good"
  case_ "a key file whose key is not the pinned one" "expected $other" "$t/d" f.zip "$t/g1.asc" "$other" "$good"
  mk "browser" g2
  case_ "a signature by another key" "signature check failed" "$t/d" f.zip "$t/g1.asc" "$fpr" "$good"
  mk "browser" g1
  GNUPGHOME="$t/g1" gpg --batch --quiet --detach-sign -o "$t/d/other.sig" "$t/g1.asc" 2> /dev/null
  mv "$t/d/other.sig" "$t/d/f.zip.sig"
  case_ "a good signature over another file" "signature check failed" "$t/d" f.zip "$t/g1.asc" "$fpr" "$good"

  if ((fails)); then echo "fetch-librewolf.sh selftest: $fails failed"; return 1; fi
  echo "fetch-librewolf.sh selftest: all passed"
}

case "${1:-}" in
  selftest) selftest ;;
  *) fetch "$@" ;;
esac

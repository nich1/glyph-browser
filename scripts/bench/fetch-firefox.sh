#!/usr/bin/env bash
# Downloads official Firefox (en-US), at the version pinned in ./version, from
# archive.mozilla.org, verifies it, and unpacks it: for Windows x64, for the
# benchmark (scripts/bench/bench.py) to compare Glyph with; for Linux x64, for
# the runtime checks that must fail on stock Firefox (stock-firefox.yml).
#
#   scripts/bench/fetch-firefox.sh <dest> [win64|linux-x86_64]
#
# The platform defaults to win64. GLYPH_BENCH_FIREFOX_VERSION, when set,
# takes the place of ./version: scripts/bench/run-on-pc.ps1 sets it to the
# Firefox version of the Glyph build it measures (Glyph 1.0 is on 162.0),
# so the control is always the same Firefox version. CI does not set it.
# Verification works like scripts/fetch.sh: SHA512SUMS must carry a valid
# signature by the key in keys/ (its fingerprint is read from fetch.sh, so
# there is one copy of it), and the installer must match its line there.
# The Windows installer is a 7-Zip self-extractor; its core/ folder is the
# browser that the installer would copy to Program Files. Nothing is
# installed. The Linux archive's firefox/ folder is the browser.
# Prints the path of the browser executable on its last line, and writes
# <dest>/download.json: the downloaded file's name, size and address.
# Needs curl, gpg and sha512sum, and 7z for Windows or tar and xz for Linux
# (all on GitHub's runners).
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
dest="${1:?usage: fetch-firefox.sh <dest> [win64|linux-x86_64]}"
platform="${2:-win64}"
version="${GLYPH_BENCH_FIREFOX_VERSION:-$(tr -d '[:space:]' < "$root/version")}"
[[ "$version" =~ ^[0-9]+(\.[0-9]+)*$ ]] || { echo "fetch-firefox.sh: bad version '$version'" >&2; exit 1; }
expected_fpr="$(sed -nE 's/^expected_fpr="([0-9A-F]{40})"$/\1/p' "$root/scripts/fetch.sh")"
[[ -n "$expected_fpr" ]] || { echo "fetch-firefox.sh: no expected_fpr in scripts/fetch.sh" >&2; exit 1; }

base="https://archive.mozilla.org/pub/firefox/releases/${version}"
case "$platform" in
  win64) name="win64/en-US/Firefox Setup ${version}.exe"; pkg=installer.exe ;;
  linux-x86_64) name="linux-x86_64/en-US/firefox-${version}.tar.xz"; pkg=firefox.tar.xz ;;
  *) echo "fetch-firefox.sh: unknown platform '$platform'" >&2; exit 1 ;;
esac

mkdir -p "$dest"
cd "$dest"
curl -fsSL --retry 3 -o SHA512SUMS "$base/SHA512SUMS"
curl -fsSL --retry 3 -o SHA512SUMS.asc "$base/SHA512SUMS.asc"
curl -fsSL --retry 3 -o "$pkg" "$base/${name// /%20}"

gnupghome="$(mktemp -d)"
cleanup() {
  GNUPGHOME="$gnupghome" gpgconf --kill gpg-agent > /dev/null 2>&1 || true
  rm -rf "$gnupghome"
}
trap cleanup EXIT
export GNUPGHOME="$gnupghome"
gpg --batch --quiet --import "$root/keys/mozilla-software-releases.asc"
actual_fpr="$(gpg --batch --with-colons --fingerprint | awk -F: '/^fpr:/ {print $10; exit}')"
if [[ "$actual_fpr" != "$expected_fpr" ]]; then
  echo "Key in keys/ has fingerprint ${actual_fpr}, expected ${expected_fpr}" >&2
  exit 1
fi
status="$(gpg --batch --status-fd 1 --verify SHA512SUMS.asc SHA512SUMS 2>/dev/null || true)"
if ! grep -q "^\[GNUPG:\] VALIDSIG .* ${expected_fpr}\$" <<<"$status"; then
  echo "Signature check failed for SHA512SUMS" >&2
  echo "$status" >&2
  exit 1
fi
echo "Signature OK: SHA512SUMS for ${version} is signed by Mozilla Software Releases"

# Lines are "<128 hex digits>  <path>"; the path has spaces, so compare it whole.
sums="$(awk -v want="$name" 'substr($0, 131) == want { print $1 }' SHA512SUMS)"
if [[ "$(grep -c . <<<"$sums")" != 1 || ! "$sums" =~ ^[0-9a-f]{128}$ ]]; then
  echo "Expected one SHA512SUMS line for '$name', found: ${sums:-none}" >&2
  exit 1
fi
echo "$sums  $pkg" | sha512sum --check --strict -
# For the size report (scripts/bench/size.py): the file as Mozilla names it.
printf '{"file": "%s", "bytes": %s, "url": "%s"}\n' "${name##*/}" "$(wc -c < "$pkg" | tr -d ' ')" \
  "$base/${name// /%20}" > download.json

rm -rf extract firefox
if [[ "$platform" == linux-x86_64 ]]; then
  mkdir extract
  tar -xJf "$pkg" -C extract
  if [[ ! -x extract/firefox/firefox ]]; then
    echo "No firefox/firefox in the archive." >&2
    ls -la extract >&2
    exit 1
  fi
  mv extract/firefox firefox
  rm -rf extract "$pkg"
  echo "$(pwd)/firefox/firefox"
  exit 0
fi
7z x -y -bd -oextract "$pkg" > /dev/null
if [[ ! -f extract/core/firefox.exe ]]; then
  echo "No core/firefox.exe in the installer." >&2
  ls -la extract >&2
  exit 1
fi
mv extract/core firefox
rm -rf extract "$pkg"
echo "$(pwd)/firefox/firefox.exe"

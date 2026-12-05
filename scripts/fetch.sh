#!/usr/bin/env bash
# Download the Firefox release source pinned in ./version, verify it against
# Mozilla's release signing key, and unpack it into ./firefox-src.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

version="$(tr -d '[:space:]' < version)"
base="https://archive.mozilla.org/pub/firefox/releases/${version}/source"
tarball="firefox-${version}.source.tar.xz"
# Primary key of "Mozilla Software Releases <release@mozilla.com>".
expected_fpr="14F26682D0916CDD81E37B6D61B7B526D98F0353"

mkdir -p downloads
if [[ ! -f "downloads/${tarball}" ]]; then
  echo "Downloading Firefox ${version} source"
  curl -fL --retry 3 -o "downloads/${tarball}.part" "${base}/${tarball}"
  mv "downloads/${tarball}.part" "downloads/${tarball}"
fi
curl -fsSL --retry 3 -o "downloads/${tarball}.asc" "${base}/${tarball}.asc"

# Verify with a throwaway keyring holding only the key committed in keys/.
gnupghome="$(mktemp -d)"
trap 'rm -rf "$gnupghome"' EXIT
export GNUPGHOME="$gnupghome"
gpg --batch --quiet --import keys/mozilla-software-releases.asc
actual_fpr="$(gpg --batch --with-colons --fingerprint | awk -F: '/^fpr:/ {print $10; exit}')"
if [[ "$actual_fpr" != "$expected_fpr" ]]; then
  echo "Key in keys/ has fingerprint ${actual_fpr}, expected ${expected_fpr}" >&2
  exit 1
fi
status="$(gpg --batch --status-fd 1 --verify "downloads/${tarball}.asc" "downloads/${tarball}" 2>/dev/null || true)"
if ! grep -q "^\[GNUPG:\] VALIDSIG .* ${expected_fpr}\$" <<<"$status"; then
  echo "Signature check failed for ${tarball}" >&2
  echo "$status" >&2
  exit 1
fi
echo "Signature OK: ${tarball} is signed by Mozilla Software Releases"

rm -rf firefox-src
mkdir firefox-src
tar -xJf "downloads/${tarball}" -C firefox-src --strip-components=1
echo "Unpacked into firefox-src/"

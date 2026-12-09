#!/usr/bin/env bash
# Checks that every MAR a feed names is published: each <patch> in the
# update.xml files under DIR must answer at its URL with a file of the size
# the patch states, so the feed never points at a missing or different file
# (docs/release.md, sections 1.7 and 2). A feed that offers nothing (no
# <patch>, as on a night without a signed MAR) passes.
#
#   scripts/release/check-feed-urls.sh DIR
#   scripts/release/check-feed-urls.sh selftest
#
# The nightly's `feed` job runs it before it publishes the feed.
set -euo pipefail

check() {
  local dir="$1" patch url size got patches
  [[ -d "$dir" ]] || { echo "$dir is not a folder." >&2; return 1; }
  # grep exits 1 when no file holds a <patch>: an empty feed, not an error.
  patches="$(grep -rhoE '<patch [^>]*>' "$dir" || true)"
  if [[ -z "$patches" ]]; then
    echo "The feed offers nothing: no MAR to check."
    return 0
  fi
  while read -r patch; do
    url="$(sed -nE 's/.* URL="([^"]+)".*/\1/p' <<<"$patch")"
    size="$(sed -nE 's/.* size="([0-9]+)".*/\1/p' <<<"$patch")"
    if [[ -z "$url" || -z "$size" ]]; then
      echo "A patch without a URL or size: $patch" >&2
      return 1
    fi
    got="$(curl -sSIL --max-time 60 "$url" | tr -d '\r' | awk 'tolower($1) == "content-length:" {n = $2} END {print n}')" || got=""
    if [[ "$got" != "$size" ]]; then
      echo "$url answers with ${got:-no} bytes, the feed says $size." >&2
      return 1
    fi
    echo "$url: $size bytes"
  done < <(sort -u <<<"$patches")
}

selftest() {
  local tmp problems=0 out rc
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' RETURN
  mkdir -p "$tmp/empty/update/nightly/A" "$tmp/empty/update/nightly/B" "$tmp/full/update/nightly/A" "$tmp/files"
  printf '<?xml version="1.0" encoding="UTF-8"?>\n<updates></updates>\n' > "$tmp/empty/update/nightly/A/update.xml"
  cp "$tmp/empty/update/nightly/A/update.xml" "$tmp/empty/update/nightly/B/update.xml"
  printf '0123456789' > "$tmp/files/a.mar"
  # file:// address of $tmp, which on Git for Windows is C:/... (pwd -W).
  local base url
  base="file://$(cd "$tmp" && { pwd -W 2> /dev/null || pwd; })"
  [[ "$base" == file:///* ]] || base="file:///${base#file://}"
  url="$base/files/a.mar"
  feed() { # dir url size
    printf '<?xml version="1.0" encoding="UTF-8"?>\n<updates><update type="minor"><patch type="complete" URL="%s" hashFunction="sha512" hashValue="00" size="%s"/></update></updates>\n' "$2" "$3" > "$1/update/nightly/A/update.xml"
  }
  expect() { # want-rc label dir want-text
    # A separate run, as the workflow runs it: errexit stays on, which a
    # function called in an `||` list would not have.
    rc=0; out="$(bash "${BASH_SOURCE[0]}" "$3" 2>&1)" || rc=$?
    if [[ ( "$1" == 0 && $rc -ne 0 ) || ( "$1" != 0 && $rc -eq 0 ) ]] || ! grep -qF -- "$4" <<<"$out"; then
      echo "selftest: $2: want exit $1 and '$4', got exit $rc: $out" >&2
      problems=$((problems + 1))
    fi
  }
  expect 0 "an empty feed passes" "$tmp/empty" "offers nothing"
  feed "$tmp/full" "$url" 10
  expect 0 "a published MAR of the right size passes" "$tmp/full" "$url: 10 bytes"
  feed "$tmp/full" "$url" 11
  expect 1 "a size mismatch fails" "$tmp/full" "answers with 10 bytes, the feed says 11"
  feed "$tmp/full" "$base/files/missing.mar" 10
  expect 1 "a missing MAR fails" "$tmp/full" "answers with no bytes"
  expect 1 "a missing folder fails" "$tmp/nowhere" "is not a folder"
  if (( problems )); then return 1; fi
  echo "check-feed-urls.sh selftest passed"
}

case "${1:-}" in
  selftest) selftest ;;
  "") echo "usage: $0 DIR | selftest" >&2; exit 2 ;;
  *) check "$1" ;;
esac

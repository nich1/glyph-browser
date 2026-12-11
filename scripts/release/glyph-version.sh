#!/usr/bin/env bash
# Glyph's version form, in one place (docs/DECISIONS.md, Versions): Glyph's
# number, three parts without leading zeros, then the Firefox version it is
# based on, two or three parts: 0.1.1-161.0.1. A release's tag is v<that>.
#
#   source scripts/release/glyph-version.sh   defines glyph_re; after a match,
#                                             BASH_REMATCH[4] is the Firefox base
#   scripts/release/glyph-version.sh VERSION  prints the Firefox base, or
#                                             fails (exit 1) if VERSION is not
#                                             in the form
#
# scripts/ci/make-mar.sh, scripts/release/stage.sh, write-feed.sh and
# publish.sh source it, and release.yml runs it, so the builds, the staging,
# the feed and the release accept exactly the same versions.
glyph_re='^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)-([0-9]+\.[0-9]+(\.[0-9]+)?)$'

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  set -euo pipefail
  if [[ "${1:-}" =~ $glyph_re ]]; then
    printf '%s\n' "${BASH_REMATCH[4]}"
  else
    echo "glyph-version.sh: '${1:-}' is not Glyph's number then the Firefox base, like 0.1.1-161.0.1." >&2
    exit 1
  fi
fi

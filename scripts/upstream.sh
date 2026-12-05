#!/usr/bin/env bash
# Compare the Firefox version pinned in ./version with Mozilla's latest
# release, as published in product-details.
#
# Exit codes:
#   0   up to date (or the newer release is not yet on archive.mozilla.org)
#   10  a newer release exists and its source tarball and .asc are on the archive
#   1   error: network failure, bad JSON, missing tools, bad version file
#
# On exit 10 the last line of stdout is "latest=<version>", so callers can
# pick it up without parsing the prose.
#
# Overrides, for testing:
#   GLYPH_PRODUCT_DETAILS_URL  product-details JSON URL
#   GLYPH_ARCHIVE_BASE         archive base (default https://archive.mozilla.org/pub/firefox/releases)
#   GLYPH_VERSION_FILE         path to the version file (default ./version)
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
url="${GLYPH_PRODUCT_DETAILS_URL:-https://product-details.mozilla.org/1.0/firefox_versions.json}"
archive="${GLYPH_ARCHIVE_BASE:-https://archive.mozilla.org/pub/firefox/releases}"
version_file="${GLYPH_VERSION_FILE:-$root/version}"

die() { echo "upstream.sh: $*" >&2; exit 1; }

command -v curl >/dev/null || die "curl is required"
# python3 is required. On Windows, "python3" may be a Store stub that does not
# run, so fall back to "python" when it is Python 3.
py=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null && "$cand" -c 'import sys; sys.exit(sys.version_info[0] != 3)' >/dev/null 2>&1; then
    py="$cand"; break
  fi
done
[[ -n "$py" ]] || die "python3 is required"

[[ -f "$version_file" ]] || die "version file not found: $version_file"
current="$(tr -d '[:space:]' < "$version_file")"
[[ "$current" =~ ^[0-9]+(\.[0-9]+)*$ ]] || die "bad version in $version_file: '$current'"

json="$(curl -fsS --retry 3 --max-time 30 "$url")" || die "could not fetch $url"
latest="$(printf '%s' "$json" | "$py" -c '
import json, sys
try:
    data = json.load(sys.stdin)
except ValueError as e:
    sys.exit("bad JSON: %s" % e)
v = data.get("LATEST_FIREFOX_VERSION") if isinstance(data, dict) else None
if not isinstance(v, str) or not v:
    sys.exit("LATEST_FIREFOX_VERSION missing")
print(v)
')" || die "could not read LATEST_FIREFOX_VERSION from $url"
[[ "$latest" =~ ^[0-9]+(\.[0-9]+)*$ ]] || die "unexpected latest version: '$latest'"

echo "current: $current"
echo "latest:  $latest"

# Numeric comparison: split on dots, compare as integers, missing parts are 0.
newer="$("$py" -c '
import sys
a, b = ([int(x) for x in s.split(".")] for s in sys.argv[1:3])
n = max(len(a), len(b))
a += [0] * (n - len(a)); b += [0] * (n - len(b))
print("yes" if b > a else "no")
' "$current" "$latest")"

if [[ "$newer" != yes ]]; then
  echo "Up to date."
  exit 0
fi

# product-details can briefly lead the archive; only report a release whose
# source is actually downloadable (same URL pattern as scripts/fetch.sh).
tarball="${archive}/${latest}/source/firefox-${latest}.source.tar.xz"
for f in "$tarball" "${tarball}.asc"; do
  code="$(curl -sS -o /dev/null -I -L --retry 3 --max-time 30 -w '%{http_code}' "$f")" \
    || die "could not reach $f"
  if [[ "$code" != 200 ]]; then
    echo "Firefox $latest is listed but not yet on the archive ($f returned HTTP $code). Treating as up to date for now."
    exit 0
  fi
done

echo "Newer release: Firefox $latest (Glyph is on $current). Source and signature are on the archive."
echo "latest=$latest"
exit 10

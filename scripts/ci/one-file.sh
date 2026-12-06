#!/usr/bin/env bash
# Prints the one file a glob matches, or fails and lists what it matched.
#
#   pkg="$(scripts/ci/one-file.sh 'firefox-src/obj-glyph-win64/dist/glyph-*.win64.zip')"
#
# Quote the glob so this script, not the calling shell, expands it. Exits 0
# and prints the path when exactly one file matches; exits 1 with the matches
# (or "no match") on stderr otherwise. A build step that picks its output
# with `ls <glob> | head -1` silently takes the wrong file when a second one
# matches (mach package writes glyph-*.win64.xpt_artifacts.zip beside the
# installable zip); this makes that a failure instead.
#
# Runs on bash 3.2 (macOS) and later.
set -euo pipefail

if [ "$#" -ne 1 ]; then
  echo "usage: $0 '<glob>'" >&2
  exit 2
fi

shopt -s nullglob
# IFS empty: expand the glob without splitting paths that contain spaces.
IFS=
matches=($1)
unset IFS

if [ "${#matches[@]}" -eq 1 ] && [ -e "${matches[0]}" ]; then
  printf '%s\n' "${matches[0]}"
  exit 0
fi

if [ "${#matches[@]}" -eq 0 ]; then
  echo "one-file.sh: no file matches $1" >&2
else
  echo "one-file.sh: ${#matches[@]} files match $1, expected exactly one:" >&2
  printf '  %s\n' "${matches[@]}" >&2
fi
exit 1

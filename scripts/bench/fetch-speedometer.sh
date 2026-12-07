#!/usr/bin/env bash
# Fetches Speedometer 3.1, WebKit's browser benchmark, at a pinned commit for
# scripts/bench/bench.py to serve from 127.0.0.1. The benchmark never loads
# browserbench.org.
#
#   scripts/bench/fetch-speedometer.sh <dest>
#
# The commit is the head of Speedometer's release/3.1 branch
# (github.com/WebKit/Speedometer, "Release/3.1 - Use 8080 as default address
# for local test server (#500)", 2025-03-11). Git checks every object it
# fetches against its hash, and the commit's hash covers the whole tree, so
# checking out exactly this commit checks the content. To upgrade, change
# the hash and the line above together.
set -euo pipefail

commit=1386415be8fef2f6b6bbdbe1828872471c5d802a
repo=https://github.com/WebKit/Speedometer
dest="${1:?usage: fetch-speedometer.sh <dest>}"

rm -rf "$dest"
git init -q "$dest"
# No line-ending conversion: serve the files exactly as committed.
git -C "$dest" config core.autocrlf false
git -C "$dest" fetch -q --depth 1 "$repo" "$commit"
git -C "$dest" -c advice.detachedHead=false checkout -q FETCH_HEAD
actual="$(git -C "$dest" rev-parse HEAD)"
if [[ "$actual" != "$commit" ]]; then
  echo "Checked out $actual, expected $commit" >&2
  exit 1
fi
if [[ ! -f "$dest/index.html" || ! -f "$dest/resources/main.mjs" ]]; then
  echo "$dest does not look like Speedometer (no index.html or resources/main.mjs)." >&2
  exit 1
fi
echo "Speedometer at $commit in $dest"

#!/usr/bin/env bash
# Fetches what scripts/bench/bench.py's on-demand measurements serve from
# 127.0.0.1, each pinned. The benchmark never loads browserbench.org.
#
#   scripts/bench/fetch-benchmark.sh jetstream|motionmark|video <dest>
#
# jetstream   JetStream 2.2: the head of the JetStream2.2 branch of
#             github.com/WebKit/JetStream ("Add branch for JetStream v2.2",
#             2024-11-18). Apple's BSD-style licence heads index.html and
#             JetStreamDriver.js; each test's files carry their own
#             authors' licence headers (web-tooling-benchmark/ a LICENSE
#             file).
# motionmark  MotionMark 1.3.3: the head of the motionmark-release-1.3.3
#             branch of github.com/WebKit/MotionMark ("Update the release
#             notes for 1.3.2 and 1.3.3", 2026-12-07). Apple's BSD-style
#             licence, LICENSE in the repository.
# video       "Artemis I Core Stage Arrival - Full Timelapse", a NASA video in
#             the public domain, from Wikimedia Commons: 1920x1080 VP9 with
#             an Opus audio track, WebM, 124 s, 56211905 bytes. Saved as
#             <dest>/clip.webm.
#
# For the repositories, git checks every object it fetches against its hash,
# and the commit's hash covers the whole tree, so checking out exactly that
# commit checks the content; the video is checked against its SHA-256. To
# upgrade one, change its hash and its line above together. Nothing is
# committed or redistributed: CI fetches the files and serves them, unchanged
# on disk, to a browser on the same machine.
set -euo pipefail

name="${1:?usage: fetch-benchmark.sh jetstream|motionmark|video <dest>}"
dest="${2:?usage: fetch-benchmark.sh jetstream|motionmark|video <dest>}"

checkout() { # repo commit marker
  rm -rf "$dest"
  git init -q "$dest"
  # No line-ending conversion: serve the files exactly as committed.
  git -C "$dest" config core.autocrlf false
  git -C "$dest" fetch -q --depth 1 "$1" "$2"
  git -C "$dest" -c advice.detachedHead=false checkout -q FETCH_HEAD
  local actual
  actual="$(git -C "$dest" rev-parse HEAD)"
  if [[ "$actual" != "$2" ]]; then
    echo "Checked out $actual, expected $2" >&2
    exit 1
  fi
  if [[ ! -f "$dest/$3" ]]; then
    echo "$dest has no $3: not the expected repository." >&2
    exit 1
  fi
  echo "$name at $2 in $dest"
}

case "$name" in
  jetstream)
    checkout https://github.com/WebKit/JetStream 332d8ee1e4d5c40d9492c56f6865e64a9525ee9f JetStreamDriver.js
    ;;
  motionmark)
    checkout https://github.com/WebKit/MotionMark 1836c190e3a68411ec8f9e721e1bd252ef530a2f MotionMark/index.html
    ;;
  video)
    url="https://upload.wikimedia.org/wikipedia/commons/4/4c/Artemis_I_Core_Stage_Arrival_-_Full_Timelapse_%28807450141316%29.webm"
    sha256=5e061cad40bc336949814c88edd6c6ddb7e848ee2520ee89490d9c6d47400c2c
    mkdir -p "$dest"
    # Wikimedia asks automated clients for a User-Agent of their own.
    curl -fsSL --retry 3 -A "glyph-benchmark (scripts/bench/fetch-benchmark.sh)" -o "$dest/clip.webm.part" "$url"
    if command -v sha256sum > /dev/null 2>&1; then
      actual="$(sha256sum "$dest/clip.webm.part" | cut -d' ' -f1)"
    else
      actual="$(shasum -a 256 "$dest/clip.webm.part" | cut -d' ' -f1)"
    fi
    if [[ "$actual" != "$sha256" ]]; then
      rm -f "$dest/clip.webm.part"
      echo "The video's SHA-256 is $actual, expected $sha256." >&2
      exit 1
    fi
    mv "$dest/clip.webm.part" "$dest/clip.webm"
    echo "video in $dest/clip.webm"
    ;;
  *)
    echo "Unknown benchmark $name: want jetstream, motionmark or video." >&2
    exit 1
    ;;
esac

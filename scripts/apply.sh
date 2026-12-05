#!/usr/bin/env bash
# Turn the Firefox source in ./firefox-src into Glyph. Run after scripts/fetch.sh.
#
#   scripts/apply.sh
#
# This file is only the driver. The work is done by the stages in
# scripts/apply.d/, one file per feature, run in byte-wise sorted order of
# their names (10-patches.sh before 20-fixups.sh before 30-branding.sh ...).
# Each stage's header says what it does. A new feature adds a stage file; it
# does not edit this driver or another stage.
#
# A stage is a bash file the driver sources. It defines:
#
#   stage_inputs    required. Prints, one per line, every repository file the
#                   stage reads (paths relative to the repository root). They
#                   go into the repeat-run fingerprint. Before reading one, the
#                   stage calls `uses PATH...`, which stops the run if PATH (or
#                   a file under it, for a directory) was not declared.
#   stage_prepare   optional. Runs before any stage changes firefox-src/: for
#                   downloads and checks that must not leave a half-changed
#                   tree when they fail.
#   stage_apply     optional. Changes firefox-src/.
#
# Phases: every stage's stage_inputs, then the repeat-run check, then every
# stage_prepare, then every stage_apply, then the driver's finish (below).
# Stages share the driver's shell: prefix any global a stage sets with its
# feature name. The driver gives them:
#
#   $root, $src             the repository and firefox-src/ (absolute)
#   die MSG                 print "apply.sh: MSG" and stop
#   need_python REASON      set $python to a working python3 or python
#   list_files DIR [GLOB]   the files under DIR (matching GLOB), sorted
#   uses PATH...            assert PATH is among the stage's declared inputs
#   install_glyph_file DEST [SOURCE]
#                           ship a file in the package at DEST (relative to
#                           the installation directory, e.g.
#                           distribution/policies.json): copies SOURCE, or
#                           stdin, into firefox-src/glyph/ and adds its
#                           moz.build and packaging-manifest lines
#   add_final_target_file DIR NAME, add_manifest_line LINE
#                           the two halves of install_glyph_file
#   add_summary TEXT        a phrase for the closing "Applied ..." line
#
# Files shipped through install_glyph_file go into a new firefox-src/glyph/
# directory whose generated moz.build copies them into dist/bin; the driver
# adds `DIRS += ["glyph"]` to firefox-src/moz.build and the manifest lines to
# browser/installer/package-manifest.in, after the anchor line below, so the
# packager includes them. Stock Firefox only packages distribution/ in
# Mozilla's own builds (#if defined(BUILT_BY_MOZILLA)), and the packager fails
# on a manifest line whose file is missing, so stages add only files present.
#
# Re-running on a tree this script already finished with the same driver,
# stages and inputs does nothing. Anything else on an already-touched tree is
# an error: run scripts/fetch.sh again for a clean tree.
#
# Portable to bash 3.2 and BSD tools: macOS CI runs it.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

src="$root/firefox-src"
done_marker="$src/.glyph-applied"
busy_marker="$src/.glyph-applying"
stage_dir="scripts/apply.d"

die() {
  echo "apply.sh: $*" >&2
  exit 1
}

# A Python that really runs. On Windows, python3 can be a Store placeholder.
python=""
need_python() {
  [[ -n "$python" ]] && return 0
  local candidate
  for candidate in python3 python; do
    if command -v "$candidate" > /dev/null 2>&1 && "$candidate" -c 'import sys' > /dev/null 2>&1; then
      python="$candidate"
      return 0
    fi
  done
  die "$1 needs python3, and no working python3 or python was found."
}

# The files under $1 (optionally only names matching $2), one per line, in
# byte-wise sorted order. Nothing if $1 does not exist.
list_files() {
  [[ -d "$1" ]] || return 0
  find "$1" -type f -name "${2:-*}" -print0 | LC_ALL=C sort -z | tr '\0' '\n'
}

if [[ ! -f "$src/mach" ]]; then
  die "no Firefox source in firefox-src/. Run scripts/fetch.sh first."
fi

stages=()
while IFS= read -r f; do
  [[ -n "$f" ]] && stages+=("$f")
done < <(list_files "$stage_dir" '*.sh')
((${#stages[@]})) || die "no stages in $stage_dir/."

# Sources stage $1 fresh, so it can only define its own stage_* functions.
current_stage=""
load_stage() {
  unset -f stage_inputs stage_prepare stage_apply 2> /dev/null || true
  current_stage="$1"
  # shellcheck source=/dev/null
  . "$root/$1"
  declare -F stage_inputs > /dev/null || die "$1 defines no stage_inputs function."
}

# --- Inputs --------------------------------------------------------------------

# "stage<TAB>input" lines, for `uses`.
tab=$'\t'
nl=$'\n'
declared=""
inputs=(scripts/apply.sh)
for stage in "${stages[@]}"; do
  load_stage "$stage"
  inputs+=("$stage")
  stage_out="$(stage_inputs)" || die "$stage: stage_inputs failed."
  while IFS= read -r f; do
    [[ -n "$f" ]] || continue
    [[ -f "$f" ]] || die "$stage declares $f as an input, but it is not a file."
    inputs+=("$f")
    declared="$declared$stage$tab$f$nl"
  done <<<"$stage_out"
done

# Stops the run unless every file at the given paths was declared by the
# current stage's stage_inputs.
uses() {
  local p f
  for p in "$@"; do
    if [[ -d "$p" ]]; then
      while IFS= read -r f; do
        [[ -n "$f" ]] && uses "$f"
      done < <(list_files "$p")
    elif ! grep -qxF "$current_stage$tab$p" <<<"$declared"; then
      die "$current_stage reads $p but its stage_inputs does not list it, so a change to it would go unnoticed on a re-run."
    fi
  done
}

# Identifies exactly what this run would apply, to recognise a repeat run.
sha256() {
  if command -v sha256sum > /dev/null 2>&1; then sha256sum; else shasum -a 256; fi
}
fingerprint="$(
  printf '%s\n' "${inputs[@]}" | LC_ALL=C sort -u | while IFS= read -r f; do
    printf '%s\n' "$f"
    sha256 < "$f"
  done | sha256 | cut -d' ' -f1
)"

if [[ -f "$busy_marker" ]]; then
  die "an earlier apply.sh run stopped partway, so firefox-src/ is partly patched.
Run scripts/fetch.sh for a clean tree, then scripts/apply.sh again."
fi
if [[ -f "$done_marker" ]]; then
  if [[ "$(cat "$done_marker")" == "$fingerprint" ]]; then
    echo "firefox-src/ already has these patches, branding, settings and extensions applied; nothing to do."
    exit 0
  fi
  die "firefox-src/ was already patched, with different patches, branding or settings.
Run scripts/fetch.sh for a clean tree, then scripts/apply.sh again."
fi

# --- Prepare: nothing in firefox-src/ changes yet ------------------------------

for stage in "${stages[@]}"; do
  load_stage "$stage"
  if declare -F stage_prepare > /dev/null; then stage_prepare; fi
done

touch "$busy_marker"

# --- Shared outputs: firefox-src/glyph/ and the packaging manifest -------------

manifest="$src/browser/installer/package-manifest.in"
# Glyph's lines go in the "[Default Preferences]" block, after this line.
anchor='@RESPATH@/browser/defaults/settings'
glyph_started=""
manifest_lines=()
summary=()

# Checks the anchor and creates firefox-src/glyph/ with its moz.build header,
# the first time a stage ships a file.
start_glyph_dir() {
  [[ -n "$glyph_started" ]] && return 0
  local count
  count="$(grep -cxF "$anchor" "$manifest" || true)"
  if [[ "$count" != 1 ]]; then
    die "expected the line '$anchor' once in browser/installer/package-manifest.in, found it $count times.
Firefox's packaging manifest changed: update the anchor in scripts/apply.sh."
  fi
  mkdir "$src/glyph"
  manifest_lines=("; Glyph settings, installed by Glyph's scripts/apply.sh (see glyph/moz.build).")
  {
    echo "# Generated by Glyph's scripts/apply.sh. Copies Glyph's settings into"
    echo "# dist/bin; browser/installer/package-manifest.in lists them for packaging."
    echo ""
  } > "$src/glyph/moz.build"
  glyph_started=1
}

# add_final_target_file DIR NAME: dist/bin/DIR/NAME from firefox-src/glyph/NAME.
# DIR is relative to the installation directory ("" for the top level).
add_final_target_file() {
  start_glyph_dir
  local var="FINAL_TARGET_FILES"
  [[ -n "$1" ]] && var="$var.$(printf '%s' "$1" | tr '/' '.')"
  echo "$var += [\"$2\"]" >> "$src/glyph/moz.build"
}

# add_manifest_line LINE: one line for browser/installer/package-manifest.in.
add_manifest_line() {
  start_glyph_dir
  manifest_lines+=("$1")
}

# install_glyph_file DEST [SOURCE]
install_glyph_file() {
  start_glyph_dir
  local dest="$1" name dir
  name="${dest##*/}"
  dir=""
  [[ "$dest" == */* ]] && dir="${dest%/*}"
  [[ -e "$src/glyph/$name" ]] && die "$current_stage: firefox-src/glyph/$name is already taken."
  if (($# > 1)); then
    cp "$2" "$src/glyph/$name"
  else
    cat > "$src/glyph/$name"
  fi
  add_final_target_file "$dir" "$name"
  add_manifest_line "@RESPATH@/$dest"
}

add_summary() {
  summary+=("$1")
}

# --- Apply ---------------------------------------------------------------------

for stage in "${stages[@]}"; do
  load_stage "$stage"
  if declare -F stage_apply > /dev/null; then stage_apply; fi
done

# --- Finish --------------------------------------------------------------------

if [[ -z "$glyph_started" ]]; then
  echo "No stage installed files into the package; generating no firefox-src/glyph/."
else
  cat >> "$src/moz.build" <<'EOF'

# Glyph: settings files, added by Glyph's scripts/apply.sh.
if CONFIG["MOZ_BUILD_APP"] == "browser":
    DIRS += ["glyph"]
EOF

  # The lines go through a file, not awk -v: macOS's awk rejects a -v value
  # that contains a newline.
  tmp="$manifest.glyph-tmp"
  lines_file="$manifest.glyph-lines"
  printf '%s\n' "${manifest_lines[@]}" > "$lines_file"
  awk -v anchor="$anchor" -v lines_file="$lines_file" '
    { print }
    $0 == anchor {
      print ""
      while ((getline line < lines_file) > 0) print line
      close(lines_file)
    }
  ' "$manifest" > "$tmp"
  mv "$tmp" "$manifest"
  rm "$lines_file"
fi

rm "$busy_marker"
echo "$fingerprint" > "$done_marker"

# "a, b, c and d"
said=""
n=${#summary[@]}
i=0
for part in ${summary[@]+"${summary[@]}"}; do
  i=$((i + 1))
  if ((i == 1)); then said="$part"
  elif ((i == n)); then said="$said and $part"
  else said="$said, $part"
  fi
done
echo "Applied ${said:-nothing} to firefox-src/."

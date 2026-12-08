#!/usr/bin/env bash
# Turn the Firefox source in ./firefox-src into Glyph. Run after scripts/fetch.sh.
#
#   scripts/apply.sh
#
# This file is the driver. The work is done by the stages in scripts/apply.d/,
# one small file per feature, run in byte-wise sorted order of their names.
# Each stage's header says what it does:
#
#   10-patches.sh       every patches/**/*.patch, in sorted path order
#   20-fixups.sh        scripts/apply-fixups.py, after the patches
#   30-updater.sh       scripts/updater.sh: the updater gate
#   40-branding.sh      branding/glyph/ as browser/branding/glyph/
#   50-exe-manifest.sh  the Windows app manifest for the executable's name
#   60-settings.sh      settings/glyph.cfg and settings/policies.json
#   70-extensions.sh    the extensions pinned in extensions/extensions.json
#
# A new feature adds a stage file; it does not edit this driver or another
# stage.
#
# A stage is a bash file the driver sources; at its top level it only defines
# functions and constants. It defines:
#
#   stage_inputs    required. Calls `input PATH...` for every repository file
#                   the stage reads, and `input_text TEXT` for any other state
#                   the result depends on (an environment variable). Both go
#                   into the repeat-run fingerprint. May also work out and keep
#                   what the later phases need, and stop the run (die) if the
#                   repository is not usable.
#   stage_fetch     optional. Downloads, before anything in firefox-src/
#                   changes, so a failed download leaves the tree as it was.
#   stage_check     optional. Checks that must pass before anything in
#                   firefox-src/ changes.
#   stage_apply     optional. Changes firefox-src/.
#
# Phases: every stage's stage_inputs, then the repeat-run check, then every
# stage_fetch, then every stage_check, then every stage_apply, then the
# driver's finish (below). Each phase runs the stages in name order. Stages
# share the driver's shell: a global a stage sets is prefixed with its
# feature's name. The driver gives them:
#
#   $root, $src             the repository and firefox-src/ (absolute); the
#                           working directory is $root
#   die MSG                 print "apply.sh: MSG" and stop
#   find_python             print python3, or python if python3 does not run;
#                           fails if neither runs
#   list_files DIR [GLOB]   the files under DIR (matching GLOB), one per line,
#                           in byte-wise sorted order
#   input PATH..., input_text TEXT
#                           in stage_inputs only, as above
#   uses PATH...            before reading a file: stops the run if the stage
#                           did not declare PATH (or each file under it, for a
#                           directory) with `input`, so the fingerprint cannot
#                           miss it
#   install_glyph_file DEST [SOURCE]
#                           ship a file in the package at DEST, relative to
#                           the installation directory (e.g.
#                           distribution/policies.json): copies SOURCE, or
#                           stdin, into firefox-src/glyph/ and adds its
#                           moz.build and packaging-manifest lines
#   add_summary TEXT        a phrase for the closing "Applied ..." line
#
# Files shipped with install_glyph_file go into a new firefox-src/glyph/
# directory whose generated moz.build copies them into dist/bin. The driver
# adds `DIRS += ["glyph"]` to firefox-src/moz.build and the files' lines to
# browser/installer/package-manifest.in, after the anchor line below, so that
# `./mach package` ships them. Stock Firefox only packages distribution/ in
# Mozilla's own builds (#if defined(BUILT_BY_MOZILLA)), and the packager fails
# on a manifest line whose file is missing, so stages ship only files present.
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

find_python() {
  local candidate
  for candidate in python3 python; do
    if command -v "$candidate" > /dev/null 2>&1 && "$candidate" -c 'import sys' > /dev/null 2>&1; then
      echo "$candidate"
      return 0
    fi
  done
  return 1
}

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
done < <(find "$stage_dir" -maxdepth 1 -type f -name '*.sh' -print0 2> /dev/null | LC_ALL=C sort -z | tr '\0' '\n')
((${#stages[@]})) || die "no stages in $stage_dir/."

# Sources stage $1 afresh, so only its own stage_* functions are defined.
current_stage=""
load_stage() {
  unset -f stage_inputs stage_fetch stage_check stage_apply 2> /dev/null || true
  current_stage="$1"
  # shellcheck source=/dev/null
  . "$root/$1"
  declare -F stage_inputs > /dev/null || die "$1 defines no stage_inputs function."
}

# Runs hook $1 of every stage that defines it, in stage order.
run_phase() {
  local stage
  for stage in "${stages[@]}"; do
    load_stage "$stage"
    if declare -F "$1" > /dev/null; then "$1"; fi
  done
}

# --- Inputs --------------------------------------------------------------------

tab=$'\t'
nl=$'\n'
inputs=(scripts/apply.sh)
declared=""      # "stage<TAB>path" lines, for uses
input_texts=""

input() {
  local f
  for f in "$@"; do
    [[ -f "$f" ]] || die "$current_stage declares $f as an input, but it is not a file."
    inputs+=("$f")
    declared="$declared$current_stage$tab$f$nl"
  done
}

input_text() {
  input_texts="$input_texts$1$nl"
}

for stage in "${stages[@]}"; do
  inputs+=("$stage")
done
run_phase stage_inputs

uses() {
  local p f
  for p in "$@"; do
    if [[ -d "$p" ]]; then
      while IFS= read -r f; do
        [[ -n "$f" ]] && uses "$f"
      done < <(list_files "$p")
    elif ! grep -qxF "$current_stage$tab$p" <<<"$declared"; then
      die "$current_stage reads $p but its stage_inputs does not declare it, so a change to it would go unnoticed on a re-run."
    fi
  done
}

# Identifies exactly what this run would apply, to recognise a repeat run.
sha256() {
  if command -v sha256sum > /dev/null 2>&1; then sha256sum; else shasum -a 256; fi
}
fingerprint="$(
  {
    printf '%s\n' "${inputs[@]}" | LC_ALL=C sort -u | while IFS= read -r f; do
      printf '%s\n' "$f"
      sha256 < "$f"
    done
    printf '%s' "$input_texts"
  } | sha256 | cut -d' ' -f1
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

# --- Before the tree changes ---------------------------------------------------

run_phase stage_fetch
run_phase stage_check

touch "$busy_marker"

# --- Files shipped in the package: firefox-src/glyph/ ---------------------------

manifest="$src/browser/installer/package-manifest.in"
# Glyph's lines go in the "[Default Preferences]" block, after this line.
# scripts/try-checks.py reads this assignment.
anchor='@RESPATH@/browser/defaults/settings'
glyph_started=""
manifest_lines=()
summary=()

# The first time a stage ships a file: checks the anchor, then creates
# firefox-src/glyph/ and the header of its moz.build.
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

install_glyph_file() {
  start_glyph_dir
  local dest="$1" name dir var
  name="${dest##*/}"
  dir=""
  [[ "$dest" == */* ]] && dir="${dest%/*}"
  [[ ! -e "$src/glyph/$name" ]] || die "$current_stage: firefox-src/glyph/$name is already taken."
  if (($# > 1)); then
    cp "$2" "$src/glyph/$name"
  else
    cat > "$src/glyph/$name"
  fi
  var="FINAL_TARGET_FILES"
  [[ -z "$dir" ]] || var="$var.$(printf '%s' "$dir" | tr '/' '.')"
  echo "$var += [\"$name\"]" >> "$src/glyph/moz.build"
  manifest_lines+=("@RESPATH@/$dest")
}

add_summary() {
  summary+=("$1")
}

# --- Apply ---------------------------------------------------------------------

run_phase stage_apply

# --- Finish --------------------------------------------------------------------

if [[ -z "$glyph_started" ]]; then
  echo "No settings/glyph.cfg, settings/policies.json or extensions/extensions.json; installing no settings."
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
i=0
for part in ${summary[@]+"${summary[@]}"}; do
  i=$((i + 1))
  if ((i == 1)); then said="$part"
  elif ((i == ${#summary[@]})); then said="$said and $part"
  else said="$said, $part"
  fi
done
echo "Applied ${said:-nothing} to firefox-src/."

#!/usr/bin/env bash
# Stage of scripts/apply.sh (its header has the stage contract): the patches.
#
# Applies every patches/**/*.patch, in byte-wise sorted order of its path (so
# patches/branding/ before patches/privacy/ before patches/ui/, and within a
# folder by file name: prefix names with 010-, 020-... when order matters).
# Patches are -p1 diffs against the Firefox source root, as made by
# `git diff` or `diff -ru a/ b/`. The first patch that does not apply stops
# the run with its name.

stage_inputs() {
  local p
  patches=()
  while IFS= read -r p; do
    [[ -n "$p" ]] && patches+=("$p")
  done < <(list_files patches '*.patch')
  if ((${#patches[@]})); then input "${patches[@]}"; fi
}

stage_apply() {
  local p n out
  if ((${#patches[@]})); then uses "${patches[@]}"; fi

  # git apply is all-or-nothing per patch: a patch that fails changes no file.
  # firefox-src/ sits inside Glyph's own checkout. The ceiling stops git from
  # finding that repository, so git apply treats firefox-src/ as a plain
  # directory: it doesn't read the checkout's git settings, and error messages
  # name paths relative to the Firefox source root, as they appear in the patch.
  export GIT_CEILING_DIRECTORIES="$root"

  if ((${#patches[@]} == 0)); then
    echo "No patches in patches/."
  fi
  n=0
  for p in ${patches[@]+"${patches[@]}"}; do
    n=$((n + 1))
    echo "Applying [$n/${#patches[@]}] $p"
    # core.autocrlf=false: Git for Windows (and GitHub's Windows runners) set
    # autocrlf=true system-wide, which would rewrite patched files with CRLF.
    if ! out="$(cd "$src" && git -c core.autocrlf=false apply --check -p1 "$root/$p" 2>&1)" \
       || ! out="$(cd "$src" && git -c core.autocrlf=false apply -p1 "$root/$p" 2>&1)"; then
      # `version` is read only for this message, so it is not an input: the
      # tree it names comes from scripts/fetch.sh.
      {
        echo ""
        echo "apply.sh: FAILED to apply $p"
        echo "$out" | sed 's/^/  /'
        echo ""
        echo "Nothing from this patch was applied. Patches applied before it: $((n - 1))."
        echo "Fix or refresh $p against Firefox $(tr -d '[:space:]' < version), then run"
        echo "scripts/fetch.sh and scripts/apply.sh again."
        echo "(If the error mentions whitespace, check the patch has LF line endings.)"
      } >&2
      exit 1
    fi
  done
  add_summary "${#patches[@]} patch(es)"
}

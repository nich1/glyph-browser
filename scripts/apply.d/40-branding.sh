#!/usr/bin/env bash
# Stage of scripts/apply.sh (its header has the stage contract): the branding.
#
# Copies the branding directory branding/glyph/ to browser/branding/glyph/,
# where build/mozconfig's --with-branding points. Two macOS files can only be
# made on a Mac (Assets.car, dsstore); while branding/glyph/ has none,
# Firefox's unofficial ones (browser/branding/unofficial/) are used.

# Mac-only branding files taken from Firefox's unofficial branding when
# branding/glyph/ doesn't have them. scripts/try-checks.py reads this line.
mac_fallbacks=(Assets.car dsstore)

stage_inputs() {
  local f
  branding_files=()
  while IFS= read -r f; do
    [[ -n "$f" ]] && branding_files+=("$f")
  done < <(list_files branding/glyph)
  if ((${#branding_files[@]})); then input "${branding_files[@]}"; fi
}

stage_apply() {
  local dest f fallback
  add_summary "the branding"
  if ((${#branding_files[@]} == 0)); then
    echo "No branding/glyph/; installing no branding."
    return 0
  fi
  uses branding/glyph
  dest="$src/browser/branding/glyph"
  if [[ -e "$dest" ]]; then
    die "browser/branding/glyph/ already exists in firefox-src/. Run scripts/fetch.sh for a clean tree."
  fi
  cp -R branding/glyph "$dest"
  for f in "${mac_fallbacks[@]}"; do
    if [[ ! -e "$dest/$f" ]]; then
      fallback="$src/browser/branding/unofficial/$f"
      [[ -f "$fallback" ]] || die "branding/glyph/ has no $f, and Firefox's browser/branding/unofficial/$f is missing too."
      cp "$fallback" "$dest/$f"
      echo "branding/glyph/ has no $f; using Firefox's unofficial one."
    fi
  done
  echo "Installed branding/glyph/ as browser/branding/glyph/ (${#branding_files[@]} files)"
}

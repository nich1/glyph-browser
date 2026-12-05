# Stage of scripts/apply.sh (see its header for the stage contract).
#
# Copies the branding directory branding/glyph/ to browser/branding/glyph/,
# where build/mozconfig's --with-branding points. Two macOS files can only be
# made on a Mac (Assets.car, dsstore); while branding/glyph/ has none,
# Firefox's unofficial ones (browser/branding/unofficial/) are used.

stage_inputs() {
  list_files branding/glyph
}

stage_apply() {
  local count dest f fallback
  count="$(list_files branding/glyph | grep -c . || true)"
  add_summary "the branding"
  if [[ "$count" == 0 ]]; then
    echo "No branding/glyph/; installing no branding."
    return 0
  fi
  uses branding/glyph
  dest="$src/browser/branding/glyph"
  if [[ -e "$dest" ]]; then
    die "browser/branding/glyph/ already exists in firefox-src/. Run scripts/fetch.sh for a clean tree."
  fi
  cp -R branding/glyph "$dest"
  # Mac-only branding files taken from Firefox's unofficial branding when
  # branding/glyph/ doesn't have them.
  for f in Assets.car dsstore; do
    if [[ ! -e "$dest/$f" ]]; then
      fallback="$src/browser/branding/unofficial/$f"
      [[ -f "$fallback" ]] || die "branding/glyph/ has no $f, and Firefox's browser/branding/unofficial/$f is missing too."
      cp "$fallback" "$dest/$f"
      echo "branding/glyph/ has no $f; using Firefox's unofficial one."
    fi
  done
  echo "Installed branding/glyph/ as browser/branding/glyph/ ($count files)"
}

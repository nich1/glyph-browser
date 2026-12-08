#!/usr/bin/env bash
# Stage of scripts/apply.sh (its header has the stage contract): the Windows
# app manifest.
#
# Writes the Windows app manifest for the executable name set in
# build/mozconfig (--with-app-name). config/create_rc.py embeds
# browser/app/<name>.exe.manifest in the executable; without one Windows
# treats glyph.exe as a legacy program (no visual styles, no DPI awareness,
# wrong OS compatibility). It is Firefox's firefox.exe.manifest with the
# assembly name and description changed to Glyph, so it follows Firefox's
# manifest on every release.

stage_inputs() {
  local names
  input build/mozconfig
  # The executable name, from build/mozconfig's one --with-app-name line.
  names="$(sed -n 's/^ac_add_options --with-app-name=\([A-Za-z0-9_-]*\)[[:space:]]*$/\1/p' build/mozconfig)"
  if [[ -z "$names" || "$names" == *$'\n'* ]]; then
    die "expected one 'ac_add_options --with-app-name=<name>' line in build/mozconfig."
  fi
  exe_manifest_app="$names"
}

stage_apply() {
  local stock ours line count
  [[ "$exe_manifest_app" != firefox ]] || return 0
  stock="$src/browser/app/firefox.exe.manifest"
  ours="$src/browser/app/$exe_manifest_app.exe.manifest"
  [[ -f "$stock" ]] || die "browser/app/firefox.exe.manifest is missing from the Firefox source: update scripts/apply.d/50-exe-manifest.sh."
  [[ ! -e "$ours" ]] || die "browser/app/$exe_manifest_app.exe.manifest already exists in firefox-src/. Run scripts/fetch.sh for a clean tree."
  # The two whole lines that name Firefox; scripts/try-checks.py reads these
  # two assignments and checks each new Firefox release still has them.
  exe_manifest_name='        name="Firefox"'
  exe_manifest_description='<description>Firefox</description>'
  awk -v a="$exe_manifest_name" -v b="$exe_manifest_description" '
    $0 == a { sub(/Firefox/, "Glyph") }
    $0 == b { sub(/Firefox/, "Glyph") }
    { print }
  ' "$stock" > "$ours"
  # Each name is replaced exactly once, and no other "Firefox" is left.
  for line in "${exe_manifest_name/Firefox/Glyph}" "${exe_manifest_description/Firefox/Glyph}"; do
    count="$(grep -cxF "$line" "$ours" || true)"
    if [[ "$count" != 1 ]] || grep -q Firefox "$ours"; then
      rm -f "$ours"
      die "browser/app/firefox.exe.manifest no longer has the lines scripts/apply.d/50-exe-manifest.sh renames
('$exe_manifest_name' and '$exe_manifest_description', once each, and no other Firefox).
Firefox's app manifest changed: update scripts/apply.d/50-exe-manifest.sh."
    fi
  done
  echo "Wrote browser/app/$exe_manifest_app.exe.manifest from firefox.exe.manifest"
}

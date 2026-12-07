#!/usr/bin/env bash
# Turn the Firefox source in ./firefox-src into Glyph. Run after scripts/fetch.sh.
#
#   scripts/apply.sh
#
# 1. Applies every patches/**/*.patch, in byte-wise sorted order of its path
#    (so patches/branding/ before patches/privacy/ before patches/ui/, and
#    within a folder by file name: prefix names with 010-, 020-... when order
#    matters). Patches are -p1 diffs against the Firefox source root, as made
#    by `git diff` or `diff -ru a/ b/`. The first patch that does not apply
#    stops the script with its name. Then scripts/apply-fixups.py repairs
#    what the patches leave inconsistent (cargo checksums of patched vendored
#    crates) and makes every Glean ping obey the data-collection switch.
#    Last, scripts/updater.sh decides whether the build has the updater: only
#    with Glyph's certificates in keys/update/, which it then copies into the
#    updater (keys/update/README.md). It writes firefox-src/.glyph-updater,
#    which build/mozconfig reads, and checks the certificates and
#    GLYPH_UPDATE_CHANNEL before anything in the tree is touched.
#
# 2. Copies the branding directory branding/glyph/ to browser/branding/glyph/,
#    where build/mozconfig's --with-branding points. Two macOS files can only
#    be made on a Mac (Assets.car, dsstore); while branding/glyph/ has none,
#    Firefox's unofficial ones (browser/branding/unofficial/) are used.
#
#    Also writes the Windows app manifest for the executable name set in
#    build/mozconfig (--with-app-name). config/create_rc.py embeds
#    browser/app/<name>.exe.manifest in the executable; without one Windows
#    treats glyph.exe as a legacy program (no visual styles, no DPI
#    awareness, wrong OS compatibility). It is Firefox's firefox.exe.manifest
#    with the assembly name and description changed to Glyph, so it follows
#    Firefox's manifest on every release.
#
# 3. Installs settings/glyph.cfg and settings/policies.json, each only if it
#    exists, so that `./mach package` ships them where Firefox reads them on
#    Linux, Windows and macOS:
#
#      glyph.cfg                          next to the executable (the GRE dir;
#                                         Contents/Resources on macOS)
#      defaults/pref/glyph-autoconfig.js  points autoconfig at glyph.cfg; the
#                                         packager puts it inside omni.ja
#      distribution/policies.json         enterprise policies
#
#    The files go into a new firefox-src/glyph/ directory whose moz.build
#    copies them into dist/bin, and three lines are added to
#    browser/installer/package-manifest.in so the packager includes them.
#    Stock Firefox only packages distribution/ in Mozilla's own builds
#    (#if defined(BUILT_BY_MOZILLA)), and the packager fails on a manifest
#    line whose file is missing, so lines are added only for files present.
#
# 4. If extensions/extensions.json exists, runs scripts/fetch-extensions.py to
#    download each pinned extension into downloads/extensions/ and verify its
#    size and SHA-256 (any mismatch stops the script), then installs each one
#    the same way as
#
#      distribution/extensions/<id>.xpi   Firefox copies it into every new
#                                         profile at first launch
#
# Re-running on a tree this script already finished with the same patches,
# branding, settings and extension pins does nothing. Anything else on an
# already-touched tree is an error: run scripts/fetch.sh again for a clean tree.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

src="$root/firefox-src"
done_marker="$src/.glyph-applied"
busy_marker="$src/.glyph-applying"

die() {
  echo "apply.sh: $*" >&2
  exit 1
}

if [[ ! -f "$src/mach" ]]; then
  die "no Firefox source in firefox-src/. Run scripts/fetch.sh first."
fi

# The patches, in the order they are applied.
patches=()
if [[ -d patches ]]; then
  while IFS= read -r -d '' p; do
    patches+=("$p")
  done < <(find patches -type f -name '*.patch' -print0 | LC_ALL=C sort -z)
fi

settings=()
for f in settings/glyph.cfg settings/policies.json; do
  [[ -f "$f" ]] && settings+=("$f")
done

branding=()
if [[ -d branding/glyph ]]; then
  while IFS= read -r -d '' f; do
    branding+=("$f")
  done < <(find branding/glyph -type f -print0 | LC_ALL=C sort -z)
fi
# The executable name, from build/mozconfig's one --with-app-name line.
mozconfig=build/mozconfig
app_names="$(sed -n 's/^ac_add_options --with-app-name=\([A-Za-z0-9_-]*\)[[:space:]]*$/\1/p' "$mozconfig")"
if [[ -z "$app_names" || "$app_names" == *$'\n'* ]]; then
  die "expected one 'ac_add_options --with-app-name=<name>' line in $mozconfig."
fi
app_name="$app_names"
# Mac-only branding files taken from Firefox's unofficial branding when
# branding/glyph/ doesn't have them.
mac_fallbacks=(Assets.car dsstore)
# Extensions to bundle, pinned by extensions/extensions.json.
extension_ids=()
pins=()
if [[ -f extensions/extensions.json ]]; then
  pins=(extensions/extensions.json)
  python=""
  for candidate in python3 python; do
    if command -v "$candidate" > /dev/null 2>&1 && "$candidate" -c 'import sys' > /dev/null 2>&1; then
      python="$candidate"
      break
    fi
  done
  [[ -n "$python" ]] || die "extensions/extensions.json needs python3 to run scripts/fetch-extensions.py."
  ids="$("$python" scripts/fetch-extensions.py --ids | tr -d '\r')" \
    || die "extensions/extensions.json is not valid."
  while IFS= read -r id; do
    [[ -n "$id" ]] && extension_ids+=("$id")
  done <<<"$ids"
fi

# Identifies exactly what this run would apply, to recognise a repeat run.
sha256() {
  if command -v sha256sum > /dev/null 2>&1; then sha256sum; else shasum -a 256; fi
}
# The updater's certificates, if any (scripts/updater.sh).
update_certs=()
for f in release_primary.der nightly_aurora_level3_primary.der dep1.der release_secondary.der nightly_aurora_level3_secondary.der dep2.der; do
  if [[ -f "keys/update/$f" ]]; then update_certs+=("keys/update/$f"); fi
done
fingerprint="$(
  {
    for f in scripts/apply.sh scripts/apply-fixups.py scripts/winicon.py scripts/winversion.py scripts/fetch-extensions.py scripts/updater.sh "$mozconfig"            ${patches[@]+"${patches[@]}"} ${branding[@]+"${branding[@]}"}            ${settings[@]+"${settings[@]}"} ${pins[@]+"${pins[@]}"} ${update_certs[@]+"${update_certs[@]}"}; do
      printf '%s\n' "$f"
      sha256 < "$f"
    done
    printf 'GLYPH_UPDATE_CHANNEL=%s\n' "${GLYPH_UPDATE_CHANNEL:-}"
    # With the updater on, this includes the update version, whose build
    # number changes with every commit (scripts/updater.sh).
    printf 'updater: %s\n' "$(bash scripts/updater.sh state 2> /dev/null || true)"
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

# Download and verify the extensions before touching the tree, so a failed
# download leaves firefox-src/ as it was.
if ((${#extension_ids[@]})); then
  "$python" scripts/fetch-extensions.py \
    || die "could not download and verify the extensions pinned in extensions/extensions.json."
fi

# Check the updater's certificates and channel before touching the tree, so a
# missing or bad certificate leaves firefox-src/ as it was.
bash scripts/updater.sh state > /dev/null \
  || die "the updater's certificates in keys/update/ or GLYPH_UPDATE_CHANNEL are not usable (see above)."

touch "$busy_marker"

# --- 1. Patches -------------------------------------------------------------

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

# Fix-ups that follow the patches (see scripts/apply-fixups.py).
py=python3
"$py" -c 'import sys' > /dev/null 2>&1 || py=python
"$py" scripts/apply-fixups.py "$src" ${patches[@]+"${patches[@]}"} \
  || die "scripts/apply-fixups.py failed; firefox-src/ is partly patched.
Run scripts/fetch.sh for a clean tree, then scripts/apply.sh again."

# The updater gate: on only with Glyph's certificates in keys/update/, which it
# copies into the updater. Writes firefox-src/.glyph-updater for build/mozconfig.
bash scripts/updater.sh apply "$src" \
  || die "scripts/updater.sh failed; firefox-src/ is partly patched.
Run scripts/fetch.sh for a clean tree, then scripts/apply.sh again."

# --- 2. Branding --------------------------------------------------------------

if ((${#branding[@]} == 0)); then
  echo "No branding/glyph/; installing no branding."
else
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
  echo "Installed branding/glyph/ as browser/branding/glyph/ (${#branding[@]} files)"
fi

# Windows app manifest for the executable (see the header).
if [[ "$app_name" != firefox ]]; then
  stock="$src/browser/app/firefox.exe.manifest"
  ours="$src/browser/app/$app_name.exe.manifest"
  [[ -f "$stock" ]] || die "browser/app/firefox.exe.manifest is missing from the Firefox source: update the manifest step in scripts/apply.sh."
  [[ ! -e "$ours" ]] || die "browser/app/$app_name.exe.manifest already exists in firefox-src/. Run scripts/fetch.sh for a clean tree."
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
      die "browser/app/firefox.exe.manifest no longer has the lines scripts/apply.sh renames
('$exe_manifest_name' and '$exe_manifest_description', once each, and no other Firefox).
Firefox's app manifest changed: update the manifest step in scripts/apply.sh."
    fi
  done
  echo "Wrote browser/app/$app_name.exe.manifest from firefox.exe.manifest"
fi

# --- 3. Settings --------------------------------------------------------------

if ((${#settings[@]} == 0 && ${#extension_ids[@]} == 0)); then
  echo "No settings/glyph.cfg, settings/policies.json or extensions/extensions.json; installing no settings."
else
  manifest="$src/browser/installer/package-manifest.in"
  # Glyph's lines go in the "[Default Preferences]" block, after this line.
  anchor='@RESPATH@/browser/defaults/settings'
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

  if [[ -f settings/glyph.cfg ]]; then
    cp settings/glyph.cfg "$src/glyph/glyph.cfg"
    # Firefox reads general.config.* from the default branch only
    # (extensions/pref/autoconfig/src/nsReadConfig.cpp).
    cat > "$src/glyph/glyph-autoconfig.js" <<'EOF'
// Glyph: load glyph.cfg from the installation directory at startup.
pref("general.config.filename", "glyph.cfg");
// glyph.cfg is plain text. The default, 13, would shift every byte.
pref("general.config.obscure_value", 0);
// Evaluate glyph.cfg in the sandbox that offers only the preference functions.
// Firefox does this by default only on the beta and release update channels.
pref("general.config.sandbox_enabled", true);
EOF
    cat >> "$src/glyph/moz.build" <<'EOF'
FINAL_TARGET_FILES += ["glyph.cfg"]
FINAL_TARGET_FILES.defaults.pref += ["glyph-autoconfig.js"]
EOF
    manifest_lines+=("@RESPATH@/glyph.cfg" "@RESPATH@/defaults/pref/glyph-autoconfig.js")
    echo "Installing settings/glyph.cfg as glyph.cfg and defaults/pref/glyph-autoconfig.js"
  fi

  if [[ -f settings/policies.json ]]; then
    cp settings/policies.json "$src/glyph/policies.json"
    echo 'FINAL_TARGET_FILES.distribution += ["policies.json"]' >> "$src/glyph/moz.build"
    manifest_lines+=("@RESPATH@/distribution/policies.json")
    echo "Installing settings/policies.json as distribution/policies.json"
  fi

  # Verified by scripts/fetch-extensions.py above. Firefox installs a file
  # named <id>.xpi from distribution/extensions/ into each new profile
  # (installDistributionAddons, toolkit/mozapps/extensions/internal/XPIProvider.sys.mjs).
  for id in ${extension_ids[@]+"${extension_ids[@]}"}; do
    cp "downloads/extensions/$id.xpi" "$src/glyph/$id.xpi"
    echo "FINAL_TARGET_FILES.distribution.extensions += [\"$id.xpi\"]" >> "$src/glyph/moz.build"
    manifest_lines+=("@RESPATH@/distribution/extensions/$id.xpi")
    echo "Installing extension $id as distribution/extensions/$id.xpi"
  done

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
echo "Applied ${#patches[@]} patch(es), the branding, ${#settings[@]} settings file(s) and ${#extension_ids[@]} extension(s) to firefox-src/."

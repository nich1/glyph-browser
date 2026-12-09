#!/usr/bin/env bash
# Stage of scripts/apply.sh (its header has the stage contract): the settings.
#
# Installs settings/glyph.cfg and settings/policies.json, each only if it
# exists, so that `./mach package` ships them where Firefox reads them on
# Linux, Windows and macOS:
#
#   glyph.cfg                          next to the executable (the GRE dir;
#                                      Contents/Resources on macOS)
#   defaults/pref/glyph-autoconfig.js  points autoconfig at glyph.cfg; the
#                                      packager puts it inside omni.ja
#   distribution/policies.json         enterprise policies

stage_inputs() {
  local f
  settings_files=()
  for f in settings/glyph.cfg settings/policies.json; do
    [[ -f "$f" ]] && settings_files+=("$f")
  done
  if ((${#settings_files[@]})); then input "${settings_files[@]}"; fi
}

stage_apply() {
  if [[ -f settings/glyph.cfg ]]; then
    uses settings/glyph.cfg
    install_glyph_file glyph.cfg settings/glyph.cfg
    # Firefox reads general.config.* from the default branch only
    # (extensions/pref/autoconfig/src/nsReadConfig.cpp). scripts/try-checks.py
    # reads these lines.
    install_glyph_file "defaults/pref/glyph-autoconfig.js" <<'EOF'
// Glyph: load glyph.cfg from the installation directory at startup.
pref("general.config.filename", "glyph.cfg");
// glyph.cfg is plain text. The default, 13, would shift every byte.
pref("general.config.obscure_value", 0);
// Evaluate glyph.cfg in the sandbox that offers only the preference functions.
// Firefox does this by default only on the beta and release update channels.
pref("general.config.sandbox_enabled", true);
EOF
    echo "Installing settings/glyph.cfg as glyph.cfg and defaults/pref/glyph-autoconfig.js"
  fi

  if [[ -f settings/policies.json ]]; then
    uses settings/policies.json
    install_glyph_file distribution/policies.json settings/policies.json
    echo "Installing settings/policies.json as distribution/policies.json"
  fi
  add_summary "${#settings_files[@]} settings file(s)"
}

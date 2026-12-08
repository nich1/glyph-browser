#!/usr/bin/env bash
# Stage of scripts/apply.sh (its header has the stage contract): the bundled
# extensions.
#
# If extensions/extensions.json exists, runs scripts/fetch-extensions.py before
# anything in firefox-src/ changes, to download each pinned extension into
# downloads/extensions/ and verify its size and SHA-256 (any mismatch stops
# the run and leaves the tree as it was), then installs each one as
#
#   distribution/extensions/<id>.xpi   Firefox copies it into every new
#                                      profile at first launch

stage_inputs() {
  local ids id
  input scripts/fetch-extensions.py
  extension_ids=()
  [[ -f extensions/extensions.json ]] || return 0
  input extensions/extensions.json
  extensions_python="$(find_python)" \
    || die "extensions/extensions.json needs python3 to run scripts/fetch-extensions.py."
  ids="$("$extensions_python" scripts/fetch-extensions.py --ids | tr -d '\r')" \
    || die "extensions/extensions.json is not valid."
  while IFS= read -r id; do
    [[ -n "$id" ]] && extension_ids+=("$id")
  done <<<"$ids"
}

stage_fetch() {
  ((${#extension_ids[@]})) || return 0
  uses extensions/extensions.json scripts/fetch-extensions.py
  "$extensions_python" scripts/fetch-extensions.py \
    || die "could not download and verify the extensions pinned in extensions/extensions.json."
}

stage_apply() {
  local id
  # Verified by scripts/fetch-extensions.py in stage_fetch. Firefox installs a
  # file named <id>.xpi from distribution/extensions/ into each new profile
  # (installDistributionAddons, toolkit/mozapps/extensions/internal/XPIProvider.sys.mjs).
  for id in ${extension_ids[@]+"${extension_ids[@]}"}; do
    install_glyph_file "distribution/extensions/$id.xpi" "downloads/extensions/$id.xpi"
    echo "Installing extension $id as distribution/extensions/$id.xpi"
  done
  add_summary "${#extension_ids[@]} extension(s)"
}

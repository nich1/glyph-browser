# Stage of scripts/apply.sh (see its header for the stage contract).
#
# If extensions/extensions.json exists, runs scripts/fetch-extensions.py in the
# prepare phase, before firefox-src/ changes, to download each pinned
# extension into downloads/extensions/ and verify its size and SHA-256 (any
# mismatch stops the run, leaving the tree as it was), then installs each one
# as
#
#   distribution/extensions/<id>.xpi   Firefox copies it into every new
#                                      profile at first launch
#
# (installDistributionAddons, toolkit/mozapps/extensions/internal/XPIProvider.sys.mjs).

stage_inputs() {
  echo scripts/fetch-extensions.py
  if [[ -f extensions/extensions.json ]]; then echo extensions/extensions.json; fi
}

stage_prepare() {
  local ids id
  # The add-on IDs, kept for stage_apply (the driver re-sources this file).
  extensions_ids=()
  [[ -f extensions/extensions.json ]] || return 0
  uses extensions/extensions.json scripts/fetch-extensions.py
  need_python "extensions/extensions.json"
  ids="$("$python" scripts/fetch-extensions.py --ids | tr -d '\r')" \
    || die "extensions/extensions.json is not valid."
  while IFS= read -r id; do
    [[ -n "$id" ]] && extensions_ids+=("$id")
  done <<<"$ids"
  if ((${#extensions_ids[@]})); then
    "$python" scripts/fetch-extensions.py \
      || die "could not download and verify the extensions pinned in extensions/extensions.json."
  fi
}

stage_apply() {
  local id
  # Verified by scripts/fetch-extensions.py in stage_prepare.
  for id in ${extensions_ids[@]+"${extensions_ids[@]}"}; do
    install_glyph_file "distribution/extensions/$id.xpi" "downloads/extensions/$id.xpi"
    echo "Installing extension $id as distribution/extensions/$id.xpi"
  done
  add_summary "${#extensions_ids[@]} extension(s)"
}

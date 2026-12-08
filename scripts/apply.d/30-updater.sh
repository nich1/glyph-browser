#!/usr/bin/env bash
# Stage of scripts/apply.sh (its header has the stage contract): the updater
# gate.
#
# scripts/updater.sh decides whether the build has the updater: only with
# Glyph's certificates in keys/update/, which it then copies into the updater
# (keys/update/README.md). It writes firefox-src/.glyph-updater, which
# build/mozconfig reads. The certificates and GLYPH_UPDATE_CHANNEL are checked
# before anything in the tree is touched.

# The certificate slots scripts/updater.sh reads from keys/update/.
updater_certs="release_primary.der nightly_aurora_level3_primary.der dep1.der release_secondary.der nightly_aurora_level3_secondary.der dep2.der"

stage_inputs() {
  local f
  input scripts/updater.sh
  for f in $updater_certs; do
    if [[ -f "keys/update/$f" ]]; then input "keys/update/$f"; fi
  done
  input_text "GLYPH_UPDATE_CHANNEL=${GLYPH_UPDATE_CHANNEL:-}"
  # With the updater on, this includes the update version, whose build
  # number changes with every commit (scripts/updater.sh).
  input_text "updater: $(bash scripts/updater.sh state 2> /dev/null || true)"
}

stage_check() {
  uses scripts/updater.sh
  bash scripts/updater.sh state > /dev/null \
    || die "the updater's certificates in keys/update/ or GLYPH_UPDATE_CHANNEL are not usable (see above)."
}

stage_apply() {
  uses scripts/updater.sh
  bash scripts/updater.sh apply "$src" \
    || die "scripts/updater.sh failed; firefox-src/ is partly patched.
Run scripts/fetch.sh for a clean tree, then scripts/apply.sh again."
}

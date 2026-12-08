#!/usr/bin/env bash
# Stage of scripts/apply.sh (its header has the stage contract): the fix-ups.
#
# Runs scripts/apply-fixups.py on the patched tree. It repairs what the
# patches leave inconsistent (cargo checksums of patched vendored crates),
# makes every Glean ping obey the data-collection switch, and renames and
# re-brands the Windows installer's self-extractor with scripts/winversion.py
# and scripts/winicon.py; its header lists each fix-up.
#
# It reads the patches (10-patches.sh's list, for their cargo checksums) and
# branding/glyph/firefox.ico (the installer's icon). Without the icon,
# apply-fixups.py stops the run with its own message, so it is declared only
# when it is there.

stage_inputs() {
  input scripts/apply-fixups.py scripts/winicon.py scripts/winversion.py ${patches[@]+"${patches[@]}"}
  if [[ -f branding/glyph/firefox.ico ]]; then input branding/glyph/firefox.ico; fi
}

stage_apply() {
  local py
  uses scripts/apply-fixups.py scripts/winicon.py scripts/winversion.py ${patches[@]+"${patches[@]}"}
  if [[ -f branding/glyph/firefox.ico ]]; then uses branding/glyph/firefox.ico; fi
  py=python3
  "$py" -c 'import sys' > /dev/null 2>&1 || py=python
  "$py" scripts/apply-fixups.py "$src" ${patches[@]+"${patches[@]}"} \
    || die "scripts/apply-fixups.py failed; firefox-src/ is partly patched.
Run scripts/fetch.sh for a clean tree, then scripts/apply.sh again."
}

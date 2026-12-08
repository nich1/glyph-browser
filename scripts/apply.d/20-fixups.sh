# Stage of scripts/apply.sh (its header has the stage contract): the fix-ups.
#
# Runs scripts/apply-fixups.py on the patched tree. It repairs what the
# patches leave inconsistent (cargo checksums of patched vendored crates),
# makes every Glean ping obey the data-collection switch, and renames and
# re-brands the Windows installer's self-extractor with scripts/winversion.py
# and scripts/winicon.py; its header lists each fix-up.

stage_inputs() {
  input scripts/apply-fixups.py scripts/winicon.py scripts/winversion.py
}

stage_apply() {
  local py
  # The patches it is given are 10-patches.sh's list.
  uses scripts/apply-fixups.py scripts/winicon.py scripts/winversion.py
  py=python3
  "$py" -c 'import sys' > /dev/null 2>&1 || py=python
  "$py" scripts/apply-fixups.py "$src" ${patches[@]+"${patches[@]}"} \
    || die "scripts/apply-fixups.py failed; firefox-src/ is partly patched.
Run scripts/fetch.sh for a clean tree, then scripts/apply.sh again."
}

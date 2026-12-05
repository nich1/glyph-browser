# Stage of scripts/apply.sh (see its header for the stage contract).
#
# Runs scripts/apply-fixups.py on the patched tree: it repairs what the
# patches leave inconsistent (cargo checksums of patched vendored crates) and
# makes every Glean ping obey the data-collection switch.

stage_inputs() {
  echo scripts/apply-fixups.py
  list_files patches '*.patch'
}

stage_apply() {
  local patches=() p
  while IFS= read -r p; do
    [[ -n "$p" ]] && patches+=("$p")
  done < <(list_files patches '*.patch')
  uses scripts/apply-fixups.py ${patches[@]+"${patches[@]}"}
  need_python "scripts/apply-fixups.py"
  "$python" scripts/apply-fixups.py "$src" ${patches[@]+"${patches[@]}"} \
    || die "scripts/apply-fixups.py failed; firefox-src/ is partly patched.
Run scripts/fetch.sh for a clean tree, then scripts/apply.sh again."
}

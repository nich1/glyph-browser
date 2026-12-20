#!/usr/bin/env bash
# The release workflow's notes and GitHub release (docs/release.md, section
# 1.6). release.yml runs `notes` in its stage job, so the run summary shows
# them when the owner is asked to approve, and `release` in its publish job.
#
#   scripts/release/publish.sh title TAG
#   scripts/release/publish.sh notes --tag TAG --sha SHA --run RUN --repo OWNER/NAME
#   scripts/release/publish.sh release --tag TAG --sha SHA --notes FILE --dir DIR --repo OWNER/NAME
#   scripts/release/publish.sh selftest
#
# TAG is v<Glyph's version>, like v0.1.1-161.0.1: Glyph's number, then the
# Firefox version it is based on (docs/DECISIONS.md, Versions).
#
# title  "Glyph 0.1.1 Beta (Firefox 161.0.1)". Until 1.0, "Beta" is a label
#        on the releases page, not part of the number (DECISIONS, Versions).
# notes  fills scripts/release/notes.md: the changes since the previous v*
#        tag reachable from SHA's parent (the first line of each commit), the
#        install notes per platform and how to check SHA256SUMS. Run in a
#        checkout with full history and tags.
# release
#        DIR must hold exactly the release's nine files: the Windows
#        installer, the two macOS disk images (Apple silicon and Intel), the
#        Linux tarball, the Linux Flatpak bundle (flatpak.yml) and the four
#        signed complete MARs, named glyph-<version>-<platform>... It writes
#        DIR/SHA256SUMS over them, creates the release as a draft with every
#        file, then publishes it, so the page never shows half the files.
#        It is a pre-release while Glyph is below 1.0. TAG must already
#        exist, at SHA: the repository ruleset "Release tags: owner only"
#        lets only the owner create v* tags (docs/release.md, section 4), so
#        the workflow's token cannot make it here. A missing tag is refused
#        before anything else is done ("push the tag first"). Refuses when
#        TAG already has a release. Needs gh, signed in with contents: write.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/release/glyph-version.sh
. "$here/glyph-version.sh"

die() { echo "publish.sh: $*" >&2; exit 1; }


# Sets version, major, firefox from TAG, or dies.
parse_tag() { # tag
  [[ "$1" == v* && "${1#v}" =~ $glyph_re ]] || die "tag '$1' is not v<Glyph's version>, like v0.1.1-161.0.1."
  version="${1#v}" major="${BASH_REMATCH[1]}" firefox="${BASH_REMATCH[4]}"
  glyph="${BASH_REMATCH[1]}.${BASH_REMATCH[2]}.${BASH_REMATCH[3]}"
}

title() { # tag
  local version major firefox glyph
  parse_tag "$1"
  if ((major < 1)); then
    echo "Glyph $glyph Beta (Firefox $firefox)"
  else
    echo "Glyph $glyph (Firefox $firefox)"
  fi
}

notes() {
  local tag="" sha="" run="" repo=""
  while (($#)); do
    case "$1" in
      --tag) tag="${2:-}"; shift 2 ;;
      --sha) sha="${2:-}"; shift 2 ;;
      --run) run="${2:-}"; shift 2 ;;
      --repo) repo="${2:-}"; shift 2 ;;
      *) die "unknown argument '$1'." ;;
    esac
  done
  local version major firefox glyph
  parse_tag "$tag"
  [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || die "--sha must be a full commit id."
  [[ "$run" =~ ^[0-9]+$ ]] || die "--run must be a run id."
  [[ "$repo" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die "--repo must be OWNER/NAME."
  local base
  base="$(git show "$sha:version" 2> /dev/null | tr -d '[:space:]')" || true
  [[ "$base" == "$firefox" ]] || die "$tag says Firefox $firefox, but version at $sha is '${base:-missing}'."

  local prev changes beta=""
  prev="$(git describe --tags --abbrev=0 --match 'v[0-9]*' "$sha^" 2> /dev/null || true)"
  if [[ -n "$prev" ]]; then
    changes="$(git log --no-merges --format='- %s' "$prev..$sha")"
    [[ -n "$changes" ]] || changes="- No changes."
  else
    prev="the start"
    changes="$(git log --no-merges --format='- %s' "$sha" | head -n 50)"
  fi
  ((major >= 1)) || beta=" This is a beta: expect rough edges, and please report what breaks in Issues."

  local line out=""
  while IFS= read -r line || [[ -n "$line" ]]; do
    if [[ "$line" == "@CHANGES@" ]]; then
      out+="$changes"$'\n'
      continue
    fi
    line="${line//@VERSION@/$version}"
    line="${line//@FIREFOX@/$firefox}"
    line="${line//@BETA_LINE@/$beta}"
    line="${line//@PREV@/$prev}"
    line="${line//@REPO@/$repo}"
    line="${line//@SHA@/$sha}"
    line="${line//@RUN@/$run}"
    out+="$line"$'\n'
  done < "$here/notes.md"
  ! grep -q '@[A-Z_]*@' <<<"$out" || die "notes.md has a placeholder this script does not fill."
  printf '%s' "$out"
}

release() {
  local tag="" sha="" notes_file="" dir="" repo=""
  while (($#)); do
    case "$1" in
      --tag) tag="${2:-}"; shift 2 ;;
      --sha) sha="${2:-}"; shift 2 ;;
      --notes) notes_file="${2:-}"; shift 2 ;;
      --dir) dir="${2:-}"; shift 2 ;;
      --repo) repo="${2:-}"; shift 2 ;;
      *) die "unknown argument '$1'." ;;
    esac
  done
  local version major firefox glyph
  parse_tag "$tag"
  [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || die "--sha must be a full commit id."
  [[ -s "$notes_file" ]] || die "no notes in '$notes_file'."
  [[ -d "$dir" ]] || die "no folder '$dir'."
  [[ "$repo" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die "--repo must be OWNER/NAME."

  # The tag first: only the owner may create v* tags (ruleset "Release tags:
  # owner only"), so a missing one cannot be made here.
  local at
  if ! at="$(gh api "repos/$repo/commits/$tag" --jq .sha 2> /dev/null)" || [[ -z "$at" ]]; then
    die "tag $tag does not exist: push the tag first (git tag $tag $sha && git push origin $tag). Only the owner may create release tags (docs/release.md, section 4)."
  fi
  [[ "$at" == "$sha" ]] || die "tag $tag is $at, not the commit built ($sha)."

  local want have f
  want="$(printf '%s\n' "glyph-$version-win64-setup.exe" "glyph-$version-macos-arm64.dmg" \
    "glyph-$version-macos-x86_64.dmg" "glyph-$version-linux-x86_64.tar.xz" "glyph-$version-linux-x86_64.flatpak" \
    "glyph-$version-win64.complete.mar" "glyph-$version-macos-arm64.complete.mar" \
    "glyph-$version-macos-x86_64.complete.mar" "glyph-$version-linux-x86_64.complete.mar" | LC_ALL=C sort)"
  have="$(cd "$dir" && find . -type f ! -name SHA256SUMS | sed 's|^\./||' | LC_ALL=C sort)"
  [[ "$have" == "$want" ]] || die "$dir must hold exactly:
$want
It holds:
$have"
  # $want is nine plain file names, one per line: split on purpose.
  # shellcheck disable=SC2086
  for f in $want; do [[ -s "$dir/$f" ]] || die "$f is empty."; done

  if gh release view "$tag" --repo "$repo" > /dev/null 2>&1; then
    die "$tag already has a release; a tag is released once."
  fi

  # shellcheck disable=SC2086
  (cd "$dir" && sha256sum -- $want > SHA256SUMS && cat SHA256SUMS)
  local pre=()
  ((major >= 1)) || pre=(--prerelease)
  local name
  name="$(title "$tag")"
  local files=()
  # shellcheck disable=SC2086
  for f in $want SHA256SUMS; do files+=("$dir/$f"); done
  gh release create "$tag" --repo "$repo" --draft ${pre[@]+"${pre[@]}"} --verify-tag \
    --target "$sha" --title "$name" --notes-file "$notes_file" "${files[@]}" \
    || die "could not create the draft release."
  gh release edit "$tag" --repo "$repo" --draft=false || die "the draft release $tag could not be published."
  echo "Published $name: https://github.com/$repo/releases/tag/$tag"
}

selftest() {
  local t fails=0
  t="$(mktemp -d)"
  # shellcheck disable=SC2064
  trap "rm -rf '$t'" EXIT
  local g=(git -c core.autocrlf=false -c user.name=Owner -c user.email=owner@example.invalid -c commit.gpgsign=false)
  ok() { echo "ok   $1"; }
  bad() { echo "FAIL $1"; shift; for l in "$@"; do echo "  $l"; done; fails=$((fails + 1)); }
  expect() { # name want-substring expect(pass|fail) cmd...
    local name="$1" want="$2" e="$3" out rc=0
    shift 3
    out="$("$@" 2>&1)" || rc=$?
    if [[ "$e" == pass && $rc -ne 0 ]]; then bad "$name: exit $rc" "$out"; return; fi
    if [[ "$e" == fail && $rc -eq 0 ]]; then bad "$name: accepted" "$out"; return; fi
    if [[ -n "$want" ]] && ! grep -qF -- "$want" <<<"$out"; then bad "$name: no '$want'" "$out"; return; fi
    ok "$name"
  }

  # title
  expect "title, beta" "Glyph 0.1.1 Beta (Firefox 161.0.1)" pass bash "$here/publish.sh" title v0.1.1-161.0.1
  expect "title, 1.0" "Glyph 1.0.0 (Firefox 162.0)" pass bash "$here/publish.sh" title v1.0.0-162.0
  expect "title, old tag format" "not v<Glyph's version>" fail bash "$here/publish.sh" title v0.1.0-beta.2
  expect "title, no v" "not v<Glyph's version>" fail bash "$here/publish.sh" title 0.1.1-161.0.1
  local bad
  for bad in v01.1.1-161.0.1 v0.01.1-161.0.1 v0.1.01-161.0.1 v0.1.1-161 v0.1.1-161.0.1.2; do
    expect "title, $bad (glyph-version.sh)" "not v<Glyph's version>" fail bash "$here/publish.sh" title "$bad"
  done
  expect "title, two-part Firefox" "Glyph 0.2.0 Beta (Firefox 162.0)" pass bash "$here/publish.sh" title v0.2.0-162.0

  # notes, in a small repository with a previous release tag.
  local r="$t/repo" first sha
  "${g[@]}" init -q -b main "$r"
  echo 161.0.1 > "$r/version"
  "${g[@]}" -C "$r" add version
  "${g[@]}" -C "$r" commit -q -m "feat: the first beta"
  "${g[@]}" -C "$r" tag v0.1.0-beta.1
  first="$("${g[@]}" -C "$r" rev-parse HEAD)"
  echo a > "$r/a"; "${g[@]}" -C "$r" add a; "${g[@]}" -C "$r" commit -q -m "feat: the shield (#90)"
  echo b > "$r/b"; "${g[@]}" -C "$r" add b; "${g[@]}" -C "$r" commit -q -m "fix: the About window (#102)"
  sha="$("${g[@]}" -C "$r" rev-parse HEAD)"
  local n
  n=(bash "$here/publish.sh" notes --sha "$sha" --run 123 --repo nich1/glyph-browser)
  expect "notes: the changes since the previous tag" "- fix: the About window (#102)" pass \
    env -C "$r" "${n[@]}" --tag v0.1.1-161.0.1
  local out
  out="$(cd "$r" && "${n[@]}" --tag v0.1.1-161.0.1 2>&1)" || true
  if grep -qF "the first beta" <<<"$out"; then bad "notes: a commit before the previous tag is listed" "$out"; else ok "notes: only commits after the previous tag"; fi
  if grep -qF "Changes since v0.1.0-beta.1" <<<"$out"; then ok "notes: names the previous tag"; else bad "notes: previous tag" "$out"; fi
  for want in "glyph-0.1.1-161.0.1-win64-setup.exe" "glyph-0.1.1-161.0.1-macos-arm64.dmg" "glyph-0.1.1-161.0.1-macos-x86_64.dmg" \
    "Open Anyway" "#installing-for-all-users" "Built by CI from $sha (run 123)." "based on Firefox 161.0.1." "This is a beta"; do
    if grep -qF -- "$want" <<<"$out"; then ok "notes: '$want'"; else bad "notes: no '$want'" "$out"; fi
  done
  if grep -q '@[A-Z_]*@' <<<"$out"; then bad "notes: a placeholder is left" "$out"; else ok "notes: every placeholder filled"; fi
  out="$(cd "$r" && "${n[@]}" --tag v1.0.0-161.0.1 2>&1)" || true
  if grep -qF "This is a beta" <<<"$out"; then bad "notes, 1.0: the beta line is left in" "$out"
  elif grep -qF "Glyph 1.0.0-161.0.1" <<<"$out" && grep -qF "based on Firefox 161.0.1." <<<"$out"; then ok "notes, 1.0: no beta line"
  else bad "notes, 1.0: not filled in" "$out"; fi
  expect "notes: another Firefox base" "version at" fail env -C "$r" "${n[@]}" --tag v0.1.1-161.0.2
  expect "notes: first release, no previous tag" "- feat: the first beta" pass \
    env -C "$r" bash "$here/publish.sh" notes --sha "$first" --run 1 --repo nich1/glyph-browser --tag v0.1.0-161.0.1
  expect "notes: bad sha" "full commit id" fail env -C "$r" bash "$here/publish.sh" notes --sha main --run 1 --repo a/b --tag v0.1.1-161.0.1

  # release, with a stand-in gh that logs its calls.
  mkdir -p "$t/bin"
  cat > "$t/bin/gh" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$GH_LOG"
case "$1 $2" in
  "release view") [ -n "${GH_HAS_RELEASE:-}" ] ;;
  "api "*) if [ -n "${GH_TAG_EMPTY:-}" ]; then exit 0; elif [ -n "${GH_TAG_AT:-}" ]; then echo "$GH_TAG_AT"; else echo '{"message":"No commit found"}' >&2; exit 1; fi ;;
  "release create") exit "${GH_CREATE_RC:-0}" ;;
  "release edit") exit 0 ;;
  *) exit 3 ;;
esac
EOF
  chmod +x "$t/bin/gh"
  local v=0.1.1-161.0.1 d="$t/out"
  files() {
    rm -rf "$d"; mkdir -p "$d"
    local f
    for f in "glyph-$v-win64-setup.exe" "glyph-$v-macos-arm64.dmg" "glyph-$v-macos-x86_64.dmg" \
      "glyph-$v-linux-x86_64.tar.xz" "glyph-$v-linux-x86_64.flatpak" "glyph-$v-win64.complete.mar" \
      "glyph-$v-macos-arm64.complete.mar" "glyph-$v-macos-x86_64.complete.mar" "glyph-$v-linux-x86_64.complete.mar"; do
      echo "$f" > "$d/$f"
    done
  }
  echo notes > "$t/notes.md"
  rel() { # extra env... --
    : > "$t/gh.log"
    env PATH="$t/bin:$PATH" GH_LOG="$t/gh.log" "$@" bash "$here/publish.sh" release --tag "v$v" --sha "$sha" \
      --notes "$t/notes.md" --dir "$d" --repo nich1/glyph-browser
  }
  files
  expect "release: a pushed tag" "Published Glyph 0.1.1 Beta" pass rel GH_TAG_AT="$sha"
  if grep -qF -- "--verify-tag" "$t/gh.log" && grep -qF -- "--draft --prerelease" "$t/gh.log" && grep -qF "release edit v$v --repo nich1/glyph-browser --draft=false" "$t/gh.log"; then
    ok "release: draft, pre-release, verified tag, then published"
  else
    bad "release: gh calls" "$(cat "$t/gh.log")"
  fi
  if (cd "$d" && sha256sum -c --quiet SHA256SUMS) && [[ "$(wc -l < "$d/SHA256SUMS")" -eq 9 ]]; then ok "release: SHA256SUMS covers the nine files"; else bad "release: SHA256SUMS"; fi
  if grep -qF "$d/SHA256SUMS" "$t/gh.log"; then ok "release: SHA256SUMS is attached"; else bad "release: SHA256SUMS not attached" "$(cat "$t/gh.log")"; fi
  files
  expect "release: no tag yet" "push the tag first" fail rel
  if grep -qF "release create" "$t/gh.log"; then bad "release: a release created without its tag" "$(cat "$t/gh.log")"; else ok "release: nothing created without the tag"; fi
  if [[ -e "$d/SHA256SUMS" ]]; then bad "release: SHA256SUMS written before the missing tag was refused"; else ok "release: the missing tag is refused first"; fi
  files; rm "$d/glyph-$v-macos-arm64.complete.mar"
  expect "release: no tag and a missing MAR, the tag is named" "push the tag first" fail rel
  files
  expect "release: the tag lookup answers empty" "push the tag first" fail rel GH_TAG_EMPTY=1
  files
  expect "release: the tag is another commit" "not the commit built" fail rel GH_TAG_AT="$first"
  files
  expect "release: already released" "already has a release" fail rel GH_HAS_RELEASE=1 GH_TAG_AT="$sha"
  files; rm "$d/glyph-$v-macos-arm64.complete.mar"
  expect "release: a missing MAR" "must hold exactly" fail rel GH_TAG_AT="$sha"
  files; rm "$d/glyph-$v-macos-x86_64.dmg"
  expect "release: no Intel macOS disk image" "must hold exactly" fail rel GH_TAG_AT="$sha"
  files; rm "$d/glyph-$v-macos-x86_64.complete.mar"
  expect "release: no Intel macOS MAR" "must hold exactly" fail rel GH_TAG_AT="$sha"
  files; rm "$d/glyph-$v-linux-x86_64.flatpak"
  expect "release: no Flatpak bundle" "must hold exactly" fail rel GH_TAG_AT="$sha"
  files; echo x > "$d/glyph-$v-win64.partial.mar"
  expect "release: an extra file" "must hold exactly" fail rel GH_TAG_AT="$sha"
  files; : > "$d/glyph-$v-win64.complete.mar"
  expect "release: an empty file" "is empty" fail rel GH_TAG_AT="$sha"
  files
  expect "release: the draft fails" "could not create" fail rel GH_TAG_AT="$sha" GH_CREATE_RC=1
  if grep -qF "release edit" "$t/gh.log"; then bad "release: published after a failed draft"; else ok "release: nothing published after a failed draft"; fi
  v=1.0.0-161.0.1; files
  expect "release, 1.0: a pushed tag" "Published Glyph 1.0.0 (Firefox 161.0.1)" pass rel GH_TAG_AT="$sha"
  if grep -qF -- "--prerelease" "$t/gh.log"; then bad "release, 1.0: marked pre-release" "$(cat "$t/gh.log")"
  elif grep -qF -- "--draft" "$t/gh.log" && grep -qF "release edit v$v --repo nich1/glyph-browser --draft=false" "$t/gh.log"; then ok "release, 1.0: draft, not pre-release, then published"
  else bad "release, 1.0: gh calls" "$(cat "$t/gh.log")"; fi

  if ((fails)); then echo "publish.sh selftest: $fails failed"; return 1; fi
  echo "publish.sh selftest: all passed"
}

case "${1:-}" in
  title) title "${2:-}" ;;
  notes) shift; notes "$@" ;;
  release) shift; release "$@" ;;
  selftest) selftest ;;
  *) sed -n '2,10p' "$0" >&2; exit 2 ;;
esac

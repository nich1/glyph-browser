#!/usr/bin/env bash
# Downloads the builds a nightly publishes into the folders
# scripts/release/stage.sh reads: nightly.yml runs it in its stage job.
#
#   scripts/release/nightly-download.sh --windows RUN [--linux RUN] [--macos RUN] [--repo OWNER/REPO] --to DIR
#   scripts/release/nightly-download.sh selftest
#
# The Windows build is required, and so is each artifact of the Linux build
# when there is one: a failed download of either fails. A failed download of
# the macOS build leaves macOS out instead, with a ::warning:: on stderr, and
# removes what it had downloaded, so the nightly publishes Windows and Linux
# without it (docs/release.md, section 2: macOS never stops a nightly). The
# same macOS run also has the Intel build (glyph-macos-x86_64 and its
# update); it is fetched the same way, on its own: a failed download, or a
# run from before the Intel build, leaves only Intel out.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
die() { echo "nightly-download.sh: $*" >&2; exit 1; }

download() {
  local windows="" linux="" macos="" repo="${GITHUB_REPOSITORY:-}" to=""
  while (($#)); do
    case "$1" in
      --windows) windows="${2:-}"; shift 2 ;;
      --linux) linux="${2:-}"; shift 2 ;;
      --macos) macos="${2:-}"; shift 2 ;;
      --repo) repo="${2:-}"; shift 2 ;;
      --to) to="${2:-}"; shift 2 ;;
      *) die "unknown argument '$1'." ;;
    esac
  done
  [[ "$windows" =~ ^[0-9]+$ ]] || die "--windows must be a run id, got '$windows'."
  [[ -z "$linux" || "$linux" =~ ^[0-9]+$ ]] || die "--linux must be a run id, got '$linux'."
  [[ -z "$macos" || "$macos" =~ ^[0-9]+$ ]] || die "--macos must be a run id, got '$macos'."
  [[ "$repo" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die "--repo must be OWNER/REPO, got '$repo'."
  [[ -n "$to" ]] || die "--to is required."
  get() { # run artifact folder
    gh run download "$1" --repo "$repo" -n "$2" -D "$to/$3"
  }
  get "$windows" glyph-windows-x64-installer win64 || die "could not download the Windows installer of run $windows."
  get "$windows" glyph-windows-x64-update win64-update || die "could not download the Windows update of run $windows."
  if [[ -n "$linux" ]]; then
    get "$linux" glyph-linux-x64 linux || die "could not download the Linux package of run $linux."
    get "$linux" glyph-linux-x64-update linux-x86_64-update || die "could not download the Linux update of run $linux."
    get "$linux" glyph-linux-x64-mar-tools mar-tools || die "could not download the MAR tools of run $linux."
  fi
  if [[ -n "$macos" ]]; then
    if ! { get "$macos" glyph-macos macos && get "$macos" glyph-macos-update macos-arm64-update; }; then
      rm -rf -- "${to:?}/macos" "${to:?}/macos-arm64-update"
      echo "::warning::No macOS build in this nightly: the artifacts of macOS build $macos could not be downloaded." >&2
    fi
    if ! { get "$macos" glyph-macos-x86_64 macos-x86_64 && get "$macos" glyph-macos-x86_64-update macos-x86_64-update; }; then
      rm -rf -- "${to:?}/macos-x86_64" "${to:?}/macos-x86_64-update"
      echo "::warning::No Intel macOS build in this nightly: the Intel artifacts of macOS build $macos could not be downloaded." >&2
    fi
  fi
}

selftest() {
  local t fails=0
  t="$(mktemp -d)"
  # shellcheck disable=SC2064
  trap "rm -rf '$t'" EXIT
  mkdir -p "$t/bin"
  # A stand-in gh: writes a file named after the artifact into the folder,
  # then fails if $GH_DATA/fail names that artifact.
  cat > "$t/bin/gh" <<'GH'
#!/usr/bin/env bash
[ "$1 $2" = "run download" ] || { echo "unexpected gh call: $*" >&2; exit 2; }
name="" dir=""
while (($#)); do
  case "$1" in -n) name="$2"; shift 2 ;; -D) dir="$2"; shift 2 ;; *) shift ;; esac
done
mkdir -p "$dir" && echo partial > "$dir/$name.file"
if [ -f "$GH_DATA/fail" ] && grep -qxF "$name" "$GH_DATA/fail"; then exit 1; fi
GH
  chmod +x "$t/bin/gh"
  run() { # name expect(ok|fail) want_text want_folders args...
    local name="$1" expect="$2" text="$3" folders="$4" out rc=0 got
    shift 4
    rm -rf "$t/d" "$t/to"; mkdir -p "$t/d"
    [[ -z "${FAIL_ON:-}" ]] || printf '%s\n' $FAIL_ON > "$t/d/fail"
    out="$(env PATH="$t/bin:$PATH" GH_DATA="$t/d" bash "$here/nightly-download.sh" --repo nich1/glyph-browser --to "$t/to" "$@" 2>&1)" || rc=$?
    got="$(cd "$t/to" 2> /dev/null && find . -mindepth 1 -maxdepth 1 -type d | sed 's|^\./||' | sort | tr '\n' ' ' || true)"
    if [[ "$expect" == ok && $rc -ne 0 ]] || [[ "$expect" == fail && $rc -eq 0 ]]; then
      echo "FAIL $name: exit $rc"; sed 's/^/  /' <<<"$out"; fails=$((fails + 1)); return
    fi
    if [[ -n "$text" ]] && ! grep -qF -- "$text" <<<"$out"; then
      echo "FAIL $name: no '$text' in:"; sed 's/^/  /' <<<"$out"; fails=$((fails + 1)); return
    fi
    if [[ "$expect" == ok && "$got" != "$folders" ]]; then
      echo "FAIL $name: folders '$got', want '$folders'"; fails=$((fails + 1)); return
    fi
    echo "ok   $name"
  }
  local all="linux linux-x86_64-update macos macos-arm64-update macos-x86_64 macos-x86_64-update mar-tools win64 win64-update "
  FAIL_ON="" run "all three" ok "" "$all" --windows 1 --linux 2 --macos 3
  FAIL_ON="" run "Windows alone" ok "" "win64 win64-update " --windows 1
  FAIL_ON="glyph-macos" run "macOS disk image fails: left out" ok \
    "::warning::No macOS build in this nightly" "linux linux-x86_64-update macos-x86_64 macos-x86_64-update mar-tools win64 win64-update " --windows 1 --linux 2 --macos 3
  FAIL_ON="glyph-macos-update" run "macOS update fails: the disk image is removed too" ok \
    "::warning::No macOS build in this nightly" "linux linux-x86_64-update macos-x86_64 macos-x86_64-update mar-tools win64 win64-update " --windows 1 --linux 2 --macos 3
  FAIL_ON="glyph-macos-x86_64" run "Intel disk image fails (an older run has none): only Intel left out" ok \
    "::warning::No Intel macOS build in this nightly" "linux linux-x86_64-update macos macos-arm64-update mar-tools win64 win64-update " --windows 1 --linux 2 --macos 3
  FAIL_ON="glyph-macos-x86_64-update" run "Intel update fails: the Intel disk image is removed too" ok \
    "::warning::No Intel macOS build in this nightly" "linux linux-x86_64-update macos macos-arm64-update mar-tools win64 win64-update " --windows 1 --linux 2 --macos 3
  FAIL_ON="glyph-macos glyph-macos-x86_64" run "both macOS builds fail: both left out" ok \
    "::warning::No Intel macOS build in this nightly" "linux linux-x86_64-update mar-tools win64 win64-update " --windows 1 --linux 2 --macos 3
  FAIL_ON="glyph-windows-x64-update" run "Windows update fails: fails" fail "Windows update" "" --windows 1 --linux 2 --macos 3
  FAIL_ON="glyph-linux-x64-mar-tools" run "Linux MAR tools fail: fails" fail "MAR tools" "" --windows 1 --linux 2 --macos 3
  FAIL_ON="" run "bad run id" fail "--macos must be a run id" "" --windows 1 --macos 3x
  FAIL_ON="" run "no Windows build" fail "--windows must be a run id" "" --linux 2

  if ((fails)); then echo "nightly-download.sh selftest: $fails failed"; return 1; fi
  echo "nightly-download.sh selftest: all passed"
}

case "${1:-}" in
  selftest) selftest ;;
  *) download "$@" ;;
esac

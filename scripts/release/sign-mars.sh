#!/usr/bin/env bash
# Signs release MARs with Glyph's signing key, glyph-mar-1, and checks each
# signature against the public certificate the updater trusts
# (docs/release.md, section 1.4; docs/keys.md, "What CI gets").
#
#   scripts/release/sign-mars.sh [--cert DER] --out DIR MAR...
#   scripts/release/sign-mars.sh selftest
#
# The key comes from the environment, as the signing job gets it:
#   GLYPH_MAR_SIGNING_P12           base64 of the PKCS#12 holding glyph-mar-1
#   GLYPH_MAR_SIGNING_P12_PASSWORD  its passphrase
# SIGNMAR names the signmar program (default: signmar on PATH); a build's
# dist/bin/signmar needs LD_LIBRARY_PATH set to that folder. certutil and
# pk12util come from Ubuntu's libnss3-tools.
#
# --cert is the certificate to verify with, default keys/update/release_primary.der
# (the primary slot; its three files are one certificate, keys/update/README.md).
# Each MAR is written to DIR under its own name, and only once every MAR is
# signed and verified. The passphrase never goes on a command line and the
# key exists only in a private temporary folder, deleted on every exit.
#
# Refuses (exit 1, nothing written to DIR) when: a variable is missing or
# empty; a MAR is not a MAR, is in the old format without a signature block,
# or already has a signature; the PKCS#12 holds no key named glyph-mar-1;
# signmar fails; a signed MAR does not have exactly one signature; or signmar
# cannot verify it with the certificate.
#
# The selftest runs the script against stand-in certutil, pk12util and
# signmar programs, so it needs no NSS tools. updater-proof.yml runs the real
# ones with TEST keys (scripts/ci/updater-proof.sh).
set -euo pipefail
set +x # Never trace: the steps below handle the key.

nick=glyph-mar-1
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "$here/../.." && pwd)"

die() { echo "sign-mars.sh: $*" >&2; exit 1; }

# The MAR header (modules/libmar/src/mar_private.h, mar_create.c): "MAR1",
# the offset to the index (4 bytes), then, in the current format, the file's
# size (8 bytes) and the number of signatures (4 bytes), all big-endian.
# Prints the number of signatures, or fails with a reason.
signature_count() { # mar
  local f="$1" b size i
  [[ -f "$f" ]] || { echo "no such file"; return 1; }
  # shellcheck disable=SC2207
  b=($(od -An -tu1 -v -N20 "$f"))
  ((${#b[@]} == 20)) || { echo "too short to be a MAR"; return 1; }
  [[ "${b[0]} ${b[1]} ${b[2]} ${b[3]}" == "77 65 82 49" ]] || { echo "not a MAR (no MAR1 header)"; return 1; }
  size=0
  for i in 8 9 10 11 12 13 14 15; do size=$((size * 256 + b[i])); done
  # An old-format MAR has no size field; mar_repackage_and_sign checks it the
  # same way (modules/libmar/sign/mar_sign.c, "Source MAR is not of the right size").
  ((size == $(wc -c < "$f"))) || { echo "no signature block (old format, or damaged)"; return 1; }
  echo $(((b[16] << 24) + (b[17] << 16) + (b[18] << 8) + b[19]))
}

selftest() {
  local t fails=0 case_dir
  t="$(mktemp -d)"
  # shellcheck disable=SC2064
  trap "rm -rf '$t'" EXIT
  mkdir "$t/bin"
  # Stand-ins: each logs its arguments and whether it can see the secrets.
  # certutil and pk12util make the database folders' files; signmar -s copies
  # the MAR and sets one signature; signmar -v passes unless STUB_VERIFY=fail.
  cat > "$t/bin/stub" <<'EOF'
#!/usr/bin/env bash
tool="$(basename "$0")"
{ printf '%s' "$tool"; printf ' %s' "$@"; echo; } >> "$STUB_LOG"
[[ -z "${GLYPH_MAR_SIGNING_P12:-}${GLYPH_MAR_SIGNING_P12_PASSWORD:-}" ]] || echo "SECRET-IN-ENV $tool" >> "$STUB_LOG"
case "$tool" in
  certutil)
    if [[ "$1" == -L ]]; then [[ "${STUB_NICK:-glyph-mar-1}" == "$5" ]]; exit; fi
    exit 0 ;;
  pk12util)
    while (($#)); do [[ "$1" == -w ]] && cat "$2" >> "$STUB_LOG.pass"; shift; done
    exit 0 ;;
  signmar)
    case "$5" in
      -s)
        [[ "${STUB_SIGN:-}" == fail ]] && exit 1
        cp "$6" "$7"
        [[ "${STUB_SIGN:-}" == none ]] && exit 0
        printf '\x00\x00\x00\x01' | dd of="$7" bs=1 seek=16 conv=notrunc 2> /dev/null
        exit 0 ;;
      -v) [[ "${STUB_VERIFY:-}" != fail ]]; exit ;;
    esac
    exit 2 ;;
esac
EOF
  chmod +x "$t/bin/stub"
  local tool
  for tool in certutil pk12util signmar; do cp "$t/bin/stub" "$t/bin/$tool"; done

  # A MAR in the current format: header, size, signature count, then filler.
  mkmar() { # path signatures
    local size=64
    {
      printf 'MAR1\x00\x00\x00\x28\x00\x00\x00\x00\x00\x00\x00'
      printf "$(printf '\\x%02x' "$size")"
      printf '\x00\x00\x00'
      printf "$(printf '\\x%02x' "$2")"
      head -c $((size - 20)) /dev/zero
    } > "$1"
  }

  # run NAME EXPECT(ok|fail) MESSAGE [args...]: runs the script in a fresh
  # folder with the secrets set, then checks the result, that the secrets
  # never reached a command line or a tool's environment or the trace, and
  # that no temporary folder is left.
  run() {
    local name="$1" want="$2" msg="$3" rc out
    shift 3
    case_dir="$t/case-$name"
    mkdir -p "$case_dir/tmp" "$case_dir/out"
    : > "$case_dir/log"
    local before
    before="$(ls -l "$case_dir/out")"
    if out="$(cd "$case_dir" && env PATH="$t/bin:$PATH" STUB_LOG="$case_dir/log" RUNNER_TEMP="$case_dir/tmp" \
      SIGNMAR=signmar "${ENV[@]}" bash -x "$here/sign-mars.sh" "$@" 2>&1)"; then rc=0; else rc=$?; fi
    local bad=()
    if [[ "$want" == ok ]]; then
      ((rc == 0)) || bad+=("exited $rc")
    else
      ((rc != 0)) || bad+=("exited 0")
      [[ "$(ls -l "$case_dir/out")" == "$before" ]] || bad+=("wrote to --out although it refused")
    fi
    [[ "$out" == *"$msg"* ]] || bad+=("does not say: $msg")
    if grep -qF 'pass-SECRET' "$case_dir/log" || [[ "$out" == *pass-SECRET* ]]; then bad+=("the passphrase reached a command line or the output"); fi
    if grep -qF 'SECRET-IN-ENV' "$case_dir/log"; then bad+=("a tool could see the secrets in its environment"); fi
    if [[ "$out" == *"$P12_B64"* ]]; then bad+=("the key reached the output"); fi
    [[ -z "$(ls -A "$case_dir/tmp")" ]] || bad+=("left a temporary folder: $(ls -A "$case_dir/tmp")")
    if ((${#bad[@]})); then
      echo "FAIL  $name"
      printf '      %s\n' "${bad[@]}"
      sed 's/^/      | /' <<<"$out" | tail -15
      fails=$((fails + 1))
    else
      echo "ok    $name"
    fi
  }

  local P12_B64 ENV
  P12_B64="$(printf 'fake p12 bytes for the selftest' | base64)"
  ENV=(GLYPH_MAR_SIGNING_P12="$P12_B64" GLYPH_MAR_SIGNING_P12_PASSWORD=pass-SECRET)
  local cert="$t/cert.der"
  echo "not a real certificate" > "$cert"
  mkmar "$t/a.mar" 0
  mkmar "$t/b.mar" 0
  mkmar "$t/signed.mar" 1
  printf 'MAR1\x00\x00\x00\x08' > "$t/old.mar"
  head -c 100 /dev/zero >> "$t/old.mar"
  head -c 100 /dev/zero > "$t/text.mar"

  run good ok "signed and verified 2 MAR(s)" --cert "$cert" --out out "$t/a.mar" "$t/b.mar"
  local n
  for n in a b; do
    if [[ "$(signature_count "$case_dir/out/$n.mar")" != 1 ]]; then
      echo "FAIL  good: out/$n.mar does not have one signature"
      fails=$((fails + 1))
    fi
  done
  if [[ "$(cat "$case_dir/log.pass" 2>/dev/null)" != pass-SECRET ]]; then
    echo "FAIL  good: pk12util did not read the passphrase from its file"
    fails=$((fails + 1))
  fi
  if ! grep -qx "signmar -d .*/verify -n $nick -v .*" "$case_dir/log"; then
    echo "FAIL  good: signmar -v did not use the database holding only the certificate"
    fails=$((fails + 1))
  fi
  if ! grep -qx "certutil -A -d .*/verify -n $nick -t ,, -i $cert" "$case_dir/log"; then
    echo "FAIL  good: the certificate given was not imported for verifying"
    fails=$((fails + 1))
  fi
  ENV=(GLYPH_MAR_SIGNING_P12_PASSWORD=pass-SECRET)
  run no-key fail "GLYPH_MAR_SIGNING_P12 is not set" --cert "$cert" --out out "$t/a.mar"
  ENV=(GLYPH_MAR_SIGNING_P12="$P12_B64" GLYPH_MAR_SIGNING_P12_PASSWORD=)
  run empty-password fail "GLYPH_MAR_SIGNING_P12_PASSWORD is not set" --cert "$cert" --out out "$t/a.mar"
  ENV=(GLYPH_MAR_SIGNING_P12="$P12_B64" GLYPH_MAR_SIGNING_P12_PASSWORD=pass-SECRET)
  run already-signed fail "already has 1 signature" --cert "$cert" --out out "$t/a.mar" "$t/signed.mar"
  if grep -q '^pk12util' "$case_dir/log"; then
    echo "FAIL  already-signed: the key was imported before the MARs were checked"
    fails=$((fails + 1))
  fi
  run old-format fail "no signature block" --cert "$cert" --out out "$t/old.mar"
  run not-a-mar fail "not a MAR" --cert "$cert" --out out "$t/text.mar"
  run missing-mar fail "no such file" --cert "$cert" --out out "$t/none.mar"
  run no-mars fail "usage" --cert "$cert" --out out
  run no-out fail "usage" --cert "$cert" "$t/a.mar"
  run no-cert fail "no certificate at" --cert "$t/none.der" --out out "$t/a.mar"
  run same-name fail "two MARs named a.mar" --cert "$cert" --out out "$t/a.mar" "$t/a.mar"
  mkdir -p "$t/case-exists/out"
  cp "$t/a.mar" "$t/case-exists/out/a.mar"
  run exists fail "out/a.mar already exists" --cert "$cert" --out out "$t/a.mar"
  ENV+=(STUB_NICK=someone-else)
  run wrong-nickname fail "holds no key named $nick" --cert "$cert" --out out "$t/a.mar"
  ENV=(GLYPH_MAR_SIGNING_P12="$P12_B64" GLYPH_MAR_SIGNING_P12_PASSWORD=pass-SECRET STUB_SIGN=fail)
  run sign-fails fail "signmar could not sign" --cert "$cert" --out out "$t/a.mar"
  ENV=(GLYPH_MAR_SIGNING_P12="$P12_B64" GLYPH_MAR_SIGNING_P12_PASSWORD=pass-SECRET STUB_SIGN=none)
  run sign-unsigned fail "has 0 signature(s) after signing" --cert "$cert" --out out "$t/a.mar"
  ENV=(GLYPH_MAR_SIGNING_P12="$P12_B64" GLYPH_MAR_SIGNING_P12_PASSWORD=pass-SECRET STUB_VERIFY=fail)
  run verify-fails fail "does not verify with" --cert "$cert" --out out "$t/a.mar" "$t/b.mar"

  if ((fails)); then
    echo "sign-mars.sh selftest FAILED: $fails"
    return 1
  fi
  echo "sign-mars.sh selftest passed"
}

if [[ "${1:-}" == selftest ]]; then
  selftest
  exit
fi

usage="usage: scripts/release/sign-mars.sh [--cert DER] --out DIR MAR..."
cert="$root/keys/update/release_primary.der"
out=""
while (($#)); do
  case "$1" in
    --cert) cert="${2:?$usage}"; shift 2 ;;
    --out) out="${2:?$usage}"; shift 2 ;;
    --) shift; break ;;
    -*) die "unknown option $1; $usage" ;;
    *) break ;;
  esac
done
[[ -n "$out" ]] && (($#)) || die "$usage"

# Everything that can be checked without the key is checked first.
for v in GLYPH_MAR_SIGNING_P12 GLYPH_MAR_SIGNING_P12_PASSWORD; do
  [[ -n "${!v:-}" ]] || die "$v is not set"
done
[[ -f "$cert" ]] || die "no certificate at $cert"
signmar="${SIGNMAR:-signmar}"
for tool in "$signmar" certutil pk12util base64 od; do
  command -v "$tool" > /dev/null || die "$tool not found"
done
[[ -d "$out" ]] || die "--out $out is not a folder"
names=" "
for mar in "$@"; do
  name="$(basename "$mar")"
  count="$(signature_count "$mar")" || die "$mar: $count"
  ((count == 0)) || die "$mar already has $count signature(s); sign only unsigned MARs"
  [[ "$names" != *" $name "* ]] || die "two MARs named $name"
  names+="$name "
  [[ ! -e "$out/$name" ]] || die "$out/$name already exists"
done

umask 077
tmp="$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/glyph-sign.XXXXXX")"
wipe() {
  if command -v shred > /dev/null; then
    find "$tmp" -type f -exec shred -u {} + 2> /dev/null || true
  fi
  rm -rf "$tmp"
}
trap wipe EXIT
trap 'exit 1' INT TERM HUP

# The key, as docs/keys.md shows: printf is a shell builtin, so neither value
# appears in a process's arguments. Then the variables are dropped, so no
# program started below can read them.
printf '%s' "$GLYPH_MAR_SIGNING_P12" | base64 -d > "$tmp/key.p12" || die "GLYPH_MAR_SIGNING_P12 is not base64"
printf '%s' "$GLYPH_MAR_SIGNING_P12_PASSWORD" > "$tmp/p12.pass"
unset GLYPH_MAR_SIGNING_P12 GLYPH_MAR_SIGNING_P12_PASSWORD
mkdir "$tmp/sign" "$tmp/verify" "$tmp/signed"
certutil -N -d "$tmp/sign" --empty-password
pk12util -i "$tmp/key.p12" -d "$tmp/sign" -w "$tmp/p12.pass" > /dev/null || die "pk12util could not import the key"
rm -f "$tmp/key.p12" "$tmp/p12.pass"
certutil -L -d "$tmp/sign" -n "$nick" > /dev/null 2>&1 || die "the PKCS#12 holds no key named $nick"

# A second database holding only the public certificate, so a signature is
# checked against what the updater trusts, not against the key's own copy
# (docs/spikes/updater.md, section 2.5).
certutil -N -d "$tmp/verify" --empty-password
certutil -A -d "$tmp/verify" -n "$nick" -t ",," -i "$cert" || die "certutil could not read $cert"

for mar in "$@"; do
  name="$(basename "$mar")"
  "$signmar" -d "$tmp/sign" -n "$nick" -s "$mar" "$tmp/signed/$name" || die "signmar could not sign $mar"
  count="$(signature_count "$tmp/signed/$name")" || die "signed $name: $count"
  ((count == 1)) || die "$name has $count signature(s) after signing, not 1"
  "$signmar" -d "$tmp/verify" -n "$nick" -v "$tmp/signed/$name" || die "$name does not verify with $cert"
  echo "signed and verified: $name"
done

for mar in "$@"; do
  name="$(basename "$mar")"
  cp "$tmp/signed/$name" "$out/$name"
done
echo "signed and verified $# MAR(s) with $nick against $cert"

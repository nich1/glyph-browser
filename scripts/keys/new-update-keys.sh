#!/usr/bin/env bash
# Make Glyph's two update-signing keys. The OWNER runs this in their own
# terminal (Git Bash on Windows, or any Linux or macOS shell). Never run it
# through an AI agent: the agent would be the one holding the private keys.
# docs/keys.md says where the keys live and how rotation works.
#
#   scripts/keys/new-update-keys.sh            make the keys for real
#   scripts/keys/new-update-keys.sh --dry-run  rehearse: throwaway keys, no
#                                              upload, nothing written to the
#                                              repository
#   scripts/keys/new-update-keys.sh --rotate   explain rotation, then stop
#
# What it does (docs/spikes/updater.md, sections 2.1 to 2.4 and 5):
#   1. checks its tools: openssl and base64, and gh for the upload;
#   2. makes two RSA-4096 keys with self-signed SHA-384 certificates in a
#      fresh temporary folder only you can read:
#        glyph-mar-1, the signing key (the updater's primary slot), used by CI;
#        glyph-mar-2, the recovery key (the secondary slot), never near CI;
#      each private key is a passphrase-encrypted PEM, and the signing key is
#      also packed as a PKCS#12 file (same passphrase) for CI to import into
#      an NSS database with pk12util;
#   3. writes the six public certificates the Firefox updater compiles in
#      (toolkit/mozapps/update/updater/moz.build, lines 110-131 in 161.0.1)
#      to keys/update/: the primary slots get glyph-mar-1, the secondary
#      slots glyph-mar-2;
#   4. uploads the signing key through stdin, never on a command line or the
#      screen, as secrets of the GitHub environments `release` and `nightly`
#      (docs/release.md, section 4), never as repository secrets, which any
#      workflow on any branch could read:
#        GLYPH_MAR_SIGNING_P12           base64 of glyph-mar-1.p12
#        GLYPH_MAR_SIGNING_P12_PASSWORD  its passphrase
#      it refuses to start while either secret still exists at repository
#      level (gh secret list, names only);
#   5. waits while you attach the private files to Vaultwarden;
#   6. overwrites and deletes the temporary folder.
# It never prints private material.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$root"

# The six non-test certificate files of toolkit/mozapps/update/updater/.
primary_slots=(release_primary.der nightly_aurora_level3_primary.der dep1.der)
secondary_slots=(release_secondary.der nightly_aurora_level3_secondary.der dep2.der)
out_dir="keys/update"
secret_p12="GLYPH_MAR_SIGNING_P12"
secret_pass="GLYPH_MAR_SIGNING_P12_PASSWORD"
# The only places the signing secrets go: the environments of the two signing
# jobs (release.yml and nightly.yml), never the repository level.
secret_envs=(release nightly)
signing="glyph-mar-1"
recovery="glyph-mar-2"

say() { printf '%s\n' "$*"; }
die() { printf 'new-update-keys.sh: %s\n' "$*" >&2; exit 1; }

usage() { sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; }

dry_run=0
rotate=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) dry_run=1 ;;
    --rotate) rotate=1 ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; die "unknown option: $arg" ;;
  esac
done

explain_rotation() {
  cat <<'EOF'
Rotation is not automatic, and this script does not do it.

The installed updater checks each update against the two certificates it was
built with, and an update carries exactly one signature
(docs/spikes/updater.md, section 2.1). So a new key has to be trusted by a
release before any update is signed with it:

  1. Make the new key (call it C) by hand, the way this script does, and keep
     it in Vaultwarden. Ship release N with the current signing key A in the
     primary slots and C in the secondary slots, still signed with A.
  2. Once most users run N or later, ship release M with C primary and the
     recovery key B secondary, still signed with A.
  3. Point the CI secrets (environments release and nightly) at C and sign every release after M with C.

If A leaked, shorten this to one release signed with A that trusts only C and
B, and ship it fast. docs/keys.md has the details.
EOF
}

if ((rotate)); then
  explain_rotation
  exit 0
fi

shopt -s nullglob
existing=("$out_dir"/*.der)
shopt -u nullglob
if ((${#existing[@]})); then
  die "$out_dir/ already holds certificates (${existing[*]}). Making new keys
would lock out every installed copy. To change keys, run with --rotate to
read how rotation works."
fi

# A real run needs a person at a terminal: no agent, script or CI job has one.
if ((!dry_run)) && { [[ ! -t 0 ]] || [[ ! -t 1 ]]; }; then
  die "run this yourself, in your own terminal. It refuses to run without one,
so an AI agent or a CI job cannot make the keys. (--dry-run needs no terminal.)"
fi

# 1. Tools.
missing=()
need() { command -v "$1" > /dev/null 2>&1 || missing+=("$1: $2"); }
need openssl "comes with Git for Windows (Git Bash); on Linux: sudo apt install openssl; on macOS: brew install openssl@3"
need base64 "comes with Git for Windows (Git Bash) and coreutils"
if ((!dry_run)); then
  need gh "winget install --id GitHub.cli, or https://cli.github.com; then run: gh auth login"
fi
if ((${#missing[@]})); then
  say "Missing tools:"
  for m in "${missing[@]}"; do say "  $m"; done
  exit 1
fi
openssl_major="$(openssl version | awk '{print $2}' | cut -d. -f1)"
[[ "$openssl_major" =~ ^[0-9]+$ ]] && ((openssl_major >= 3)) \
  || die "openssl 3 or later is needed, found: $(openssl version)"

repo=""
if ((!dry_run)); then
  gh auth status > /dev/null 2>&1 || die "gh is not signed in: run gh auth login"
  repo="$(gh repo view --json nameWithOwner -q .nameWithOwner)" \
    || die "gh cannot tell which GitHub repository this is"
  # The signing secrets belong in the release and nightly environments only.
  # A repository-level copy would reach every workflow on every branch, so
  # refuse before any key is made. gh lists names only, never values.
  repo_secrets="$(gh secret list --repo "$repo" --json name --jq '.[].name')" \
    || die "could not list the repository-level secrets of $repo"
  for s in "$secret_p12" "$secret_pass"; do
    if grep -qxF "$s" <<<"$repo_secrets"; then
      die "$repo still has $s as a repository-level secret. Delete it first
(gh secret delete $s --repo $repo); the script sets it only in the
environments ${secret_envs[*]}."
    fi
  done
fi

# 2. A fresh folder only this user can read. Every file below is created
#    inside it, by relative name (Git Bash would rewrite /CN=... and absolute
#    paths it hands to the native openssl).
umask 077
export MSYS2_ARG_CONV_EXCL='*'   # keep Git Bash from rewriting /CN=... and /grant:r
if ((dry_run)); then
  work="$(mktemp -d "${TMPDIR:-/tmp}/glyph-update-keys-dryrun.XXXXXXXX")"
else
  work="$(mktemp -d "${TMPDIR:-/tmp}/glyph-update-keys.XXXXXXXX")"
fi
chmod 700 "$work"
# On Windows, chmod does not change who can read the folder: also strip
# inherited permissions so only the current user has access.
if command -v icacls > /dev/null 2>&1 && command -v cygpath > /dev/null 2>&1; then
  icacls "$(cygpath -w "$work")" /inheritance:r /grant:r "${USERNAME:-$(whoami)}:(OI)(CI)F" > /dev/null \
    || die "could not restrict the permissions of $work"
fi

written=()   # certificates written to the repository, removed on failure
finished=0
wipe() {
  local f
  [[ -d "$work" ]] || return 0
  # Overwrite each file before deleting it. On SSDs and journalled file
  # systems this is best effort: the old blocks may survive elsewhere.
  while IFS= read -r -d '' f; do
    if command -v shred > /dev/null 2>&1; then
      shred -u -n 1 "$f" 2> /dev/null || rm -f "$f"
    else
      dd if=/dev/urandom of="$f" bs=1024 count=$(( ($(wc -c < "$f") + 1023) / 1024 )) conv=notrunc 2> /dev/null || true
      rm -f "$f"
    fi
  done < <(find "$work" -type f -print0)
  rm -rf "$work"
}
on_exit() {
  local status=$?
  wipe
  if ((!finished)); then
    if ((${#written[@]})); then
      rm -f "${written[@]}"
      say "Stopped before the end: removed the certificates it had written."
      if ((!dry_run)); then
        say "The release or nightly environment may already hold the discarded signing key. Run the"
        say "script again; it replaces them."
      fi
    fi
    say "The temporary folder was overwritten and deleted. No key was kept."
  fi
  exit "$status"
}
trap on_exit EXIT
trap 'exit 130' INT TERM HUP

cd "$work"

# make_key NAME "COMMON NAME": NAME.key.pem (encrypted), NAME.crt.pem,
# NAME.der and NAME.pass.txt. The passphrase reaches openssl only through
# the environment, never the command line.
make_key() {
  local name="$1" cn="$2"
  GLYPH_KEY_PASS="$(openssl rand -hex 32)"
  export GLYPH_KEY_PASS
  printf '%s' "$GLYPH_KEY_PASS" > "$name.pass.txt"
  say "Making $name (RSA-4096; this takes a few seconds)"
  openssl genpkey -quiet -algorithm RSA -pkeyopt rsa_keygen_bits:4096 \
    -aes-256-cbc -pass env:GLYPH_KEY_PASS -out "$name.key.pem"
  # Self-signed; the updater ignores the dates and the issuer, only the
  # public key counts (docs/spikes/updater.md, section 2.1).
  openssl req -new -x509 -key "$name.key.pem" -passin env:GLYPH_KEY_PASS \
    -sha384 -days 36500 -subj "/CN=$cn" -out "$name.crt.pem"
  openssl x509 -in "$name.crt.pem" -outform DER -out "$name.der"
  # Checks: encrypted at rest, 4096 bits, SHA-384, and the certificate
  # holds this key's public half.
  grep -q 'ENCRYPTED PRIVATE KEY' "$name.key.pem" || die "$name.key.pem is not encrypted"
  openssl x509 -inform DER -in "$name.der" -noout -text | grep -q 'Public-Key: (4096 bit)' \
    || die "$name.der is not an RSA-4096 certificate"
  openssl x509 -inform DER -in "$name.der" -noout -text | grep -q 'sha384WithRSAEncryption' \
    || die "$name.der is not signed with SHA-384"
  local from_cert from_key
  from_cert="$(openssl x509 -inform DER -in "$name.der" -noout -pubkey | openssl sha256 -r)"
  from_key="$(openssl pkey -in "$name.key.pem" -passin env:GLYPH_KEY_PASS -pubout | openssl sha256 -r)"
  [[ "$from_cert" == "$from_key" ]] || die "$name.der does not match $name.key.pem"
}

make_key "$signing" "Glyph MAR signing key 1"
# The signing key also as PKCS#12, for pk12util on the CI signer.
openssl pkcs12 -export -inkey "$signing.key.pem" -passin env:GLYPH_KEY_PASS \
  -in "$signing.crt.pem" -name "$signing" -passout env:GLYPH_KEY_PASS \
  -keypbe AES-256-CBC -certpbe AES-256-CBC -macalg sha256 -out "$signing.p12"
openssl pkcs12 -in "$signing.p12" -passin env:GLYPH_KEY_PASS -noout \
  || die "$signing.p12 does not open with its passphrase"
base64 < "$signing.p12" | tr -d '\r\n' > "$signing.p12.b64"
cp "$signing.pass.txt" "$signing.p12.pass.txt"
make_key "$recovery" "Glyph MAR recovery key 2"
unset GLYPH_KEY_PASS

# 3. Public certificates into the repository (a dry run keeps them in the
#    temporary folder, which is deleted at the end).
if ((dry_run)); then
  dest="$work/preview-keys-update"
else
  dest="$root/$out_dir"
fi
mkdir -p "$dest"
for slot in "${primary_slots[@]}"; do
  cp "$signing.der" "$dest/$slot"; written+=("$dest/$slot")
done
for slot in "${secondary_slots[@]}"; do
  cp "$recovery.der" "$dest/$slot"; written+=("$dest/$slot")
done
chmod 644 "${written[@]}"
say ""
say "Public certificates (SHA-256 fingerprints, safe to share):"
for name in "$signing" "$recovery"; do
  say "  $name  $(openssl x509 -inform DER -in "$name.der" -noout -fingerprint -sha256 | cut -d= -f2)"
done
if ((dry_run)); then
  say "Dry run: the six .der files went to the temporary folder, not to $out_dir/:"
else
  say "Wrote to $out_dir/:"
fi
for f in "${written[@]}"; do say "  $(basename "$f")  ($(wc -c < "$f" | tr -d ' ') bytes)"; done

# 4. Upload the signing key. gh reads each value from stdin.
say ""
if ((dry_run)); then
  say "Dry run: NOT uploading. A real run would set $secret_p12 and $secret_pass"
  say "in the GitHub environments ${secret_envs[*]} with gh secret set --env <environment>."
else
  for env in "${secret_envs[@]}"; do
    say "Uploading the signing key to the $env environment of $repo"
    gh secret set "$secret_p12" --env "$env" --repo "$repo" < "$signing.p12.b64" \
      || die "could not set $secret_p12 in the $env environment. Create the environments release and nightly first (docs/release.md, section 5, step 6), then run the script again."
    gh secret set "$secret_pass" --env "$env" --repo "$repo" < "$signing.p12.pass.txt" \
      || die "could not set $secret_pass in the $env environment. Run the script again."
  done
fi

# 5. Offline copies, in Vaultwarden only.
if command -v cygpath > /dev/null 2>&1; then shown="$(cygpath -w "$work")"; else shown="$work"; fi
cat <<EOF

Now put the private files in Vaultwarden. They are in:
  $shown

Make two items (Vaultwarden encrypts attachments before they leave your
browser). Attach the files; do not paste key text into notes.

  Item "Glyph update signing key (glyph-mar-1)"
    attach  glyph-mar-1.key.pem   the private key, encrypted with the passphrase
    attach  glyph-mar-1.p12       the same key as uploaded to CI
    attach  glyph-mar-1.pass.txt  the passphrase of both
            (you may also copy it into the item's password field)

  Item "Glyph update recovery key (glyph-mar-2)"
    attach  glyph-mar-2.key.pem   the private key, encrypted with the passphrase
    attach  glyph-mar-2.pass.txt  its passphrase

The recovery key exists only in Vaultwarden: if it is lost there, it is gone.
Open both items once more to check the attachments download.
EOF
if ((dry_run)); then
  say ""
  say "Dry run: these are throwaway keys. Do not store them."
elif command -v explorer.exe > /dev/null 2>&1; then
  explorer.exe "$shown" || true
fi
say ""
say "Press Enter when both items are saved (Ctrl+C discards everything)."
IFS= read -r _ || true

# 6. Clean up (the EXIT trap overwrites and deletes the folder).
finished=1
wipe
say "The temporary folder was overwritten and deleted."
say ""
if ((dry_run)); then
  say "Dry run complete. Nothing was uploaded and the repository is unchanged."
else
  cat <<EOF
Next steps:
  1. git switch -c chore/update-keys
     git add keys/update/*.der
     git commit -m "chore: Glyph's update-signing certificates"
     git push -u origin chore/update-keys, then open a pull request.
  2. Record the two fingerprints above in docs/keys.md in that pull request.
  3. Check the secrets exist in both environments (names only, values are
     never shown):
     gh secret list --env release
     gh secret list --env nightly
     (The script refused to start while a repository-level copy existed.)
EOF
fi

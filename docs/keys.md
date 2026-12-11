# Update-signing keys

Glyph's updater installs only updates signed with Glyph's key
([DECISIONS.md](DECISIONS.md), Updates; the recipe is
[spikes/updater.md](spikes/updater.md), sections 2 and 5). This page says
where the keys live, how to make them, and what to do when one must change.

## The keys

| Key | Updater slot | Private key lives in | Public certificate |
|---|---|---|---|
| `glyph-mar-1`, the signing key | primary | secrets of the GitHub environments `release` and `nightly`, and the owner's Vaultwarden | `keys/update/release_primary.der`, `nightly_aurora_level3_primary.der`, `dep1.der` |
| `glyph-mar-2`, the recovery key | secondary | the owner's Vaultwarden only; never near CI | `keys/update/release_secondary.der`, `nightly_aurora_level3_secondary.der`, `dep2.der` |

Both are RSA-4096 with self-signed SHA-384 certificates. The six file names
are the certificates Firefox 161.0.1 compiles into its updater
(`toolkit/mozapps/update/updater/moz.build`, lines 110-131); every slot gets a
Glyph key, so no channel can fall back to a Mozilla key.

Offline copies exist **only in the owner's Vaultwarden**. No private key, PKCS#12
bundle or NSS database is ever committed: `scripts/check.sh` ("no private key material",
`scripts/key-guard.py`) fails if one is. AI agents must never read them, and
three things stand in the way. The real guard is that private keys only ever
exist in the owner's terminal session and in Vaultwarden: the script refuses
to run without a terminal. On top of that, `.claude/settings.json` denies
Claude Code's own file tools on key files, and the commands `bw get`,
`bw list` and `gh secret`. Those deny rules do not stop every path (a script
or a recursive `grep` run through the shell can still read a file), so they
are a backstop, not the guarantee.

Fingerprints (SHA-256 of each certificate), made 2026-12-07:

| Key | SHA-256 fingerprint |
|---|---|
| `glyph-mar-1` (signing) | `6B:FA:41:B5:59:50:28:1F:97:55:F6:C1:DE:6C:0A:0C:D9:E6:FA:39:72:8C:AF:2A:4F:5F:81:90:23:4F:DA:59` |
| `glyph-mar-2` (recovery) | `D5:BC:DD:47:41:7D:E2:60:B7:6D:4B:11:0E:53:EF:D6:96:B2:7B:0E:D9:F4:AB:40:CD:00:A9:0D:62:BF:38:1F` |

Check one with `openssl x509 -inform DER -in keys/update/release_primary.der -noout -fingerprint -sha256`.

## What CI gets

Two secrets, set by the key script through stdin in each of the GitHub
environments `release` and `nightly` (`gh secret set --env`), never as
repository secrets, which any workflow on any branch could read
([release.md](release.md), section 4):

| Secret | Value |
|---|---|
| `GLYPH_MAR_SIGNING_P12` | base64 of `glyph-mar-1.p12`: the signing key and its certificate, nickname `glyph-mar-1`, encrypted with the passphrase below |
| `GLYPH_MAR_SIGNING_P12_PASSWORD` | that passphrase |

The signing job turns them into an NSS database for `signmar`
([spikes/updater.md](spikes/updater.md), section 2.4), without putting the
passphrase on a command line:

```sh
printf '%s' "$GLYPH_MAR_SIGNING_P12" | base64 -d > glyph-mar-1.p12
printf '%s' "$GLYPH_MAR_SIGNING_P12_PASSWORD" > p12.pass
mkdir nssdb && certutil -N -d nssdb --empty-password
pk12util -i glyph-mar-1.p12 -d nssdb -w p12.pass
rm -f glyph-mar-1.p12 p12.pass
signmar -d nssdb -n glyph-mar-1 -s unsigned.mar signed.mar
signmar -d nssdb -n glyph-mar-1 -v signed.mar
```

`scripts/release/sign-mars.sh` does exactly this, in a private temporary
folder it deletes on every exit, and verifies each signature against
`keys/update/release_primary.der` rather than the key's own copy. It refuses
a MAR that already has a signature. The updater proof
(`.github/workflows/updater-proof.yml`) runs it with a TEST key.

Only the signing jobs read the secrets: `release.yml`'s, in the `release`
environment, which waits for the owner's approval, and `nightly.yml`'s, in the
`nightly` environment. Each environment gives its secrets only to jobs on the
refs it allows ([release.md](release.md), section 4).

## Making the keys

The owner runs the script in their own terminal, never through an AI agent.
On Windows, use Git Bash in the repository:

```sh
scripts/keys/new-update-keys.sh --dry-run   # rehearsal: throwaway keys, no upload
scripts/keys/new-update-keys.sh             # the real thing
```

It needs `openssl` 3 and `base64` (both come with Git for Windows) and `gh`,
signed in (`winget install --id GitHub.cli`, then `gh auth login`). It makes
both keys in a new temporary folder only you can read, writes the six
certificates to `keys/update/`, uploads the two secrets to the `release`
and `nightly` environments (create both first, [release.md](release.md),
section 5, step 6), then waits while you
attach the private files to two Vaultwarden items, which it names. When you
press Enter it overwrites and deletes the folder. It refuses to run without a
terminal, refuses if `keys/update/` already holds certificates, and refuses
while either signing secret still exists at repository level (it lists
names only, with `gh secret list --json name`). Then
commit `keys/update/*.der` and add the two fingerprints it printed to this
page, in one pull request.

## Rotation

An update carries one signature, and the *installed* updater checks it
against the two certificates it was built with
([spikes/updater.md](spikes/updater.md), sections 1.1 and 2.1). So a new key
must be trusted by a release before anything is signed with it. To move from
signing key A to a new key C, with recovery key B:

1. Make C by hand the way the script does, and store it in Vaultwarden.
   Release N carries A as primary and C as secondary, signed with A.
2. Once most users run N or later, release M carries C as primary and B as
   secondary, still signed with A.
3. Replace the two secrets with C, and sign every release after M with C.

A copy older than N when signing switches fails its update check and asks
the user to download Glyph again. `scripts/keys/new-update-keys.sh --rotate`
prints these steps and stops; it never makes a rotation key itself.

## If a key leaks or is lost

- **Signing key leaked** (a secret exposed, a log, a stolen Vaultwarden
  export): an attacker still needs control of the update feed or of TLS to
  it. Make a new signing key C at once. Ship one release, signed with A, that
  carries C as primary and B as secondary, then replace the secrets with C.
  Installed copies trust A until they take that release, so ship it fast and
  say why in its notes.
- **Recovery key leaked:** make a new recovery key D and ship a release
  signed with A that carries A as primary and D as secondary.
- **Signing key lost:** sign the next release with B, taken from Vaultwarden
  by the owner on their own machine. That release carries a new signing key
  as primary and B as secondary.
- **Both lost:** installed copies can never update automatically again. Users
  must reinstall from a download, and the README and release notes say so
  ([spikes/updater.md](spikes/updater.md), section 5).

After any of these, check `gh secret list --env release` and
`gh secret list --env nightly` show the secrets updated, and
record what happened in the release notes.

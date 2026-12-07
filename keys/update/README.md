# Glyph's update signing certificates

The public certificates Glyph's updater trusts. They are compiled into the
`updater` program, which refuses any update (a MAR file) not signed by the
private key of one of them. Only public certificates belong here: private
keys never enter the repository (`.gitignore` refuses the usual key files).

| File | Slot | Key |
|---|---|---|
| `primary.der` | Primary | The signing key. CI signs releases with it. |
| `secondary.der` | Secondary | The offline recovery key. Signs only if the signing key is lost. |

Both are X.509 certificates in DER form, each for its own RSA key of 4096
bits: the updater verifies RSA PKCS#1 v1.5 signatures with SHA-384
(`docs/spikes/updater.md`, section 2.1). The certificate's dates and issuer
don't matter, only its key. The owner makes them; see
`docs/spikes/updater.md`, section 2.3.

## The gate

**While this folder holds neither file, Glyph builds without the updater**
(`--disable-updater`), as it always has. `scripts/updater.sh`, run by
`scripts/apply.sh`, decides and says so in the build log:

| This folder holds | Build |
|---|---|
| Neither file | No updater. Nothing trusts a key that does not exist yet. |
| Both files, each a valid 4096-bit RSA certificate, different keys, neither one of Mozilla's | The updater, trusting only these two keys |
| Anything else (one file, a PEM file, a short key, the same key twice) | `apply.sh` stops with the reason |

With both files, `scripts/updater.sh` copies them over all six of Firefox's
non-test certificates in `toolkit/mozapps/update/updater/` (primary over
`release_primary.der`, `nightly_aurora_level3_primary.der` and `dep1.der`;
secondary over the three others), so no Glyph build trusts a Mozilla key
whatever its channel. `build/mozconfig` then turns the updater on.

CI's updater proof (`.github/workflows/updater-proof.yml`) puts throwaway
test certificates here in its own checkout to open the gate; they are never
committed.

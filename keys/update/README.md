# Glyph's update signing certificates

The public certificates Glyph's updater trusts. They are compiled into the
`updater` program, which refuses any update (a MAR file) not signed by the
private key of one of them. Only public certificates belong here: private
keys never enter the repository (`.gitignore` refuses the usual key files).

| Files | Slot | Key |
|---|---|---|
| `release_primary.der`, `nightly_aurora_level3_primary.der`, `dep1.der` | Primary | The signing key. CI signs releases with it. |
| `release_secondary.der`, `nightly_aurora_level3_secondary.der`, `dep2.der` | Secondary | The offline recovery key. Signs only if the signing key is lost. |

The names are those of Firefox's six non-test updater certificates in
`toolkit/mozapps/update/updater/`. The three primary files are one
certificate, and so are the three secondary files.

Both are X.509 certificates in DER form, each for its own RSA key of 4096
bits: the updater verifies RSA PKCS#1 v1.5 signatures with SHA-384
(`docs/spikes/updater.md`, section 2.1). The certificate's dates and issuer
don't matter, only its key. The owner makes them with
`scripts/keys/new-update-keys.sh` (`docs/keys.md`).

## The gate

**While this folder holds none of the six, Glyph builds without the updater**
(`--disable-updater`), as it always has. `scripts/updater.sh`, run by
`scripts/apply.sh`, decides and says so in the build log:

| This folder holds | Build |
|---|---|
| None of the six | No updater. Nothing trusts a key that does not exist yet. |
| All six, each a valid 4096-bit RSA certificate, the primary files identical, the secondary files identical, two different keys, neither one of Mozilla's | The updater, trusting only these two keys |
| Anything else (some files missing, slots that differ, a PEM file, a short key, the same key in both) | `apply.sh` stops with the reason |
| A certificate whose subject contains `TEST` | `apply.sh` stops, unless `GLYPH_ALLOW_TEST_KEYS=1`, which only `.github/workflows/updater-proof.yml` sets |

With all six, `scripts/updater.sh` copies each over its namesake in
`toolkit/mozapps/update/updater/`, so no Glyph build trusts a Mozilla key
whatever its channel. `build/mozconfig` then turns the updater on.

CI's updater proof (`.github/workflows/updater-proof.yml`) puts throwaway
test certificates here in its own checkout to open the gate; they are never
committed.

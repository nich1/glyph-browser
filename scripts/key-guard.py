#!/usr/bin/env python3
"""Refuse private key material in the repository.

    scripts/key-guard.py check      every file git would commit is clean
    scripts/key-guard.py selftest   each rule rejects the input it should,
                                    and removing any one raise fails the selftest

Glyph's update-signing keys live only in a GitHub Actions secret and the
owner's Vaultwarden (docs/keys.md). The repository holds public material
only: public OpenPGP keys (keys/*.asc: Mozilla's, LibreWolf's) and Glyph's update certificates
(keys/update/*.der). A file fails when it looks like any of:

- a PEM or OpenSSH private key ("-----BEGIN ... PRIVATE KEY-----"), a PGP
  private key block, or a PuTTY key file, anywhere in the file;
- a private key in DER form (PKCS#1, PKCS#8 or SEC 1), whatever its name;
- a PKCS#12 bundle: a .p12 or .pfx name, PKCS#12 bytes under any name, or a
  file that is only the base64 of PKCS#12 bytes (a GitHub secret's value);
- an NSS database (cert8.db, cert9.db, key3.db, key4.db, secmod.db), or any
  SQLite file under keys/;
- any file under keys/ over 64 KiB (keys/mozilla-software-releases.asc is
  about 31 KB; a certificate is under 2 KB).

The files checked are the ones scripts/check.sh checks: tracked plus
untracked, minus what .gitignore excludes. Exits 1 on any finding.
"""

import base64
import binascii
import os
import re
import subprocess
import sys

KEYS_SIZE_LIMIT = 64 * 1024
PEM_PRIVATE = re.compile(rb"-{5}\s*BEGIN\s+(?:[A-Z0-9]+\s+)*PRIVATE\s+KEY(?:\s+BLOCK)?\s*-{5}", re.I)
PUTTY_PRIVATE = re.compile(rb"PuTTY-User-Key-File-\d+:")
NSS_DB_NAMES = {"cert8.db", "cert9.db", "key3.db", "key4.db", "secmod.db"}
PKCS12_SUFFIXES = (".p12", ".pfx")
SQLITE_MAGIC = b"SQLite format 3\x00"
# OID 1.2.840.113549.1.7.1 (PKCS#7 data), which opens every PKCS#12 AuthSafe.
OID_PKCS7_DATA = bytes.fromhex("06092a864886f70d010701")
BASE64_ONLY = re.compile(rb"[A-Za-z0-9+/=\s]+")


class KeyMaterial(Exception):
    pass


def _der_body(data):
    """Offset of the first element inside a DER SEQUENCE at the start, or None."""
    if len(data) < 4 or data[0] != 0x30:
        return None
    n = data[1]
    if n < 0x80:
        return 2
    count = n & 0x7F
    if count == 0 or count > 4 or len(data) < 2 + count:
        return None
    return 2 + count


def _is_der_private_key(data):
    at = _der_body(data)
    if at is None:
        return False
    # version INTEGER 0 (PKCS#1, PKCS#8) or 1 (SEC 1 EC key), then an
    # INTEGER (PKCS#1 modulus), SEQUENCE (PKCS#8 algorithm) or OCTET STRING
    # (SEC 1 private value). A certificate's first element is a SEQUENCE.
    head = data[at:at + 4]
    return len(head) == 4 and head[:2] == b"\x02\x01" and head[2] in (0, 1) and head[3] in (0x02, 0x30, 0x04)


def _is_pkcs12(data):
    at = _der_body(data)
    if at is None:
        return False
    # PFX ::= SEQUENCE { version INTEGER (3), authSafe ContentInfo (data) ... }
    return data[at:at + 3] == b"\x02\x01\x03" and OID_PKCS7_DATA in data[at:at + 32]


def _base64_pkcs12(data):
    stripped = data.strip()
    if len(stripped) < 64 or not BASE64_ONLY.fullmatch(stripped):
        return False
    try:
        decoded = base64.b64decode(b"".join(stripped.split()), validate=True)
    except (binascii.Error, ValueError):
        return False
    return _is_pkcs12(decoded)


def classify(path, data):
    """Raise KeyMaterial if the file at repository path `path` (with / separators) looks private."""
    name = path.rsplit("/", 1)[-1].lower()
    in_keys = path.startswith("keys/")
    if PEM_PRIVATE.search(data):
        raise KeyMaterial("holds a PEM private key header (BEGIN ... PRIVATE KEY)")
    if PUTTY_PRIVATE.search(data):
        raise KeyMaterial("is a PuTTY private key file")
    if name.endswith(PKCS12_SUFFIXES):
        raise KeyMaterial("is named like a PKCS#12 bundle (.p12, .pfx)")
    if _is_pkcs12(data):
        raise KeyMaterial("is a PKCS#12 bundle (DER)")
    if _base64_pkcs12(data):
        raise KeyMaterial("is a base64-encoded PKCS#12 bundle")
    if _is_der_private_key(data):
        raise KeyMaterial("is a private key in DER form")
    if name in NSS_DB_NAMES:
        raise KeyMaterial("is named like an NSS database file")
    if in_keys and data.startswith(SQLITE_MAGIC):
        raise KeyMaterial("is an SQLite database under keys/ (an NSS database?)")
    if in_keys and len(data) > KEYS_SIZE_LIMIT:
        raise KeyMaterial(f"is {len(data)} bytes, over the {KEYS_SIZE_LIMIT}-byte limit for keys/")


def repo_files(root):
    out = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=root, check=True, capture_output=True,
    ).stdout
    return [p for p in out.decode("utf-8", "surrogateescape").split("\0") if p]


def check(root):
    findings = []
    for path in repo_files(root):
        full = os.path.join(root, path)
        if not os.path.isfile(full):
            continue
        with open(full, "rb") as f:
            data = f.read()
        try:
            classify(path, data)
        except KeyMaterial as e:
            findings.append(f"{path}: {e}")
    return findings


def _der(*parts):
    body = b"".join(parts)
    return b"\x30\x82" + len(body).to_bytes(2, "big") + body


def selftest():
    """Returns (failures, number of cases)."""
    dash = "-" * 5
    pem = lambda label: f"{dash}BEGIN {label}{dash}\nMIIB\n{dash}END {label}{dash}\n".encode()
    pkcs12 = _der(b"\x02\x01\x03", b"\x30\x80", OID_PKCS7_DATA, b"\xa0\x80" + b"\x00" * 300)
    certificate = _der(_der(b"\xa0\x03\x02\x01\x02", b"\x02\x01\x01" + b"\x00" * 200), b"\x00" * 300)
    # (path, content, the message expected, or None for a clean file)
    cases = [
        ("notes/a.txt", pem("PRIVATE KEY"), "PEM private key"),
        ("a/b/server.pem", pem("RSA PRIVATE KEY"), "PEM private key"),
        ("x.key", pem("ENCRYPTED PRIVATE KEY"), "PEM private key"),
        ("id_ed25519", pem("OPENSSH PRIVATE KEY"), "PEM private key"),
        ("k.asc", pem("PGP PRIVATE KEY BLOCK"), "PEM private key"),
        ("crlf.txt", f"text\r\n{dash}BEGIN  EC   PRIVATE KEY{dash}\r\n".encode(), "PEM private key"),
        ("lower.txt", f"  {dash}begin private key{dash}".encode(), "PEM private key"),
        ("in/doc.md", b"see:\n\n    " + pem("RSA PRIVATE KEY"), "PEM private key"),
        ("k.ppk", b"PuTTY-User-Key-" + b"File-3: ssh-ed25519\n", "PuTTY"),
        ("signing.p12", b"x", "named like a PKCS#12"),
        ("SIGNING.PFX", b"", "named like a PKCS#12"),
        ("renamed.bin", pkcs12, "PKCS#12 bundle (DER)"),
        ("secret.txt", base64.b64encode(pkcs12) + b"\n", "base64-encoded PKCS#12"),
        ("wrapped.txt", base64.encodebytes(pkcs12), "base64-encoded PKCS#12"),
        ("keys/update/release_primary.der", _der(b"\x02\x01\x00\x02\x82\x02\x01\x00" + b"\x01" * 100), "private key in DER"),
        ("k8.der", _der(b"\x02\x01\x00\x30\x0d" + b"\x00" * 100), "private key in DER"),
        ("ec.der", _der(b"\x02\x01\x01\x04\x20" + b"\x00" * 40), "private key in DER"),
        ("nssdb/key4.db", b"x", "NSS database"),
        ("deep/cert9.db", b"x", "NSS database"),
        ("CERT8.DB", b"x", "NSS database"),
        ("secmod.db", b"x", "NSS database"),
        ("keys/update/store.bin", SQLITE_MAGIC + b"\x00" * 100, "SQLite"),
        ("keys/big.asc", b"a" * (KEYS_SIZE_LIMIT + 1), "limit for keys/"),
        # Clean files.
        ("keys/mozilla-software-releases.asc", pem("PGP PUBLIC KEY BLOCK") + b"a" * 30000, None),
        ("keys/update/release_secondary.der", certificate, None),
        ("keys/at-limit.der", b"a" * KEYS_SIZE_LIMIT, None),
        ("docs/keys.md", b"PRIVATE KEY headers, BEGIN RSA PRIVATE KEY, key4.db and *.p12 are refused.\n", None),
        ("scripts/x.sh", b"grep -q 'ENCRYPTED PRIVATE KEY' k.pem\n", None),
        ("big/outside-keys.bin", b"\x00" * (KEYS_SIZE_LIMIT * 2), None),
        ("tests/data.db", SQLITE_MAGIC + b"\x00" * 100, None),
        ("b64.txt", base64.b64encode(b"just some bytes " * 10), None),
        ("img.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 50, None),
        ("cert.pem", pem("CERTIFICATE"), None),
        ("keydb.txt", b"key4.db", None),
    ]
    failures = []
    for path, data, expected in cases:
        try:
            classify(path, data)
            got = None
        except KeyMaterial as e:
            got = str(e)
        if expected is None and got is not None:
            failures.append(f"selftest: {path} is clean but was refused: {got}")
        elif expected is not None and got is None:
            failures.append(f"selftest: {path} should be refused ({expected}) but passed")
        elif expected is not None and expected not in got:
            failures.append(f"selftest: {path} was refused for the wrong rule: {got} (want {expected})")
    return failures, len(cases)


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    if len(sys.argv) == 2 and sys.argv[1] == "selftest":
        sys.path.insert(0, here)
        import winversion
        failures, n = selftest()
        if not failures:
            failures, removed = winversion.guard_mutations(os.path.abspath(__file__), "KeyMaterial")
        for f in failures:
            print(f)
        if not failures:
            print(f"selftest: all {n} cases behave, and removing any of the {removed} raises fails one")
        sys.exit(1 if failures else 0)
    if len(sys.argv) == 2 and sys.argv[1] == "check":
        findings = check(os.path.dirname(here))
        for f in findings:
            print(f)
        sys.exit(1 if findings else 0)
    sys.stderr.write(__doc__.split("\n\n")[1] + "\n")
    sys.exit(2)


if __name__ == "__main__":
    main()

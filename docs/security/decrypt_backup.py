#!/usr/bin/env python3
"""Opens the encrypted secrets of an OptiGate full backup without OptiGate.

    pip install "cryptography>=44"
    python decrypt_backup.py optigate-backup-20261009T120000Z.zip

It asks for the backup's passphrase and prints the secrets as JSON: the
AdGuard API account, the YouTube API key, and the CA certificate with its
private key. Use --out FILE to write them to a file instead (created
readable by you only where the system supports it). The output is as
sensitive as the secrets themselves: delete it when you are done.

The file format is described in docs/security/backup-encryption.md. This
script shares no code with OptiGate on purpose, so it keeps working if an
install is lost; tests/test_secret_envelope.py runs it against a backup the
dashboard made.
"""
from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import json
import os
import sys
import unicodedata
import zipfile

MAGIC = b"OPTIGATE-SECRETS\n"
SECRETS_FILE = "secrets.enc"


def derive_key(passphrase: str, header: dict) -> bytes:
    secret = unicodedata.normalize("NFKC", passphrase).encode("utf-8")
    salt = base64.b64decode(header["salt"])
    if header["kdf"] == "argon2id":
        from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
        return Argon2id(salt=salt, length=32, iterations=header["iterations"], lanes=header["lanes"],
                        memory_cost=header["memory_kib"]).derive(secret)
    if header["kdf"] == "scrypt":
        n, r, p = header["n"], header["r"], header["p"]
        return hashlib.scrypt(secret, salt=salt, n=n, r=r, p=p, maxmem=128 * n * r * 2, dklen=32)
    raise SystemExit(f"Unknown key-derivation function: {header['kdf']!r}")


def decrypt(blob: bytes, passphrase: str) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not blob.startswith(MAGIC):
        raise SystemExit("That is not an OptiGate secrets file.")
    end = blob.index(b"\n", len(MAGIC))
    header_line = blob[len(MAGIC):end + 1]
    header = json.loads(header_line)
    if header.get("v") != 1 or header.get("cipher") != "AES-256-GCM":
        raise SystemExit("These secrets use a newer format than this script knows.")
    body = blob[end + 1:]
    nonce, ciphertext = body[:12], body[12:]
    try:
        return AESGCM(derive_key(passphrase, header)).decrypt(nonce, ciphertext, MAGIC + header_line)
    except InvalidTag:
        raise SystemExit("Wrong passphrase, or the file was changed.") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Decrypt the secrets of an OptiGate full backup.")
    parser.add_argument("backup", help="the backup .zip, or a secrets.enc file taken out of one")
    parser.add_argument("--out", help="write the secrets to this file instead of printing them")
    args = parser.parse_args(argv)

    if zipfile.is_zipfile(args.backup):
        with zipfile.ZipFile(args.backup) as zf:
            if SECRETS_FILE not in zf.namelist():
                raise SystemExit("This backup has no encrypted secrets (it is a configuration-only backup).")
            blob = zf.read(SECRETS_FILE)
    else:
        with open(args.backup, "rb") as f:
            blob = f.read()

    passphrase = os.environ.get("OPTIGATE_BACKUP_PASSPHRASE") or getpass.getpass("Backup passphrase: ")
    text = json.dumps(json.loads(decrypt(blob, passphrase)), indent=2)
    if args.out:
        fd = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print(f"Secrets written to {args.out}. Delete it when you are done.", file=sys.stderr)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

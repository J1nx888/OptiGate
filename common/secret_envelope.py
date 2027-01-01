#!/usr/bin/env python3
"""Passphrase-encrypted envelope for secrets that leave the box (internal #176):
a backup's CA private key, API keys and service passwords.

The file layout, so a backup can be opened without OptiGate
(docs/security/backup-encryption.md has the full description and
docs/security/decrypt_backup.py is a stand-alone reader):

    MAGIC                 b"OPTIGATE-SECRETS\\n"
    header                one line of JSON, then b"\\n"
    nonce                 12 random bytes
    ciphertext + tag      AES-256-GCM

The header names the key-derivation function and its settings and holds the
random salt, so the settings can be raised later and old files still open.
MAGIC and the header line are authenticated as associated data: changing any
of them, or the ciphertext, fails exactly like a wrong passphrase.

The passphrase is normalised (Unicode NFKC) and UTF-8 encoded before key
derivation, so the same passphrase typed on another keyboard or operating
system gives the same key.

Dependencies: `cryptography` (pyca) for AES-256-GCM and Argon2id, the one
documented exception to common/ being standard-library only. It is imported
inside the functions, so importing this module never needs it; every image
has it now (common/stored_secrets.py), but only the dashboard seals and
opens envelopes. scrypt comes from hashlib and is the fallback when the installed
`cryptography` has no Argon2id.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import unicodedata

MAGIC = b"OPTIGATE-SECRETS\n"
VERSION = 1
CIPHER = "AES-256-GCM"
_KEY_BYTES = 32
_SALT_BYTES = 16
_NONCE_BYTES = 12

# RFC 9106's second recommended Argon2id setting: 64 MiB, 3 passes, 4 lanes.
ARGON2ID = {"kdf": "argon2id", "memory_kib": 64 * 1024, "iterations": 3, "lanes": 4}
# About 128 MB and a fraction of a second.
SCRYPT = {"kdf": "scrypt", "n": 2 ** 17, "r": 8, "p": 1}

# The settings come from the file being opened, so they are bounded before
# any memory is allocated: a crafted backup must not be able to make the
# dashboard allocate gigabytes or spin for minutes.
_MAX_MEMORY_KIB = 256 * 1024
_MAX_HEADER_BYTES = 4096


class EnvelopeError(Exception):
    """Not an envelope this code can read (damaged, or a newer format)."""


class WrongPassphrase(EnvelopeError):
    """Decryption failed: the passphrase is wrong, or the file was changed.
    AES-GCM cannot tell the two apart, by design."""


def _passphrase_bytes(passphrase: str) -> bytes:
    return unicodedata.normalize("NFKC", passphrase).encode("utf-8")


def _int(header: dict, name: str, low: int, high: int) -> int:
    value = header.get(name)
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise EnvelopeError(f"unsupported {name} in the secrets header")
    return value


def _derive_key(passphrase: str, salt: bytes, header: dict) -> bytes:
    secret = _passphrase_bytes(passphrase)
    kdf = header.get("kdf")
    if kdf == "argon2id":
        memory = _int(header, "memory_kib", 8 * 1024, _MAX_MEMORY_KIB)
        iterations = _int(header, "iterations", 1, 16)
        lanes = _int(header, "lanes", 1, 16)
        try:
            from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
            return Argon2id(salt=salt, length=_KEY_BYTES, iterations=iterations, lanes=lanes,
                            memory_cost=memory).derive(secret)
        except ImportError as exc:
            raise EnvelopeError("this install cannot read Argon2id-protected secrets") from exc
    if kdf == "scrypt":
        n = _int(header, "n", 2 ** 14, 2 ** 20)
        r = _int(header, "r", 1, 16)
        p = _int(header, "p", 1, 4)
        if n & (n - 1) or 128 * n * r > _MAX_MEMORY_KIB * 1024:
            raise EnvelopeError("unsupported scrypt settings in the secrets header")
        return hashlib.scrypt(secret, salt=salt, n=n, r=r, p=p, maxmem=128 * n * r * 2, dklen=_KEY_BYTES)
    raise EnvelopeError(f"unknown key-derivation function {kdf!r} in the secrets header")


def _argon2id_available() -> bool:
    """False when `cryptography` is too old for Argon2id, or its OpenSSL
    doesn't provide it."""
    try:
        from cryptography.exceptions import UnsupportedAlgorithm
        from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
    except ImportError:
        return False
    try:
        Argon2id(salt=b"\0" * _SALT_BYTES, length=_KEY_BYTES, iterations=1, lanes=1, memory_cost=8)
    except UnsupportedAlgorithm:
        return False
    return True


def seal(plaintext: bytes, passphrase: str, *, kdf: dict | None = None) -> bytes:
    """Encrypts `plaintext` under a key derived from `passphrase`, with a
    fresh salt and nonce every time. `kdf` overrides the key-derivation
    settings (tests use cheap ones)."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if kdf is None:
        kdf = ARGON2ID if _argon2id_available() else SCRYPT
    salt = os.urandom(_SALT_BYTES)
    header = {"v": VERSION, "cipher": CIPHER, **kdf, "salt": base64.b64encode(salt).decode("ascii")}
    header_line = json.dumps(header, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"
    key = _derive_key(passphrase, salt, header)
    nonce = os.urandom(_NONCE_BYTES)
    return MAGIC + header_line + nonce + AESGCM(key).encrypt(nonce, plaintext, MAGIC + header_line)


def open_sealed(blob: bytes, passphrase: str) -> bytes:
    """The plaintext, or WrongPassphrase / EnvelopeError. Nothing is
    returned unless the whole file authenticated."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not blob.startswith(MAGIC):
        raise EnvelopeError("not an OptiGate secrets file")
    end = blob.find(b"\n", len(MAGIC), len(MAGIC) + _MAX_HEADER_BYTES)
    if end < 0:
        raise EnvelopeError("the secrets header is missing or too long")
    header_line = blob[len(MAGIC):end + 1]
    try:
        header = json.loads(header_line)
        if not isinstance(header, dict):
            raise ValueError
        salt = base64.b64decode(header.get("salt", ""), validate=True)
    except (ValueError, TypeError) as exc:
        raise EnvelopeError("the secrets header is damaged") from exc
    if header.get("v") != VERSION or header.get("cipher") != CIPHER:
        raise EnvelopeError("these secrets were written by a newer OptiGate version")
    if len(salt) != _SALT_BYTES:
        raise EnvelopeError("the secrets header is damaged")
    body = blob[end + 1:]
    if len(body) < _NONCE_BYTES + 16:
        raise EnvelopeError("the secrets file is cut short")
    key = _derive_key(passphrase, salt, header)
    try:
        return AESGCM(key).decrypt(body[:_NONCE_BYTES], body[_NONCE_BYTES:], MAGIC + header_line)
    except InvalidTag as exc:
        raise WrongPassphrase("wrong passphrase, or the file was changed") from exc

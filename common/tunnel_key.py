#!/usr/bin/env python3
"""The box's own key pair for protection away from home (internal #214,
the internal design notes).

The private key is a stored secret (common/stored_secrets.py), so it is
encrypted on the box and carried in a backup's encrypted envelope: a box
restored from backup keeps every phone working without a new QR code. The
controller hands it to tunnel-manager as a file (controller/tunnel_key_file.py);
the dashboard needs only the public key, for the QR code.

Keys are Curve25519, written as 32 raw bytes in base64, the tunnel's own
format.
"""
from __future__ import annotations

import base64
import sqlite3

import stored_secrets


class KeyPair:
    """A fresh Curve25519 key pair: the box's own, or a phone's, made on the
    box and shown once."""

    def __init__(self, private_key: str | None = None) -> None:
        self.private_key = private_key or self._generate()
        self.public_key = self._public_from(self.private_key)

    @staticmethod
    def _generate() -> str:
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

        raw = X25519PrivateKey.generate().private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())

        return base64.b64encode(raw).decode("ascii")

    @staticmethod
    def _public_from(private_key: str) -> str:
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

        private = X25519PrivateKey.from_private_bytes(base64.b64decode(private_key))
        raw = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)

        return base64.b64encode(raw).decode("ascii")


class BoxKeyUnreadable(RuntimeError):
    """The box has a key, but it can't be opened: the secrets volume is missing or another one."""

    def __init__(self) -> None:
        super().__init__("the box's stored tunnel key can't be opened")


class BoxKey:
    """The box's key pair, made the first time it is needed. One that can't
    be opened is never replaced on its own: every phone knows the box by it
    and would lose its internet (internal #819)."""

    NAME = "tunnel_box_key"

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def private_key(self) -> str | None:
        return stored_secrets.get_secret(self._conn, self.NAME) or None

    def ensure(self) -> str:
        """The dashboard and the controller may both get here first; only
        the first key is ever stored, so a QR code already issued against
        it keeps working."""
        if not stored_secrets.is_stored(self._conn, self.NAME):
            stored_secrets.set_secret_if_absent(self._conn, self.NAME, KeyPair().private_key)
        if not stored_secrets.is_stored(self._conn, self.NAME):  # stored as nothing, which isn't absent
            self.store(KeyPair())

        key = self.private_key()
        if key is None:
            raise BoxKeyUnreadable()

        return key

    def unreadable(self) -> bool:
        return stored_secrets.is_stored(self._conn, self.NAME) and self.private_key() is None

    def store(self, keys: KeyPair) -> None:
        """Replaces the box's key, for the same one read elsewhere or by a parent's choice."""
        stored_secrets.set_secret(self._conn, self.NAME, keys.private_key)

    def public_key(self) -> str | None:
        key = self.private_key()

        return KeyPair(key).public_key if key is not None else None

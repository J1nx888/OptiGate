"""The parent code for a managed phone (internal #484): a time-based code
(RFC 6238) that opens Parent options in the OptiGate app, with no box
needed at that moment.

The box makes a random secret when the phone enrols and sends it in the
enrolment answer; the phone keeps it in its Keystore. The box keeps it
encrypted like a stored secret (common/stored_secrets.py, internal #176), its
associated data naming the device, so a copied database doesn't expose
it and one phone's value can't be moved onto another.

A parent sees the current code on the device page, at home only and after
typing the admin password again, or adds the secret to an authenticator
app from the QR code shown with it. Each showing goes into Events.

A full backup carries the secret inside its encrypted envelope and a
restore seals it again under the new install's key (common/
parent_secrets.py); a configuration-only backup doesn't, so a box restored
from one can't show the code until the phone is enrolled again.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import sqlite3
import struct
import time
from collections.abc import Callable
from urllib.parse import quote, urlencode

import parent_secrets
import stored_secrets
import system_events
from services.qr_code import QrCode
from services.result import ServiceError


class Totp:
    """RFC 6238 with the authenticator apps' defaults: HMAC-SHA1, six
    digits, 30-second steps."""

    DIGITS = 6
    STEP_SECONDS = 30
    ALGORITHM = "SHA1"

    _TRUNCATE_MASK = 0x0F
    _SIGN_MASK = 0x7FFFFFFF

    def __init__(self, secret: bytes) -> None:
        self._secret = secret

    def code(self, now: float) -> str:
        return self.code_at(self.step(now))

    def code_at(self, step: int) -> str:
        digest = hmac.new(self._secret, struct.pack(">Q", step), hashlib.sha1).digest()
        offset = digest[-1] & self._TRUNCATE_MASK
        value = struct.unpack(">I", digest[offset:offset + 4])[0] & self._SIGN_MASK
        return str(value % 10 ** self.DIGITS).zfill(self.DIGITS)

    @classmethod
    def step(cls, now: float) -> int:
        return int(now) // cls.STEP_SECONDS

    @classmethod
    def seconds_left(cls, now: float) -> int:
        return cls.STEP_SECONDS - int(now) % cls.STEP_SECONDS


class ParentSecret:
    """One phone's secret, stored encrypted in its managed_devices row."""

    BYTES = 20

    def __init__(self, conn: sqlite3.Connection, device_id: int) -> None:
        self._conn = conn
        self._device_id = device_id

    @classmethod
    def random(cls) -> bytes:
        return secrets.token_bytes(cls.BYTES)

    def sealed(self, secret: bytes) -> str:
        """The stored form of `secret`. Raises StoredSecretError when it
        can't be encrypted: the phone then isn't sent one either."""
        return stored_secrets.protect(self._name(), base64.b64encode(secret).decode("ascii"))

    def read(self) -> bytes | None:
        """The secret, or None when the phone has none or it can't be
        opened (key file replaced, value damaged): fail closed."""
        row = self._conn.execute(
            "SELECT parent_secret FROM managed_devices WHERE device_id = ?", (self._device_id,)
        ).fetchone()
        if row is None or not row["parent_secret"]:
            return None
        try:
            return base64.b64decode(stored_secrets.reveal(self._name(), row["parent_secret"]), validate=True)
        except (stored_secrets.StoredSecretError, ValueError):
            return None

    def _name(self) -> str:
        return parent_secrets.setting_name(self._device_id)


class ParentCode:
    """What the device page shows a parent: the current code, how long it
    lasts, and the QR code for an authenticator app."""

    ISSUER = "OptiGate"
    EVENT_SOURCE = "managed_parent_code"

    def __init__(self, conn: sqlite3.Connection, clock: Callable[[], float] | None = None) -> None:
        self._conn = conn
        self._clock = clock or time.time

    def show(self, device_id: int, device_name: str, client_ip: str) -> dict:
        secret = ParentSecret(self._conn, device_id).read()
        if secret is None:
            raise ServiceError(
                "managed.no_parent_code",
                "This phone has no parent code: it was enrolled before parent codes, or the box was restored "
                "from a configuration-only backup. Use its recovery code, or enrol it again.",
                status=409,
            )

        now = self._clock()
        system_events.log_event(
            self._conn, self.EVENT_SOURCE, "info",
            f"The parent code for {device_name} was shown on the dashboard (from {client_ip}).",
        )
        return {
            "code": Totp(secret).code(now),
            "seconds_left": Totp.seconds_left(now),
            "authenticator_qr": QrCode(self._uri(secret, device_name)).data_uri(),
        }

    def refused(self, device_name: str, client_ip: str) -> None:
        system_events.log_event(
            self._conn, self.EVENT_SOURCE, "info",
            f"Showing the parent code for {device_name} was refused: wrong admin password (from {client_ip}).",
        )

    def _uri(self, secret: bytes, device_name: str) -> str:
        label = quote(f"{self.ISSUER}:{device_name}", safe="")
        query = urlencode({
            "secret": base64.b32encode(secret).decode("ascii").rstrip("="),
            "issuer": self.ISSUER,
            "algorithm": Totp.ALGORITHM,
            "digits": Totp.DIGITS,
            "period": Totp.STEP_SECONDS,
        })
        return f"otpauth://totp/{label}?{query}"

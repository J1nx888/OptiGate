"""The managed phones' parent-code secrets (internal #484) in a backup.

Each phone's secret is stored encrypted in its managed_devices row under
the name `managed_parent_secret:<device id>` (dashboard/services/
parent_code.py), the name being the encryption's associated data. A full
backup carries the real values inside its passphrase-encrypted envelope
under the same names, next to the stored secrets (export_secrets()); a
restore seals each again under this install's key, for the phone with
that device id. Device ids survive a restore, since the devices come
back with theirs.

A configuration-only backup has no envelope, so a box restored from one
can't show a parent code until the phone is enrolled again; the phone's
own code, an authenticator app and the recovery code keep working.
"""
from __future__ import annotations

import base64
import binascii
import sqlite3

import plain_number
import stored_secrets

PREFIX = "managed_parent_secret:"
SECRET_BYTES = 20


class ParentSecretError(Exception):
    """A backup's parent secret can't be put back safely."""


def setting_name(device_id: int) -> str:
    return f"{PREFIX}{device_id}"


def device_of(name: str) -> int | None:
    """The device id a secret's name is for, or None for any other name."""
    if not name.startswith(PREFIX):
        return None
    return plain_number.parse(name[len(PREFIX):])


def export(conn: sqlite3.Connection) -> dict[str, str]:
    """{name: base64 secret} for every managed phone with one this install
    can open; an unreadable one is left out (fail closed)."""
    secrets: dict[str, str] = {}
    for row in conn.execute("SELECT device_id, parent_secret FROM managed_devices WHERE parent_secret IS NOT NULL"):
        name = setting_name(row["device_id"])
        try:
            secrets[name] = stored_secrets.reveal(name, row["parent_secret"])
        except stored_secrets.StoredSecretError:
            continue
    return secrets


def restore(conn: sqlite3.Connection, secrets: dict[str, str], keeping: frozenset[int] = frozenset()) -> None:
    """Seals each of the backup's parent secrets under this install's key
    for the restored phone it names. A name for a phone the backup didn't
    bring back is skipped, and so is one for a device in `keeping`, whose
    own secret stays (common/kept_phones.py). Raises ParentSecretError for a value that isn't
    a secret, or when it can't be encrypted here, rather than store one
    readable."""
    for name, value in secrets.items():
        device_id = device_of(name)
        if device_id is None:
            continue
        try:
            raw = base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError):
            raw = b""
        if len(raw) != SECRET_BYTES:
            raise ParentSecretError(f"The backup's parent code for device {device_id} is damaged.")
        if device_id in keeping:
            continue
        try:
            sealed = stored_secrets.protect(name, value)
        except stored_secrets.StoredSecretError as exc:
            raise ParentSecretError(f"This install can't store the backup's parent codes safely: {exc}") from exc
        conn.execute("UPDATE managed_devices SET parent_secret = ? WHERE device_id = ?", (sealed, device_id))

#!/usr/bin/env python3
"""Secrets OptiGate has to keep in its database in a usable form, encrypted
at rest (internal #176): the YouTube Data API key and the others SECRET_SETTINGS
lists. They cannot be hashed, because another service, or OptiGate itself
signing or encrypting with a key, needs the real value.

Each is stored in its `settings` row as `enc:v1:<base64>`: AES-256-GCM with
a random nonce, and the setting's own name as associated data, so one
setting's stored value cannot be moved into another's row. The key is 32
random bytes in a file that is NOT in the database or on its volume:
`OG_SECRETS_KEY_PATH`, by default /secrets/stored-secrets.key on the
`optigate_secrets` volume, mode 0400. A copy of the database file, or of
the whole configuration volume, therefore does not expose these values.

What this does not protect against: anyone who can read both volumes, or
run code in a container that mounts them, has the key and the data. The
docs say so plainly (docs/security/overview.md).

Every reader and writer of these settings goes through get_secret() and
set_secret(); tests/test_stored_secrets.py fails on a direct
get_setting()/set_setting() of one of them anywhere else. A value still in
plain text (an install from before this change, or one whose key file could
not be written) is read as it is, and encrypt_stored() converts it.

Fails closed on read: an encrypted value that cannot be opened (key file
missing or replaced, value damaged) is treated as not set, never returned
as garbage to be sent to another service.

Dependencies: `cryptography`, imported inside the functions. The dashboard
and controller images install it with pip; the proxy image uses Debian's
python3-cryptography (no pip there). The key is created by whichever
process needs it first, safely when several start at once.

    python3 stored_secrets.py status     which secrets are set, and how stored
    python3 stored_secrets.py encrypt    encrypt any still in plain text
    python3 stored_secrets.py decrypt    back to plain text (before a rollback
                                         to an image from before this change)
"""
from __future__ import annotations

import base64
import logging
import os
import secrets as _secrets
import sqlite3
import sys

import integration_folders

log = logging.getLogger("stored_secrets")

# Every setting stored encrypted, as common/backup.py's ENCRYPTED_SETTINGS.
# Each integration folder's backup.py adds its own SECRET_SETTINGS
# (common/integration_folders.py). kids_alerts_vapid_key signs alerts to
# the children's devices (internal #265). tunnel_box_key is the box's private
# key for protection away from home (internal #214, common/tunnel_key.py), and
# ntfy_topic and ntfy_token read and post the parents' alerts
# (common/ntfy_sender.py); ddns_token updates the endpoint's name on deSEC
# (common/ddns.py).
SECRET_SETTINGS = (
    "yt_api_key", "kids_alerts_vapid_key", "tunnel_box_key", "ntfy_topic", "ntfy_token", "ddns_token",
) + tuple(
    name for _, module in integration_folders.FOLDERS.modules("backup")
    for name in getattr(module, "SECRET_SETTINGS", ())
)

PREFIX = "enc:v1:"
DEFAULT_KEY_PATH = "/secrets/stored-secrets.key"
_KEY_BYTES = 32
_NONCE_BYTES = 12

_key_cache: dict[str, bytes] = {}


class StoredSecretError(Exception):
    """The key file or the cipher is unavailable, or a stored value cannot
    be opened."""


def key_path() -> str:
    return os.environ.get("OG_SECRETS_KEY_PATH") or DEFAULT_KEY_PATH


def _read_key(path: str) -> bytes:
    with open(path, "rb") as f:
        raw = f.read().strip()
    try:
        key = base64.b64decode(raw, validate=True)
    except ValueError as exc:
        raise StoredSecretError(f"the key file {path} is damaged") from exc
    if len(key) != _KEY_BYTES:
        raise StoredSecretError(f"the key file {path} is damaged")
    return key


def _create_key(path: str) -> None:
    """Writes a new key unless one appeared meanwhile. The file is written
    under a temporary name and hard-linked into place, which fails if the
    name exists, so of several processes starting together exactly one
    key wins and all of them read that one."""
    directory = os.path.dirname(path) or "."
    tmp = os.path.join(directory, f".{os.path.basename(path)}.{os.getpid()}.{_secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(base64.b64encode(os.urandom(_KEY_BYTES)) + b"\n")
        try:
            # Read-only for its owner, set while this process still owns
            # it. Then a root process (the controller) hands it to the
            # directory's owner, the user the dashboard and Squid's helpers
            # run as.
            if os.name != "nt":  # a read-only file can't be unlinked there
                os.chmod(tmp, 0o400)
            owner = os.stat(directory)
            os.chown(tmp, owner.st_uid, owner.st_gid)
        except (OSError, AttributeError):
            pass  # not root, or Windows in local dev
        try:
            os.link(tmp, path)
        except FileExistsError:
            pass
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _key(create: bool) -> bytes:
    path = key_path()
    cached = _key_cache.get(path)
    if cached is not None:
        return cached
    try:
        try:
            key = _read_key(path)
        except FileNotFoundError:
            if not create:
                raise StoredSecretError(f"the key file {path} is missing") from None
            _create_key(path)
            key = _read_key(path)
    except OSError as exc:
        raise StoredSecretError(f"the key file {path} can't be used: {exc}") from exc
    _key_cache[path] = key
    return key


def ensure_key() -> None:
    """Creates the key file if there is none yet (the proxy entrypoint
    calls this before anything else starts)."""
    _key(create=True)


def _cipher(create: bool):
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:
        raise StoredSecretError("the 'cryptography' package is not installed in this image") from exc
    return AESGCM(_key(create))


def _associated_data(name: str) -> bytes:
    return b"optigate-setting:" + name.encode("utf-8")


def is_encrypted(stored: str | None) -> bool:
    return bool(stored) and stored.startswith(PREFIX)


def protect(name: str, value: str) -> str:
    """The form `value` is stored in. An empty value stays empty ("not
    set"). Raises StoredSecretError when it cannot be encrypted."""
    if not value:
        return ""
    nonce = os.urandom(_NONCE_BYTES)
    sealed = _cipher(create=True).encrypt(nonce, value.encode("utf-8"), _associated_data(name))
    return PREFIX + base64.b64encode(nonce + sealed).decode("ascii")


def reveal(name: str, stored: str | None) -> str:
    """The real value of a stored one. Plain text (not yet encrypted) is
    returned as it is. Raises StoredSecretError when an encrypted value
    cannot be opened."""
    if not stored:
        return ""
    if not is_encrypted(stored):
        return stored
    try:
        blob = base64.b64decode(stored[len(PREFIX):], validate=True)
    except ValueError as exc:
        raise StoredSecretError(f"the stored {name} is damaged") from exc
    cipher = _cipher(create=False)
    try:
        from cryptography.exceptions import InvalidTag
        return cipher.decrypt(blob[:_NONCE_BYTES], blob[_NONCE_BYTES:], _associated_data(name)).decode("utf-8")
    except (InvalidTag, ValueError) as exc:
        raise StoredSecretError(
            f"the stored {name} can't be opened with the key in {key_path()} (the key file was replaced, "
            "or the value was changed)"
        ) from exc


def _stored(conn: sqlite3.Connection, name: str) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (name,)).fetchone()
    return row["value"] if row else None


def is_stored(conn: sqlite3.Connection, name: str) -> bool:
    """Whether the secret is set at all, whether or not it can be opened."""
    return bool(_stored(conn, name))


def _report(conn: sqlite3.Connection, message: str) -> None:
    """Container log, and the Events page when the write can be made
    (identical errors are kept to one row per ten minutes there)."""
    log.error("%s", message)
    try:
        import system_events
        system_events.log_event(conn, "stored_secrets", "error", message)
    except Exception:  # noqa: BLE001 -- reporting must never break a read
        log.warning("that couldn't be added to Events", exc_info=True)


def get_secret(conn: sqlite3.Connection, name: str, default: str = "") -> str:
    """The secret's real value, or `default` when it is not set or cannot
    be opened (reported, and treated as not set: fail closed)."""
    stored = _stored(conn, name)
    if not stored:
        return default
    try:
        return reveal(name, stored)
    except StoredSecretError as exc:
        _report(conn, f"Stored secret unavailable: {exc}. Features that need it are off until it is set again.")
        return default


def set_secret(conn: sqlite3.Connection, name: str, value: str) -> None:
    """Stores `value` encrypted. Raises StoredSecretError (and stores
    nothing) when it cannot be encrypted. Like db.set_setting(), an
    unchanged value is not rewritten."""
    stored = _stored(conn, name)
    if stored == "" and not value:
        return
    if value and is_encrypted(stored):
        try:
            if reveal(name, stored) == value:
                return
        except StoredSecretError:
            pass  # unreadable: replace it
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (name, protect(name, value)),
    )


def set_secret_if_absent(conn: sqlite3.Connection, name: str, value: str) -> None:
    """First-run seeding. If the value cannot be encrypted it is stored as
    it is and reported: a first start must not fail over it, and
    encrypt_stored() converts it once the key file works."""
    if _stored(conn, name) is not None:
        return
    try:
        stored = protect(name, value)
    except StoredSecretError as exc:
        _report(conn, f"Could not encrypt {name} ({exc}); it is stored unencrypted for now.")
        stored = value
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO NOTHING", (name, stored))


def encrypt_stored(conn: sqlite3.Connection) -> list[str]:
    """Encrypts every secret still stored in plain text; returns their
    names. Leaves them as they are (reported) when it cannot."""
    done: list[str] = []
    for name in SECRET_SETTINGS:
        stored = _stored(conn, name)
        if not stored or is_encrypted(stored):
            continue
        try:
            sealed = protect(name, stored)
        except StoredSecretError as exc:
            _report(conn, f"Could not encrypt the stored secrets ({exc}); they stay unencrypted for now.")
            break
        # Only if nobody changed it meanwhile.
        conn.execute("UPDATE settings SET value = ? WHERE key = ? AND value = ?", (sealed, name, stored))
        done.append(name)
    return done


def decrypt_stored(conn: sqlite3.Connection) -> list[str]:
    """Back to plain text, for a rollback to an image that cannot read the
    encrypted form. Raises StoredSecretError if one cannot be opened."""
    done: list[str] = []
    for name in SECRET_SETTINGS:
        stored = _stored(conn, name)
        if is_encrypted(stored):
            conn.execute("UPDATE settings SET value = ? WHERE key = ?", (reveal(name, stored), name))
            done.append(name)
    return done


def status(conn: sqlite3.Connection) -> dict[str, str]:
    """{name: "not set" | "encrypted" | "plain text" | "unreadable"}; never a value."""
    result = {}
    for name in SECRET_SETTINGS:
        stored = _stored(conn, name)
        if not stored:
            result[name] = "not set"
        elif not is_encrypted(stored):
            result[name] = "plain text"
        else:
            try:
                reveal(name, stored)
                result[name] = "encrypted"
            except StoredSecretError:
                result[name] = "unreadable"
    return result


def main(argv: list[str]) -> int:
    import db

    command = argv[1] if len(argv) > 1 else "status"
    if command not in ("status", "encrypt", "decrypt"):
        print(__doc__.strip().split("\n\n")[-1], file=sys.stderr)
        return 2
    conn = db.get_conn()
    try:
        if command == "encrypt":
            print("encrypted:", ", ".join(encrypt_stored(conn)) or "nothing to do")
        elif command == "decrypt":
            try:
                print("now in plain text:", ", ".join(decrypt_stored(conn)) or "nothing to do")
            except StoredSecretError as exc:
                print(f"failed: {exc}", file=sys.stderr)
                return 1
        for name, state in status(conn).items():
            print(f"{name}: {state}")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

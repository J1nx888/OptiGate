"""Taking a backup off the box: the zip, and an Events row for each one that leaves or is refused.

Security: a "config" backup holds no usable secret. A "full" backup carries the credentials and the CA
private key only inside a passphrase-encrypted envelope, and the passphrase is never stored (internal #176)."""
from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timezone

import backup
import secret_envelope
import system_events
from services import admin
from services.result import ServiceError
from services.settings_ca import BACKUP_STAMP_FORMAT, CaStore

# Generous but bounded: a real backup is config only (see common/backup.py).
BACKUP_UPLOAD_MAX_BYTES = 50_000_000
# The restore request: the file, its passphrase and the multipart form around them. Above the
# dashboard's request limit, so the restore routes raise their own (internal #463).
RESTORE_REQUEST_MAX_BYTES = BACKUP_UPLOAD_MAX_BYTES + 1024 * 1024
# The same bound on what the files read from it hold once unpacked: a
# small zip can expand without limit (internal #463).
BACKUP_UNPACKED_MAX_BYTES = BACKUP_UPLOAD_MAX_BYTES
# "full": everything, with the secrets in an encrypted envelope. "config":
# configuration only, no secret at all (internal #176).
BACKUP_KINDS = ("full", "config")
BACKUP_PASSPHRASE_MIN_LENGTH = 12
BACKUP_PASSPHRASE_MAX_LENGTH = 1024
CONFIG_FILE = "config.json"
# The encrypted envelope inside a full backup (common/secret_envelope.py).
SECRETS_FILE = "secrets.enc"
CONFIG_JSON_INDENT = 2


class BackupExport:
    """common/backup.py's export as config.json; a "full" backup adds secrets.enc."""

    def __init__(self, conn, ca_store: CaStore) -> None:
        self._conn = conn
        self._ca_store = ca_store

    def zip(self, kind: str = "config", passphrase: str = "") -> tuple[bytes, str]:
        """(the zip, its file name). secrets.enc holds the stored secrets (the YouTube API key,
        the alert keys, ...) and the CA certificate with its private key, encrypted under
        `passphrase`, so a restore elsewhere needs nothing re-entered and no device has to trust a new CA. A "config" backup has no secrets; restoring
        it keeps the ones the install already has."""
        if kind not in BACKUP_KINDS:
            raise ServiceError("settings.backup.bad_kind", "Pick a full or a configuration-only backup.",
                               field="kind")
        if kind == "full" and len(passphrase) < BACKUP_PASSPHRASE_MIN_LENGTH:
            raise ServiceError(
                "settings.backup.passphrase_short",
                f"Use a passphrase of at least {BACKUP_PASSPHRASE_MIN_LENGTH} characters.",
                params={"count": BACKUP_PASSPHRASE_MIN_LENGTH}, field="passphrase",
            )

        data = backup.export_config(self._conn)
        secrets_payload = self._secrets()
        # A note of which secrets exist, never their values.
        data["secrets"] = {
            "included": kind == "full",
            "names": sorted(secrets_payload["settings"]) + (["ca_key"] if "ca_key_pem" in secrets_payload else []),
        }

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(CONFIG_FILE, json.dumps(data, indent=CONFIG_JSON_INDENT))
            if kind == "full":
                zf.writestr(SECRETS_FILE, secret_envelope.seal(json.dumps(secrets_payload).encode("utf-8"), passphrase))
        stamp = datetime.now(timezone.utc).strftime(BACKUP_STAMP_FORMAT)
        name = "optigate-backup" if kind == "full" else "optigate-config-only"
        return buf.getvalue(), f"{name}-{stamp}.zip"

    def _secrets(self) -> dict:
        payload: dict = {"settings": backup.export_secrets(self._conn)}
        pair = self._ca_store.current()
        if pair is not None:
            payload["ca_cert_pem"] = pair.cert_pem.decode("utf-8", "replace")
            payload["ca_key_pem"] = pair.key_pem.decode("utf-8", "replace")
        return payload


class BackupAudit:
    """An Events row for every backup that leaves the box, and every refused download (internal #176)."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def downloaded(self, *, kind: str, client_ip: str) -> None:
        who = admin.display_name(self._conn)
        what = "full, secrets encrypted" if kind == "full" else "configuration only, no secrets"
        system_events.log_event(self._conn, "backup", "info", f"Backup downloaded by {who} from {client_ip} ({what}).")
        self._conn.commit()

    def refused(self, *, client_ip: str) -> None:
        system_events.log_event(self._conn, "backup", "error",
                                f"Backup download refused: wrong admin password from {client_ip}.")
        self._conn.commit()

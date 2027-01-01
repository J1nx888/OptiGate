"""Restoring a backup in two steps: a preview of what it would change, then the restore the admin agreed
to (internal #172).

Security: a full backup's encrypted secrets are opened before anything on this install changes; a wrong
passphrase restores nothing (internal #176)."""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import zipfile
from dataclasses import asdict, dataclass
from http import HTTPStatus

import admin_sessions
import backup
import db
import secret_envelope
import stored_secrets
import system_events
from services.result import Notice, ServiceError, chain
from services.settings_backup import BACKUP_UNPACKED_MAX_BYTES, BACKUP_UPLOAD_MAX_BYTES, CONFIG_FILE, SECRETS_FILE
from services.settings_ca import CA_CERT_RESTART_NOTICE, CaPair, CaStore

# Only a backup from before internal #176 has the CA pair as plain files.
PLAIN_CERT_FILE = "ca_cert.pem"
PLAIN_KEY_FILE = "ca_key.pem"
# Every file a restore reads from the zip.
READ_FILES = (CONFIG_FILE, SECRETS_FILE, PLAIN_CERT_FILE, PLAIN_KEY_FILE)


class SealedSecrets:
    """A full backup's encrypted envelope."""

    def __init__(self, blob: bytes) -> None:
        self._blob = blob

    def open(self, passphrase: str) -> dict:
        """The decrypted payload. Raises before anything on this install has changed."""
        if not passphrase:
            raise ServiceError("settings.restore.passphrase_required",
                               "This backup's secrets are encrypted. Enter the passphrase it was made with.",
                               field="passphrase")
        try:
            payload = json.loads(secret_envelope.open_sealed(self._blob, passphrase))
        except secret_envelope.WrongPassphrase:
            raise ServiceError("settings.restore.wrong_passphrase",
                               "That passphrase doesn't open this backup (or the file was changed). Nothing was "
                               "restored.",
                               field="passphrase") from None
        except (secret_envelope.EnvelopeError, ValueError) as exc:
            raise ServiceError("settings.restore.secrets_unreadable",
                               f"This backup's encrypted secrets can't be read ({exc}). Nothing was restored.",
                               params={"detail": str(exc)}) from None

        if not isinstance(payload, dict) or not isinstance(payload.get("settings", {}), dict):
            raise ServiceError("settings.restore.secrets_unreadable",
                               "This backup's encrypted secrets can't be read (unexpected content). Nothing was "
                               "restored.",
                               params={"detail": "unexpected content"})
        return payload


@dataclass(frozen=True)
class OpenedBackup:
    """An uploaded backup, read and (for a full one) decrypted. Nothing on this install has changed yet."""
    raw: bytes
    data: dict
    # A full backup's decrypted settings; None when it carries no secrets.
    secret_settings: dict | None
    ca_pair: CaPair | None
    # It held its secrets in plain text (a backup from before internal #176).
    unprotected: bool
    sealed: bool

    @classmethod
    def read(cls, raw: bytes | None, passphrase: str) -> OpenedBackup:
        if raw is None:
            raise ServiceError("settings.restore.no_file", "Pick a backup file to restore.")
        if len(raw) > BACKUP_UPLOAD_MAX_BYTES:
            raise ServiceError("settings.restore.too_large", "That backup file is too large.")

        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                names = zf.namelist()
                if CONFIG_FILE not in names:
                    raise ServiceError("settings.restore.missing_config",
                                       "That doesn't look like an OptiGate backup (missing config.json).")
                # zipfile reads no more than a file's stated size, so this bounds what is unpacked.
                unpacked = sum(zf.getinfo(name).file_size for name in READ_FILES if name in names)
                if unpacked > BACKUP_UNPACKED_MAX_BYTES:
                    raise ServiceError("settings.restore.too_large", "That backup file is too large.")
                try:
                    data = json.loads(zf.read(CONFIG_FILE))
                except json.JSONDecodeError:
                    raise ServiceError("settings.restore.corrupt", "That backup's config.json is corrupted.") from None
                sealed = zf.read(SECRETS_FILE) if SECRETS_FILE in names else None
                cert_pem = zf.read(PLAIN_CERT_FILE) if PLAIN_CERT_FILE in names else None
                key_pem = zf.read(PLAIN_KEY_FILE) if PLAIN_KEY_FILE in names else None
        except zipfile.BadZipFile:
            raise ServiceError("settings.restore.not_zip",
                               "That doesn't look like a valid backup file (not a zip archive).") from None

        unprotected = backup.has_unprotected_secrets(data) or key_pem is not None
        secret_settings = None
        if sealed is not None:
            secrets_payload = SealedSecrets(sealed).open(passphrase)
            secret_settings = secrets_payload.get("settings", {})
            cert_pem = cls._pem_bytes(secrets_payload.get("ca_cert_pem"))
            key_pem = cls._pem_bytes(secrets_payload.get("ca_key_pem"))
            unprotected = False
        ca_pair = CaPair(cert_pem, key_pem) if cert_pem and key_pem else None
        return cls(raw, data, secret_settings, ca_pair, unprotected, sealed is not None)

    @staticmethod
    def _pem_bytes(value) -> bytes | None:
        return value.encode("utf-8") if isinstance(value, str) and value else None

    def skipped_integrations(self) -> list[str]:
        """Integrations the backup holds settings for that this install doesn't have (internal #152)."""
        return backup.skipped_integrations(self.data)


class BackupRestore:
    """A full replace, not a merge (common/backup.py)."""

    def __init__(self, conn, ca_store: CaStore) -> None:
        self._conn = conn
        self._ca_store = ca_store

    def preview(self, raw: bytes | None, passphrase: str = "") -> dict:
        """The first of a restore's two steps: reads the backup (a full one needs its passphrase here
        already) and says what restoring it would do to the integration switches and to the phones the
        OptiGate app manages (internal #819). Writes nothing."""
        opened = OpenedBackup.read(raw, passphrase)
        changes, phones, token = self._agreement(opened)
        return {
            "format_version": opened.data["format_version"],
            # False: the backup is from before switches were saved, and the
            # changes listed are worked out from what it holds.
            "carries_switches": backup.carries_switches(opened.data),
            "changes": changes,
            "phones": phones,
            # Left out; the rest restores.
            "skipped": opened.skipped_integrations(),
            "token": token,
        }

    def restore(self, raw: bytes | None, passphrase: str = "", *, preview_token: str | None = None) -> Notice:
        """A configuration-only backup leaves this install's CA, YouTube API key and other keys as
        they are. The CA pair is validated like an upload and swapped in the same way (the previous pair
        backed up); a bad pair skips only the CA half. Every sign-in ends when the admin login changed, and
        the notice says so (internal #72). A backup from before internal #176 still restores, with a warning that its
        secrets were unprotected.

        `preview_token` is preview()'s: the admin agreed to that list of switch changes and phones, and
        nothing is restored if the list would be different now (internal #172). Each household switch the restore flips
        gets an Events row."""
        opened = OpenedBackup.read(raw, passphrase)
        changes, _phones, token = self._agreement(opened)
        if preview_token is not None and not hmac.compare_digest(preview_token.encode(), token.encode()):
            raise ServiceError(
                "settings.restore.preview_changed",
                "What this restore would change is different now. Nothing was restored: check the list again.",
                status=HTTPStatus.CONFLICT)

        before = self._credentials()
        try:
            backup.restore_config(self._conn, opened.data, opened.secret_settings)
        except backup.RestoreError as exc:
            raise ServiceError("settings.restore.invalid", str(exc), params={"detail": str(exc)}) from None
        after = self._credentials()
        self._log_switch_changes(changes)
        self._conn.commit()

        parts = (self._ca_notices(opened) + self._credential_notices(before, after) + self._secret_notices(opened)
                 + self._skipped_notices(opened) + self._category_notices())
        level = "warning" if any(p.level != "success" for p in parts) else "success"
        return chain(Notice("settings.restore.done", "Configuration restored.", level=level), parts)

    def _agreement(self, opened: OpenedBackup) -> tuple[list[dict], list[dict], str]:
        """The integration switches this restore would flip (internal #172), which managed phones keep their
        enrolment (internal #819), and a token that stands for exactly this file doing exactly that, and leaving
        out exactly the integrations this install doesn't have (internal #152): what the admin agrees to. A
        restore sent with the token is refused when any of that has changed since."""
        try:
            changes = backup.switch_changes(self._conn, opened.data)
            phones = [asdict(phone) for phone in
                      backup.phone_outcomes(self._conn, opened.data, opened.secret_settings)]
        except backup.RestoreError as exc:
            raise ServiceError("settings.restore.invalid", str(exc), params={"detail": str(exc)}) from None
        digest = hashlib.sha256(opened.raw)
        digest.update(json.dumps(changes, sort_keys=True).encode("utf-8"))
        digest.update(json.dumps(phones).encode("utf-8"))
        digest.update(json.dumps(opened.skipped_integrations()).encode("utf-8"))
        return changes, phones, digest.hexdigest()

    def _credentials(self) -> dict:
        return {key: db.get_setting(self._conn, key, "") for key in ("admin_username", "admin_password_hash")}

    def _log_switch_changes(self, changes: list[dict]) -> None:
        for change in changes:
            if change["person"] is None:
                state = "on" if change["enabled"] else "off"
                system_events.log_event(
                    self._conn, "integrations", "info",
                    f"{change['name']} integration switched {state} by a restored backup.")

    def _ca_notices(self, opened: OpenedBackup) -> list[Notice]:
        pair = opened.ca_pair
        if pair is None:
            return []
        problem = pair.problem()
        if problem:
            reason = problem[1]
            return [Notice("settings.restore.ca_invalid",
                           f" CA certificate NOT restored ({reason}) -- the rest of the configuration was.",
                           {"detail": reason}, level="warning")]
        if self._ca_store.holds(pair):
            # The same CA this box already has: no "re-trust every device",
            # and no identical .bak files piling up.
            return [Notice("settings.restore.ca_unchanged",
                           " CA certificate unchanged (already matched what's currently installed).")]
        self._ca_store.replace(pair)
        return [Notice("settings.restore.ca_replaced", f" {CA_CERT_RESTART_NOTICE}", level="warning"),
                *self._ca_store.left_out(pair)]

    def _credential_notices(self, before: dict, after: dict) -> list[Notice]:
        notices: list[Notice] = []
        login = ("admin_username", "admin_password_hash")
        if any(after[key] != before[key] for key in login):
            notices.append(Notice("settings.restore.login_changed",
                                  " The dashboard login is now the one saved in the backup.", level="warning"))
            # Every existing sign-in was made with the old login (the internal planning notes).
            admin_sessions.revoke_all(self._conn)

        return notices

    def _secret_notices(self, opened: OpenedBackup) -> list[Notice]:
        if opened.unprotected:
            return [Notice(
                "settings.restore.unprotected",
                " This backup held its passwords and the certificate's private key in plain text. Make a new "
                "backup now, then delete this file everywhere it was saved.", level="warning")]
        if opened.sealed:
            return []

        notices = [Notice(
            "settings.restore.no_secrets",
            " This was a configuration-only backup: this install's certificate, YouTube API key and other keys "
            "were left as they are.")]
        youtube_on = db.get_setting(self._conn, "yt_enabled", "0") == "1"
        if youtube_on and not stored_secrets.get_secret(self._conn, "yt_api_key"):
            notices.append(Notice(
                "settings.restore.youtube_key_missing",
                " YouTube is switched on but this install has no API key: enter it under Integrations > YouTube.",
                level="warning"))
        return notices

    @staticmethod
    def _skipped_notices(opened: OpenedBackup) -> list[Notice]:
        skipped = opened.skipped_integrations()
        if not skipped:
            return []
        names = ", ".join(skipped)
        return [Notice(
            "settings.restore.skipped",
            f" Not restored: the settings for {names}, which this install doesn't have.",
            {"names": names}, level="warning")]

    def _category_notices(self) -> list[Notice]:
        downloaded = self._conn.execute(
            "SELECT COUNT(*) FROM categories WHERE subscription_url IS NOT NULL AND subscription_url != ''"
        ).fetchone()[0]
        if not downloaded:
            return []
        # The backup carries no downloaded list; restore_config() asked the
        # controller for them (internal #356).
        lists = "list is" if downloaded == 1 else "lists are"
        return [Notice(
            "settings.restore.categories_downloading",
            f" The {downloaded} downloaded category {lists} downloading again, usually within a few minutes: "
            "until then, sites on them aren't blocked. Health shows when it's done.",
            {"count": downloaded}, level="warning")]

"""Settings page logic shared by the classic page and the API (the internal planning notes
created it with the interface switch; step 19 moved the rest of the
Settings page here from dashboard.py with the same checks and wording).

Security: nothing here ever returns the admin password hash, the AdGuard
password, the YouTube API key, the session secret or the CA private key to
a caller in plain form. A full backup carries the credentials and the CA
private key only inside a passphrase-encrypted envelope (internal #176)."""
from __future__ import annotations

import hashlib
import hmac
import io
import ipaddress
import json
import logging
import os
import re
import secrets
import subprocess
import tempfile
import zipfile
import zoneinfo
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import adguard_client
import adguard_config_sync
import admin_sessions
import auth
import backup
import category_catalog_sync
import category_fetch
import db
import optigate_rewrite
import secret_envelope
import sni_router_config_sync
import stored_secrets
import system_events
from services import devices as devices_service
from services import health
from services.result import Notice, ServiceError, chain
from services.timefmt import iso_utc

log = logging.getLogger("dashboard")

# ---- the SSL-Bump CA ----

@dataclass(frozen=True)
class CaPaths:
    cert: Path
    key: Path


CA_CERT_RESTART_NOTICE = (
    "Restart the proxy container (docker compose restart proxy) for Squid to actually use it -- "
    "unlike everything else in this dashboard, cert=/key= is only read at Squid startup, not live. "
    "Every device also needs the new certificate re-trusted; the old one no longer matches."
)
# Real CA certs/keys are a few KB -- a generous cap against picking a huge
# file, without needing a streaming read for what is always a tiny upload.
CA_UPLOAD_MAX_BYTES = 64_000


def ca_cert_info(path: Path) -> dict | None:
    """Subject/expiry/fingerprint of the current SSL-Bump CA certificate.
    Parsed fresh with openssl every time (no new Python crypto dependency,
    and it always reflects the file Squid will actually load). None if the
    file doesn't exist yet or openssl can't parse it."""
    if not path.exists():
        return None
    try:
        cert_pem = path.read_bytes()
    except OSError:
        return None
    result = subprocess.run(
        ["openssl", "x509", "-noout", "-subject", "-enddate", "-fingerprint", "-sha256"],
        input=cert_pem, capture_output=True,
    )
    if result.returncode != 0:
        return None
    info: dict[str, str] = {}
    for line in result.stdout.decode("utf-8", "replace").splitlines():
        # Case-insensitive "Fingerprint=": openssl 3.5 prints "sha256
        # Fingerprint=", not "SHA256 Fingerprint=".
        if line.startswith("subject="):
            info["subject"] = line[len("subject="):].strip()
        elif line.startswith("notAfter="):
            info["expires"] = line[len("notAfter="):].strip()
        elif "fingerprint=" in line.lower():
            info["fingerprint"] = line.partition("=")[2].strip()
    return info or None


def public_key_der(pem_bytes: bytes, *, from_cert: bool) -> bytes | None:
    """DER public key from a cert or a private key, to confirm an uploaded
    pair matches whatever the key algorithm (RSA, EC, ...). None if openssl
    can't extract one."""
    extract = subprocess.run(
        ["openssl", "x509", "-noout", "-pubkey"] if from_cert else ["openssl", "pkey", "-pubout"],
        input=pem_bytes, capture_output=True,
    )
    if extract.returncode != 0:
        return None
    der = subprocess.run(
        ["openssl", "pkey", "-pubin", "-outform", "DER"], input=extract.stdout, capture_output=True,
    )
    return der.stdout if der.returncode == 0 else None


def ca_pair_problem(cert_pem: bytes, key_pem: bytes) -> tuple[str, str] | None:
    """(code, reason) if an uploaded CA cert+key pair can't be used for
    Squid's ssl-bump, else None. Checked before anything is written: Squid
    itself reads cert=/key= with no validation, so a bad pair would fail
    every bump-mode site silently."""
    cert_check = subprocess.run(["openssl", "x509", "-noout", "-text"], input=cert_pem, capture_output=True)
    if cert_check.returncode != 0:
        return "settings.ca.not_x509", "That doesn't look like a valid X.509 certificate."
    cert_text = cert_check.stdout.decode("utf-8", "replace")
    # The two extensions proxy/entrypoint.sh sets on the default CA --
    # without them Squid can't mint per-site certificates from this key.
    if "CA:TRUE" not in cert_text:
        return ("settings.ca.not_ca", 'This isn\'t a CA certificate (missing "basicConstraints CA:TRUE") -- '
                "Squid can't mint per-site certificates from it.")
    if "Certificate Sign" not in cert_text:
        return ("settings.ca.no_cert_sign", "This certificate's key usage doesn't allow certificate signing "
                '("keyCertSign") -- Squid can\'t mint per-site certificates from it.')
    key_check = subprocess.run(["openssl", "pkey", "-noout"], input=key_pem, capture_output=True)
    if key_check.returncode != 0:
        return ("settings.ca.bad_key", "That doesn't look like a valid private key (or it's encrypted/"
                "password-protected -- Squid needs an unencrypted key).")
    cert_pubkey = public_key_der(cert_pem, from_cert=True)
    key_pubkey = public_key_der(key_pem, from_cert=False)
    if cert_pubkey is None or key_pubkey is None or cert_pubkey != key_pubkey:
        return "settings.ca.mismatch", "The certificate and private key don't match each other."
    return None


def validate_ca_cert_pair(cert_pem: bytes, key_pem: bytes) -> str | None:
    """The reason text only (the classic page's signature)."""
    problem = ca_pair_problem(cert_pem, key_pem)
    return problem[1] if problem else None


def write_private(path: Path, data: bytes) -> None:
    """Writes a private-key file readable by its owner only, from the moment
    it exists: created 0600 in a temp file, then renamed into place (internal #108)."""
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    try:
        os.chmod(tmp, 0o600)  # in case the tmp file already existed with a wider mode
    except OSError:
        pass  # e.g. Windows in local dev
    os.replace(tmp, path)


def replace_ca_cert_pair(paths: CaPaths, cert_pem: bytes, key_pem: bytes) -> None:
    """Backs up the current pair (timestamped, next to the originals), then
    writes the new one. A botched swap makes every trusting device distrust
    bump-mode connections at once, so the previous pair stays recoverable.
    Doesn't restart the proxy: see CA_CERT_RESTART_NOTICE."""
    paths.cert.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if paths.cert.exists():
        paths.cert.with_name(f"{paths.cert.stem}.{stamp}.bak{paths.cert.suffix}").write_bytes(paths.cert.read_bytes())
    if paths.key.exists():
        write_private(paths.key.with_name(f"{paths.key.stem}.{stamp}.bak{paths.key.suffix}"), paths.key.read_bytes())
    paths.cert.write_bytes(cert_pem)
    write_private(paths.key, key_pem)


def upload_ca(paths: CaPaths, cert_pem: bytes | None, key_pem: bytes | None) -> Notice:
    if not cert_pem or not key_pem:
        raise ServiceError("settings.ca.pick_both", "Pick both a certificate file and a private key file.")
    if len(cert_pem) > CA_UPLOAD_MAX_BYTES or len(key_pem) > CA_UPLOAD_MAX_BYTES:
        raise ServiceError("settings.ca.too_large", "That file is too large to be a certificate or key.")
    problem = ca_pair_problem(cert_pem, key_pem)
    if problem:
        raise ServiceError(problem[0], problem[1])
    replace_ca_cert_pair(paths, cert_pem, key_pem)
    return Notice("settings.ca.replaced", f"CA certificate replaced. {CA_CERT_RESTART_NOTICE}", level="warning")


def regenerate_ca(paths: CaPaths, org: str, common_name: str) -> Notice:
    """A fresh self-signed CA with the same openssl invocation
    proxy/entrypoint.sh uses on first run (RSA 2048, SHA-256, 10 years, the
    two required extensions), admin-triggered."""
    org = (org or "").strip()[:200]
    common_name = (common_name or "").strip()[:200]
    if not org or not common_name:
        raise ServiceError("settings.ca.fields_required", "Org and Common Name can't be empty.")
    # "/" is openssl -subj's field separator: it would let the typed value
    # inject extra RDN fields into the subject.
    if "/" in org or "/" in common_name:
        raise ServiceError("settings.ca.no_slash", "Org and Common Name can't contain \"/\".")
    with tempfile.TemporaryDirectory() as tmp:
        cert_path = Path(tmp) / "ca_cert.pem"
        key_path = Path(tmp) / "ca_key.pem"
        result = subprocess.run(
            [
                "openssl", "req", "-new", "-newkey", "rsa:2048", "-sha256", "-days", "3650", "-nodes", "-x509",
                "-keyout", str(key_path), "-out", str(cert_path),
                "-subj", f"/O={org}/CN={common_name}",
                "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign",
            ],
            capture_output=True,
        )
        if result.returncode != 0 or not cert_path.exists() or not key_path.exists():
            log.error("CA cert regeneration failed: %s", result.stderr.decode("utf-8", "replace"))
            raise ServiceError("settings.ca.generate_failed",
                               "Certificate generation failed -- see the dashboard container logs.", status=500)
        replace_ca_cert_pair(paths, cert_path.read_bytes(), key_path.read_bytes())
    return Notice("settings.ca.regenerated", f"New CA certificate generated. {CA_CERT_RESTART_NOTICE}",
                  level="warning")


# ---- backup / restore ----

# Generous but bounded: a real backup is config only (see common/backup.py).
BACKUP_UPLOAD_MAX_BYTES = 50_000_000


# "full": everything, with the secrets in an encrypted envelope. "config":
# configuration only, no secret at all (internal #176).
BACKUP_KINDS = ("full", "config")
BACKUP_PASSPHRASE_MIN_LENGTH = 12
BACKUP_PASSPHRASE_MAX_LENGTH = 1024
# The encrypted envelope inside a full backup (common/secret_envelope.py).
SECRETS_FILE = "secrets.enc"


def admin_password_matches(conn, password: str) -> bool:
    """Re-confirms the signed-in admin's password before a sensitive action
    (a backup download). False when no admin login exists."""
    return auth.verify_password(password or "", db.get_setting(conn, "admin_password_hash", "") or "")


def backup_zip(conn, paths: CaPaths, *, kind: str = "config", passphrase: str = "") -> tuple[bytes, str]:
    """common/backup.py's export as config.json, which holds no usable
    secret. A "full" backup adds secrets.enc: the AdGuard API account, the
    YouTube API key and the CA certificate with its private key, encrypted
    under `passphrase` (never stored), so a restore elsewhere needs nothing
    re-entered and no device has to trust a new CA. A "config" backup has no
    secrets; restoring it keeps the ones the install already has."""
    if kind not in BACKUP_KINDS:
        raise ServiceError("settings.backup.bad_kind", "Pick a full or a configuration-only backup.", field="kind")
    if kind == "full" and len(passphrase) < BACKUP_PASSPHRASE_MIN_LENGTH:
        raise ServiceError(
            "settings.backup.passphrase_short",
            f"Use a passphrase of at least {BACKUP_PASSPHRASE_MIN_LENGTH} characters.",
            params={"count": BACKUP_PASSPHRASE_MIN_LENGTH}, field="passphrase",
        )
    data = backup.export_config(conn)
    secrets_payload: dict = {"settings": backup.export_secrets(conn)}
    if paths.cert.exists() and paths.key.exists():
        secrets_payload["ca_cert_pem"] = paths.cert.read_bytes().decode("utf-8", "replace")
        secrets_payload["ca_key_pem"] = paths.key.read_bytes().decode("utf-8", "replace")
    # A note of which secrets exist, never their values.
    data["secrets"] = {
        "included": kind == "full",
        "names": sorted(secrets_payload["settings"]) + (["ca_key"] if "ca_key_pem" in secrets_payload else []),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("config.json", json.dumps(data, indent=2))
        if kind == "full":
            zf.writestr(SECRETS_FILE, secret_envelope.seal(json.dumps(secrets_payload).encode("utf-8"), passphrase))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = "optigate-backup" if kind == "full" else "optigate-config-only"
    return buf.getvalue(), f"{name}-{stamp}.zip"


def record_backup_download(conn, *, kind: str, client_ip: str) -> None:
    """An Events row for every backup that leaves the box (internal #176)."""
    admin = db.get_setting(conn, "admin_username", "") or "the admin"
    what = "full, secrets encrypted" if kind == "full" else "configuration only, no secrets"
    system_events.log_event(conn, "backup", "info", f"Backup downloaded by {admin} from {client_ip} ({what}).")
    conn.commit()


def record_backup_refusal(conn, *, client_ip: str) -> None:
    system_events.log_event(conn, "backup", "error",
                            f"Backup download refused: wrong admin password from {client_ip}.")
    conn.commit()


def _open_backup_secrets(blob: bytes, passphrase: str) -> dict:
    """The decrypted envelope of a full backup. Raises before anything on
    this install has changed."""
    if not passphrase:
        raise ServiceError("settings.restore.passphrase_required",
                           "This backup's secrets are encrypted. Enter the passphrase it was made with.",
                           field="passphrase")
    try:
        payload = json.loads(secret_envelope.open_sealed(blob, passphrase))
    except secret_envelope.WrongPassphrase:
        raise ServiceError("settings.restore.wrong_passphrase",
                           "That passphrase doesn't open this backup (or the file was changed). Nothing was restored.",
                           field="passphrase") from None
    except (secret_envelope.EnvelopeError, ValueError) as exc:
        raise ServiceError("settings.restore.secrets_unreadable",
                           f"This backup's encrypted secrets can't be read ({exc}). Nothing was restored.",
                           params={"detail": str(exc)}) from None
    if not isinstance(payload, dict) or not isinstance(payload.get("settings", {}), dict):
        raise ServiceError("settings.restore.secrets_unreadable",
                           "This backup's encrypted secrets can't be read (unexpected content). Nothing was restored.",
                           params={"detail": "unexpected content"})
    return payload


def _pem_bytes(value) -> bytes | None:
    return value.encode("utf-8") if isinstance(value, str) and value else None


@dataclass(frozen=True)
class _OpenedBackup:
    """An uploaded backup, read and (for a full one) decrypted. Nothing on
    this install has changed yet."""
    data: dict
    # A full backup's decrypted settings; None when it carries no secrets.
    secret_settings: dict | None
    cert_pem: bytes | None
    key_pem: bytes | None
    # It held its secrets in plain text (a backup from before internal #176).
    unprotected: bool
    sealed: bool


def _open_backup(raw: bytes | None, passphrase: str) -> _OpenedBackup:
    if raw is None:
        raise ServiceError("settings.restore.no_file", "Pick a backup file to restore.")
    if len(raw) > BACKUP_UPLOAD_MAX_BYTES:
        raise ServiceError("settings.restore.too_large", "That backup file is too large.")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = zf.namelist()
            if "config.json" not in names:
                raise ServiceError("settings.restore.missing_config",
                                   "That doesn't look like an OptiGate backup (missing config.json).")
            try:
                data = json.loads(zf.read("config.json"))
            except json.JSONDecodeError:
                raise ServiceError("settings.restore.corrupt", "That backup's config.json is corrupted.") from None
            sealed = zf.read(SECRETS_FILE) if SECRETS_FILE in names else None
            # Only a backup from before internal #176 has the pair as plain files.
            cert_pem = zf.read("ca_cert.pem") if "ca_cert.pem" in names else None
            key_pem = zf.read("ca_key.pem") if "ca_key.pem" in names else None
    except zipfile.BadZipFile:
        raise ServiceError("settings.restore.not_zip",
                           "That doesn't look like a valid backup file (not a zip archive).") from None

    unprotected = backup.has_unprotected_secrets(data) or key_pem is not None
    secret_settings = None
    if sealed is not None:
        secrets_payload = _open_backup_secrets(sealed, passphrase)
        secret_settings = secrets_payload.get("settings", {})
        cert_pem = _pem_bytes(secrets_payload.get("ca_cert_pem"))
        key_pem = _pem_bytes(secrets_payload.get("ca_key_pem"))
        unprotected = False
    return _OpenedBackup(data, secret_settings, cert_pem, key_pem, unprotected, sealed is not None)


def _switch_preview(conn, raw: bytes, opened: _OpenedBackup) -> tuple[list[dict], str]:
    """The integration switches this restore would flip (internal #172), and a
    token that stands for exactly this file changing exactly those: what
    the admin agrees to. A restore sent with the token is refused when
    either has changed since."""
    try:
        changes = backup.switch_changes(conn, opened.data)
    except backup.RestoreError as exc:
        raise ServiceError("settings.restore.invalid", str(exc), params={"detail": str(exc)}) from None
    digest = hashlib.sha256(raw)
    digest.update(json.dumps(changes, sort_keys=True).encode("utf-8"))
    return changes, digest.hexdigest()


def preview_restore(conn, raw: bytes | None, passphrase: str = "") -> dict:
    """The first of a restore's two steps: reads the backup (a full one
    needs its passphrase here already) and says what restoring it would
    do to the integration switches. Writes nothing."""
    opened = _open_backup(raw, passphrase)
    changes, token = _switch_preview(conn, raw, opened)
    return {
        "format_version": opened.data["format_version"],
        # False: the backup is from before switches were saved, and the
        # changes listed are worked out from what it holds.
        "carries_switches": backup.carries_switches(opened.data),
        "changes": changes,
        "token": token,
    }


def restore_backup(conn, raw: bytes | None, paths: CaPaths, passphrase: str = "", *,
                   preview_token: str | None = None) -> Notice:
    """A full replace, not a merge (common/backup.py). A full backup's
    encrypted secrets are opened with `passphrase` before anything changes;
    a wrong one restores nothing. A configuration-only backup leaves this
    install's CA, AdGuard account and YouTube API key as they are. The CA
    pair is validated like an upload and swapped in the same way (the
    previous pair backed up); a bad pair skips only the CA half. Changed
    admin or AdGuard credentials are pushed to AdGuard and sni-router like a
    password change, every sign-in ends when the admin login changed, and
    the notice says so (internal #72). A backup from before internal #176 still
    restores, with a warning that its secrets were unprotected.

    `preview_token` is preview_restore()'s: the admin agreed to that
    list of switch changes, and nothing is restored if the list would be
    different now (internal #172). Each household switch the restore flips gets
    an Events row."""
    opened = _open_backup(raw, passphrase)
    data, secret_settings = opened.data, opened.secret_settings
    cert_pem, key_pem, unprotected = opened.cert_pem, opened.key_pem, opened.unprotected
    sealed = True if opened.sealed else None
    changes, token = _switch_preview(conn, raw, opened)
    if preview_token is not None and not hmac.compare_digest(preview_token, token):
        raise ServiceError(
            "settings.restore.preview_changed",
            "What this restore would change is different now. Nothing was restored: check the list again.",
            status=409)

    def credentials() -> dict:
        found = {key: db.get_setting(conn, key, "") for key in ("admin_username", "admin_password_hash",
                                                                 "adguard_username")}
        found["adguard_password"] = stored_secrets.get_secret(conn, "adguard_password")
        return found

    before = credentials()
    try:
        backup.restore_config(conn, data, secret_settings)
    except backup.RestoreError as exc:
        raise ServiceError("settings.restore.invalid", str(exc), params={"detail": str(exc)}) from None
    after = credentials()
    for change in changes:
        if change["person"] is None:
            system_events.log_event(
                conn, "integrations", "info",
                f"{change['name']} integration switched {'on' if change['enabled'] else 'off'} by a restored backup.")
    conn.commit()

    ca_parts: list[Notice] = []
    if cert_pem and key_pem:
        problem = validate_ca_cert_pair(cert_pem, key_pem)
        if problem:
            ca_parts.append(Notice("settings.restore.ca_invalid",
                                   f" CA certificate NOT restored ({problem}) -- the rest of the configuration was.",
                                   {"detail": problem}, level="warning"))
        elif (paths.cert.exists() and paths.cert.read_bytes() == cert_pem
              and paths.key.exists() and paths.key.read_bytes() == key_pem):
            # The same CA this box already has: no "re-trust every device",
            # and no identical .bak files piling up.
            ca_parts.append(Notice("settings.restore.ca_unchanged",
                                   " CA certificate unchanged (already matched what's currently installed)."))
        else:
            replace_ca_cert_pair(paths, cert_pem, key_pem)
            ca_parts.append(Notice("settings.restore.ca_replaced", f" {CA_CERT_RESTART_NOTICE}", level="warning"))

    credential_parts: list[Notice] = []
    if after["admin_username"] != before["admin_username"] or after["admin_password_hash"] != before["admin_password_hash"]:
        credential_parts.append(Notice("settings.restore.login_changed",
                                       " The dashboard login is now the one saved in the backup.", level="warning"))
        # Every existing sign-in was made with the old login (the internal planning notes).
        admin_sessions.revoke_all(conn)
    adguard_changed = (after["adguard_username"], after["adguard_password"]) != (
        before["adguard_username"], before["adguard_password"])
    if adguard_changed and after["adguard_username"] and after["adguard_password"]:
        credential_parts.append(sync_adguard_api_credentials(after["adguard_username"], after["adguard_password"]))
    # An older backup may carry the admin password as AdGuard's (internal #81).
    switched = ensure_separate_adguard_account(conn)
    if switched:
        credential_parts.append(Notice("settings.adguard.switched", " " + switched,
                                       {"username": ADGUARD_API_USERNAME}))
    secret_parts: list[Notice] = []
    if unprotected:
        secret_parts.append(Notice(
            "settings.restore.unprotected",
            " This backup held its passwords and the certificate's private key in plain text. Make a new backup "
            "now, then delete this file everywhere it was saved.", level="warning"))
    elif sealed is None:
        secret_parts.append(Notice(
            "settings.restore.no_secrets",
            " This was a configuration-only backup: this install's certificate, AdGuard account and YouTube API "
            "key were left as they are."))
        if db.get_setting(conn, "yt_enabled", "0") == "1" and not stored_secrets.get_secret(conn, "yt_api_key"):
            secret_parts.append(Notice(
                "settings.restore.youtube_key_missing",
                " YouTube is switched on but this install has no API key: enter it under Integrations > YouTube.",
                level="warning"))
    parts = ca_parts + credential_parts + secret_parts
    level = "warning" if any(p.level != "success" for p in parts) else "success"
    return chain(Notice("settings.restore.done", "Configuration restored.", level=level), parts)


# ---- admin login, AdGuard and sni-router credentials ----

ADGUARD_API_USERNAME = "optigate-api"


def sync_adguard_api_credentials(username: str, password: str) -> Notice:
    """Hands AdGuard the credential OptiGate uses for its API. Never raises:
    a failed sync is reported, it doesn't undo the save."""
    try:
        adguard_config_sync.sync_adguard_credentials(username, password)
    except adguard_config_sync.AdGuardConfigSyncError as exc:
        log.warning("AdGuard credential sync failed: %s", exc)
        return Notice(
            "settings.adguard.sync_failed",
            f" Could not update AdGuard's own login automatically ({exc}) -- AdGuard-dependent features "
            "(filter updates, SafeSearch, category blocking) may stop working until this is resolved.",
            {"detail": str(exc)}, level="warning",
        )
    return Notice(
        "settings.adguard.sync_pending",
        " AdGuard will switch to its restored login by itself within about 10 seconds (it restarts briefly "
        "to apply it, so DNS pauses for a moment).",
    )


def sync_sni_router_stats_login(username: str, password: str) -> Notice:
    """Pushes the admin login to sni-router's optional stats page and waits
    a few seconds for sni-router to apply it (internal #132). Never raises. Call
    with no database transaction open: it can wait up to ~6 s."""
    try:
        written = sni_router_config_sync.sync_sni_router_credentials(username, password)
    except sni_router_config_sync.SniRouterConfigSyncError as exc:
        log.warning("sni-router stats-page credential sync failed: %s", exc)
        return Notice(
            "settings.sni.failed",
            f" Could not update sni-router's own stats-page login automatically ({exc}) -- that page (an "
            "optional escape hatch, not required for normal use) may keep accepting the previous credential "
            "until this is resolved.",
            {"detail": str(exc)}, level="warning",
        )
    outcome = sni_router_config_sync.wait_for_apply(written)
    if outcome == "applied":
        return Notice("settings.sni.applied", " sni-router's stats-page login was updated too.")
    if outcome == "rejected":
        log.warning("sni-router rejected the new stats-page login file")
        return Notice(
            "settings.sni.rejected",
            " sni-router couldn't use the new stats-page login (HAProxy rejected the file), so that page keeps "
            "its previous login -- see 'docker logs optigate-sni-router'. Nothing else is affected.",
            level="warning",
        )
    return Notice(
        "settings.sni.pending",
        " sni-router's stats-page login should switch over within a few seconds; if it doesn't, the SNI "
        "routing card on the Health page says why.",
    )


def ensure_separate_adguard_account(conn) -> str | None:
    """internal #81: OptiGate's AdGuard API credential must not be the admin's own
    password. If the stored AdGuard password verifies against the admin
    password hash, replace it with a generated account handed to AdGuard
    via adguard_config_sync. Returns a message when it switched. Best
    effort: if AdGuard can't take the new login yet, nothing changes and
    the next start tries again."""
    stored = stored_secrets.get_secret(conn, "adguard_password")
    admin_hash = db.get_setting(conn, "admin_password_hash", "")
    if not stored or not admin_hash or not auth.verify_password(stored, admin_hash):
        return None
    new_password = secrets.token_urlsafe(32)
    try:
        adguard_config_sync.sync_adguard_credentials(ADGUARD_API_USERNAME, new_password)
    except adguard_config_sync.AdGuardConfigSyncError as exc:
        log.warning("couldn't switch AdGuard to its own account yet: %s", exc)
        return None
    db.set_setting(conn, "adguard_username", ADGUARD_API_USERNAME)
    stored_secrets.set_secret(conn, "adguard_password", new_password)
    conn.commit()
    message = (
        f"AdGuard's API now uses its own generated account ({ADGUARD_API_USERNAME}); "
        "your admin password is no longer stored in plain text."
    )
    system_events.log_event(conn, "adguard_account", "info", message)
    return message


def encrypt_stored_secrets(conn) -> list[str]:
    """Encrypts an AdGuard password or YouTube key still stored in plain
    text (an install from before internal #176); returns what it converted.
    Waits while an interception controller is running: it may still be an
    image from before this change, which can only read plain text. The
    controller converts them at its own start."""
    if health.interception_controller_is_up(conn):
        return []
    done = stored_secrets.encrypt_stored(conn)
    if done:
        system_events.log_event(conn, "stored_secrets", "info",
                                f"Now stored encrypted in the database: {', '.join(done)} (internal #176).")
        conn.commit()
    return done


def rehand_adguard_login_if_rejected(conn) -> bool:
    """If AdGuard answers "wrong login" to the credential OptiGate has
    stored (AdGuard was reset, and made up a login of its own), hands
    AdGuard the stored one again; AdGuard applies it within about 10
    seconds. OptiGate owns that login (internal #81), and since internal #176 no copy
    of it is left in .env for a reset AdGuard to pick up. True when it
    handed it over. Does nothing when AdGuard is unreachable."""
    url, username, password = _adguard_login(conn)
    if not url or not password:
        return False
    try:
        adguard_client.get_filters_status(url, username, password)
        return False
    except adguard_client.AdGuardError as exc:
        if exc.status_code != 401:
            return False
    try:
        adguard_config_sync.sync_adguard_credentials(username, password)
    except adguard_config_sync.AdGuardConfigSyncError as exc:
        log.warning("AdGuard rejects the stored login and it couldn't be handed over again: %s", exc)
        return False
    system_events.log_event(conn, "adguard_account", "info",
                            "AdGuard rejected OptiGate's stored login, so it was handed to AdGuard again.")
    conn.commit()
    return True


FIRST_RUN_PASSWORD_VARIABLES = ("DASHBOARD_PASSWORD", "ADGUARD_PASSWORD")


def leftover_first_run_passwords(conn, environ) -> list[str]:
    """The first-run password variables this container still holds
    although nothing reads them any more: the admin login and the AdGuard
    credential are already in the database (internal #176). setup.sh blanks them
    in .env; this is how a hand-made install finds out."""
    if not db.get_setting(conn, "admin_password_hash", ""):
        return []
    left = [name for name in FIRST_RUN_PASSWORD_VARIABLES if environ.get(name)]
    if "ADGUARD_PASSWORD" in left and not stored_secrets.get_secret(conn, "adguard_password"):
        left.remove("ADGUARD_PASSWORD")
    return left


def update_admin(conn, username: str, password: str, *, keep_token: str | None) -> Notice:
    """The dashboard's own admin login. A blank password keeps the current
    one; it's stored only as a PBKDF2 hash (internal #81). A new password ends
    every other sign-in and is pushed to sni-router's optional stats page.
    Validated before anything is written (internal #117, #118)."""
    username = (username or "").strip()
    if not username:
        raise ServiceError("settings.admin.username_required", "Admin username can't be empty.",
                           field="admin_username")
    if ":" in username or any(ord(ch) < 32 or ord(ch) == 127 for ch in username):
        # HTTP Basic Auth splits "user:password" at the first colon (internal #118).
        raise ServiceError("settings.admin.username_invalid",
                           "The admin username can't contain a colon or control characters.",
                           field="admin_username")
    username_changed = username != db.get_setting(conn, "admin_username", "")
    db.set_setting(conn, "admin_username", username)
    followups: list[Notice] = []
    if password:
        db.set_setting(conn, "admin_password_hash", auth.hash_password(password))
        # A new password ends every other sign-in, including a stolen
        # session; the admin making the change stays signed in (the internal planning notes).
        admin_sessions.revoke_all(conn, keep_token=keep_token)
    elif username_changed:
        followups.append(Notice("settings.admin.save_password_again",
                                " To use the new username on sni-router's stats page too, save your password again."))
    # Committed before the sni-router sync, which can wait a few seconds:
    # the write lock mustn't be held that long.
    conn.commit()
    if password:
        followups.append(sync_sni_router_stats_login(username, password))
    level = "warning" if any(f.level != "success" for f in followups) else "success"
    return chain(Notice("settings.admin.saved", "Saved.", level=level), followups)


# ---- filtering & AdGuard ----

BLOCK_PAGE_MODES = ("redirect", "terminate")


def adguard_ui_url(adguard_url: str, browser_host: str) -> str | None:
    """A link to AdGuard Home's own admin UI: the host the admin's browser
    used to reach this page (the stored adguard_url host is the container's
    loopback, wrong for a remote browser) and the port from adguard_url.
    None when AdGuard isn't configured."""
    if not adguard_url:
        return None
    try:
        adguard_port = urlparse(adguard_url).port
    except ValueError:
        return None
    if not adguard_port:
        return None
    return f"http://{browser_host.split(':')[0]}:{adguard_port}"


def update_filtering(conn, adguard_url: str, safesearch_enabled: bool, block_page_mode: str) -> Notice:
    """AdGuard's connection address, SafeSearch and the blocked-site
    experience, saved together. The AdGuard username/password are not set
    here (internal #81). A missing/odd mode must fail safe, never flip blocks to
    the certificate-requiring mode."""
    if block_page_mode not in BLOCK_PAGE_MODES:
        raise ServiceError("settings.filtering.bad_mode", "Invalid blocked-site experience option.",
                           field="block_page_mode")
    db.set_setting(conn, "adguard_url", (adguard_url or "").strip())
    db.set_setting(conn, "safesearch_enabled", "1" if safesearch_enabled else "0")
    db.set_setting(conn, "block_page_mode", block_page_mode)
    conn.commit()
    return Notice("settings.filtering.saved",
                  "Saved. Blocked-site experience takes effect on the next new connection, no restart needed.")


def _adguard_login(conn) -> tuple[str, str, str]:
    return (db.get_setting(conn, "adguard_url", ""), db.get_setting(conn, "adguard_username", "admin"),
            stored_secrets.get_secret(conn, "adguard_password"))


def sync_optigate_rewrite_now(conn) -> str | None:
    """Pushes the optigate.home DNS rewrite to AdGuard now (not only via
    the controller's cycle, which most installs don't run). None on success,
    else a human-readable reason. Never raises."""
    block_page_ip = optigate_rewrite.parse_block_page_ip(os.environ.get("DASHBOARD_URL"))
    if not block_page_ip:
        return "DASHBOARD_URL isn't set to a plain IP address (see the hint below)"
    url, username, password = _adguard_login(conn)
    if not url or not password:
        return "AdGuard's connection details aren't set (see the Ad-block card below)"
    try:
        optigate_rewrite.sync_optigate_rewrite(conn, url, username, password, block_page_ip)
    except adguard_client.AdGuardError as exc:
        return f"couldn't reach AdGuard: {exc}"
    return None


def refresh_adguard(conn) -> Notice:
    """"Check for filter updates now", which also re-pushes the
    optigate.home rewrite (a manual fix after AdGuard was reset)."""
    url, username, password = _adguard_login(conn)
    if not url or not password:
        raise ServiceError("settings.adguard.not_configured", "Set AdGuard's connection details below first.")
    try:
        updated = adguard_client.refresh_filters(url, username, password)
    except adguard_client.AdGuardError as exc:
        raise ServiceError("settings.adguard.unreachable", f"Couldn't reach AdGuard: {exc}",
                           params={"detail": str(exc)}, status=502) from None
    rewrite_problem = sync_optigate_rewrite_now(conn)
    followups = [] if rewrite_problem is None else [Notice(
        "settings.adguard.rewrite_problem", f" (optigate.home not active: {rewrite_problem})",
        {"problem": rewrite_problem}, level="warning")]
    if updated:
        main = Notice("settings.adguard.refreshed", f"Checked now -- {updated} list(s) had new content.",
                      {"count": updated})
    else:
        main = Notice("settings.adguard.up_to_date", "Checked now -- everything was already up to date.")
    return chain(main, followups)


def optigate_rewrite_status(conn, adguard_url: str, adguard_username: str, adguard_password: str) -> str:
    """Live check (calls AdGuard) of the troubleshooting address, so a gap
    is visible on the page instead of silently invisible. Never writes."""
    block_page_ip = optigate_rewrite.parse_block_page_ip(os.environ.get("DASHBOARD_URL"))
    if not block_page_ip:
        return "not active -- DASHBOARD_URL isn't set to a plain IP address"
    if not adguard_url or not adguard_password:
        return "not active -- AdGuard's connection details aren't set"
    desired_domain = db.optigate_hostname(conn)
    try:
        current = adguard_client.get_rewrites(adguard_url, adguard_username, adguard_password)
    except adguard_client.AdGuardError as exc:
        # 401: AdGuard is up but rejects the stored login (e.g. it's still
        # switching over after a credential change) -- distinguished so
        # troubleshooting points at the right fix.
        if exc.status_code == 401:
            return (
                "couldn't check -- AdGuard rejected this login. If you changed the admin "
                "password in the last few seconds, AdGuard may still be switching over; "
                "otherwise check that the adguard container is up to date and running"
            )
        return "couldn't check -- AdGuard isn't reachable right now"
    if any(
        isinstance(r, dict) and r.get("domain") == desired_domain and r.get("answer") == block_page_ip
        for r in current
    ):
        return f"live -- resolves to {block_page_ip}"
    return "not active yet -- click Save below to push it"


def rewrite_status(conn) -> dict:
    """{"live": bool, "status": the sentence} for the API's lazy check."""
    url, _username, password = _adguard_login(conn)
    username = db.get_setting(conn, "adguard_username", "") or db.get_setting(conn, "admin_username", "")
    status = optigate_rewrite_status(conn, url, username, password)
    return {"live": status.startswith("live"), "status": status, "host": db.optigate_hostname(conn)}


# ---- category catalog ----

def refresh_catalog(conn) -> Notice:
    """An immediate catalog refresh; a failure leaves the existing catalog
    (bundled seed or last good sync) untouched."""
    try:
        count = category_catalog_sync.sync_category_catalog(conn)
    except category_fetch.CategoryFetchError as exc:
        raise ServiceError("settings.catalog.unreachable", f"Couldn't reach the category catalog source: {exc}",
                           params={"detail": str(exc)}, status=502) from None
    return Notice("settings.catalog.refreshed", f"Checked now -- catalog has {count} categories.", {"count": count})


def set_region_specific(conn, on: bool) -> Notice:
    db.set_setting(conn, "show_region_specific_categories", "1" if on else "0")
    conn.commit()
    return Notice("settings.catalog.saved", "Saved.")


# ---- network ----

# Kept in step with controller/network_sweep.DEFAULT_INTERVAL_MINUTES by
# hand: the dashboard image doesn't contain controller/.
DEFAULT_NETWORK_SWEEP_INTERVAL_MINUTES = 60


def parse_local_network(raw: str) -> str:
    """Canonical, space-separated IPv4 CIDRs (commas or spaces accepted; a
    bare IP becomes /32, a dotted netmask a prefix length). One bad token
    used to make every address "off-LAN" (internal #65), and forms nftables-
    manager's parser didn't accept silently installed nothing (internal #89)."""
    networks: list[str] = []
    for token in re.split(r"[\s,]+", (raw or "").strip()):
        if not token:
            continue
        try:
            network = ipaddress.ip_network(token, strict=False)
        except ValueError:
            raise ServiceError("settings.network.bad_network",
                               f"{token!r} isn't a network address like 192.168.1.0/24. Nothing was saved.",
                               params={"token": token}, field="local_network") from None
        if network.version != 4:
            raise ServiceError("settings.network.ipv6",
                               f"{token!r} is IPv6; only IPv4 networks are supported here. Nothing was saved.",
                               params={"token": token}, field="local_network")
        if str(network) not in networks:
            networks.append(str(network))
    return " ".join(networks)


def update_network(conn, *, local_network: str, sweep_enabled: bool, interval_minutes, arp_stall_detector: bool,
                   snat: bool) -> Notice:
    """One atomic save: either everything saves or nothing does. The
    controller re-reads the sweep settings every tick, so no restart."""
    value = parse_local_network(local_network)
    try:
        interval = int(str(interval_minutes).strip())
        if interval < 1:
            raise ValueError
    except (TypeError, ValueError):
        raise ServiceError("settings.network.bad_interval", "Interval must be a whole number of minutes, 1 or more.",
                           field="network_sweep_interval_minutes") from None
    with db.transaction(conn):
        db.set_setting(conn, "local_network", value)
        db.set_setting(conn, "network_sweep_enabled", "1" if sweep_enabled else "0")
        db.set_setting(conn, "network_sweep_interval_minutes", str(interval))
        db.set_setting(conn, "arp_stall_detector_enabled", "1" if arp_stall_detector else "0")
        db.set_setting(conn, "snat_enabled", "1" if snat else "0")
    if not value:
        return Notice("settings.network.saved_no_lan",
                      "Saved. LAN restriction disabled -- access is now controlled only by each device's own rules.")
    if not sweep_enabled:
        return Notice("settings.network.saved_sweep_off", "Saved. Network discovery sweep is now off.")
    return Notice("settings.network.saved", f"Saved. Sweeping every {interval} minute(s).", {"count": interval})


def run_network_sweep(conn) -> Notice:
    """Writes a timestamp controller/network_sweep.py's loop consumes within
    ~30 s (the dashboard can't call the controller directly). Queued either
    way; the message says plainly when nothing is running to act on it."""
    db.set_setting(conn, "network_sweep_run_now_requested_at", db.now_iso())
    conn.commit()
    if not health.interception_controller_is_up(conn):
        return Notice(
            "settings.sweep.queued_not_running",
            "Queued, but the interception profile isn't running right now, so nothing will act on it yet -- "
            "start it first (docker compose --profile interception up -d). This request will still run the "
            "moment it comes up.",
            level="warning",
        )
    return Notice("settings.sweep.requested", "Requested -- will run within about 30 seconds.")


# ---- household ----

# A DNS label; no dots: only the first part of <prefix>.home can change.
OPTIGATE_PREFIX_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")


def update_household(conn, time_zone: str, prefix: str) -> Notice:
    """The household time zone and the troubleshooting hostname, saved
    together; then the rewrite is pushed to AdGuard and the real outcome
    reported."""
    time_zone = (time_zone or "").strip()
    if time_zone not in zoneinfo.available_timezones():
        raise ServiceError("settings.household.bad_zone", "That doesn't look like a real time zone.",
                           field="household_time_zone")
    prefix = (prefix or "").strip().lower() or db.DEFAULT_OPTIGATE_HOSTNAME_PREFIX
    if not OPTIGATE_PREFIX_RE.match(prefix):
        raise ServiceError(
            "settings.household.bad_prefix",
            "Invalid address -- letters, numbers, and hyphens only (no dots; the .home suffix is fixed and "
            "can't be changed).",
            field="optigate_hostname_prefix",
        )
    renamed = f"{prefix}.home" != db.optigate_hostname(conn)
    with db.transaction(conn):
        db.set_setting(conn, "household_time_zone", time_zone)
        db.set_setting(conn, "optigate_hostname_prefix", prefix)
    problem = sync_optigate_rewrite_now(conn)
    host = f"{prefix}.home"
    if problem is None and renamed:
        # Squid reads the block page's address when the proxy starts
        # (proxy/entrypoint.sh, internal #209).
        return Notice("settings.household.saved_renamed",
                      f"Saved and pushed to AdGuard -- {host} is live now. Restart the proxy container so its "
                      "block page uses the new address.", {"host": host})
    if problem is None:
        return Notice("settings.household.saved_live", f"Saved and pushed to AdGuard -- {host} is live now.",
                      {"host": host})
    return Notice("settings.household.saved_pending",
                  f"Saved -- {host} will take effect once you fix this: {problem}.",
                  {"host": host, "problem": problem}, level="error")


# ---- devices & data ----

def set_device_stale_days(conn, raw) -> Notice:
    value = "" if raw is None else str(raw).strip()
    if not value:
        db.set_setting(conn, "device_stale_days", "")
        conn.commit()
        return Notice("settings.stale.off", "Saved. Outdated-device cleanup is now off.")
    try:
        days = int(value)
        if days < 1:
            raise ValueError
    except ValueError:
        raise ServiceError("settings.stale.invalid", "Enter a whole number of days (1 or more).",
                           field="device_stale_days") from None
    db.set_setting(conn, "device_stale_days", str(days))
    conn.commit()
    return Notice("settings.stale.saved", "Saved.")


def cleanup_stale_devices(conn) -> Notice:
    """Deletes exactly what the review table shows (same query)."""
    days = db.get_setting(conn, "device_stale_days", "")
    if not days:
        raise ServiceError("settings.stale.no_threshold", "Set a threshold first.")
    stale = devices_service.stale_devices(conn, int(days))
    if not stale:
        return Notice("settings.stale.nothing", "Nothing to clean up.")
    with db.transaction(conn):
        placeholders = ",".join("?" * len(stale))
        conn.execute(f"DELETE FROM devices WHERE id IN ({placeholders})", tuple(d["id"] for d in stale))
    n = len(stale)
    return Notice("settings.stale.cleaned", f"Removed {n} device{'s' if n != 1 else ''}.", {"count": n})


# ---- the page ----

def _assignment_json(d) -> dict:
    if d["ignored"]:
        return {"kind": "ignored"}
    if d["display_name"]:
        return {"kind": "user", "id": d["user_id"], "label": d["display_name"]}
    if d["group_name"]:
        return {"kind": "group", "id": d["group_id"], "label": d["group_name"]}
    return {"kind": "none"}


def settings_view(conn, *, browser_host: str, ca_paths: CaPaths) -> dict:
    """Everything the Settings page shows except the live rewrite status
    (its own request: it calls AdGuard). Never any secret."""
    admin_username = db.get_setting(conn, "admin_username", "")
    adguard_url = db.get_setting(conn, "adguard_url", "")
    # Normally the generated API account; a setup.sh install starts with its
    # own until the first save, so show the one actually stored (internal #118).
    adguard_username = db.get_setting(conn, "adguard_username", "") or admin_username
    stale_days = db.get_setting(conn, "device_stale_days", "")
    stale = devices_service.stale_devices(conn, int(stale_days)) if stale_days else []
    zone_raw = db.get_setting(conn, "household_time_zone", "")
    last_run_at = db.get_setting(conn, "network_sweep_last_run_at", "")
    return {
        "security": {"admin_username": admin_username, "ca_cert": ca_cert_info(ca_paths.cert)},
        "catalog": {
            "show_region_specific_categories": db.get_setting(conn, "show_region_specific_categories", "0") == "1",
            "last_synced_at": iso_utc(conn.execute("SELECT MAX(updated_at) AS t FROM category_catalog").fetchone()["t"]),
        },
        "filtering": {
            "adguard_url": adguard_url,
            "adguard_configured": bool(adguard_url and stored_secrets.get_secret(conn, "adguard_password")),
            "adguard_username": adguard_username,
            "adguard_ui_url": adguard_ui_url(adguard_url, browser_host),
            "safesearch_enabled": db.get_setting(conn, "safesearch_enabled", "0") == "1",
            "block_page_mode": db.get_setting(conn, "block_page_mode", "terminate"),
        },
        "network": {
            "local_network": db.get_setting(conn, "local_network", ""),
            "network_sweep_enabled": db.get_setting(conn, "network_sweep_enabled", "1") == "1",
            "network_sweep_interval_minutes": int(db.get_setting(
                conn, "network_sweep_interval_minutes", str(DEFAULT_NETWORK_SWEEP_INTERVAL_MINUTES)) or 0),
            "arp_stall_detector_enabled": db.get_setting(conn, "arp_stall_detector_enabled", "1") == "1",
            "snat_enabled": db.get_setting(conn, "snat_enabled", "0") == "1",
            "sweep_status": {
                "last_run_at": iso_utc(last_run_at) if last_run_at else None,
                "host_count": int(db.get_setting(conn, "network_sweep_last_host_count", "0") or 0),
            },
            "interception_controller_is_up": health.interception_controller_is_up(conn),
        },
        "household": {
            "household_time_zone": zone_raw or "UTC",
            "household_time_zone_unset": not zone_raw,
            "optigate_hostname_prefix": db.get_setting(conn, "optigate_hostname_prefix",
                                                       db.DEFAULT_OPTIGATE_HOSTNAME_PREFIX),
        },
        "devices": {
            "device_stale_days": int(stale_days) if stale_days else None,
            "stale_devices": [
                {"id": d["id"], "mac_address": d["mac_address"], "label": d["label"],
                 "assignment": _assignment_json(d), "network_last_seen": iso_utc(d["network_last_seen"])}
                for d in stale
            ],
        },
    }

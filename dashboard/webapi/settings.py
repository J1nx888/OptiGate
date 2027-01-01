"""Settings API (the internal planning notes creates it with the interface switch; step 19
fills in the rest of the Settings page, the internal planning notes section 3)."""
from __future__ import annotations

from flask import Response, jsonify, request

import admin_sessions
import dns_resolver
from services.result import ServiceError
from services.settings_accounts import AdminLogin
from services.settings import SettingsPage
from services.settings_backup import (
    BACKUP_KINDS, BACKUP_PASSPHRASE_MAX_LENGTH, BACKUP_UPLOAD_MAX_BYTES, RESTORE_REQUEST_MAX_BYTES, BackupAudit,
)
from services.settings_ca import CA_UPLOAD_MAX_BYTES, CaAudit, CaPaths
from webapi import context, payload, reauth, responses
from webapi.errors import ApiError
from webapi.known_browser import KnownBrowser


def _page() -> SettingsPage:
    cert, key = context.deps().ca_paths()
    return SettingsPage(context.conn(), CaPaths(cert, key))


def _read_upload(field: str, limit: int) -> bytes | None:
    """The file's bytes, reading at most limit + 1 so an oversized upload is
    never buffered whole (the service rejects anything over the limit)."""
    upload = request.files.get(field)
    if upload is None or not upload.filename:
        return None
    return upload.read(limit + 1)


def _record_refusal(conn, *, client_ip: str) -> None:
    BackupAudit(conn).refused(client_ip=client_ip)


def _confirm_admin_password(password: str) -> None:
    """A signed-in session alone must not be enough to take a backup off the
    box (internal #176), or to replace everything with one (internal #463)."""
    reauth.confirm_admin_password(password, error_code="settings.backup.wrong_password",
                                  record_refusal=_record_refusal)


def _record_admin_change_refusal(conn, *, client_ip: str) -> None:
    AdminLogin(conn).refused(client_ip=client_ip)


def _record_ca_refusal(conn, *, client_ip: str) -> None:
    CaAudit(conn).refused(client_ip=client_ip)


def _confirm_ca_change(password: str) -> None:
    """A new CA is trusted by every device: a pair whose key is known decrypts
    their HTTPS, so replacing it asks for the password like a backup does."""
    reauth.confirm_admin_password(password, error_code="settings.ca.wrong_password",
                                  record_refusal=_record_ca_refusal)


def register(bp) -> None:
    @bp.get("/settings")
    def settings_page_data():
        return jsonify(_page().view())

    @bp.get("/settings/optigate-rewrite-status")
    def settings_rewrite_status():
        """Separate (D19-2): it reads the DNS App's status file."""
        return jsonify(_page().rewrite.status_view())

    @bp.put("/settings/admin")
    def settings_update_admin():
        """{"admin_username", "admin_password" (blank keeps it), "current_password"}: a signed-in session
        alone must not be enough to take the login over (internal #463)."""
        body = payload.json_body()
        reauth.confirm_admin_password(body.text("current_password", strip=False, max_len=1000),
                                      error_code="settings.admin.wrong_password",
                                      record_refusal=_record_admin_change_refusal, field="current_password")
        notice = _page().admin.update(
            body.text("admin_username", max_len=200), body.text("admin_password", strip=False, max_len=1000),
            keep_token=request.cookies.get(admin_sessions.COOKIE_NAME),
        )
        response = responses.notice(notice, admin_username=(body.text("admin_username", max_len=200)))
        # A new password forgets every browser; this one stays known.
        KnownBrowser(context.conn()).remember(response, secure=request.is_secure)
        return response

    @bp.post("/settings/ca-cert/regenerate")
    def settings_regenerate_ca():
        """{"ca_org", "ca_common_name", "admin_password"}."""
        body = payload.json_body()
        _confirm_ca_change(body.text("admin_password", strip=False, max_len=1024))
        return responses.notice(_page().ca.regenerate(
            body.text("ca_org", max_len=500), body.text("ca_common_name", max_len=500)))

    @bp.post("/settings/ca-cert/upload")
    def settings_upload_ca():
        """Multipart: ca_cert_file, ca_key_file and admin_password."""
        limit = CA_UPLOAD_MAX_BYTES
        _confirm_ca_change(request.form.get("admin_password", "")[:1024])
        return responses.notice(_page().ca.upload(
            _read_upload("ca_cert_file", limit), _read_upload("ca_key_file", limit)))

    @bp.post("/settings/backup")
    def settings_backup():
        """{"kind": "full" | "config", "admin_password", "passphrase"}: the
        zip itself. A POST so the passwords travel in the body and the CSRF
        check applies; the admin password is confirmed again (internal #176)."""
        body = payload.json_body()
        kind = body.choice("kind", BACKUP_KINDS)
        passphrase = body.text("passphrase", strip=False, max_len=BACKUP_PASSPHRASE_MAX_LENGTH)
        _confirm_admin_password(body.text("admin_password", strip=False, max_len=1024))
        page = _page()
        data, filename = page.backup.zip(kind, passphrase)
        page.backup_audit.downloaded(kind=kind, client_ip=request.remote_addr or "unknown")
        return Response(data, mimetype="application/zip", headers={
            "Content-Disposition": f"attachment; filename={filename}", "Cache-Control": "no-store"})

    @bp.post("/settings/backup/restore/preview")
    def settings_restore_preview():
        """Step one of a restore: what it would do to the integration
        switches, and the token that agrees to it (internal #172). Writes nothing."""
        request.max_content_length = RESTORE_REQUEST_MAX_BYTES
        raw = _read_upload("backup_file", BACKUP_UPLOAD_MAX_BYTES)
        passphrase = request.form.get("passphrase", "")[:BACKUP_PASSPHRASE_MAX_LENGTH]
        return jsonify(_page().restore.preview(raw, passphrase))

    @bp.post("/settings/backup/restore")
    def settings_restore():
        """Step two: the same file again, with the preview's token and the admin password."""
        request.max_content_length = RESTORE_REQUEST_MAX_BYTES
        raw = _read_upload("backup_file", BACKUP_UPLOAD_MAX_BYTES)
        passphrase = request.form.get("passphrase", "")[:BACKUP_PASSPHRASE_MAX_LENGTH]
        token = request.form.get("preview_token", "")[:200]
        if raw is not None and not token:
            raise ApiError(400, "settings.restore.preview_required",
                           "Check what this restore will change first, then agree to it.")
        if raw is not None:
            _confirm_admin_password(request.form.get("admin_password", "")[:BACKUP_PASSPHRASE_MAX_LENGTH])
        return responses.notice(_page().restore.restore(raw, passphrase, preview_token=token or None))

    @bp.put("/settings/filtering")
    def settings_update_filtering():
        """What is absent stays as it is."""
        body = payload.json_body()
        engines = body.text_list("safesearch_engines", max_items=20) if body.has("safesearch_engines") else None
        return responses.notice(_page().filtering.update(
            safesearch_enabled=body.optional_flag("safesearch_enabled"),
            block_page_mode=body.optional_text("block_page_mode", max_len=20), safesearch_engines=engines))

    @bp.put("/settings/resolver")
    def settings_update_resolver():
        """{"mode": "forward" | "recursive", "forwarders": [at most 10], "protocol", "dnssec_validation",
        "backup": [preset id, ...] ([] for none)}. An absent backup stays as it is."""
        body = payload.json_body()
        backup = body.text_list("backup", max_items=len(dns_resolver.PRESETS)) if body.has("backup") else None
        return responses.notice(_page().resolver.update(
            mode=body.text("mode", max_len=20),
            forwarders=body.text_list("forwarders", max_items=10), protocol=body.text("protocol", max_len=10),
            dnssec_validation=body.flag("dnssec_validation"), backup=backup))

    @bp.put("/settings/protections")
    def settings_update_protections():
        """{"aaaa_filter": bool, "rebinding": bool, "rebinding_allowed": [name, ...]}.
        An omitted switch stays on."""
        body = payload.json_body()
        return responses.notice(_page().protections.update(
            aaaa_filter=body.flag("aaaa_filter", default=True),
            rebinding=body.flag("rebinding", default=True), rebinding_allowed=body.text_list("rebinding_allowed")))

    @bp.post("/settings/category-catalog/refresh")
    def settings_refresh_catalog():
        payload.json_body()
        return responses.notice(_page().catalog.refresh())

    @bp.put("/settings/category-catalog")
    def settings_update_catalog():
        body = payload.json_body()
        return responses.notice(_page().catalog.set_region_specific(body.flag("show_region_specific_categories")))

    @bp.put("/settings/network")
    def settings_update_network():
        """What is absent stays as it is. An empty "local_network" turns the home-address check off."""
        body = payload.json_body()
        interval = body.raw("network_sweep_interval_minutes")
        given = body.has("network_sweep_interval_minutes")
        if given and (isinstance(interval, bool) or not isinstance(interval, (int, str))):
            raise ServiceError("settings.network.bad_interval",
                               "Interval must be a whole number of minutes, 1 or more.",
                               field="network_sweep_interval_minutes")
        return responses.notice(_page().network.update(
            local_network=body.optional_text("local_network", max_len=2000),
            sweep_enabled=body.optional_flag("network_sweep_enabled"), interval_minutes=interval,
            arp_stall_detector=body.optional_flag("arp_stall_detector_enabled"),
            snat=body.optional_flag("snat_enabled")))

    @bp.post("/settings/network-sweep/run")
    def settings_run_sweep():
        payload.json_body()
        return responses.notice(_page().network.run_sweep())

    @bp.put("/settings/household")
    def settings_update_household():
        """What is absent stays as it is. A blank "optigate_hostname_prefix" is the default one."""
        body = payload.json_body()
        return responses.notice(_page().household.update(
            time_zone=body.optional_text("household_time_zone", max_len=64),
            prefix=body.optional_text("optigate_hostname_prefix", max_len=63)))

    @bp.put("/settings/device-stale-days")
    def settings_update_stale_days():
        body = payload.json_body()
        days = body.raw("device_stale_days")
        if isinstance(days, bool) or not (days is None or isinstance(days, (int, str))):
            raise ServiceError("settings.stale.invalid", "Enter a whole number of days (1 or more).",
                               field="device_stale_days")
        return responses.notice(_page().devices.set_days(days))

    @bp.post("/devices/cleanup-stale")
    def settings_cleanup_stale():
        payload.json_body()
        return responses.notice(_page().devices.cleanup())

"""Settings API (the internal planning notes creates it with the interface switch; step 19
fills in the rest of the Settings page, the internal planning notes section 3)."""
from __future__ import annotations

from flask import Response, jsonify, request

import admin_sessions
from services import settings as settings_service
from services.result import ServiceError
from webapi import context, payload, responses
from webapi.errors import ApiError


def _ca_paths() -> settings_service.CaPaths:
    cert, key = context.deps().ca_paths()
    return settings_service.CaPaths(cert, key)


def _read_upload(field: str, limit: int) -> bytes | None:
    """The file's bytes, reading at most limit + 1 so an oversized upload is
    never buffered whole (the service rejects anything over the limit)."""
    upload = request.files.get(field)
    if upload is None or not upload.filename:
        return None
    return upload.read(limit + 1)


def _confirm_admin_password(password: str) -> None:
    """A signed-in session alone must not be enough to take a backup off the
    box (internal #176). Wrong attempts count against the same per-address budget
    as the login page. 403, not 401: the session itself is still valid."""
    deps = context.deps()
    client_ip = request.remote_addr or "unknown"
    if deps.login_limiter.is_limited(client_ip):
        raise ApiError(429, "auth.rate_limited", "Too many failed login attempts. Wait a minute and try again.",
                       headers={"Retry-After": "60"})
    conn = context.conn()
    if not settings_service.admin_password_matches(conn, password):
        deps.login_limiter.record_failure(client_ip)
        settings_service.record_backup_refusal(conn, client_ip=client_ip)
        raise ApiError(403, "settings.backup.wrong_password", "That isn't the admin password.",
                       field="admin_password")


def register(bp) -> None:
    @bp.get("/settings")
    def settings_page_data():
        return jsonify(settings_service.settings_view(
            context.conn(), browser_host=request.host, ca_paths=_ca_paths()))

    @bp.get("/settings/optigate-rewrite-status")
    def settings_rewrite_status():
        """Separate and lazy: it calls AdGuard over the network (D19-2)."""
        return jsonify(settings_service.rewrite_status(context.conn()))

    @bp.put("/settings/admin")
    def settings_update_admin():
        body = payload.json_body()
        conn = context.conn()
        notice = settings_service.update_admin(
            conn, body.text("admin_username", max_len=200), body.text("admin_password", strip=False, max_len=1000),
            keep_token=request.cookies.get(admin_sessions.COOKIE_NAME),
        )
        return responses.notice(notice, admin_username=(body.text("admin_username", max_len=200)))

    @bp.post("/settings/ca-cert/regenerate")
    def settings_regenerate_ca():
        body = payload.json_body()
        return responses.notice(settings_service.regenerate_ca(
            _ca_paths(), body.text("ca_org", max_len=500), body.text("ca_common_name", max_len=500)))

    @bp.post("/settings/ca-cert/upload")
    def settings_upload_ca():
        limit = settings_service.CA_UPLOAD_MAX_BYTES
        return responses.notice(settings_service.upload_ca(
            _ca_paths(), _read_upload("ca_cert_file", limit), _read_upload("ca_key_file", limit)))

    @bp.post("/settings/backup")
    def settings_backup():
        """{"kind": "full" | "config", "admin_password", "passphrase"}: the
        zip itself. A POST so the passwords travel in the body and the CSRF
        check applies; the admin password is confirmed again (internal #176)."""
        body = payload.json_body()
        kind = body.choice("kind", settings_service.BACKUP_KINDS)
        passphrase = body.text("passphrase", strip=False, max_len=settings_service.BACKUP_PASSPHRASE_MAX_LENGTH)
        _confirm_admin_password(body.text("admin_password", strip=False, max_len=1024))
        conn = context.conn()
        data, filename = settings_service.backup_zip(conn, _ca_paths(), kind=kind, passphrase=passphrase)
        settings_service.record_backup_download(conn, kind=kind, client_ip=request.remote_addr or "unknown")
        return Response(data, mimetype="application/zip", headers={
            "Content-Disposition": f"attachment; filename={filename}", "Cache-Control": "no-store"})

    @bp.post("/settings/backup/restore/preview")
    def settings_restore_preview():
        """Step one of a restore: what it would do to the integration
        switches, and the token that agrees to it (internal #172). Writes nothing."""
        raw = _read_upload("backup_file", settings_service.BACKUP_UPLOAD_MAX_BYTES)
        passphrase = request.form.get("passphrase", "")[:settings_service.BACKUP_PASSPHRASE_MAX_LENGTH]
        return jsonify(settings_service.preview_restore(context.conn(), raw, passphrase))

    @bp.post("/settings/backup/restore")
    def settings_restore():
        """Step two: the same file again, with the preview's token."""
        raw = _read_upload("backup_file", settings_service.BACKUP_UPLOAD_MAX_BYTES)
        passphrase = request.form.get("passphrase", "")[:settings_service.BACKUP_PASSPHRASE_MAX_LENGTH]
        token = request.form.get("preview_token", "")[:200]
        if raw is not None and not token:
            raise ApiError(400, "settings.restore.preview_required",
                           "Check what this restore will change first, then agree to it.")
        return responses.notice(settings_service.restore_backup(
            context.conn(), raw, _ca_paths(), passphrase, preview_token=token or None))

    @bp.put("/settings/filtering")
    def settings_update_filtering():
        body = payload.json_body()
        return responses.notice(settings_service.update_filtering(
            context.conn(), body.text("adguard_url", max_len=500), body.flag("safesearch_enabled"),
            body.text("block_page_mode", max_len=20, default="terminate")))

    @bp.post("/settings/adguard/refresh")
    def settings_refresh_adguard():
        payload.json_body()
        return responses.notice(settings_service.refresh_adguard(context.conn()))

    @bp.post("/settings/category-catalog/refresh")
    def settings_refresh_catalog():
        payload.json_body()
        return responses.notice(settings_service.refresh_catalog(context.conn()))

    @bp.put("/settings/category-catalog")
    def settings_update_catalog():
        body = payload.json_body()
        return responses.notice(settings_service.set_region_specific(
            context.conn(), body.flag("show_region_specific_categories")))

    @bp.put("/settings/network")
    def settings_update_network():
        body = payload.json_body()
        interval = body.raw("network_sweep_interval_minutes")
        if isinstance(interval, bool) or not isinstance(interval, (int, str)):
            raise ServiceError("settings.network.bad_interval",
                               "Interval must be a whole number of minutes, 1 or more.",
                               field="network_sweep_interval_minutes")
        return responses.notice(settings_service.update_network(
            context.conn(), local_network=body.text("local_network", max_len=2000),
            sweep_enabled=body.flag("network_sweep_enabled"), interval_minutes=interval,
            arp_stall_detector=body.flag("arp_stall_detector_enabled"), snat=body.flag("snat_enabled")))

    @bp.post("/settings/network-sweep/run")
    def settings_run_sweep():
        payload.json_body()
        return responses.notice(settings_service.run_network_sweep(context.conn()))

    @bp.put("/settings/household")
    def settings_update_household():
        body = payload.json_body()
        return responses.notice(settings_service.update_household(
            context.conn(), body.text("household_time_zone", max_len=64),
            body.text("optigate_hostname_prefix", max_len=63)))

    @bp.put("/settings/device-stale-days")
    def settings_update_stale_days():
        body = payload.json_body()
        days = body.raw("device_stale_days")
        if isinstance(days, bool) or not (days is None or isinstance(days, (int, str))):
            raise ServiceError("settings.stale.invalid", "Enter a whole number of days (1 or more).",
                               field="device_stale_days")
        return responses.notice(settings_service.set_device_stale_days(context.conn(), days))

    @bp.post("/devices/cleanup-stale")
    def settings_cleanup_stale():
        payload.json_body()
        return responses.notice(settings_service.cleanup_stale_devices(context.conn()))

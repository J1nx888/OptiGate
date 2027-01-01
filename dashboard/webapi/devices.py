"""Devices API (the internal planning notes)."""
from __future__ import annotations

import ipaddress

from flask import Response, jsonify, request

from services import devices, pagination
from services.result import ServiceError
from webapi import context, payload, responses

# Thousands of devices fit well under this; the classic route had only the
# global request limit (D17-2).
MAX_IMPORT_BYTES = 1_000_000


def register(bp) -> None:
    @bp.get("/devices")
    def list_devices():
        page, per_page = pagination.parse_pagination(
            request.args, default_per_page=pagination.DEFAULT_LIST_PAGE_SIZE,
            options=pagination.LIST_PAGE_SIZE_OPTIONS,
        )
        q = (request.args.get("q") or "").strip()[:200]
        view = devices.list_view(context.conn(), q, request.args.get("owner") or "", page, per_page)
        info = view.pop("page")
        return responses.paginated(view.pop("items"), info, **view)

    @bp.post("/devices")
    def create_device():
        body = payload.json_body()
        notice = devices.add_device(
            context.conn(), body.text("mac_address", max_len=40), body.text("label", max_len=200),
            body.text("assignment", max_len=40),
        )
        return responses.notice(notice, status=201)

    @bp.post("/devices/import")
    def import_devices():
        upload = request.files.get("csv_file")
        if upload is None or not upload.filename:
            raise ServiceError("devices.import.no_file", "Choose a CSV file first.", field="csv_file")
        data = upload.read(MAX_IMPORT_BYTES + 1)
        if len(data) > MAX_IMPORT_BYTES:
            raise ServiceError("devices.import.too_large", "That CSV is too large (1 MB max).", field="csv_file")
        return responses.notice(devices.import_csv(context.conn(), data))

    @bp.get("/devices/export.csv")
    def export_devices():
        return Response(
            devices.export_csv(context.conn()), mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=devices.csv"},
        )

    @bp.get("/devices/<int:device_id>")
    def get_device(device_id: int):
        return jsonify(devices.detail(context.conn(), device_id))

    @bp.patch("/devices/<int:device_id>")
    def patch_device(device_id: int):
        """What is absent stays as it is; an empty "label" clears the name."""
        body = payload.json_body()
        conn = context.conn()
        devices.device_or_404(conn, device_id)
        notice = devices.update_device(
            conn, device_id, label=body.optional_text("label", max_len=200),
            assignment=body.optional_text("assignment", max_len=40),
            bump_enabled=body.optional_flag("bump_enabled"), bypass_login_on=body.optional_flag("bypass_login"),
        )
        return responses.notice(notice)

    @bp.delete("/devices/<int:device_id>")
    def delete_device(device_id: int):
        conn = context.conn()
        devices.device_or_404(conn, device_id)
        return responses.notice(devices.delete_device(conn, device_id))

    def _one(device_id: int, action):
        payload.json_body()
        conn = context.conn()
        devices.device_or_404(conn, device_id)
        return responses.notice(action(conn, device_id))

    @bp.post("/devices/<int:device_id>/bypass-login")
    def device_bypass_login(device_id: int):
        return _one(device_id, devices.bypass_login)

    @bp.post("/devices/<int:device_id>/dismiss-pending")
    def device_dismiss_pending(device_id: int):
        return _one(device_id, devices.dismiss_pending)

    @bp.post("/devices/<int:device_id>/pause")
    def device_pause(device_id: int):
        return _one(device_id, devices.pause_device)

    @bp.post("/devices/<int:device_id>/resume")
    def device_resume(device_id: int):
        return _one(device_id, devices.resume_device)

    @bp.post("/devices/pause-all")
    def devices_pause_all():
        payload.json_body()
        # request.remote_addr is the real client (waitress trusts
        # dashboard-tls's X-Forwarded-For for one hop): it stays online.
        return responses.notice(devices.pause_all(context.conn(), request.remote_addr))

    @bp.post("/devices/resume-all")
    def devices_resume_all():
        payload.json_body()
        return responses.notice(devices.resume_all(context.conn()))

    @bp.post("/devices/bulk-assign-group")
    def devices_bulk_assign_group():
        body = payload.json_body()
        return responses.notice(devices.bulk_assign_group(
            context.conn(), body.id_set("ids"), body.integer("group_id", required=False)))

    @bp.post("/devices/bulk-ignore")
    def devices_bulk_ignore():
        body = payload.json_body()
        return responses.notice(devices.bulk_set_ignored(context.conn(), body.id_set("ids"), body.flag("ignored")))

    @bp.post("/devices/bulk-pause")
    def devices_bulk_pause():
        return responses.notice(devices.bulk_pause(context.conn(), payload.json_body().id_set("ids")))

    @bp.post("/devices/bulk-resume")
    def devices_bulk_resume():
        return responses.notice(devices.bulk_resume(context.conn(), payload.json_body().id_set("ids")))

    @bp.post("/devices/bulk-delete")
    def devices_bulk_delete():
        return responses.notice(devices.bulk_delete(context.conn(), payload.json_body().id_set("ids")))

    @bp.delete("/spoof-quarantine/<ipv4>")
    def clear_spoof_quarantine(ipv4: str):
        try:
            address = str(ipaddress.IPv4Address(ipv4))
        except ValueError as exc:
            raise ServiceError("devices.spoof.not_found", "That address isn't quarantined any more.",
                               status=404) from exc
        return responses.notice(devices.clear_spoof_quarantine(context.conn(), address))

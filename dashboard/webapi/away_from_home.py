"""Protection away from home API (internal #214, the internal design notes):
Integrations > Away from home, and the card on a device's page."""
from __future__ import annotations

import tempfile

from flask import jsonify, request, send_file

import tunnel
from services import admin, devices as devices_service
from services.app_updates import AppPhones
from services.away_from_home import AwaySetup, DeviceTunnel, DynamicDns, ParentAlerts, ProtectedDevices
from services.managed_app import MAX_APK_BYTES, UPLOAD_LIMIT_BYTES, AppReleases
from services.phone_setup_kit import PhoneSetupKit
from services.result import Notice
from webapi import context, payload, responses

# The configuration is in the same response, shown once.
_QR_READY = Notice("away.qr_ready", "Scan the code on the phone now. It won't be shown again.")


def register(bp) -> None:
    @bp.get("/away-from-home")
    def get_away_from_home():
        conn = context.conn()
        return jsonify({
            "setup": AwaySetup(conn).view(),
            "alerts": ParentAlerts(conn).view(),
            "ddns": DynamicDns(conn).view(),
            "devices": ProtectedDevices(conn).rows(),
            "app": AppReleases(conn).current(),
            "app_phones": AppPhones(conn).rows(),
        })

    @bp.put("/away-from-home/ddns")
    def put_away_ddns():
        body = payload.json_body()
        return responses.notice(DynamicDns(context.conn()).update(token=body.text("token")))

    @bp.put("/away-from-home/setup")
    def put_away_setup():
        body = payload.json_body()
        notice = AwaySetup(context.conn()).update(
            enabled=body.flag("enabled"),
            endpoint=body.text("endpoint"),
            tunnel_range=body.text("range", required=True),
            not_seen_minutes=body.integer(
                "not_seen_minutes", minimum=tunnel.MIN_NOT_SEEN_MINUTES, maximum=tunnel.MAX_NOT_SEEN_MINUTES
            ),
            asleep_minutes=body.integer(
                "asleep_minutes", required=False,
                minimum=tunnel.MIN_ASLEEP_MINUTES, maximum=tunnel.MAX_ASLEEP_MINUTES,
            ),
        )
        return responses.notice(notice)

    @bp.post("/away-from-home/box-key")
    def post_away_box_key():
        return responses.notice(AwaySetup(context.conn()).new_key())

    @bp.put("/away-from-home/alerts")
    def put_away_alerts():
        body = payload.json_body()
        notice = ParentAlerts(context.conn()).update(
            server=body.text("server"),
            topic=body.optional_text("topic"),
            token=body.optional_text("token"),
        )
        return responses.notice(notice)

    @bp.post("/away-from-home/alerts/test")
    def post_away_alerts_test():
        return responses.notice(ParentAlerts(context.conn()).test())

    @bp.post("/away-from-home/app")
    def post_away_app():
        request.max_content_length = UPLOAD_LIMIT_BYTES
        upload = request.files.get("apk")
        data = upload.read(MAX_APK_BYTES + 1) if upload is not None and upload.filename else None
        conn = context.conn()
        return responses.notice(AppReleases(conn).upload(data, admin.display_name(conn)))

    @bp.delete("/away-from-home/app")
    def delete_away_app():
        conn = context.conn()
        return responses.notice(AppReleases(conn).remove(admin.display_name(conn)))

    @bp.get("/away-from-home/app/setup-kit")
    def get_away_app_setup_kit():
        """The app on offer and the scripts that put it on a phone (docs/features/phone-setup.md)."""
        kit = PhoneSetupKit(AppReleases(context.conn()))
        spool = tempfile.TemporaryFile()
        kit.write(spool)
        size = spool.tell()
        spool.seek(0)
        response = send_file(spool, mimetype="application/zip", as_attachment=True, download_name=kit.file_name(),
                             conditional=False, etag=False, max_age=0)
        # send_file sizes only a path or a BytesIO; the dashboard's download
        # button shows a percentage from this.
        response.content_length = size
        return response

    @bp.post("/devices/<int:device_id>/away")
    def post_device_away(device_id: int):
        return responses.notice(_QR_READY, 201, **_device_tunnel(device_id).turn_on())

    @bp.post("/devices/<int:device_id>/away/new-qr")
    def post_device_away_new_qr(device_id: int):
        return responses.notice(_QR_READY, **_device_tunnel(device_id).new_qr())

    @bp.post("/devices/<int:device_id>/away/acknowledge")
    def post_device_away_acknowledge(device_id: int):
        conn = context.conn()
        devices_service.device_or_404(conn, device_id)
        return responses.notice(ProtectedDevices(conn).acknowledge(device_id))

    @bp.delete("/devices/<int:device_id>/away")
    def delete_device_away(device_id: int):
        return responses.notice(_device_tunnel(device_id).turn_off())


def _device_tunnel(device_id: int) -> DeviceTunnel:
    conn = context.conn()
    devices_service.device_or_404(conn, device_id)
    return DeviceTunnel(conn, device_id)

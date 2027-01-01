"""Device groups API (the internal planning notes)."""
from __future__ import annotations

from datetime import datetime, timezone

from flask import jsonify

from services import groups
from webapi import context, payload, responses


def register(bp) -> None:
    @bp.post("/groups")
    def device_group_create_group():
        notice = groups.add_group(context.conn(), payload.json_body().text("name", max_len=200))
        return responses.notice(notice, status=201)

    @bp.delete("/groups/<int:group_id>")
    def device_group_delete_group(group_id: int):
        conn = context.conn()
        groups.group_or_404(conn, group_id)
        return responses.notice(groups.delete_group(conn, group_id))

    @bp.get("/groups/<int:group_id>")
    def device_group_get_group(group_id: int):
        return jsonify(groups.detail(context.conn(), group_id, datetime.now(timezone.utc)))

    @bp.post("/groups/<int:group_id>/devices")
    def device_group_add_group_devices(group_id: int):
        body = payload.json_body()
        return responses.notice(groups.add_devices(context.conn(), group_id, body.id_set("device_ids")))

    @bp.delete("/groups/<int:group_id>/devices/<int:device_id>")
    def device_group_remove_group_device(group_id: int, device_id: int):
        conn = context.conn()
        groups.group_or_404(conn, group_id)
        return responses.notice(groups.remove_device(conn, group_id, device_id))

    @bp.put("/groups/<int:group_id>/bypass-login")
    def device_group_put_group_bypass_login(group_id: int):
        return responses.notice(groups.set_bypass_login(
            context.conn(), group_id, payload.json_body().flag("enabled")))

    @bp.put("/groups/<int:group_id>/ignored")
    def device_group_put_group_ignored(group_id: int):
        body = payload.json_body()
        conn = context.conn()
        groups.group_or_404(conn, group_id)
        return responses.notice(groups.set_ignored(conn, group_id, body.flag("enabled")))

    @bp.post("/groups/<int:group_id>/pause")
    def device_group_pause_group(group_id: int):
        payload.json_body()
        conn = context.conn()
        groups.group_or_404(conn, group_id)
        return responses.notice(groups.pause_group(conn, group_id))

    @bp.post("/groups/<int:group_id>/resume")
    def device_group_resume_group(group_id: int):
        payload.json_body()
        conn = context.conn()
        groups.group_or_404(conn, group_id)
        return responses.notice(groups.resume_group(conn, group_id))

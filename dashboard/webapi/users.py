"""Users API (the internal planning notes)."""
from __future__ import annotations

from datetime import datetime, timezone

from flask import Response, jsonify, request

from services import pagination, pausing
from services import users as users_service
from services.timefmt import household_tz_name
from webapi import context, payload, responses


def register(bp) -> None:
    @bp.get("/users")
    def list_users():
        conn = context.conn()
        return responses.items(
            users_service.list_users(conn), cert_banner_dismissed=users_service.cert_banner_dismissed(conn),
        )

    @bp.post("/users")
    def create_user():
        body = payload.json_body()
        notice = users_service.add_user(
            context.conn(), body.text("username", max_len=64), body.text("display_name", max_len=100),
            body.text("password", strip=False, max_len=1024),
        )
        return responses.notice(notice, status=201)

    @bp.delete("/users/<int:user_id>")
    def delete_user(user_id: int):
        return responses.notice(users_service.delete_user(context.conn(), user_id))

    @bp.post("/users/bulk-delete")
    def bulk_delete_users():
        ids = payload.json_body().id_set("ids")
        return responses.notice(users_service.bulk_delete_users(context.conn(), ids))

    @bp.post("/users/bulk-pause")
    def bulk_pause_users():
        return responses.notice(pausing.bulk_pause_users(context.conn(), payload.json_body().id_set("ids")))

    @bp.post("/users/bulk-resume")
    def bulk_resume_users():
        return responses.notice(pausing.bulk_resume_users(context.conn(), payload.json_body().id_set("ids")))

    @bp.get("/users/export.csv")
    def export_users():
        return Response(
            users_service.export_csv(context.conn()), mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=users.csv"},
        )

    @bp.post("/users/cert-banner/dismiss")
    def dismiss_banner():
        payload.json_body()
        return responses.notice(users_service.dismiss_cert_banner(context.conn()))

    @bp.get("/users/<int:user_id>")
    def get_user(user_id: int):
        conn = context.conn()
        return jsonify(users_service.user_detail(
            conn, user_id, now_utc=datetime.now(timezone.utc), household_tz=household_tz_name(conn),
        ))

    @bp.get("/users/<int:user_id>/domains")
    def get_user_domains(user_id: int):
        conn = context.conn()
        users_service.require_user(conn, user_id)
        page, per_page = pagination.parse_pagination(
            request.args, default_per_page=pagination.DEFAULT_LIST_PAGE_SIZE,
            options=pagination.LIST_PAGE_SIZE_OPTIONS,
        )
        rows, info = users_service.assigned_domains_page(conn, user_id, page, per_page)
        return responses.paginated(rows, info)

    @bp.put("/users/<int:user_id>/password")
    def put_password(user_id: int):
        body = payload.json_body()
        conn = context.conn()
        users_service.require_user(conn, user_id)
        password = body.text("password", strip=False, max_len=1024)
        return responses.notice(users_service.reset_password(conn, user_id, password))

    @bp.post("/users/<int:user_id>/pause")
    def pause(user_id: int):
        payload.json_body()
        conn = context.conn()
        users_service.require_user(conn, user_id)
        return responses.notice(pausing.pause_user(conn, user_id))

    @bp.post("/users/<int:user_id>/resume")
    def resume(user_id: int):
        payload.json_body()
        conn = context.conn()
        users_service.require_user(conn, user_id)
        return responses.notice(pausing.resume_user(conn, user_id))

    @bp.post("/users/<int:user_id>/shows")
    def add_show(user_id: int):
        body = payload.json_body()
        conn = context.conn()
        users_service.require_user(conn, user_id)
        notice = users_service.approve_show(
            conn, user_id,
            existing_series_id=body.text("existing_series_id", max_len=64),
            url=body.text("url", max_len=500), name=body.text("name", max_len=200),
        )
        return responses.notice(notice, status=201)

    @bp.delete("/users/<int:user_id>/shows/<series_id>")
    def remove_show(user_id: int, series_id: str):
        return responses.notice(users_service.remove_show(context.conn(), user_id, series_id))

"""Schedules API (spa/steps/16-page-schedules.md). "Shift mode now" is
/schedule-overrides (webapi/overrides.py)."""
from __future__ import annotations

from flask import Response, jsonify

from services import schedules
from services.timefmt import household_tz_name
from webapi import context, payload, responses


def _windows(body: payload.Body) -> list[schedules.WindowInput]:
    # 100 rows only bounds the request; the service's own rule is 20.
    return [
        schedules.WindowInput(row.text_list("days", max_items=7), row.text("start_time", max_len=5),
                              row.text("end_time", max_len=5))
        for row in body.object_list("windows", max_items=100)
    ]


def register(bp) -> None:
    @bp.get("/schedules")
    def list_schedules():
        conn = context.conn()
        return jsonify(schedules.list_view(conn, household_tz_name(conn)))

    @bp.post("/schedules")
    def create_schedule():
        body = payload.json_body()
        notice, schedule_id = schedules.add_schedule(
            context.conn(), name=body.text("name", max_len=200), windows=_windows(body),
            time_zone=body.text("time_zone", max_len=64, default="UTC"), lockout_all=body.flag("lockout_all"),
            is_fallback=body.flag("is_fallback"),
        )
        return responses.notice(notice, status=201, id=schedule_id)

    @bp.delete("/schedules/<int:schedule_id>")
    def delete_schedule(schedule_id: int):
        conn = context.conn()
        schedules.schedule_or_404(conn, schedule_id)
        return responses.notice(schedules.delete_schedule(conn, schedule_id))

    @bp.post("/schedules/<int:schedule_id>/copy")
    def copy_schedule(schedule_id: int):
        payload.json_body()
        notice, new_id = schedules.copy_schedule(context.conn(), schedule_id)
        return responses.notice(notice, status=201, id=new_id)

    @bp.post("/schedules/bulk-delete")
    def bulk_delete_schedules():
        return responses.notice(schedules.bulk_delete(context.conn(), payload.json_body().id_set("ids")))

    @bp.post("/schedules/bulk-access")
    def bulk_access_schedules():
        body = payload.json_body()
        return responses.notice(schedules.bulk_access(context.conn(), body.id_set("ids"), body.access()))

    @bp.get("/schedules/export.csv")
    def export_schedules():
        return Response(
            schedules.export_csv(context.conn()), mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=schedules.csv"},
        )

    @bp.get("/schedules/<int:schedule_id>")
    def get_schedule(schedule_id: int):
        conn = context.conn()
        return jsonify(schedules.detail(conn, schedule_id, household_tz_name(conn)))

    @bp.put("/schedules/<int:schedule_id>")
    def put_schedule(schedule_id: int):
        body = payload.json_body()
        conn = context.conn()
        schedules.schedule_or_404(conn, schedule_id)
        # category_ids null (or absent) = leave the categories as they are.
        category_ids = None if body.raw("category_ids") is None else body.id_set("category_ids")
        notice = schedules.update_schedule(
            conn, schedule_id, name=body.optional_text("name", strip=False, max_len=200), windows=_windows(body),
            time_zone=body.text("time_zone", max_len=64, default="UTC"), lockout_all=body.flag("lockout_all"),
            is_fallback=body.flag("is_fallback"), access=body.access(), category_ids=category_ids,
        )
        return responses.notice(notice)

"""Holidays API (internal #276, the internal design notes)."""
from __future__ import annotations

from flask import jsonify, request

from services.holidays import (
    DateInput, HolidayClashes, HolidayEditor, HolidayPreview, HolidayRecords, HolidayView, household_today,
)
from webapi import context, payload, responses


def _today(conn):
    return household_today(conn)


def _editor(conn) -> HolidayEditor:
    records = HolidayRecords(conn)
    return HolidayEditor(conn, records, HolidayClashes(records))


def _dates(body: payload.Body) -> DateInput:
    return DateInput(body.text("start", max_len=10), body.text("end", max_len=10), body.flag("yearly"))


def register(bp) -> None:
    @bp.get("/holidays")
    def list_holidays():
        conn = context.conn()
        return jsonify(HolidayView(HolidayRecords(conn), _today(conn)).list_view())

    @bp.post("/holidays")
    def create_holiday():
        body = payload.json_body()
        conn = context.conn()
        notice, holiday_id = _editor(conn).add(
            name=body.text("name", max_len=200), day_type=body.text("day_type", max_len=3), access=body.access(),
        )
        return responses.notice(notice, status=201, id=holiday_id)

    @bp.get("/holidays/<int:holiday_id>")
    def get_holiday(holiday_id: int):
        conn = context.conn()
        return jsonify(HolidayView(HolidayRecords(conn), _today(conn)).detail(holiday_id))

    @bp.get("/holidays/<int:holiday_id>/preview")
    def preview_holiday(holiday_id: int):
        conn = context.conn()
        day = (request.args.get("date") or "")[:10]
        return jsonify(HolidayPreview(conn, HolidayRecords(conn)).on(holiday_id, day))

    @bp.put("/holidays/<int:holiday_id>")
    def put_holiday(holiday_id: int):
        body = payload.json_body()
        notice = _editor(context.conn()).update(
            holiday_id, name=body.text("name", max_len=200), day_type=body.text("day_type", max_len=3),
            access=body.access(),
        )
        return responses.notice(notice)

    @bp.delete("/holidays/<int:holiday_id>")
    def delete_holiday(holiday_id: int):
        return responses.notice(_editor(context.conn()).delete(holiday_id))

    @bp.post("/holidays/<int:holiday_id>/dates")
    def add_holiday_dates(holiday_id: int):
        notice, dates_id = _editor(context.conn()).add_dates(holiday_id, _dates(payload.json_body()))
        return responses.notice(notice, status=201, id=dates_id)

    @bp.post("/holidays/<int:holiday_id>/today")
    def start_holiday_today(holiday_id: int):
        """Body {} for today only ("Snow Day today"), or {"until": date}."""
        body = payload.json_body()
        conn = context.conn()
        notice, dates_id = _editor(conn).start_today(holiday_id, _today(conn), body.text("until", max_len=10))
        return responses.notice(notice, status=201, id=dates_id)

    @bp.post("/holidays/<int:holiday_id>/dates/<int:dates_id>/next-year")
    def copy_holiday_dates_to_next_year(holiday_id: int, dates_id: int):
        payload.json_body()
        notice, new_id = _editor(context.conn()).copy_to_next_year(holiday_id, dates_id)
        return responses.notice(notice, status=201, id=new_id)

    @bp.delete("/holidays/<int:holiday_id>/dates/<int:dates_id>")
    def delete_holiday_dates(holiday_id: int, dates_id: int):
        return responses.notice(_editor(context.conn()).delete_dates(holiday_id, dates_id))

"""The "Shift mode now" overrides API (the internal planning notes section 3; also used by the
Groups and Schedules pages)."""
from __future__ import annotations

from datetime import datetime, timezone

from services import overrides
from services.timefmt import household_tz
from webapi import context, payload, responses


def register(bp) -> None:
    @bp.post("/schedule-overrides")
    def create_override():
        body = payload.json_body()
        conn = context.conn()
        notice = overrides.add_override(
            conn,
            schedule_id=body.integer("schedule_id"),
            target=body.text("target", required=True, max_len=40),
            duration_minutes=body.integer("duration_minutes", required=False),
            until_time=body.text("until_time", max_len=5),
            until_start=body.flag("until_start"),
            household_tz=household_tz(conn),
            now_utc=datetime.now(timezone.utc),
        )
        return responses.notice(notice, status=201)

    @bp.delete("/schedule-overrides/<int:override_id>")
    def delete_override(override_id: int):
        return responses.notice(overrides.cancel_override(context.conn(), override_id))

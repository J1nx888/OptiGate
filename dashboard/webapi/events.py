"""GET /events (spa/steps/10-page-events.md)."""
from __future__ import annotations

from flask import jsonify

from services import events as events_service
from webapi import context


def register(bp) -> None:
    @bp.get("/events")
    def list_events():
        limit = events_service.EVENT_DISPLAY_LIMIT
        return jsonify({"items": events_service.recent_events(context.conn(), limit), "limit": limit})

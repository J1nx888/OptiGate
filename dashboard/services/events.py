"""System events (Events page, the internal planning notes). Writers live elsewhere
(common/system_events.py); this is read-only."""
from __future__ import annotations

from services.timefmt import iso_utc

EVENT_DISPLAY_LIMIT = 200


def recent_events(conn, limit: int = EVENT_DISPLAY_LIMIT) -> list[dict]:
    """Newest first. `message` is stored English text written by the
    background loops -- shown as data, not translated. (The default is
    bound at definition time; callers pass the limit explicitly so a
    monkeypatched EVENT_DISPLAY_LIMIT takes effect.)"""
    rows = conn.execute(
        "SELECT id, ts, source, severity, message FROM system_events ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [
        {"id": r["id"], "ts": iso_utc(r["ts"]), "source": r["source"],
         "severity": r["severity"], "message": r["message"]}
        for r in rows
    ]

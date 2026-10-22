"""Gaps in schedule coverage (owner decision 2026-09-28).

A category attached only to schedules is open whenever none of a person's
schedules is active -- only the household-wide categories apply then. The
household's School -> Free Time -> Bedtime chains leave no such gaps
today, but an edit could open one silently (Free Time ending at 20:00
while Bedtime still starts at 20:30 leaves 30 minutes of TikTok, YouTube,
Games...). This finds every such span in the coming week for each person,
group and device that has at least one schedule, so the Schedules page, a
schedule's own page and a person's page can show it, and records an event
when one appears or goes away. Time a fallback schedule covers is not a
gap: that's the gap being handled on purpose.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import db
import matching
import schedule_eval
import system_events

log = logging.getLogger("schedule_coverage")

EVENT_SOURCE = "schedule_coverage"
HORIZON = timedelta(days=7)
DEFAULT_INTERVAL_SECONDS = 600.0


def _targets(conn) -> list[dict]:
    """Everyone who has at least one schedule: people, groups, and devices
    with a schedule of their own (a device also gets its person's or
    group's schedules, the way enforcement does)."""
    targets = []
    for u in conn.execute("SELECT id, display_name FROM users ORDER BY display_name"):
        targets.append({"kind": "user", "id": u["id"], "label": u["display_name"], "ids": {"user_id": u["id"]}})
    for g in conn.execute("SELECT id, name FROM groups ORDER BY name"):
        targets.append({"kind": "group", "id": g["id"], "label": g["name"], "ids": {"group_id": g["id"]}})
    for d in conn.execute(
        "SELECT DISTINCT d.id, d.user_id, d.group_id, COALESCE(d.label, d.mac_address) AS name "
        "FROM devices d JOIN schedule_devices sd ON sd.device_id = d.id ORDER BY name"
    ):
        targets.append({"kind": "device", "id": d["id"], "label": d["name"],
                        "ids": {"user_id": d["user_id"], "group_id": d["group_id"], "device_id": d["id"]}})
    return targets


def week_start(time_zone: str, now_utc: datetime | None = None) -> datetime:
    """Monday 00:00 of the current week in `time_zone`: gaps are a weekly
    pattern, so they're always measured over one calendar week and don't
    drift as time passes."""
    tz = ZoneInfo(time_zone)
    local = (now_utc or datetime.now(timezone.utc)).astimezone(tz)
    monday = local.date() - timedelta(days=local.weekday())
    return datetime.combine(monday, datetime.min.time(), tzinfo=tz).astimezone(timezone.utc)


def coverage(conn, time_zone: str, now_utc: datetime | None = None) -> list[dict]:
    """[{"kind", "id", "label", "schedule_ids", "gaps": [(start, end), ...]}]
    for every target with at least one schedule, gaps within this week."""
    start = week_start(time_zone, now_utc)
    schedules = conn.execute("SELECT * FROM schedules").fetchall()
    windows = {s["id"]: schedule_eval.windows_for(conn, s["id"]) for s in schedules}
    out = []
    for target in _targets(conn):
        mine = [s for s in schedules if matching.schedule_applies_to_target(conn, s, **target["ids"])]
        if not mine:
            continue
        gaps = schedule_eval.uncovered_spans(
            [(s["time_zone"], windows[s["id"]]) for s in mine], start, start + HORIZON
        )
        out.append({**{k: target[k] for k in ("kind", "id", "label")},
                    "schedule_ids": {s["id"] for s in mine}, "gaps": gaps})
    return out


def describe(gaps: list[tuple[datetime, datetime]], time_zone: str) -> list[str]:
    """ "Tue 20:00-20:30" per gap, in the household's time zone; a gap that
    crosses midnight names both days."""
    tz = ZoneInfo(time_zone)
    out = []
    for start, end in gaps:
        a, b = start.astimezone(tz), end.astimezone(tz)
        if a.date() == b.date():
            out.append(f"{a:%a %H:%M}-{b:%H:%M}")
        elif b.date() == a.date() + timedelta(days=1) and (b.hour, b.minute) == (0, 0):
            out.append(f"{a:%a %H:%M}-24:00")
        else:
            out.append(f"{a:%a %H:%M}-{b:%a %H:%M}")
    return out


def with_gaps(conn, time_zone: str, now_utc: datetime | None = None, schedule_id: int | None = None,
              user_id: int | None = None) -> list[dict]:
    """The targets that have gaps, each with "spans" (describe()) -- all of
    them, or only those a given schedule reaches, or only one person."""
    result = []
    for row in coverage(conn, time_zone, now_utc):
        if not row["gaps"]:
            continue
        if schedule_id is not None and schedule_id not in row["schedule_ids"]:
            continue
        if user_id is not None and not (row["kind"] == "user" and row["id"] == user_id):
            continue
        result.append({**row, "spans": describe(row["gaps"], time_zone)})
    return result


def check_once(conn, previous: dict | None, now_utc: datetime | None = None) -> dict:
    """Logs an event when a target's gaps appear, change, or go away;
    returns {target key: spans} for the next call. The first check after
    the dashboard starts counts existing gaps as new."""
    previous = previous or {}
    time_zone = db.get_setting(conn, "household_time_zone", "UTC") or "UTC"
    # Weekly pattern, not these exact dates: the same gap a week later
    # isn't news.
    current = {f"{r['kind']}:{r['id']}": (r["label"], tuple(r["spans"])) for r in with_gaps(conn, time_zone, now_utc)}
    for key, (label, spans) in current.items():
        if previous.get(key, (None, None))[1] != spans:
            system_events.log_event(
                conn, EVENT_SOURCE, "error",
                f"{label} has no schedule active {', '.join(spans)} -- only the household-wide categories "
                "apply then. Adjust a window or add a fallback schedule on the Schedules page.",
            )
    for key, (label, _spans) in previous.items():
        if key not in current:
            system_events.log_event(conn, EVENT_SOURCE, "recovery", f"{label} has a schedule active all week again")
    return current


def start(interval: float = DEFAULT_INTERVAL_SECONDS, stop_event: threading.Event | None = None) -> threading.Thread:
    """Runs check_once() every `interval` seconds on a daemon thread with its own
    DB connection. A failed check is logged and retried next cycle."""
    stop = stop_event or threading.Event()

    def _loop() -> None:
        conn = None
        state = None
        try:
            while True:
                try:
                    if conn is None:
                        conn = db.get_conn()
                    state = check_once(conn, state)
                except Exception:
                    log.exception("schedule coverage check failed -- retrying next cycle")
                if stop.wait(interval):
                    break
        finally:
            if conn is not None:
                conn.close()

    thread = threading.Thread(target=_loop, name="schedule-coverage", daemon=True)
    thread.stop_event = stop  # type: ignore[attr-defined]
    thread.start()
    return thread

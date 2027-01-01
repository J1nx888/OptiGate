"""The "Shift mode now" action: a one-off, time-boxed override that forces one
schedule active for a single user/group/device (the internal planning notes section 2f;
reused by the Groups and Schedules pages in steps 16-17). Moved from
dashboard.add_schedule_override() unchanged in order and wording; the
helpers keep aliases in dashboard.py."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import db
import holiday_calendar
import plain_number
import schedule_eval
from services.result import Notice, ServiceError, not_found
from services.timefmt import clock_label


def next_wall_clock(hhmm: str, tz, now_utc: datetime) -> datetime | None:
    """The next time the clock in `tz` reads `hhmm` ("16:00"), after
    `now_utc`: today if that's still ahead, otherwise tomorrow -- the way
    an alarm clock works, so "until 7:00" set at 21:00 means tomorrow
    morning. None for a malformed value."""
    try:
        wall = datetime.strptime(hhmm, "%H:%M").time()
    except ValueError:
        return None
    now_local = now_utc.astimezone(tz)
    ends = datetime.combine(now_local.date(), wall, tzinfo=tz)
    if ends <= now_local:
        ends = datetime.combine(now_local.date() + timedelta(days=1), wall, tzinfo=tz)
    return ends


def wall_clock_label(ends: datetime, now_utc: datetime) -> str:
    """ "4:00 PM EDT today" / "7:00 AM EDT tomorrow" -- spelled out so an
    end time that rolled over to tomorrow is never a surprise."""
    now_local = now_utc.astimezone(ends.tzinfo)
    day = "today" if ends.date() == now_local.date() else "tomorrow"
    return f"{clock_label(ends)} {ends.strftime('%Z')} {day}"


def parse_override_target(value: str) -> tuple[int | None, int | None, int | None]:
    """Decodes a 'Shift mode now' target ("user:5" / "group:2" /
    "device:9") into (user_id, group_id, device_id) -- exactly one set,
    the other two None. Anything unrecognized (empty, malformed) comes back
    as all-None, which the caller treats as "no target picked"."""
    kind, _, raw_id = value.partition(":")
    entity_id = plain_number.parse(raw_id)
    if entity_id is None:
        return None, None, None
    if kind == "user":
        return entity_id, None, None
    if kind == "group":
        return None, entity_id, None
    if kind == "device":
        return None, None, entity_id
    return None, None, None


def schedule_targets_selection(
    conn, schedule_id, *, user_id: int | None, group_id: int | None, device_id: int | None
) -> bool:
    """Whether `schedule_id` already targets the exact user/group/device
    picked for an override -- same is_global-or-junction-table logic as
    matching.schedule_applies_to_device(), checked directly against the
    chosen target. Required before creating an override: forcing a
    schedule that was never assigned to this target would silently do
    nothing at enforcement time, so it's rejected with an actionable
    message instead of a mystery no-op."""
    schedule = conn.execute("SELECT is_global FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
    if schedule is None:
        return False
    if schedule["is_global"]:
        return True
    if user_id is not None and conn.execute(
        "SELECT 1 FROM schedule_users WHERE schedule_id = ? AND user_id = ?", (schedule_id, user_id)
    ).fetchone():
        return True
    if group_id is not None and conn.execute(
        "SELECT 1 FROM schedule_groups WHERE schedule_id = ? AND group_id = ?", (schedule_id, group_id)
    ).fetchone():
        return True
    if device_id is not None and conn.execute(
        "SELECT 1 FROM schedule_devices WHERE schedule_id = ? AND device_id = ?", (schedule_id, device_id)
    ).fetchone():
        return True
    return False


class ScheduleChoices:
    """The "Use another schedule" choices parents made for one schedule."""

    def __init__(self, conn, schedule_id) -> None:
        self._conn = conn
        self._schedule_id = schedule_id

    def end_uncovered(self) -> None:
        """Ends the choices for a child, group or device the schedule no longer
        covers: such a choice holds back every other schedule they have and
        turns nothing on (internal #823). No commit."""
        rows = self._conn.execute(
            "SELECT id, user_id, group_id, device_id FROM schedule_overrides WHERE schedule_id = ?",
            (self._schedule_id,),
        ).fetchall()

        for row in rows:
            if not schedule_targets_selection(self._conn, self._schedule_id, user_id=row["user_id"],
                                              group_id=row["group_id"], device_id=row["device_id"]):
                self._conn.execute("DELETE FROM schedule_overrides WHERE id = ?", (row["id"],))


def clear_overrides_for_target(conn, *, user_id: int | None, group_id: int | None, device_id: int | None) -> None:
    """Only one override can be in effect per target, so a new one replaces
    any existing row for the exact same target (and opportunistically
    clears already-expired ones, which nothing else prunes)."""
    if user_id is not None:
        conn.execute("DELETE FROM schedule_overrides WHERE user_id = ?", (user_id,))
    elif group_id is not None:
        conn.execute("DELETE FROM schedule_overrides WHERE group_id = ?", (group_id,))
    elif device_id is not None:
        conn.execute("DELETE FROM schedule_overrides WHERE device_id = ?", (device_id,))


def add_override(conn, *, schedule_id, target: str, duration_minutes: int | None,
                 until_time: str, until_start: bool, household_tz, now_utc: datetime) -> Notice:
    """`until_start` (the "Use it until it next starts by itself" button, internal #28)
    wins over `until_time` ("until 4pm", household zone), which wins over
    the minutes."""
    schedule = conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
    if schedule is None:
        raise not_found("schedules.not_found", "That schedule no longer exists.")
    name = schedule["name"]
    user_id, group_id, device_id = parse_override_target(target)
    if until_start:
        calendar = holiday_calendar.HolidayCalendars(conn).for_target(user_id=user_id, group_id=group_id, device_id=device_id)
        if schedule_eval.schedule_is_active(conn, schedule, now_utc, calendar):
            raise ServiceError(
                "overrides.already_running",
                f"{name} is already on by itself right now. Choose minutes or an end time instead.",
                params={"name": name},
            )
        ends = schedule_eval.next_window_start(
            schedule_eval.windows_for(conn, schedule["id"]), schedule["time_zone"], now_utc, timedelta(hours=24),
            calendar,
        )
        if ends is None:
            raise ServiceError(
                "overrides.no_start_within_day",
                f"{name} doesn't start by itself in the next 24 hours. Choose minutes or an end time instead.",
                params={"name": name},
            )
        ends_text = f"until it next starts by itself, {wall_clock_label(ends, now_utc)}"
    elif until_time:
        ends = next_wall_clock(until_time, household_tz, now_utc)
        if ends is None:
            raise ServiceError("overrides.bad_until_time", "Pick a valid end time.", field="until_time")
        ends_text = f"until {wall_clock_label(ends, now_utc)}"
    else:
        minutes = duration_minutes or 0
        if minutes <= 0 or minutes > 1440:
            raise ServiceError(
                "overrides.bad_duration", "Pick a duration between 1 minute and 24 hours.", field="duration_minutes",
            )
        ends = now_utc + timedelta(minutes=minutes)
        ends_text = f'for {minutes} minute{"s" if minutes != 1 else ""}'

    if user_id is None and group_id is None and device_id is None:
        raise ServiceError("overrides.no_target", "Pick who this applies to.", field="target")
    if not schedule_targets_selection(conn, schedule_id, user_id=user_id, group_id=group_id, device_id=device_id):
        raise ServiceError(
            "overrides.not_assigned",
            f"{name} isn't for that child, group or device yet. Choose them on the schedule's own page first.",
            params={"name": name},
        )
    expires_at = ends.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S") + "Z"
    # Replace, not delete then insert: a failed insert must not leave the
    # target with its earlier override gone and no new one (internal #463).
    with db.transaction(conn):
        clear_overrides_for_target(conn, user_id=user_id, group_id=group_id, device_id=device_id)
        conn.execute(
            "INSERT INTO schedule_overrides (schedule_id, user_id, group_id, device_id, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (schedule_id, user_id, group_id, device_id, db.now_iso(), expires_at),
        )
    return Notice("overrides.add.done", f"{name} is on {ends_text}.",
                  {"name": name, "expires_at": expires_at})


def cancel_override(conn, override_id) -> Notice:
    conn.execute("DELETE FROM schedule_overrides WHERE id = ?", (override_id,))
    conn.commit()
    return Notice("overrides.cancel.done", "Stopped. The usual schedules are back.")

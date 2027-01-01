#!/usr/bin/env python3
"""Time-window evaluation for `schedules` rows.

A schedule is active while any of its `schedule_windows` rows is open
(internal #29). `window_is_active()` and `next_window_start()` are pure (no DB
access) and do the actual day-of-week/time-of-day/time-zone arithmetic,
so the tricky part is unit-testable without a database;
`schedule_is_active()` loads a schedule's windows and applies them.

Which day of the week a local date counts as comes from a
holiday_calendar.HolidayCalendar (internal #276): on a holiday every window is judged
as if it were Saturday or Sunday. A window belongs to the day it starts
on, so an overnight window's morning leg follows the day before.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, time, timedelta, timezone
from typing import Iterable
from zoneinfo import ZoneInfo

from holiday_calendar import NO_HOLIDAYS, HolidayCalendar, HolidayCalendars


def _parse_hhmm(value: str) -> tuple[int, int]:
    """Parses a `schedule_windows.start_time`/`end_time` value ("HH:MM"). Assumes
    well-formed input -- the dashboard's add/update routes are responsible
    for rejecting a malformed value before it ever reaches the database,
    same boundary-validation discipline as add_domain()'s regex check."""
    hour_str, _, minute_str = value.partition(":")
    return int(hour_str), int(minute_str)


def _days(window) -> set[str]:
    return {d.strip().lower() for d in window["days_of_week"].split(",") if d.strip()}


def _aware(now_utc: datetime) -> datetime:
    """`now_utc` may be naive (assumed UTC, matching this project's own
    now_iso() convention) or tz-aware."""
    if now_utc.tzinfo is None:
        return now_utc.replace(tzinfo=ZoneInfo("UTC"))
    return now_utc


def window_is_active(window, time_zone: str, now_utc: datetime, calendar: HolidayCalendar = NO_HOLIDAYS) -> bool:
    """True if `now_utc` falls within one `schedule_windows` row's
    days_of_week/start_time/end_time, evaluated in the schedule's OWN
    `time_zone` (never the server's local time, never bare UTC --
    "bedtime 21:00" means 21:00 in the household's zone).

    Handles the overnight-wraparound case (`end_time < start_time`, e.g.
    bedtime "21:00" to "06:00") explicitly: such a window is active either
    during today's evening leg (today is a scheduled day, now is at or
    after start_time) OR during today's early-morning leg carried over
    from LAST night (yesterday was a scheduled day, now is still before
    end_time) -- so a Monday-night bedtime scheduled for "mon" alone still
    covers the Tuesday-morning hours before it ends, without needing "tue"
    listed too.
    """
    local = _aware(now_utc).astimezone(ZoneInfo(time_zone))

    days = _days(window)
    start_h, start_m = _parse_hhmm(window["start_time"])
    end_h, end_m = _parse_hhmm(window["end_time"])
    start_minutes = start_h * 60 + start_m
    end_minutes = end_h * 60 + end_m
    now_minutes = local.hour * 60 + local.minute
    today_code = calendar.day_code(local.date())

    if start_minutes == end_minutes:
        # Equal start/end times (e.g. "00:00" to "00:00") is the natural
        # way to type "block all day" -- but the same-day branch below
        # evaluates `start_minutes <= now_minutes < end_minutes`, a range
        # no integer satisfies when they're equal. Treated as "active all
        # day on a scheduled day" instead, matching the obvious intent.
        return today_code in days

    if start_minutes < end_minutes:
        # Same-day window: active only on a scheduled day, only inside
        # [start, end).
        return today_code in days and start_minutes <= now_minutes < end_minutes

    # Overnight window -- see docstring above for the two-leg logic.
    yesterday_code = calendar.yesterday_code(local.date())
    evening_leg = today_code in days and now_minutes >= start_minutes
    morning_leg = yesterday_code in days and now_minutes < end_minutes
    return evening_leg or morning_leg


def windows_for(conn: sqlite3.Connection, schedule_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM schedule_windows WHERE schedule_id = ? ORDER BY id", (schedule_id,)
    ).fetchall()


def schedule_is_active(
    conn: sqlite3.Connection, schedule_row, now_utc: datetime, calendar: HolidayCalendar | None = None
) -> bool:
    """The bare clock check: True while any of the schedule's windows is
    open. Ignores overrides -- see schedule_is_active_for_target(). With
    no `calendar`, Everyone's holidays apply."""
    if calendar is None:
        calendar = HolidayCalendars(conn).household()

    return any(
        window_is_active(w, schedule_row["time_zone"], now_utc, calendar)
        for w in windows_for(conn, schedule_row["id"])
    )


def next_window_start(
    windows: Iterable, time_zone: str, now_utc: datetime, within: timedelta, calendar: HolidayCalendar = NO_HOLIDAYS
) -> datetime | None:
    """The first moment after `now_utc`, and no later than `within` from
    it, at which one of `windows` opens -- tz-aware, in `time_zone`. None
    if none opens in that span. An all-day window (equal start and end)
    opens at midnight. Used by "Shift mode now ... until it starts on its
    own" (internal #28); the caller checks the schedule isn't already active."""
    tz = ZoneInfo(time_zone)
    now = _aware(now_utc)
    local_today = now.astimezone(tz).date()
    horizon = now + within
    best = None
    for window in windows:
        days = _days(window)
        start = time(*_parse_hhmm(window["start_time"]))
        if window["start_time"] == window["end_time"]:
            start = time(0, 0)
        for offset in range(0, within.days + 2):
            day = local_today + timedelta(days=offset)
            if calendar.day_code(day) not in days:
                continue
            wall = datetime.combine(day, start)
            opens = wall.replace(tzinfo=tz).astimezone(ZoneInfo("UTC"))
            if opens.astimezone(tz).replace(tzinfo=None) != wall:
                # A DST jump skips this wall time; the window opens the
                # moment the clock jumps past it.
                opens = wall.replace(tzinfo=tz, fold=1).astimezone(ZoneInfo("UTC"))
                while opens.astimezone(tz).replace(tzinfo=None) < wall:
                    opens += timedelta(minutes=1)
            if now < opens <= horizon and (best is None or opens < best):
                best = opens
    return best.astimezone(tz) if best is not None else None


def change_points(windows: Iterable, time_zone: str, now_utc: datetime, within: timedelta) -> list[datetime]:
    """Every moment after `now_utc`, and no later than `within` from it,
    at which one of `windows` could open or close -- tz-aware UTC, in
    order, each once. A superset: a start or end on a day the window does
    not run is included too. The caller asks what is active at each one
    (the kids' "now and next", internal #174), so an extra moment costs a lookup
    and changes no answer."""
    tz = ZoneInfo(time_zone)
    utc = ZoneInfo("UTC")
    now = _aware(now_utc)
    horizon = now + within
    local_today = now.astimezone(tz).date()
    walls = {time(0, 0)}

    for window in windows:
        walls.add(time(*_parse_hhmm(window["start_time"])))
        walls.add(time(*_parse_hhmm(window["end_time"])))

    points = set()

    for offset in range(-1, within.days + 3):
        day = local_today + timedelta(days=offset)

        for wall in walls:
            moment = datetime.combine(day, wall).replace(tzinfo=tz).astimezone(utc)

            if now < moment <= horizon:
                points.add(moment)

    return sorted(points)


def uncovered_spans(
    schedules_with_windows: list[tuple], start_utc: datetime, end_utc: datetime,
    calendar: HolidayCalendar = NO_HOLIDAYS,
) -> list[tuple[datetime, datetime]]:
    """The spans in [start_utc, end_utc) during which none of the given
    schedules' windows is open -- `schedules_with_windows` is
    [(time_zone, [window, ...]), ...]. Exact to the minute without stepping
    through every minute: coverage can only change where some window opens
    or closes, so each stretch between consecutive such moments is checked
    once, at its middle. Overrides are ignored (this is about the standing
    plan, not a one-off shift)."""
    start_utc, end_utc = _aware(start_utc), _aware(end_utc)
    utc = ZoneInfo("UTC")
    marks = {start_utc, end_utc}
    for time_zone, windows in schedules_with_windows:
        tz = ZoneInfo(time_zone)
        first_day = start_utc.astimezone(tz).date() - timedelta(days=1)
        last_day = end_utc.astimezone(tz).date() + timedelta(days=1)
        for window in windows:
            for value in (window["start_time"], window["end_time"]):
                wall_time = time(*_parse_hhmm(value))
                day = first_day
                while day <= last_day:
                    moment = datetime.combine(day, wall_time, tzinfo=tz).astimezone(utc)
                    if start_utc < moment < end_utc:
                        marks.add(moment)
                    day += timedelta(days=1)
    ordered = sorted(marks)
    gaps: list[tuple[datetime, datetime]] = []
    for a, b in zip(ordered, ordered[1:]):
        middle = a + (b - a) / 2
        covered = any(
            window_is_active(w, time_zone, middle, calendar)
            for time_zone, windows in schedules_with_windows for w in windows
        )
        if covered:
            continue
        if gaps and gaps[-1][1] == a:
            gaps[-1] = (gaps[-1][0], b)
        else:
            gaps.append((a, b))
    return gaps


def active_override_for_target(
    conn: sqlite3.Connection, now_utc: datetime,
    *, user_id: int | None = None, group_id: int | None = None, device_id: int | None = None,
) -> sqlite3.Row | None:
    """The currently-unexpired `schedule_overrides` row targeting this
    user/group/device -- or None if no override is in effect right now.
    Device-level match wins over user-level, which wins over group-level,
    on the rare chance more than one somehow targets this same identity
    at once (dashboard.add_schedule_override() already clears any
    existing override for the exact target it's about to write, so this
    is a defensive tie-break, not the normal case).

    Accepts a bare user/group/device id rather than requiring a full
    device row, so a caller with only a user id in hand -- e.g. the user
    detail page's "what's active for this kid right now" display, which
    has no single device to check against -- doesn't need to fabricate
    one. `schedule_is_active_for_device()` below passes all three ids
    from a real device row; a user-only caller passes just `user_id`.

    `now_utc` follows schedule_is_active()'s own naive-treated-as-UTC
    convention. `expires_at` is stored the same ISO-8601-UTC way every
    other timestamp column in this project is (see db.now_iso()), so a
    plain string comparison against a same-format value is correct and
    avoids parsing the stored value back into a datetime.
    """
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=ZoneInfo("UTC"))
    now_iso = now_utc.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%S") + "Z"

    if device_id is not None:
        row = conn.execute(
            "SELECT * FROM schedule_overrides WHERE device_id = ? AND expires_at > ? "
            "ORDER BY created_at DESC LIMIT 1",
            (device_id, now_iso),
        ).fetchone()
        if row is not None:
            return row
    if user_id is not None:
        row = conn.execute(
            "SELECT * FROM schedule_overrides WHERE user_id = ? AND expires_at > ? "
            "ORDER BY created_at DESC LIMIT 1",
            (user_id, now_iso),
        ).fetchone()
        if row is not None:
            return row
    if group_id is not None:
        row = conn.execute(
            "SELECT * FROM schedule_overrides WHERE group_id = ? AND expires_at > ? "
            "ORDER BY created_at DESC LIMIT 1",
            (group_id, now_iso),
        ).fetchone()
        if row is not None:
            return row
    return None


def schedule_is_active_for_target(
    conn: sqlite3.Connection, schedule_row: sqlite3.Row, now_utc: datetime,
    *, user_id: int | None = None, group_id: int | None = None, device_id: int | None = None,
) -> bool:
    """Target-aware wrapper around schedule_is_active() -- the one choke
    point both controller/policy_state.py (via is_full_lockout_active()
    below) and controller/dns_rules.py's CategoryApplicability (via
    schedule_is_active_for_device() below) call instead of the bare clock check, so an override affects both
    enforcement paths (nftables lockout AND DNS-tier category blocks)
    without either module needing its own special case. Also what
    active_schedules_for_target() below uses for the user detail page's
    "what's active right now" display, generalized to accept a bare
    user/group/device id rather than requiring a full device row.

    Every schedule is override-aware, unconditionally (the `is_mode`
    column that used to gate this -- opting a schedule in as one of a
    kid's swappable daily modes -- was removed as a behavioral gate
    2026-09-17: there's no real distinction between a "mode" schedule and
    a standing one here, so every schedule now behaves the way
    `lockout_all=1` schedules already did).

    An active override for this target means the schedule is active only
    if the override names IT specifically -- every OTHER schedule
    targeting the same identity is forced INACTIVE for the override's
    duration, regardless of what the clock says (that's the "instead of",
    not "in addition to", semantics the feature exists for). No override
    at all falls through to the normal schedule_is_active() clock check,
    unchanged.

    A fallback schedule (`is_fallback`) is active only while its own
    windows are open AND none of the target's regular schedules is -- it
    fills the gaps between them instead of adding to them.

    The clock check uses this target's holidays (holiday_calendar.HolidayCalendars).

    A managed phone where a parent turned bedtime and downtime off, behind
    the parent code, has its full lockouts and app-pausing schedules off
    until then (lifted_on_phone()), whatever the clock or an override says.
    An override that forces one of those on doesn't hold for the phone
    either: its other schedules run by the clock, so lifting a forced
    bedtime leaves the filtering it would have had without it.
    """
    if lifted_on_phone(conn, schedule_row, now_utc, device_id):
        return False
    override = active_override_for_target(conn, now_utc, user_id=user_id, group_id=group_id, device_id=device_id)
    if override is not None and not _override_lifted_on_phone(conn, override, now_utc, device_id):
        return override["schedule_id"] == schedule_row["id"]
    calendar = HolidayCalendars(conn).for_target(user_id=user_id, group_id=group_id, device_id=device_id)
    if not schedule_is_active(conn, schedule_row, now_utc, calendar):
        return False
    if is_fallback(schedule_row):
        return not _regular_schedule_active(
            conn, now_utc, calendar, user_id=user_id, group_id=group_id, device_id=device_id
        )
    return True


def is_fallback(schedule_row) -> bool:
    """Whether a schedules row is a fallback (tolerates rows from before the
    column existed)."""
    try:
        return bool(schedule_row["is_fallback"])
    except (IndexError, KeyError):
        return False


def _regular_schedule_active(
    conn: sqlite3.Connection, now_utc: datetime, calendar: HolidayCalendar,
    *, user_id: int | None = None, group_id: int | None = None, device_id: int | None = None,
) -> bool:
    """Whether any non-fallback schedule that reaches this target is inside
    one of its windows now (overrides are handled by the caller)."""
    import matching  # local import: keeps schedule_is_active() usable with zero DB dependency

    for row in conn.execute("SELECT * FROM schedules"):
        if is_fallback(row):
            continue
        if matching.schedule_applies_to_target(
            conn, row, user_id=user_id, group_id=group_id, device_id=device_id
        ) and schedule_is_active(conn, row, now_utc, calendar) and not lifted_on_phone(conn, row, now_utc, device_id):
            return True
    return False


def _override_lifted_on_phone(conn: sqlite3.Connection, override, now_utc: datetime, device_id: int | None) -> bool:
    """Whether the schedule `override` forces on is one the phone has lifted."""
    if device_id is None:
        return False
    forced = conn.execute("SELECT * FROM schedules WHERE id = ?", (override["schedule_id"],)).fetchone()
    return forced is not None and lifted_on_phone(conn, forced, now_utc, device_id)


def lifted_on_phone(conn: sqlite3.Connection, schedule_row, now_utc: datetime, device_id: int | None) -> bool:
    """Whether a parent turned bedtime and downtime off on this managed
    phone itself until after `now_utc` (managed_devices.
    screen_time_off_until, internal #214) and `schedule_row` is one of those: a
    full lockout (bedtime) or a schedule that pauses apps on managed phones
    (downtime), "only these apps" with none ticked included (internal #718). Its
    internet and its category blocks then match what the phone shows."""
    if device_id is None:
        return False
    row = conn.execute(
        "SELECT screen_time_off_until FROM managed_devices WHERE device_id = ?", (device_id,),
    ).fetchone()
    if row is None or not row[0] or row[0] <= now_utc.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"):
        return False
    if schedule_row["lockout_all"] or schedule_row["app_mode"] == "only":
        return True
    return conn.execute(
        "SELECT 1 FROM schedule_apps WHERE schedule_id = ? LIMIT 1", (schedule_row["id"],),
    ).fetchone() is not None


def schedule_is_active_for_device(
    conn: sqlite3.Connection, schedule_row: sqlite3.Row, device: sqlite3.Row, now_utc: datetime
) -> bool:
    """Device-shaped wrapper over schedule_is_active_for_target() -- kept
    as the entry point every existing enforcement call site
    (controller/policy_state.py, controller/dns_rules.py) already
    uses."""
    return schedule_is_active_for_target(
        conn, schedule_row, now_utc,
        user_id=device["user_id"], group_id=device["group_id"], device_id=device["id"],
    )


def active_schedules_for_target(
    conn: sqlite3.Connection, now_utc: datetime,
    *, user_id: int | None = None, group_id: int | None = None, device_id: int | None = None,
) -> list[sqlite3.Row]:
    """Every schedule that's actually in effect for this user/group/device
    RIGHT NOW -- combines "who" (matching.schedule_applies_to_target())
    and "when" (schedule_is_active_for_target(), override-aware) into the
    one list the dashboard's "what's active for this kid right now"
    display (user detail page) needs. Ordered `lockout_all DESC, name` so
    a full lockout (the most severe/attention-grabbing state) always
    sorts first when one applies alongside ordinary category-block
    schedules.
    """
    import matching  # local import: keeps schedule_is_active() usable with zero DB dependency

    active = [
        row for row in conn.execute("SELECT * FROM schedules ORDER BY lockout_all DESC, name")
        if matching.schedule_applies_to_target(conn, row, user_id=user_id, group_id=group_id, device_id=device_id)
        and schedule_is_active_for_target(conn, row, now_utc, user_id=user_id, group_id=group_id, device_id=device_id)
    ]
    return active


def is_full_lockout_active(conn: sqlite3.Connection, device: sqlite3.Row, now_utc: datetime) -> bool:
    """True if any `lockout_all=1` schedule is both currently active and
    targets `device` right now. Used by controller/policy_state.py's
    compute_desired_policy() as a pure computed overlay onto the nftables
    QUARANTINE set -- see that module's own comment on why this
    deliberately never writes devices.quarantined_at (a manual operator
    quarantine and a scheduled bedtime lockout stay on independent axes,
    the same separation `bump_eligible()` already established for bump vs.
    base classification).

    "Currently active" is schedule_is_active_for_device(), not the bare
    clock check -- so a Bedtime schedule can be manually suppressed
    (shifted into Free Time instead) via the same schedule_overrides
    mechanism any other schedule uses -- a full lockout is a total
    blackout, not one of several coexisting states, so any active shift
    override for the target lifts it too.
    """
    import matching  # local import: keeps schedule_is_active() usable with zero DB dependency

    for row in conn.execute("SELECT * FROM schedules WHERE lockout_all = 1"):
        if matching.schedule_applies_to_device(conn, device, row) and schedule_is_active_for_device(
            conn, row, device, now_utc
        ):
            return True
    return False

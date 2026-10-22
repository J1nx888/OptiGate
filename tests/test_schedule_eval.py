"""common/schedule_eval.py -- pure day/time/timezone evaluation, plus
is_full_lockout_active()'s thin DB-touching wrapper."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import schedule_eval


def _schedule(**overrides):
    row = {
        "days_of_week": "mon,tue,wed,thu,fri",
        "start_time": "08:00",
        "end_time": "15:00",
        "time_zone": "UTC",
        "lockout_all": 0,
        "is_global": 1,
    }
    row.update(overrides)
    return row


def _active(row, now):
    return schedule_eval.window_is_active(row, row["time_zone"], now)


def test_same_day_window_active_inside_range():
    # Monday 2026-08-31 is a Monday.
    now = datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc)
    assert _active(_schedule(), now) is True


def test_same_day_window_inactive_before_start():
    now = datetime(2026, 8, 31, 7, 59, tzinfo=timezone.utc)
    assert _active(_schedule(), now) is False


def test_same_day_window_inactive_at_end_boundary():
    # end_time is exclusive.
    now = datetime(2026, 8, 31, 15, 0, tzinfo=timezone.utc)
    assert _active(_schedule(), now) is False


def test_same_day_window_inactive_on_unscheduled_day():
    # 2026-09-05 is a Saturday -- not in "mon,tue,wed,thu,fri".
    now = datetime(2026, 9, 5, 10, 0, tzinfo=timezone.utc)
    assert _active(_schedule(), now) is False


def test_equal_start_and_end_time_means_active_all_day():
    """"00:00" to "00:00" is the natural way an admin would type "block
    all day," but the same-day branch's own [start, end) range is empty
    when start == end -- must not silently never activate."""
    schedule = _schedule(start_time="00:00", end_time="00:00")
    for hour in (0, 6, 12, 18, 23):
        now = datetime(2026, 8, 31, hour, 30, tzinfo=timezone.utc)  # Monday, a scheduled day
        assert _active(schedule, now) is True, f"expected active at {hour:02d}:30"


def test_equal_start_and_end_time_still_respects_days_of_week():
    schedule = _schedule(start_time="00:00", end_time="00:00")
    now = datetime(2026, 9, 5, 12, 0, tzinfo=timezone.utc)  # Saturday -- not scheduled
    assert _active(schedule, now) is False


def test_a_genuine_nonzero_equal_time_also_means_all_day():
    # Not just the "00:00" special case -- ANY equal start/end (e.g. an
    # admin picking "09:00" to "09:00" by mistake, or deliberately)
    # means "the whole day" under this same fix, not just midnight.
    schedule = _schedule(start_time="09:00", end_time="09:00")
    now = datetime(2026, 8, 31, 3, 0, tzinfo=timezone.utc)  # well before 09:00
    assert _active(schedule, now) is True


def test_overnight_window_active_in_evening_leg():
    bedtime = _schedule(days_of_week="mon", start_time="21:00", end_time="06:00")
    now = datetime(2026, 8, 31, 22, 0, tzinfo=timezone.utc)  # Monday 22:00
    assert _active(bedtime, now) is True


def test_overnight_window_active_in_morning_leg_next_day():
    bedtime = _schedule(days_of_week="mon", start_time="21:00", end_time="06:00")
    now = datetime(2026, 9, 1, 5, 30, tzinfo=timezone.utc)  # Tuesday 05:30, carried over from Monday
    assert _active(bedtime, now) is True


def test_overnight_window_inactive_after_morning_leg_ends():
    bedtime = _schedule(days_of_week="mon", start_time="21:00", end_time="06:00")
    now = datetime(2026, 9, 1, 6, 0, tzinfo=timezone.utc)  # Tuesday 06:00 -- end is exclusive
    assert _active(bedtime, now) is False


def test_overnight_window_inactive_daytime_with_no_carryover():
    # Sunday was NOT a scheduled day, so Monday 05:00 has no prior-night leg.
    bedtime = _schedule(days_of_week="mon", start_time="21:00", end_time="06:00")
    now = datetime(2026, 8, 31, 5, 0, tzinfo=timezone.utc)  # Monday 05:00
    assert _active(bedtime, now) is False


def test_naive_datetime_treated_as_utc():
    now = datetime(2026, 8, 31, 10, 0)  # no tzinfo
    assert _active(_schedule(), now) is True


def test_timezone_conversion_shifts_the_active_window():
    # 08:00-15:00 in America/Chicago (UTC-5 in August, CDT) is 13:00-20:00 UTC.
    sched = _schedule(time_zone="America/Chicago")
    still_utc_morning = datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc)
    assert _active(sched, still_utc_morning) is False
    now_in_window = datetime(2026, 8, 31, 14, 0, tzinfo=timezone.utc)
    assert _active(sched, now_in_window) is True


def test_timezone_can_shift_which_local_calendar_day_it_is():
    # 2026-08-31 22:30 UTC is already 2026-09-01 (Tuesday) 08:30 in
    # Australia/Sydney (UTC+10 in the southern winter) -- a schedule that
    # only fires Tuesdays should be active here even though the UTC
    # instant itself is still Monday.
    sched = _schedule(
        days_of_week="tue", start_time="08:00", end_time="09:00", time_zone="Australia/Sydney"
    )
    now = datetime(2026, 8, 31, 22, 30, tzinfo=timezone.utc)
    assert _active(sched, now) is True


def test_dst_spring_forward_transition_day_still_evaluates():
    # 2027-03-14 is a US DST spring-forward day (America/Chicago) -- just
    # confirming this doesn't raise and evaluates a normal, non-skipped
    # window sanely (02:00-02:30 local is the hour that gets skipped, so
    # deliberately testing a window that doesn't touch it).
    sched = _schedule(days_of_week="sun", start_time="08:00", end_time="09:00", time_zone="America/Chicago")
    now = datetime(2027, 3, 14, 13, 30, tzinfo=timezone.utc)  # 08:30 CDT
    assert _active(sched, now) is True


# --- is_full_lockout_active() -----------------------------------------

def _insert_schedule(conn, name, *, lockout_all=1, is_global=1, days="mon,tue,wed,thu,fri,sat,sun",
                      start="21:00", end="06:00", tz="UTC"):
    schedule_id = conn.execute(
        "INSERT INTO schedules (name, time_zone, lockout_all, is_global, created_at) "
        "VALUES (?, ?, ?, ?, datetime('now'))",
        (name, tz, int(lockout_all), int(is_global)),
    ).lastrowid
    conn.execute(
        "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) "
        "VALUES (?, ?, ?, ?)", (schedule_id, days, start, end),
    )
    conn.commit()
    return schedule_id


def _insert_device(conn, mac, *, ignored=0, user_id=None, group_id=None):
    conn.execute(
        "INSERT INTO devices (mac_address, ignored, is_authenticated, user_id, group_id, created_at) "
        "VALUES (?, ?, 1, ?, ?, datetime('now'))",
        (mac, int(ignored), user_id, group_id),
    )
    conn.commit()
    return conn.execute("SELECT * FROM devices WHERE mac_address = ?", (mac,)).fetchone()


def _insert_override(conn, schedule_id, *, minutes=60, user_id=None, group_id=None, device_id=None, relative_to=None):
    reference = relative_to or datetime.now(timezone.utc)
    expires_at = (reference + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S") + "Z"
    conn.execute(
        "INSERT INTO schedule_overrides (schedule_id, user_id, group_id, device_id, created_at, expires_at) "
        "VALUES (?, ?, ?, ?, datetime('now'), ?)",
        (schedule_id, user_id, group_id, device_id, expires_at),
    )
    conn.commit()


def test_is_full_lockout_active_true_for_global_schedule_during_window(conn):
    _insert_schedule(conn, "Bedtime")
    device = _insert_device(conn, "aa:bb:cc:dd:ee:01")
    now = datetime(2026, 8, 31, 22, 0, tzinfo=timezone.utc)
    assert schedule_eval.is_full_lockout_active(conn, device, now) is True


def test_is_full_lockout_active_false_outside_window(conn):
    _insert_schedule(conn, "Bedtime", days="mon", start="21:00", end="06:00")
    device = _insert_device(conn, "aa:bb:cc:dd:ee:02")
    now = datetime(2026, 8, 31, 12, 0, tzinfo=timezone.utc)  # Monday noon -- not bedtime
    assert schedule_eval.is_full_lockout_active(conn, device, now) is False


def test_is_full_lockout_active_false_when_lockout_all_is_zero(conn):
    _insert_schedule(conn, "School hours", lockout_all=0, days="mon", start="00:00", end="23:59")
    device = _insert_device(conn, "aa:bb:cc:dd:ee:03")
    now = datetime(2026, 8, 31, 10, 0, tzinfo=timezone.utc)
    assert schedule_eval.is_full_lockout_active(conn, device, now) is False


# --- schedule_overrides / schedule_is_active_for_device -------------------

def test_override_forces_a_schedule_active_outside_its_own_window(conn):
    # Bedtime's own clock window hasn't started yet (it's noon), but an
    # override should still force it active.
    bedtime = _insert_schedule(conn, "Bedtime", days="mon", start="21:00", end="06:00")
    device = _insert_device(conn, "aa:bb:cc:dd:ee:10")
    _insert_override(conn, bedtime, device_id=device["id"])
    now = datetime(2026, 8, 31, 12, 0, tzinfo=timezone.utc)  # Monday noon
    assert schedule_eval.is_full_lockout_active(conn, device, now) is True


def test_override_suppresses_a_different_schedule_during_its_own_window(conn):
    # Bedtime's clock window IS active, but an override forcing a
    # different schedule should suppress it -- "instead of", not
    # "in addition to".
    bedtime = _insert_schedule(conn, "Bedtime", days="mon,tue,wed,thu,fri,sat,sun",
                                start="21:00", end="06:00")
    free_time = _insert_schedule(conn, "Free Time", lockout_all=0,
                                  days="mon,tue,wed,thu,fri,sat,sun", start="00:00", end="23:59")
    device = _insert_device(conn, "aa:bb:cc:dd:ee:11")
    _insert_override(conn, free_time, device_id=device["id"])
    now = datetime(2026, 8, 31, 22, 0, tzinfo=timezone.utc)  # Monday 22:00 -- normally bedtime
    assert schedule_eval.is_full_lockout_active(conn, device, now) is False


def test_override_suppresses_a_plain_category_block_schedule_too(conn):
    # Every schedule is override-aware unconditionally (the old is_mode
    # opt-in gate was removed 2026-09-17) -- even a plain, non-lockout
    # category-block schedule like this one is suppressed by an active
    # override targeting the same device, not just "mode" schedules.
    porn_block = _insert_schedule(conn, "Always block adult content", lockout_all=0,
                                   days="mon,tue,wed,thu,fri,sat,sun", start="00:00", end="23:59")
    free_time = _insert_schedule(conn, "Free Time", lockout_all=0,
                                  days="mon,tue,wed,thu,fri,sat,sun", start="00:00", end="23:59")
    device = _insert_device(conn, "aa:bb:cc:dd:ee:12")
    _insert_override(conn, free_time, device_id=device["id"])
    now = datetime(2026, 8, 31, 22, 0, tzinfo=timezone.utc)
    porn_block_row = conn.execute("SELECT * FROM schedules WHERE id = ?", (porn_block,)).fetchone()
    assert schedule_eval.schedule_is_active_for_device(conn, porn_block_row, device, now) is False


def test_override_suppresses_a_lockout_all_schedule_too(conn):
    # A full lockout is a total blackout incompatible with being "in" any
    # other schedule, so a shift override must lift it too.
    bedtime = _insert_schedule(conn, "Bedtime", lockout_all=1,
                                days="mon,tue,wed,thu,fri,sat,sun", start="21:00", end="06:00")
    free_time = _insert_schedule(conn, "Free Time", lockout_all=0,
                                  days="mon,tue,wed,thu,fri,sat,sun", start="00:00", end="23:59")
    device = _insert_device(conn, "aa:bb:cc:dd:ee:17")
    now = datetime(2026, 8, 31, 22, 0, tzinfo=timezone.utc)  # normally bedtime
    # Without an override, the lockout still applies by the clock.
    assert schedule_eval.is_full_lockout_active(conn, device, now) is True

    _insert_override(conn, free_time, device_id=device["id"])
    assert schedule_eval.is_full_lockout_active(conn, device, now) is False


def test_override_expires_and_normal_schedule_resumes(conn):
    bedtime = _insert_schedule(conn, "Bedtime", days="mon,tue,wed,thu,fri,sat,sun",
                                start="21:00", end="06:00")
    free_time = _insert_schedule(conn, "Free Time", lockout_all=0,
                                  days="mon,tue,wed,thu,fri,sat,sun", start="00:00", end="23:59")
    device = _insert_device(conn, "aa:bb:cc:dd:ee:13")
    now = datetime(2026, 8, 31, 22, 0, tzinfo=timezone.utc)
    _insert_override(conn, free_time, minutes=-5, device_id=device["id"], relative_to=now)  # already expired
    assert schedule_eval.is_full_lockout_active(conn, device, now) is True


def test_override_targets_via_user_id_when_device_has_no_direct_override(conn):
    conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) "
        "VALUES ('kid1', 'Kid One', 'x', datetime('now'))"
    )
    conn.commit()
    user_id = conn.execute("SELECT id FROM users WHERE username = 'kid1'").fetchone()["id"]
    bedtime = _insert_schedule(conn, "Bedtime", days="mon,tue,wed,thu,fri,sat,sun",
                                start="21:00", end="06:00")
    free_time = _insert_schedule(conn, "Free Time", lockout_all=0,
                                  days="mon,tue,wed,thu,fri,sat,sun", start="00:00", end="23:59")
    device = _insert_device(conn, "aa:bb:cc:dd:ee:14", user_id=user_id)
    _insert_override(conn, free_time, user_id=user_id)  # targets the kid, not the device directly
    now = datetime(2026, 8, 31, 22, 0, tzinfo=timezone.utc)
    assert schedule_eval.is_full_lockout_active(conn, device, now) is False


def test_active_override_for_device_returns_none_with_no_override(conn):
    device = _insert_device(conn, "aa:bb:cc:dd:ee:15")
    now = datetime(2026, 8, 31, 22, 0, tzinfo=timezone.utc)
    assert schedule_eval.active_override_for_device(conn, device, now) is None


# --- active_schedules_for_target() (backs the user/group detail pages' -----
# "what's active right now" display) --------------------------------------

def test_active_schedules_for_target_lists_currently_active_schedules_for_a_user(conn):
    conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) "
        "VALUES ('kid1', 'Kid One', 'x', datetime('now'))"
    )
    conn.commit()
    user_id = conn.execute("SELECT id FROM users WHERE username = 'kid1'").fetchone()["id"]
    bedtime = _insert_schedule(conn, "Bedtime", is_global=0, days="mon,tue,wed,thu,fri,sat,sun",
                                start="21:00", end="06:00")
    conn.execute("INSERT INTO schedule_users (schedule_id, user_id) VALUES (?, ?)", (bedtime, user_id))
    conn.commit()

    now = datetime(2026, 8, 31, 22, 0, tzinfo=timezone.utc)  # inside bedtime's window
    active = schedule_eval.active_schedules_for_target(conn, now, user_id=user_id)
    assert [row["name"] for row in active] == ["Bedtime"]

    outside = datetime(2026, 8, 31, 12, 0, tzinfo=timezone.utc)
    assert schedule_eval.active_schedules_for_target(conn, outside, user_id=user_id) == []


def test_active_schedules_for_target_reflects_an_override(conn):
    bedtime = _insert_schedule(conn, "Bedtime", is_global=1,
                                days="mon,tue,wed,thu,fri,sat,sun", start="21:00", end="06:00")
    # Free Time's own clock window (08:00-20:00) deliberately does NOT
    # cover 22:00 -- otherwise it'd already be clock-active alongside
    # Bedtime with no override involved at all, which would prove
    # nothing about the override actually being what forced it on.
    free_time = _insert_schedule(conn, "Free Time", is_global=1, lockout_all=0,
                                  days="mon,tue,wed,thu,fri,sat,sun", start="08:00", end="20:00")
    device = _insert_device(conn, "aa:bb:cc:dd:ee:16")
    now = datetime(2026, 8, 31, 22, 0, tzinfo=timezone.utc)  # normally bedtime

    active = schedule_eval.active_schedules_for_target(conn, now, device_id=device["id"])
    assert [row["name"] for row in active] == ["Bedtime"]

    _insert_override(conn, free_time, minutes=60, device_id=device["id"], relative_to=now)
    active = schedule_eval.active_schedules_for_target(conn, now, device_id=device["id"])
    assert [row["name"] for row in active] == ["Free Time"]


def test_active_schedules_for_target_excludes_schedules_targeting_someone_else(conn):
    conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) "
        "VALUES ('other_kid', 'Other Kid', 'x', datetime('now'))"
    )
    conn.commit()
    other_user_id = conn.execute("SELECT id FROM users WHERE username = 'other_kid'").fetchone()["id"]
    schedule = _insert_schedule(conn, "Other Kid's Bedtime", is_global=0,
                                 days="mon,tue,wed,thu,fri,sat,sun", start="00:00", end="23:59")
    conn.execute("INSERT INTO schedule_users (schedule_id, user_id) VALUES (?, ?)", (schedule, other_user_id))
    conn.commit()

    now = datetime(2026, 8, 31, 12, 0, tzinfo=timezone.utc)
    assert schedule_eval.active_schedules_for_target(conn, now, user_id=other_user_id) != []
    assert schedule_eval.active_schedules_for_target(conn, now, user_id=999999) == []


# --- several windows per schedule (internal #29) -------------------------------

def _add_window(conn, schedule_id, days, start, end):
    conn.execute(
        "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) VALUES (?, ?, ?, ?)",
        (schedule_id, days, start, end),
    )
    conn.commit()


def test_a_schedule_is_active_while_any_of_its_windows_is_open(conn):
    # Free Time: Mon-Thu 15:00-20:30 and Sat 07:00-21:30.
    free_time = _insert_schedule(conn, "Free Time", lockout_all=0, days="mon,tue,wed,thu",
                                 start="15:00", end="20:30")
    _add_window(conn, free_time, "sat", "07:00", "21:30")
    row = conn.execute("SELECT * FROM schedules WHERE id = ?", (free_time,)).fetchone()
    assert schedule_eval.schedule_is_active(conn, row, datetime(2026, 8, 31, 16, 0, tzinfo=timezone.utc))  # Mon
    assert schedule_eval.schedule_is_active(conn, row, datetime(2026, 9, 5, 8, 0, tzinfo=timezone.utc))  # Sat
    assert not schedule_eval.schedule_is_active(conn, row, datetime(2026, 9, 4, 16, 0, tzinfo=timezone.utc))  # Fri
    assert not schedule_eval.schedule_is_active(conn, row, datetime(2026, 9, 6, 8, 0, tzinfo=timezone.utc))  # Sun


def test_a_schedule_with_no_windows_is_never_active(conn):
    schedule_id = _insert_schedule(conn, "Empty")
    conn.execute("DELETE FROM schedule_windows WHERE schedule_id = ?", (schedule_id,))
    row = conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
    assert not schedule_eval.schedule_is_active(conn, row, datetime(2026, 8, 31, 22, 0, tzinfo=timezone.utc))


def test_deleting_a_schedule_deletes_its_windows(conn):
    schedule_id = _insert_schedule(conn, "Bedtime")
    conn.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
    assert conn.execute("SELECT COUNT(*) FROM schedule_windows").fetchone()[0] == 0


# --- next_window_start() ("until it starts on its own", internal #28) ----------

_DAY = timedelta(hours=24)


def _window(days, start, end):
    return {"days_of_week": days, "start_time": start, "end_time": end}


def test_next_start_is_later_today():
    now = datetime(2026, 8, 31, 13, 0, tzinfo=timezone.utc)  # Monday
    starts = schedule_eval.next_window_start([_window("mon,tue", "15:00", "20:30")], "UTC", now, _DAY)
    assert starts == datetime(2026, 8, 31, 15, 0, tzinfo=timezone.utc)


def test_next_start_rolls_to_the_next_scheduled_day():
    now = datetime(2026, 8, 31, 21, 0, tzinfo=timezone.utc)  # Monday, after today's start
    starts = schedule_eval.next_window_start([_window("mon,tue", "15:00", "20:30")], "UTC", now, _DAY)
    assert starts == datetime(2026, 9, 1, 15, 0, tzinfo=timezone.utc)


def test_next_start_picks_the_earliest_window():
    now = datetime(2026, 9, 4, 22, 0, tzinfo=timezone.utc)  # Friday night
    windows = [_window("mon,tue,wed,thu", "15:00", "20:30"), _window("sat", "07:00", "21:30")]
    starts = schedule_eval.next_window_start(windows, "UTC", now, _DAY)
    assert starts == datetime(2026, 9, 5, 7, 0, tzinfo=timezone.utc)


def test_next_start_is_none_beyond_the_horizon():
    now = datetime(2026, 9, 1, 21, 0, tzinfo=timezone.utc)  # Tuesday; next is Saturday
    assert schedule_eval.next_window_start([_window("sat", "07:00", "21:30")], "UTC", now, _DAY) is None


def test_next_start_is_in_the_schedules_time_zone():
    now = datetime(2026, 8, 31, 17, 0, tzinfo=timezone.utc)  # Monday 12:00 CDT
    starts = schedule_eval.next_window_start(
        [_window("mon", "15:00", "20:30")], "America/Chicago", now, _DAY
    )
    assert starts == datetime(2026, 8, 31, 20, 0, tzinfo=timezone.utc)
    assert starts.utcoffset() == timedelta(hours=-5)


def test_an_all_day_window_starts_at_midnight():
    now = datetime(2026, 8, 31, 12, 0, tzinfo=timezone.utc)  # Monday
    starts = schedule_eval.next_window_start([_window("tue", "07:00", "07:00")], "UTC", now, _DAY)
    assert starts == datetime(2026, 9, 1, 0, 0, tzinfo=timezone.utc)


def test_a_start_skipped_by_daylight_saving_still_lands_inside_the_window():
    # 2027-03-14 02:30 doesn't exist in Chicago (clocks jump 02:00 -> 03:00).
    now = datetime(2027, 3, 14, 6, 0, tzinfo=timezone.utc)  # 00:00 CST
    window = _window("sun", "02:30", "04:00")
    starts = schedule_eval.next_window_start([window], "America/Chicago", now, _DAY)
    assert starts is not None
    assert schedule_eval.window_is_active(window, "America/Chicago", starts)
    assert starts == datetime(2027, 3, 14, 8, 0, tzinfo=timezone.utc)  # the 03:00 CDT jump
    just_before = starts.astimezone(timezone.utc) - timedelta(minutes=1)  # UTC: no wall-clock arithmetic
    assert not schedule_eval.window_is_active(window, "America/Chicago", just_before)



def test_overlapping_windows_on_one_schedule_combine(conn):
    # Friday 08:00-21:00 and Friday 07:00-22:00: active 07:00-22:00, no conflict to resolve.
    schedule_id = _insert_schedule(conn, "Free Time", lockout_all=0, days="fri", start="08:00", end="21:00")
    _add_window(conn, schedule_id, "fri", "07:00", "22:00")
    row = conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
    friday = lambda h, m=0: datetime(2026, 9, 4, h, m, tzinfo=timezone.utc)
    assert not schedule_eval.schedule_is_active(conn, row, friday(6, 59))
    assert schedule_eval.schedule_is_active(conn, row, friday(7, 0))
    assert schedule_eval.schedule_is_active(conn, row, friday(21, 30))
    assert not schedule_eval.schedule_is_active(conn, row, friday(22, 0))

"""common/holiday_calendar.py (internal #276): on a holiday's dates every schedule
uses the windows of the holiday's day type, Saturday or Sunday. The pure
calendar first, then schedule_eval's use of it, then the database reader
and the target-aware checks that enforcement calls."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

import schedule_coverage
import schedule_eval
from holiday_calendar import (
    NO_HOLIDAYS, REACH_DEVICE, REACH_EVERYONE, REACH_PERSON, HolidayCalendar, HolidayCalendars, HolidayDates,
)

# Christmas break 2026: Monday 21 December to Friday 1 January.
BREAK_START, BREAK_END = date(2026, 12, 21), date(2027, 1, 1)
# A snow day: Tuesday 13 October 2026.
SNOW_DAY = date(2026, 10, 13)

SCHOOL_NIGHTS = "sun,mon,tue,wed,thu"
WEEKEND_NIGHTS = "fri,sat"


def _dates(start, end, day_type="sat", *, holiday_id=1, name="Christmas", yearly=False, reach=REACH_EVERYONE):
    return HolidayDates(holiday_id=holiday_id, name=name, day_type=day_type, start=start, end=end,
                        yearly=yearly, reach=reach)


def _at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=timezone.utc)


def _window(days, start, end):
    return {"days_of_week": days, "start_time": start, "end_time": end}


# Bedtime: 21:00-07:00 on school nights, 23:00-09:00 on weekend nights.
BEDTIME = [_window(SCHOOL_NIGHTS, "21:00", "07:00"), _window(WEEKEND_NIGHTS, "23:00", "09:00")]


def _in_bed(calendar, moment) -> bool:
    return any(schedule_eval.window_is_active(w, "UTC", moment, calendar) for w in BEDTIME)


# ---- the calendar ----

def test_no_holidays_means_every_date_is_its_own_weekday():
    assert not NO_HOLIDAYS
    for offset in range(7):
        day = BREAK_START + timedelta(days=offset)
        assert NO_HOLIDAYS.weekday(day) == day.weekday()
        assert NO_HOLIDAYS.holiday_on(day) is None


def test_a_holiday_covers_both_of_its_end_dates_and_nothing_outside():
    calendar = HolidayCalendar([_dates(BREAK_START, BREAK_END)])

    assert calendar.day_code(BREAK_START) == "sat"
    assert calendar.day_code(BREAK_END) == "sat"
    assert calendar.day_code(BREAK_START - timedelta(days=1)) == "sun"
    assert calendar.day_code(BREAK_END + timedelta(days=1)) == "sat"  # a real Saturday
    assert calendar.day_code(BREAK_END + timedelta(days=3)) == "mon"
    assert calendar.holiday_on(BREAK_START).name == "Christmas"


def test_a_snow_day_can_behave_like_a_sunday():
    calendar = HolidayCalendar([_dates(SNOW_DAY, SNOW_DAY, "sun", name="Snow Day")])

    assert calendar.day_code(SNOW_DAY) == "sun"
    assert calendar.day_code(SNOW_DAY + timedelta(days=1)) == "wed"


def test_a_yearly_holiday_repeats_across_new_year_but_not_before_its_first_year():
    christmas = _dates(date(2026, 12, 24), date(2027, 1, 1), yearly=True)

    assert christmas.covers(date(2026, 12, 24))
    assert christmas.covers(date(2027, 1, 1))
    assert christmas.covers(date(2030, 12, 31))
    assert christmas.covers(date(2031, 1, 1))
    assert not christmas.covers(date(2031, 1, 2))
    assert not christmas.covers(date(2025, 12, 25))
    assert christmas.opened(date(2031, 1, 1)) == date(2030, 12, 24)


def test_a_yearly_holiday_on_29_february_falls_on_the_28th_in_other_years():
    leap = _dates(date(2028, 2, 29), date(2028, 2, 29), yearly=True)

    assert leap.covers(date(2028, 2, 29))
    assert leap.covers(date(2029, 2, 28))
    assert not leap.covers(date(2029, 3, 1))


@pytest.mark.parametrize("kwargs", [
    {"day_type": "mon"},
    {"start": date(2027, 1, 2), "end": date(2027, 1, 1)},
    {"start": date(2027, 1, 1), "end": date(2028, 1, 1), "yearly": True},
], ids=["not a weekend day", "ends before it starts", "a yearly range of a year or more"])
def test_a_holiday_that_cannot_be_evaluated_is_refused(kwargs):
    values = {"start": BREAK_START, "end": BREAK_END, "day_type": "sat", **kwargs}

    with pytest.raises(ValueError):
        _dates(values["start"], values["end"], values["day_type"], yearly=values.get("yearly", False))


def test_the_more_specific_holiday_wins_then_the_later_one():
    everyone = _dates(BREAK_START, BREAK_END, "sat", holiday_id=1, name="Christmas")
    person = _dates(BREAK_START, BREAK_START, "sun", holiday_id=2, name="Alex's day", reach=REACH_PERSON)
    device = _dates(BREAK_END, BREAK_END, "sun", holiday_id=3, name="Tablet", reach=REACH_DEVICE)
    later = _dates(date(2026, 12, 30), BREAK_END, "sun", holiday_id=4, name="New Year")

    calendar = HolidayCalendar([everyone, person, device, later])

    assert calendar.holiday_on(BREAK_START).name == "Alex's day"
    assert calendar.holiday_on(date(2026, 12, 25)).name == "Christmas"
    assert calendar.holiday_on(date(2026, 12, 30)).name == "New Year"
    assert calendar.holiday_on(BREAK_END).name == "Tablet"


def test_overlaps_compares_every_year_a_yearly_range_repeats_in():
    christmas = _dates(date(2026, 12, 24), date(2027, 1, 1), yearly=True)
    new_year = _dates(date(2030, 1, 1), date(2030, 1, 1), yearly=True)
    july = _dates(date(2026, 7, 4), date(2026, 7, 4), yearly=True)
    one_off = _dates(date(2031, 12, 31), date(2032, 1, 2))
    before_it_began = _dates(date(2025, 12, 25), date(2025, 12, 25))

    assert christmas.overlaps(new_year) and new_year.overlaps(christmas)
    assert christmas.overlaps(one_off) and one_off.overlaps(christmas)
    assert not christmas.overlaps(july)
    assert not christmas.overlaps(before_it_began)


def test_a_year_later_keeps_the_number_of_days_across_a_leap_day():
    moved = _dates(date(2028, 2, 28), date(2028, 3, 3)).a_year_later()

    assert (moved.start, moved.end) == (date(2029, 2, 28), date(2029, 3, 4))


# ---- schedule_eval with a calendar ----

def test_a_weekday_window_is_off_and_a_weekend_window_is_on_during_a_break():
    calendar = HolidayCalendar([_dates(BREAK_START, BREAK_END)])
    school = _window("mon,tue,wed,thu,fri", "08:00", "15:00")
    weekend = _window("sat", "10:00", "12:00")
    monday_morning = _at(date(2026, 12, 28), 11)

    assert schedule_eval.window_is_active(school, "UTC", monday_morning) is True
    assert schedule_eval.window_is_active(school, "UTC", monday_morning, calendar) is False
    assert schedule_eval.window_is_active(weekend, "UTC", monday_morning, calendar) is True


def test_the_night_before_a_break_ends_at_its_normal_time():
    """A window belongs to the day it starts on: Sunday night's school
    bedtime still ends at 07:00 on the first Monday of the break."""
    calendar = HolidayCalendar([_dates(BREAK_START, BREAK_END)])

    assert _in_bed(calendar, _at(date(2026, 12, 20), 22)) is True
    assert _in_bed(calendar, _at(BREAK_START, 6, 59)) is True
    assert _in_bed(calendar, _at(BREAK_START, 7, 0)) is False


def test_nights_inside_a_break_use_the_weekend_bedtime():
    calendar = HolidayCalendar([_dates(BREAK_START, BREAK_END)])

    assert _in_bed(calendar, _at(BREAK_START, 22)) is False
    assert _in_bed(calendar, _at(BREAK_START, 23, 30)) is True
    assert _in_bed(calendar, _at(BREAK_START + timedelta(days=1), 8, 30)) is True


def test_the_last_night_of_a_break_keeps_its_rules_until_they_end():
    calendar = HolidayCalendar([_dates(BREAK_START, BREAK_END)])

    assert _in_bed(calendar, _at(BREAK_END, 23, 30)) is True
    assert _in_bed(calendar, _at(date(2027, 1, 2), 8, 30)) is True
    assert _in_bed(calendar, _at(date(2027, 1, 3), 21, 30)) is True  # Sunday, a school night again


def test_a_snow_day_as_sunday_keeps_the_school_night_bedtime():
    calendar = HolidayCalendar([_dates(SNOW_DAY, SNOW_DAY, "sun", name="Snow Day")])

    assert _in_bed(calendar, _at(SNOW_DAY, 6, 30)) is True  # Monday night's bedtime, as normal
    assert _in_bed(calendar, _at(SNOW_DAY, 21, 30)) is True
    assert _in_bed(calendar, _at(SNOW_DAY + timedelta(days=1), 7, 30)) is False


def test_holiday_dates_are_judged_in_the_schedules_own_time_zone():
    calendar = HolidayCalendar([_dates(BREAK_START, BREAK_END)])
    school = _window("mon,tue,wed,thu,fri", "00:00", "00:00")

    # 03:00 UTC on the 21st is still Sunday evening in New York.
    assert schedule_eval.window_is_active(school, "America/New_York", _at(BREAK_START, 3), calendar) is False
    assert schedule_eval.window_is_active(school, "UTC", _at(BREAK_START, 3), calendar) is False
    assert schedule_eval.window_is_active(
        school, "America/New_York", _at(BREAK_END + timedelta(days=3), 15), calendar
    ) is True


def test_the_next_start_skips_the_days_a_holiday_turns_into_a_weekend():
    calendar = HolidayCalendar([_dates(SNOW_DAY, SNOW_DAY, "sun", name="Snow Day")])
    school = [_window("mon,tue,wed,thu,fri", "08:00", "15:00")]
    monday_evening = _at(SNOW_DAY - timedelta(days=1), 18)

    assert schedule_eval.next_window_start(school, "UTC", monday_evening, timedelta(hours=24)) == _at(SNOW_DAY, 8)
    assert schedule_eval.next_window_start(school, "UTC", monday_evening, timedelta(hours=24), calendar) is None
    assert schedule_eval.next_window_start(school, "UTC", monday_evening, timedelta(hours=48), calendar) == _at(
        SNOW_DAY + timedelta(days=1), 8
    )


def test_a_break_onto_a_day_with_no_windows_shows_as_uncovered():
    calendar = HolidayCalendar([_dates(BREAK_START, BREAK_START)])
    school = ("UTC", [_window("mon,tue,wed,thu,fri", "00:00", "00:00")])
    monday, tuesday = _at(BREAK_START, 0), _at(BREAK_START + timedelta(days=1), 0)

    assert schedule_eval.uncovered_spans([school], monday, tuesday) == []
    assert schedule_eval.uncovered_spans([school], monday, tuesday, calendar) == [(monday, tuesday)]


# ---- the database ----

def _user(conn, name):
    return conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', datetime('now'))",
        (name.lower(), name),
    ).lastrowid


def _device(conn, mac, user_id=None):
    conn.execute(
        "INSERT INTO devices (mac_address, is_authenticated, user_id, created_at) VALUES (?, 1, ?, datetime('now'))",
        (mac, user_id),
    )
    return conn.execute("SELECT * FROM devices WHERE mac_address = ?", (mac,)).fetchone()


def _holiday(conn, name, day_type, ranges, *, users=(), devices=()):
    holiday_id = conn.execute(
        "INSERT INTO holidays (name, day_type, is_global, created_at) VALUES (?, ?, ?, datetime('now'))",
        (name, day_type, 0 if users or devices else 1),
    ).lastrowid
    for start, end in ranges:
        conn.execute(
            "INSERT INTO holiday_dates (holiday_id, start_date, end_date, created_at) VALUES (?, ?, ?, datetime('now'))",
            (holiday_id, start.isoformat(), end.isoformat()),
        )
    for user_id in users:
        conn.execute("INSERT INTO holiday_users (holiday_id, user_id) VALUES (?, ?)", (holiday_id, user_id))
    for device_id in devices:
        conn.execute("INSERT INTO holiday_devices (holiday_id, device_id) VALUES (?, ?)", (holiday_id, device_id))
    conn.commit()
    return holiday_id


def _schedule(conn, name, windows, *, lockout=0, fallback=0):
    schedule_id = conn.execute(
        "INSERT INTO schedules (name, time_zone, lockout_all, is_global, is_fallback, created_at) "
        "VALUES (?, 'UTC', ?, 1, ?, datetime('now'))",
        (name, lockout, fallback),
    ).lastrowid
    for days, start, end in windows:
        conn.execute(
            "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) VALUES (?, ?, ?, ?)",
            (schedule_id, days, start, end),
        )
    conn.commit()
    return conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()


def test_an_install_with_no_holidays_reads_no_holidays(conn):
    assert HolidayCalendars(conn).household() is NO_HOLIDAYS
    assert HolidayCalendars(conn).for_target(user_id=1) is NO_HOLIDAYS


def test_a_holiday_reaches_everyone_or_only_the_people_and_devices_it_names(conn):
    alex, sam = _user(conn, "Alex"), _user(conn, "Sam")
    tablet = _device(conn, "aa:bb:cc:dd:ee:01", sam)
    _holiday(conn, "Christmas", "sat", [(BREAK_START, BREAK_END)])
    _holiday(conn, "Alex off", "sun", [(SNOW_DAY, SNOW_DAY)], users=[alex])
    _holiday(conn, "Tablet day", "sun", [(BREAK_START, BREAK_START)], devices=[tablet["id"]])

    calendars = HolidayCalendars(conn)

    assert calendars.household().day_code(SNOW_DAY) == "tue"
    assert calendars.household().day_code(BREAK_START) == "sat"
    assert calendars.for_target(user_id=alex).day_code(SNOW_DAY) == "sun"
    assert calendars.for_target(user_id=sam).day_code(SNOW_DAY) == "tue"
    assert calendars.for_target(user_id=sam, device_id=tablet["id"]).day_code(BREAK_START) == "sun"
    assert calendars.for_target(user_id=sam).day_code(BREAK_START) == "sat"


def test_enforcement_follows_the_targets_holidays(conn):
    alex, sam = _user(conn, "Alex"), _user(conn, "Sam")
    alex_tablet, sam_tablet = _device(conn, "aa:bb:cc:dd:ee:01", alex), _device(conn, "aa:bb:cc:dd:ee:02", sam)
    school = _schedule(conn, "School", [("mon,tue,wed,thu,fri", "08:00", "15:00")])
    _holiday(conn, "Snow Day", "sun", [(SNOW_DAY, SNOW_DAY)], users=[alex])
    morning = _at(SNOW_DAY, 10)

    assert schedule_eval.schedule_is_active_for_device(conn, school, alex_tablet, morning) is False
    assert schedule_eval.schedule_is_active_for_device(conn, school, sam_tablet, morning) is True
    assert [s["name"] for s in schedule_eval.active_schedules_for_target(conn, morning, user_id=alex)] == []
    assert schedule_eval.schedule_is_active(conn, school, morning) is True  # not Everyone's holiday


def test_the_household_wide_check_follows_everyones_holidays(conn):
    school = _schedule(conn, "School", [("mon,tue,wed,thu,fri", "08:00", "15:00")])
    _holiday(conn, "Snow Day", "sun", [(SNOW_DAY, SNOW_DAY)])

    assert schedule_eval.schedule_is_active(conn, school, _at(SNOW_DAY, 10)) is False
    assert schedule_eval.schedule_is_active(conn, school, _at(SNOW_DAY + timedelta(days=1), 10)) is True


def test_a_full_lockout_follows_the_holiday_like_any_other_schedule(conn):
    alex = _user(conn, "Alex")
    tablet = _device(conn, "aa:bb:cc:dd:ee:01", alex)
    _schedule(conn, "Bedtime", [(SCHOOL_NIGHTS, "21:00", "07:00"), (WEEKEND_NIGHTS, "23:00", "09:00")], lockout=1)
    _holiday(conn, "Christmas", "sat", [(BREAK_START, BREAK_END)])

    assert schedule_eval.is_full_lockout_active(conn, tablet, _at(BREAK_START, 22)) is False
    assert schedule_eval.is_full_lockout_active(conn, tablet, _at(BREAK_START, 23, 30)) is True


def test_a_parents_shift_still_wins_over_a_holiday(conn):
    alex = _user(conn, "Alex")
    tablet = _device(conn, "aa:bb:cc:dd:ee:01", alex)
    school = _schedule(conn, "School", [("mon,tue,wed,thu,fri", "08:00", "15:00")])
    _holiday(conn, "Snow Day", "sun", [(SNOW_DAY, SNOW_DAY)])
    conn.execute(
        "INSERT INTO schedule_overrides (schedule_id, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (school["id"], alex, "2026-10-13T09:00:00Z", "2026-10-13T12:00:00Z"),
    )
    conn.commit()

    assert schedule_eval.schedule_is_active_for_device(conn, school, tablet, _at(SNOW_DAY, 10)) is True


def test_a_fallback_is_judged_on_the_holidays_day_too(conn):
    alex = _user(conn, "Alex")
    tablet = _device(conn, "aa:bb:cc:dd:ee:01", alex)
    _schedule(conn, "School", [("mon,tue,wed,thu,fri", "08:00", "15:00")])
    default = _schedule(conn, "Default", [("mon,tue,wed,thu,fri,sat,sun", "00:00", "00:00")], fallback=1)
    _holiday(conn, "Snow Day", "sun", [(SNOW_DAY, SNOW_DAY)])

    assert schedule_eval.schedule_is_active_for_device(conn, default, tablet, _at(SNOW_DAY - timedelta(days=1), 10)) \
        is False
    assert schedule_eval.schedule_is_active_for_device(conn, default, tablet, _at(SNOW_DAY, 10)) is True


def test_the_coverage_check_sees_a_holiday_in_the_current_week(conn):
    alex = _user(conn, "Alex")
    conn.execute(
        "INSERT INTO schedules (name, time_zone, created_at) VALUES ('School', 'UTC', datetime('now'))"
    )
    school_id = conn.execute("SELECT id FROM schedules WHERE name = 'School'").fetchone()["id"]
    conn.execute(
        "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) "
        "VALUES (?, 'mon,tue,wed,thu,fri,sun', '00:00', '00:00')", (school_id,)
    )
    conn.execute("INSERT INTO schedule_users (schedule_id, user_id) VALUES (?, ?)", (school_id, alex))
    conn.commit()
    now = _at(SNOW_DAY - timedelta(days=1), 12)

    before = schedule_coverage.with_gaps(conn, "UTC", now, user_id=alex)
    _holiday(conn, "Long weekend", "sat", [(SNOW_DAY, SNOW_DAY)])
    after = schedule_coverage.with_gaps(conn, "UTC", now, user_id=alex)

    assert before[0]["spans"] == ["Sat 00:00-24:00"]
    assert after[0]["spans"] == ["Tue 00:00-24:00", "Sat 00:00-24:00"]

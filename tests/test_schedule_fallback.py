"""Fallback schedules and schedule-coverage gaps (owner decision 2026-09-28).

A fallback schedule applies only while none of its target's other schedules
is active; gaps are the times in a week when a target with schedules has
none active (a fallback covers them)."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

import schedule_coverage
import schedule_eval

# 2026-09-28 is a Monday.
MON = datetime(2026, 9, 28, tzinfo=timezone.utc)


def _schedule(conn, name, windows, *, user_id=None, fallback=0, lockout=0, is_global=0, tz="UTC"):
    sid = conn.execute(
        "INSERT INTO schedules (name, time_zone, lockout_all, is_fallback, is_global, created_at) "
        "VALUES (?, ?, ?, ?, ?, datetime('now'))",
        (name, tz, lockout, fallback, is_global),
    ).lastrowid
    for days, start, end in windows:
        conn.execute("INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) VALUES (?,?,?,?)",
                     (sid, days, start, end))
    if user_id is not None:
        conn.execute("INSERT INTO schedule_users (schedule_id, user_id) VALUES (?, ?)", (sid, user_id))
    conn.commit()
    return conn.execute("SELECT * FROM schedules WHERE id = ?", (sid,)).fetchone()


def _user(conn, name="Alex"):
    uid = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', datetime('now'))",
        (name.lower(), name),
    ).lastrowid
    conn.commit()
    return uid


def _device(conn, user_id, mac="aa:bb:cc:dd:ee:01"):
    conn.execute("INSERT INTO devices (mac_address, is_authenticated, user_id, created_at) VALUES (?, 1, ?, datetime('now'))",
                 (mac, user_id))
    conn.commit()
    return conn.execute("SELECT * FROM devices WHERE mac_address = ?", (mac,)).fetchone()


EVERY_DAY = "mon,tue,wed,thu,fri,sat,sun"
WEEKDAYS = "mon,tue,wed,thu,fri"


# ---- fallback evaluation ----

def test_a_fallback_applies_only_while_no_other_schedule_does(conn):
    uid = _user(conn)
    _schedule(conn, "School", [(WEEKDAYS, "07:00", "15:00")], user_id=uid)
    fallback = _schedule(conn, "Default", [(EVERY_DAY, "00:00", "00:00")], user_id=uid, fallback=1)
    during_school = MON + timedelta(hours=10)
    after_school = MON + timedelta(hours=18)
    assert schedule_eval.schedule_is_active_for_target(conn, fallback, during_school, user_id=uid) is False
    assert schedule_eval.schedule_is_active_for_target(conn, fallback, after_school, user_id=uid) is True


def test_a_fallback_still_needs_its_own_window(conn):
    uid = _user(conn)
    fallback = _schedule(conn, "Weekday default", [(WEEKDAYS, "00:00", "00:00")], user_id=uid, fallback=1)
    saturday = MON + timedelta(days=5, hours=12)
    assert schedule_eval.schedule_is_active_for_target(conn, fallback, saturday, user_id=uid) is False


def test_a_schedule_for_someone_else_doesnt_suppress_a_fallback(conn):
    alex, jordan = _user(conn, "Alex"), _user(conn, "Jordan")
    _schedule(conn, "Jordan school", [(WEEKDAYS, "07:00", "15:00")], user_id=jordan)
    fallback = _schedule(conn, "Default", [(EVERY_DAY, "00:00", "00:00")], user_id=alex, fallback=1)
    assert schedule_eval.schedule_is_active_for_target(conn, fallback, MON + timedelta(hours=10), user_id=alex)


def test_an_everyone_schedule_counts_as_one_of_theirs(conn):
    uid = _user(conn)
    _schedule(conn, "Household quiet hours", [(EVERY_DAY, "12:00", "13:00")], is_global=1)
    fallback = _schedule(conn, "Default", [(EVERY_DAY, "00:00", "00:00")], user_id=uid, fallback=1)
    assert schedule_eval.schedule_is_active_for_target(conn, fallback, MON + timedelta(hours=12, minutes=30), user_id=uid) is False


def test_other_fallbacks_dont_suppress_each_other(conn):
    uid = _user(conn)
    a = _schedule(conn, "Default A", [(EVERY_DAY, "00:00", "00:00")], user_id=uid, fallback=1)
    b = _schedule(conn, "Default B", [(EVERY_DAY, "00:00", "00:00")], user_id=uid, fallback=1)
    now = MON + timedelta(hours=18)
    assert schedule_eval.schedule_is_active_for_target(conn, a, now, user_id=uid)
    assert schedule_eval.schedule_is_active_for_target(conn, b, now, user_id=uid)


def test_a_shift_override_suppresses_the_fallback_too(conn):
    uid = _user(conn)
    school = _schedule(conn, "School", [(WEEKDAYS, "07:00", "15:00")], user_id=uid)
    fallback = _schedule(conn, "Default", [(EVERY_DAY, "00:00", "00:00")], user_id=uid, fallback=1)
    now = MON + timedelta(hours=18)
    expires = (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute("INSERT INTO schedule_overrides (schedule_id, user_id, created_at, expires_at) VALUES (?, ?, datetime('now'), ?)",
                 (school["id"], uid, expires))
    conn.commit()
    assert schedule_eval.schedule_is_active_for_target(conn, fallback, now, user_id=uid) is False
    assert schedule_eval.schedule_is_active_for_target(conn, school, now, user_id=uid) is True


def test_a_fallback_lockout_blocks_the_internet_in_the_gaps(conn):
    uid = _user(conn)
    device = _device(conn, uid)
    _schedule(conn, "Allowed hours", [(EVERY_DAY, "08:00", "20:00")], user_id=uid)
    _schedule(conn, "Otherwise off", [(EVERY_DAY, "00:00", "00:00")], user_id=uid, fallback=1, lockout=1)
    assert schedule_eval.is_full_lockout_active(conn, device, MON + timedelta(hours=22)) is True
    assert schedule_eval.is_full_lockout_active(conn, device, MON + timedelta(hours=10)) is False


def test_rows_without_the_column_are_not_fallbacks():
    assert schedule_eval.is_fallback({"id": 1}) is False
    assert schedule_eval.is_fallback({"is_fallback": 1}) is True


# ---- finding gaps ----

def _w(days, start, end):
    return {"days_of_week": days, "start_time": start, "end_time": end}


def test_uncovered_spans_between_windows():
    week = [("UTC", [_w(WEEKDAYS, "07:00", "15:00")]), ("UTC", [_w(WEEKDAYS, "15:00", "20:00")])]
    gaps = schedule_eval.uncovered_spans(week, MON, MON + timedelta(days=1))
    assert gaps == [(MON, MON + timedelta(hours=7)), (MON + timedelta(hours=20), MON + timedelta(days=1))]


def test_an_overnight_window_closes_the_gap():
    week = [("UTC", [_w(EVERY_DAY, "07:00", "20:30")]), ("UTC", [_w(EVERY_DAY, "20:30", "07:00")])]
    assert schedule_eval.uncovered_spans(week, MON, MON + timedelta(days=7)) == []


def test_a_one_minute_gap_is_found():
    week = [("UTC", [_w(EVERY_DAY, "07:00", "20:29")]), ("UTC", [_w(EVERY_DAY, "20:30", "07:00")])]
    gaps = schedule_eval.uncovered_spans(week, MON, MON + timedelta(days=1))
    assert gaps == [(MON + timedelta(hours=20, minutes=29), MON + timedelta(hours=20, minutes=30))]


def test_windows_in_another_time_zone_are_placed_correctly():
    # 09:00-17:00 in New York (EDT, UTC-4) is 13:00-21:00 UTC.
    week = [("America/New_York", [_w("mon", "09:00", "17:00")])]
    gaps = schedule_eval.uncovered_spans(week, MON, MON + timedelta(days=1))
    assert gaps == [(MON, MON + timedelta(hours=13)), (MON + timedelta(hours=21), MON + timedelta(days=1))]


def test_no_windows_is_one_long_gap():
    assert schedule_eval.uncovered_spans([], MON, MON + timedelta(days=1)) == [(MON, MON + timedelta(days=1))]


# ---- coverage per person ----

def _household(conn, *, free_time_end="20:30"):
    """The real household's shape: School, Free Time, Bedtime for Alex."""
    uid = _user(conn)
    _schedule(conn, "School", [(WEEKDAYS, "07:00", "15:00")], user_id=uid)
    _schedule(conn, "Free Time", [("mon,tue,wed,thu", "15:00", free_time_end), ("fri", "15:00", "21:30"),
                                  ("sat", "07:00", "21:30"), ("sun", "07:00", "20:30")], user_id=uid)
    _schedule(conn, "Bedtime", [("mon,tue,wed,thu,sun", "20:30", "07:00"), ("fri,sat", "21:30", "07:00")],
              user_id=uid, lockout=1)
    return uid


def test_the_households_schedules_have_no_gaps(conn):
    _household(conn)
    assert schedule_coverage.with_gaps(conn, "UTC", now_utc=MON + timedelta(days=2)) == []


def test_an_edit_that_opens_a_gap_is_found(conn):
    _household(conn, free_time_end="20:00")
    [row] = schedule_coverage.with_gaps(conn, "UTC", now_utc=MON + timedelta(days=2))
    assert row["label"] == "Alex"
    assert row["spans"] == ["Mon 20:00-20:30", "Tue 20:00-20:30", "Wed 20:00-20:30", "Thu 20:00-20:30"]


def test_a_fallback_covers_the_gap(conn):
    uid = _household(conn, free_time_end="20:00")
    _schedule(conn, "Default", [(EVERY_DAY, "00:00", "00:00")], user_id=uid, fallback=1)
    assert schedule_coverage.with_gaps(conn, "UTC", now_utc=MON) == []


def test_people_without_schedules_are_not_flagged(conn):
    _household(conn)
    _user(conn, "Taylor")
    assert [r["label"] for r in schedule_coverage.coverage(conn, "UTC", MON)] == ["Alex"]


def test_gaps_are_the_same_all_week_long(conn):
    _household(conn, free_time_end="20:00")
    monday = schedule_coverage.with_gaps(conn, "UTC", now_utc=MON + timedelta(hours=1))
    friday = schedule_coverage.with_gaps(conn, "UTC", now_utc=MON + timedelta(days=4, hours=22))
    assert monday[0]["spans"] == friday[0]["spans"]


def test_filtering_by_schedule_and_person(conn):
    alex = _household(conn, free_time_end="20:00")
    jordan = _user(conn, "Jordan")
    lonely = _schedule(conn, "Jordan mornings", [(EVERY_DAY, "07:00", "08:00")], user_id=jordan)
    labels = lambda rows: [r["label"] for r in rows]
    assert labels(schedule_coverage.with_gaps(conn, "UTC", MON)) == ["Alex", "Jordan"]
    assert labels(schedule_coverage.with_gaps(conn, "UTC", MON, schedule_id=lonely["id"])) == ["Jordan"]
    assert labels(schedule_coverage.with_gaps(conn, "UTC", MON, user_id=alex)) == ["Alex"]


def test_describe_names_both_days_across_midnight():
    tz_gaps = [(MON + timedelta(hours=23), MON + timedelta(days=1)),
               (MON + timedelta(hours=23), MON + timedelta(days=1, hours=1)),
               (MON + timedelta(hours=10), MON + timedelta(hours=11))]
    assert schedule_coverage.describe(tz_gaps, "UTC") == ["Mon 23:00-24:00", "Mon 23:00-Tue 01:00", "Mon 10:00-11:00"]


def _events(conn):
    return [tuple(r) for r in conn.execute("SELECT severity, message FROM system_events WHERE source = 'schedule_coverage'")]


def test_events_when_a_gap_appears_and_when_it_is_closed(conn):
    uid = _household(conn, free_time_end="20:00")
    state = schedule_coverage.check_once(conn, None, now_utc=MON)
    state = schedule_coverage.check_once(conn, state, now_utc=MON + timedelta(days=1))
    assert len(_events(conn)) == 1
    assert _events(conn)[0][0] == "error" and "Alex has no schedule active Mon 20:00-20:30" in _events(conn)[0][1]
    assert "in Rules > Schedules." in _events(conn)[0][1]
    _schedule(conn, "Default", [(EVERY_DAY, "00:00", "00:00")], user_id=uid, fallback=1)
    schedule_coverage.check_once(conn, state, now_utc=MON + timedelta(days=1))
    assert _events(conn)[1] == ("recovery", "Alex has a schedule active all week again")


def test_no_events_for_a_fully_covered_household(conn):
    _household(conn)
    schedule_coverage.check_once(conn, None, now_utc=MON)
    assert _events(conn) == []


# ---- migration ----

def test_an_older_database_gets_the_column(tmp_path, monkeypatch):
    import db
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE schedules (id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, time_zone TEXT NOT NULL, "
                "lockout_all INTEGER NOT NULL DEFAULT 0, is_global INTEGER NOT NULL DEFAULT 0, "
                "is_mode INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)")
    old.execute("INSERT INTO schedules (name, time_zone, created_at) VALUES ('Bedtime', 'UTC', 'x')")
    old.commit()
    old.close()
    monkeypatch.setattr(db, "DB_PATH", path)
    conn = db.get_conn()
    db.init_db(conn)
    row = conn.execute("SELECT is_fallback FROM schedules WHERE name = 'Bedtime'").fetchone()
    assert row["is_fallback"] == 0

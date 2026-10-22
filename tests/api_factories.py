"""Small row factories for API tests (spa/steps/07-testing-strategy.md).
Direct SQL, so API tests don't depend on other endpoints working. Each
returns the new row's id. Column lists must match common/db.py's schema;
check it when adding a factory. Page steps add what they need
(make_category, make_schedule, make_access_log_row, ...)."""
from __future__ import annotations

import auth
import db


def make_user(username="kid1", display_name="Alex", password="pw12345") -> int:
    conn = db.get_conn()
    try:
        return conn.execute(
            "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?,?,?,?)",
            (username, display_name, auth.hash_password(password), db.now_iso()),
        ).lastrowid
    finally:
        conn.close()


def make_group(name="TVs", **flags) -> int:
    conn = db.get_conn()
    try:
        return conn.execute(
            "INSERT INTO groups (name, ignored, bypass_login, created_at) VALUES (?,?,?,?)",
            (name, int(flags.get("ignored", 0)), int(flags.get("bypass_login", 0)), db.now_iso()),
        ).lastrowid
    finally:
        conn.close()


def make_device(mac="aa:bb:cc:dd:ee:01", label=None, user_id=None, group_id=None, **flags) -> int:
    conn = db.get_conn()
    try:
        return conn.execute(
            "INSERT INTO devices (mac_address, label, user_id, group_id, ignored, is_authenticated, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (mac, label, user_id, group_id, int(flags.get("ignored", 0)),
             int(flags.get("is_authenticated", 1)), db.now_iso()),
        ).lastrowid
    finally:
        conn.close()


def make_domain(pattern=r"example\.com", mode="splice", is_global=0, note=None, protected=0) -> int:
    conn = db.get_conn()
    try:
        return conn.execute(
            "INSERT INTO domains (pattern, mode, kind, is_global, note, protected, created_at) "
            "VALUES (?,?,'generic',?,?,?,?)",
            (pattern, mode, is_global, note, protected, db.now_iso()),
        ).lastrowid
    finally:
        conn.close()


def make_schedule(name="School", *, windows=(("mon,tue,wed,thu,fri", "08:00", "15:00"),), time_zone="UTC",
                  is_global=0, lockout_all=0, is_fallback=0, user_ids=(), device_ids=()) -> int:
    conn = db.get_conn()
    try:
        schedule_id = conn.execute(
            "INSERT INTO schedules (name, time_zone, lockout_all, is_global, is_fallback, created_at) "
            "VALUES (?,?,?,?,?,?)",
            (name, time_zone, lockout_all, is_global, is_fallback, db.now_iso()),
        ).lastrowid
        conn.executemany(
            "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) VALUES (?,?,?,?)",
            [(schedule_id, *w) for w in windows],
        )
        conn.executemany("INSERT INTO schedule_users (schedule_id, user_id) VALUES (?,?)",
                         [(schedule_id, u) for u in user_ids])
        conn.executemany("INSERT INTO schedule_devices (schedule_id, device_id) VALUES (?,?)",
                         [(schedule_id, d) for d in device_ids])
        return schedule_id
    finally:
        conn.close()


def make_access_log_row(domain="example.com", *, username="kid1", user_id=None, device_id=None, allowed=0,
                        reason="domain_not_assigned", ts=None, path=None, series_id=None, series_name=None,
                        approval_requested_at=None, ip_address=None) -> int:
    conn = db.get_conn()
    try:
        return conn.execute(
            "INSERT INTO access_log (ts, user_id, device_id, username, domain, path, series_id, series_name, "
            "allowed, reason, approval_requested_at, ip_address) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (ts or db.now_iso(), user_id, device_id, username, domain, path, series_id, series_name, allowed,
             reason, approval_requested_at, ip_address),
        ).lastrowid
    finally:
        conn.close()

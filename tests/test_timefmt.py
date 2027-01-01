"""services/timefmt.py: the household's time zone."""
from __future__ import annotations

import sqlite3

import pytest

import db
from services import timefmt


@pytest.mark.parametrize("stored", ["Mars/Olympus", "../etc", "America"])
def test_an_unknown_zone_reads_as_utc_and_is_logged_once(conn, caplog, stored):
    timefmt.zone_named.cache_clear()
    db.set_setting(conn, "household_time_zone", stored)

    assert timefmt.household_tz(conn).key == timefmt.household_tz(conn).key == "UTC"

    assert [record.getMessage() for record in caplog.records] == [f"unknown time zone {stored!r}: showing UTC"]


def test_an_unreadable_setting_is_never_taken_for_utc(conn, monkeypatch):
    """The day a limit counts for comes from this zone."""
    def locked(*_args):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(db, "get_setting", locked)

    with pytest.raises(sqlite3.OperationalError):
        timefmt.household_tz(conn)

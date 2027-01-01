"""Interception turned off from the dashboard (internal #142):
common/interception_off.py."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

import db
import interception_off

NOW = datetime(2026, 10, 25, 14, 0, 0, tzinfo=timezone.utc)


def _events(conn) -> list[tuple[str, str]]:
    return [(r["severity"], r["message"]) for r in conn.execute(
        "SELECT severity, message FROM system_events WHERE source = 'interception' ORDER BY id")]


def test_interception_is_on_when_nothing_was_ever_turned_off(conn):
    assert interception_off.read(conn, NOW) is None


@pytest.mark.parametrize("duration, until", [
    ("15m", "2026-10-25T14:15:00Z"), ("1h", "2026-10-25T15:00:00Z"), ("until_on", None),
])
def test_turning_off_stores_who_when_and_until_when(conn, duration, until):
    off = interception_off.turn_off(conn, duration, by="alex", client_ip="192.168.1.50", now=NOW)
    assert off.to_json() == {"at": "2026-10-25T14:00:00Z", "until": until, "by": "alex"}
    assert interception_off.read(conn, NOW) == off


def test_turning_off_logs_who_from_where_and_for_how_long(conn):
    interception_off.turn_off(conn, "15m", by="alex", client_ip="192.168.1.50", now=NOW)
    interception_off.turn_off(conn, "until_on", by="alex", client_ip="192.168.1.50", now=NOW)
    assert _events(conn) == [
        ("info", "Interception turned off by alex from 192.168.1.50, until 2026-10-25T14:15:00Z."),
        ("info", "Interception turned off by alex from 192.168.1.50, until it is turned back on."),
    ]


def test_an_unknown_duration_is_refused(conn):
    with pytest.raises(ValueError):
        interception_off.turn_off(conn, "forever", by="alex", client_ip="192.168.1.50", now=NOW)
    assert interception_off.read(conn, NOW) is None


def test_a_timed_off_reads_as_on_once_it_has_ended(conn):
    interception_off.turn_off(conn, "15m", by="alex", client_ip="192.168.1.50", now=NOW)
    assert interception_off.read(conn, NOW + timedelta(minutes=14, seconds=59)) is not None
    assert interception_off.read(conn, NOW + timedelta(minutes=15)) is None


def test_an_off_until_turned_back_on_never_ends_by_itself(conn):
    interception_off.turn_off(conn, "until_on", by="alex", client_ip="192.168.1.50", now=NOW)
    assert interception_off.read(conn, NOW + timedelta(days=365)) is not None
    assert interception_off.end_if_due(conn, NOW + timedelta(days=365)) is False


def test_turning_back_on_clears_the_off_and_logs_it(conn):
    interception_off.turn_off(conn, "until_on", by="alex", client_ip="192.168.1.50", now=NOW)
    assert interception_off.turn_on(conn, by="alex", client_ip="192.168.1.51") is True
    assert interception_off.read(conn) is None
    assert _events(conn)[-1] == ("recovery", "Interception turned back on by alex from 192.168.1.51.")


def test_turning_on_when_already_on_changes_and_logs_nothing(conn):
    assert interception_off.turn_on(conn, by="alex", client_ip="192.168.1.51") is False
    assert _events(conn) == []


def test_an_ended_off_is_cleared_once_and_logged_once(conn):
    interception_off.turn_off(conn, "15m", by="alex", client_ip="192.168.1.50", now=NOW)
    later = NOW + timedelta(minutes=16)
    assert interception_off.end_if_due(conn, later) is True
    assert interception_off.end_if_due(conn, later) is False
    assert db.get_setting(conn, interception_off.SETTING) is None
    assert _events(conn)[-1] == (
        "recovery", "Interception turned back on: the off alex set at 2026-10-25T14:00:00Z ended.")
    assert len(_events(conn)) == 2


def test_an_off_still_running_is_not_cleared(conn):
    interception_off.turn_off(conn, "1h", by="alex", client_ip="192.168.1.50", now=NOW)
    assert interception_off.end_if_due(conn, NOW + timedelta(minutes=30)) is False
    assert interception_off.read(conn, NOW + timedelta(minutes=30)) is not None


def test_clearing_an_ended_off_never_undoes_one_turned_on_at_the_same_moment(conn, monkeypatch):
    """The controller reads the ended value, then an admin turns
    interception off again before the controller clears it: only the exact
    value read is cleared."""
    interception_off.turn_off(conn, "15m", by="alex", client_ip="192.168.1.50", now=NOW)
    real_get = db.get_setting
    raced = []

    def get_then_admin_turns_off_again(c, key, default=None):
        value = real_get(c, key, default)
        if key == interception_off.SETTING and not raced:
            raced.append(True)
            interception_off.turn_off(c, "1h", by="sam", client_ip="192.168.1.52", now=NOW + timedelta(minutes=16))
        return value

    monkeypatch.setattr(db, "get_setting", get_then_admin_turns_off_again)
    assert interception_off.end_if_due(conn, NOW + timedelta(minutes=16)) is False
    monkeypatch.undo()
    assert interception_off.read(conn, NOW + timedelta(minutes=16)).by == "sam"


@pytest.mark.parametrize("raw", [
    "not json", "{}", '{"at": "yesterday"}', '{"at": "2026-10-25T14:00:00Z", "until": 5}', "[1]",
])
def test_a_value_that_can_not_be_read_raises_instead_of_guessing(conn, raw):
    db.set_setting(conn, interception_off.SETTING, raw)
    with pytest.raises(ValueError):
        interception_off.read(conn, NOW)
    with pytest.raises(ValueError):
        interception_off.end_if_due(conn, NOW)


def test_turning_back_on_clears_a_value_that_can_not_be_read(conn):
    db.set_setting(conn, interception_off.SETTING, "not json")
    assert interception_off.turn_on(conn, by="alex", client_ip="192.168.1.51") is True
    assert interception_off.read(conn) is None


def test_the_stored_value_is_one_json_row(conn):
    interception_off.turn_off(conn, "1h", by="alex", client_ip="192.168.1.50", now=NOW)
    assert json.loads(db.get_setting(conn, interception_off.SETTING)) == {
        "at": "2026-10-25T14:00:00Z", "until": "2026-10-25T15:00:00Z", "by": "alex"}

"""controller/technitium_sync.TroubleAlert, through DnsServerWatch: the
Technitium-trouble alert (section 16a, R1-D5; armed always since section
16b). Raised after three bad checks in a row, cleared by three good ones."""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

import db
import technitium_sync
from technitium_alert import ALERT_SETTING, Alert
from technitium_client import TechnitiumError
from technitium_sync import DnsServerWatch, TroubleAlert

UNREACHABLE = "Technitium isn't answering its health check: the DNS server is stopped or failing"


class _Health:
    def __init__(self, answering: bool = True) -> None:
        self.answering = answering

    def health_check(self) -> dict:
        if not self.answering:
            raise TechnitiumError("could not reach http://127.0.0.1:5380/api/dnsClient/healthCheck: refused")
        return {"server": "optigate-dns", "status": "ok"}


class _Clock:
    def __init__(self) -> None:
        self.now = datetime.now(timezone.utc).replace(microsecond=0)

    def __call__(self) -> datetime:
        return self.now


class _Box:
    """A DNS directory with a fresh status.json and the newest policy in
    force; `report()` refreshes status.json at the clock's time."""

    def __init__(self, conn, directory, clock: _Clock) -> None:
        self.conn, self.directory, self.clock = conn, directory, clock
        self.policy_version = "a" * 64
        self.policy_error = None
        written = clock.now - timedelta(minutes=10)
        path = directory / "policy.json"
        path.write_text("{}", encoding="utf-8")
        os.utime(path, (written.timestamp(), written.timestamp()))
        db.set_setting(conn, "dns_policy_version", "a" * 64)
        self.report()

    def report(self) -> None:
        at = self.clock.now.strftime("%Y-%m-%dT%H:%M:%SZ")
        (self.directory / "status.json").write_text(json.dumps({
            "schema": 1, "at": at, "started_at": at, "plugin_version": "1.0.0",
            "policy_version": self.policy_version, "policy_generated_at": None, "policy_error": self.policy_error,
            "counters": {}, "sets": [], "skipped_regex": [], "events_written": 0, "events_dropped": 0,
        }), encoding="utf-8")


@pytest.fixture
def box(conn, tmp_path):
    clock = _Clock()
    health = _Health()
    box = _Box(conn, tmp_path, clock)
    box.health = health
    # Past the start-up grace unless a test says otherwise.
    box.port_answering = True
    box.watch = DnsServerWatch(conn, health, str(tmp_path), clock, port_answers=lambda: box.port_answering)
    clock.now += timedelta(minutes=2)
    box.report()
    return box


def _check(box, times: int = 1) -> None:
    for _ in range(times):
        box.clock.now += timedelta(seconds=60)
        box.report()
        box.watch.check()


def _alert_events(conn) -> list[tuple[str, str]]:
    return [(r["severity"], r["message"]) for r in conn.execute(
        "SELECT severity, message FROM system_events WHERE source = 'dns_server' ORDER BY id")
        if r["message"].startswith("Technitium isn't working properly") or "Technitium-trouble" in r["message"]]


def _alert(conn) -> Alert | None:
    return Alert.stored(conn)


def test_two_bad_checks_raise_nothing_and_the_third_raises_one_alert(conn, box):
    box.health.answering = False
    _check(box, 2)
    assert _alert(conn) is None
    assert _alert_events(conn) == []

    _check(box)
    alert = _alert(conn)
    assert alert is not None and alert.problem == "unreachable"
    events = _alert_events(conn)
    assert len(events) == 1 and events[0][0] == "error"
    assert events[0][1] == f"Technitium isn't working properly: {UNREACHABLE}."
    assert "AdGuard" not in events[0][1] and "dns-switch" not in events[0][1]
    assert alert.message == events[0][1]


def test_a_dns_port_that_gets_no_answer_raises_the_alert_though_the_api_is_fine(conn, box):
    """The API health check only resolves `localhost`: a dead listener or an
    upstream failing every lookup leaves every dns_status check green."""
    box.port_answering = False
    _check(box, 2)
    assert _alert(conn) is None
    _check(box)
    alert = _alert(conn)
    assert alert is not None and alert.problem == TroubleAlert.PORT_SILENT
    # Read in Events and inside Health's DNS server card, so it points to neither.
    assert alert.message == (
        "Technitium isn't working properly: its DNS port gets no usable answer to a lookup of example.com.")

    box.port_answering = True
    _check(box, 3)
    assert _alert(conn) is None
    assert [severity for severity, _ in _alert_events(conn)] == ["error", "recovery"]


def test_one_event_per_episode(conn, box):
    box.health.answering = False
    _check(box, 5)
    box.health.answering = True
    box.policy_version, box.policy_error = None, "policy.json not found"  # a different problem
    _check(box, 5)
    assert [severity for severity, _ in _alert_events(conn)] == ["error"]


def test_three_good_checks_clear_it_with_a_recovery(conn, box):
    box.health.answering = False
    _check(box, 3)
    box.health.answering = True
    _check(box, 3)
    assert _alert(conn) is None
    assert [severity for severity, _ in _alert_events(conn)] == ["error", "recovery"]


def test_two_good_checks_do_not(conn, box):
    box.health.answering = False
    _check(box, 3)
    box.health.answering = True
    _check(box, 2)
    box.health.answering = False
    _check(box)
    box.health.answering = True
    _check(box, 2)
    assert _alert(conn) is not None
    assert [severity for severity, _ in _alert_events(conn)] == ["error"]


def test_an_unreadable_alert_changes_nothing(conn, box, monkeypatch):
    box.health.answering = False
    _check(box, 3)

    def broken(_conn):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(Alert, "stored", broken)
    box.health.answering = True
    _check(box, 5)
    monkeypatch.undo()
    assert _alert(conn) is not None
    assert [severity for severity, _ in _alert_events(conn)] == ["error"]


def test_bad_checks_while_the_alert_is_unreadable_raise_nothing(conn, box, monkeypatch):
    def broken(_conn):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(Alert, "stored", broken)
    box.health.answering = False
    _check(box, 5)
    monkeypatch.undo()
    assert _alert(conn) is None
    assert _alert_events(conn) == []


def test_policy_problems_in_the_start_up_grace_count_neither_way(conn, box):
    box.policy_version = None  # no_policy, one of dns_status.POLICY_PROBLEMS
    _check(box, 3)
    assert _alert(conn) is not None

    # A controller restart: its watch is inside the grace and Technitium
    # still has no policy. The stored alert stays; nothing new is raised.
    restarted = DnsServerWatch(conn, box.health, str(box.directory), box.clock, port_answers=lambda: True)
    box.watch = restarted
    for _ in range(3):
        box.clock.now += timedelta(seconds=15)
        box.report()
        restarted.check()
    assert _alert(conn) is not None
    assert [severity for severity, _ in _alert_events(conn)] == ["error"]


def test_a_restart_inside_the_grace_does_not_raise_early(conn, tmp_path):
    clock = _Clock()
    box = _Box(conn, tmp_path, clock)
    box.policy_version = None
    watch = DnsServerWatch(conn, _Health(), str(tmp_path), clock, port_answers=lambda: True)
    for _ in range(3):
        clock.now += timedelta(seconds=15)
        box.report()
        watch.check()
    assert _alert(conn) is None


def test_the_stored_alert_keeps_the_previous_releases_shape(conn):
    """Its JSON keys are what the previous release parses after a rollback."""
    alert = TroubleAlert(conn, lambda: True)
    for _ in range(TroubleAlert.CHECKS):
        alert.observe("unreachable", UNREACHABLE)
    assert sorted(json.loads(db.get_setting(conn, ALERT_SETTING))) == ["message", "problem", "since"]


def test_trouble_alert_alone_raises_on_the_third_problem(conn):
    alert = TroubleAlert(conn, lambda: True)
    for _ in range(TroubleAlert.CHECKS - 1):
        alert.observe("unreachable", UNREACHABLE)
    assert _alert(conn) is None
    alert.observe("unreachable", UNREACHABLE)
    assert _alert(conn).problem == "unreachable"


def test_the_watch_shares_the_controllers_module():
    assert technitium_sync.TroubleAlert is TroubleAlert

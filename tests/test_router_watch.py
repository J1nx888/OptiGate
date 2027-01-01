"""controller/router_watch.py: the parents hear once about a router with another hardware address (internal #823)."""
from __future__ import annotations

import pytest

import health
from ntfy_sender import NtfyError
from parent_alert import ParentAlert
from router_watch import EVENT_SOURCE, ROUTER_CHANGED, RouterWatch

REFUSED = "worker fault: reason='gateway_changed' action='generation_rejected'"


class _Sender:
    """Stands in for NtfySender."""

    def __init__(self) -> None:
        self.sent = []
        self.fails = False

    def send(self, message: str, click: str = "") -> None:
        if self.fails:
            raise NtfyError("ntfy alert not delivered: timed out")
        self.sent.append((message, click))


@pytest.fixture()
def sender():
    return _Sender()


@pytest.fixture()
def watch(sender):
    return RouterWatch(ParentAlert(
        EVENT_SOURCE, lambda conn: sender, "http://192.168.1.200:8787", page=lambda origins: origins.health))


def _refused(conn, watch, looks: int = 2) -> None:
    for _ in range(looks):
        health.report_fail_open(conn, REFUSED, still_intercepting=True)
        watch.check(conn)


def _events(conn) -> list[str]:
    return [row["severity"] for row in conn.execute(
        "SELECT severity FROM system_events WHERE source = ? ORDER BY id", (EVENT_SOURCE,))]


def test_the_parents_hear_once_and_the_alert_opens_health(conn, watch, sender):
    health.report_healthy(conn, 4)
    watch.check(conn)
    assert sender.sent == []

    _refused(conn, watch, looks=5)
    assert sender.sent == [(ROUTER_CHANGED, "https://optigate.home:8787/app/system?tab=health")]
    assert _events(conn) == ["error"]


def test_one_odd_answer_alarms_nobody(conn, watch, sender):
    _refused(conn, watch, looks=1)
    health.report_healthy(conn, 5)
    watch.check(conn)
    _refused(conn, watch, looks=1)
    assert sender.sent == []


def test_other_failures_are_not_a_changed_router(conn, watch, sender):
    for _ in range(3):
        health.report_fail_open(conn, "worker fault: reason='gateway_unverified' action='generation_rejected'")
        watch.check(conn)
    assert sender.sent == []


def test_a_cycle_without_a_new_device_does_not_repeat_the_alert(conn, watch, sender):
    """With the old device list wanted again nothing is sent to arp-worker, so the cycle reads healthy."""
    health.report_healthy(conn, 4)
    _refused(conn, watch)
    health.report_healthy(conn, 4)
    watch.check(conn)
    _refused(conn, watch)
    assert len(sender.sent) == 1


def test_a_change_after_the_router_was_right_again_is_told(conn, watch, sender):
    health.report_healthy(conn, 4)
    _refused(conn, watch)
    health.report_healthy(conn, 5)
    watch.check(conn)
    _refused(conn, watch)
    assert len(sender.sent) == 2


def test_a_push_that_fails_is_logged_once(conn, watch, sender):
    sender.fails = True
    _refused(conn, watch, looks=4)
    assert _events(conn) == ["error", "error"]


def test_nothing_reported_yet_is_no_alarm(conn, watch, sender):
    watch.check(conn)
    assert sender.sent == []

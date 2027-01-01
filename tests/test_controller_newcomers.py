"""controller/newcomers.py: an address arp-worker heard asking for the router is looked up at once
(internal #823), within limits, because such a request can be forged."""
from __future__ import annotations

import types

import pytest

import db
import identity
import newcomers
import sdnotify
from ipc_client import Target
from newcomers import Newcomers
from worker_link import ArpSendHealth, WorkerLink

NEW = Target("192.168.1.90", "aa:bb:cc:dd:ee:90")


class Lookups:
    """Newcomers with a clock the test moves and a record of what it nudged."""

    def __init__(self, conn) -> None:
        self.now = 1000.0
        self.nudged: list[str] = []
        self.newcomers = Newcomers(nudge=self.nudged.append, clock=lambda: self.now)
        self._conn = conn

    def cycle(self, *requesters: Target, after: float = 0.0) -> list[str]:
        """What this cycle nudges, `after` seconds later."""
        self.now += after
        before = len(self.nudged)
        self.newcomers.report(requesters)
        self.newcomers.check(self._conn)
        return self.nudged[before:]


@pytest.fixture
def lookups(conn):
    db.set_setting(conn, "local_network", "192.168.1.0/24")
    return Lookups(conn)


def test_a_new_device_is_looked_up_until_it_is_recorded(conn, lookups):
    assert lookups.cycle(NEW) == [NEW.ip]
    assert lookups.cycle(NEW, after=2) == []
    assert lookups.cycle(after=newcomers.RETRY_SECONDS) == [NEW.ip]

    identity.record_binding(conn, NEW.mac, NEW.ip, source="rtnetlink")
    assert lookups.cycle(after=newcomers.RETRY_SECONDS) == []


def test_one_that_never_answers_is_dropped_and_looked_up_again_when_it_asks_again(lookups):
    lookups.cycle(NEW)
    for _ in range(5):
        lookups.cycle(after=newcomers.RETRY_SECONDS)
    assert lookups.nudged == [NEW.ip] * newcomers.MAX_NUDGES

    assert lookups.cycle(NEW) == [NEW.ip]


def test_a_device_the_box_already_has_there_is_left_alone(conn, lookups):
    """An ignored device is no target, so arp-worker reports it whenever it asks."""
    identity.record_binding(conn, NEW.mac, NEW.ip, source="rtnetlink")

    assert lookups.cycle(NEW) == []


@pytest.mark.parametrize("ip, mac", [(NEW.ip, "aa:bb:cc:dd:ee:91"), ("192.168.1.91", NEW.mac)],
                         ids=["a new hardware address", "a new network address"])
def test_a_known_device_with_a_changed_address_is_looked_up(conn, lookups, ip, mac):
    identity.record_binding(conn, NEW.mac, NEW.ip, source="rtnetlink")

    assert lookups.cycle(Target(ip, mac)) == [ip]


@pytest.mark.parametrize("network, looked_up", [("10.9.0.0/16", []), ("", [NEW.ip])],
                         ids=["outside the home network", "no home network set"])
def test_the_home_network_setting_limits_what_is_looked_up(conn, lookups, network, looked_up):
    db.set_setting(conn, "local_network", network)

    assert lookups.cycle(NEW) == looked_up


def test_a_flood_of_requests_is_limited(lookups):
    flood = [Target(f"192.168.1.{n}", NEW.mac) for n in range(1, 200)]

    assert len(lookups.cycle(*flood)) == newcomers.MAX_NUDGES_PER_CYCLE
    for _ in range(10):
        lookups.cycle(after=2)
    assert len(set(lookups.nudged)) == newcomers.MAX_WAITING


def test_the_heartbeat_passes_on_who_asked(monkeypatch, lookups):
    monkeypatch.setattr(sdnotify, "watchdog", lambda: None)
    ack = types.SimpleNamespace(consecutive_send_failures=0, sent_counters={}, unknown_requesters=(NEW,))
    client = types.SimpleNamespace(heartbeat=lambda sequence: ack)

    WorkerLink("/run/worker.sock", client, ArpSendHealth(), None, lookups.newcomers).heartbeat()

    assert lookups.cycle() == [NEW.ip]

"""controller/worker_link.py: ArpSendHealth and WorkerLink with a fake client -- what a heartbeat
records, how its failures are routed to the main thread, and reconnecting."""
from __future__ import annotations

import types

import pytest

import health
import sdnotify
import worker_link
from ipc_client import Target, WorkerConnectionError, WorkerError
from newcomers import Newcomers
from reconcile import AppliedState, DesiredState
from worker_link import REPAIR_ONLY_ACTION, ArpSendHealth, ReconcileCycle, WorkerLink


class FakeClient:
    def __init__(self, failures: int = 0, counters: dict | None = None) -> None:
        self.sequences: list[int] = []
        self.closed = False
        self.shutdown_reason = None
        self._ack = types.SimpleNamespace(consecutive_send_failures=failures, sent_counters=counters or {}, unknown_requesters=())

    def heartbeat(self, sequence: int):
        self.sequences.append(sequence)
        return self._ack

    def shutdown(self, reason: str) -> None:
        self.shutdown_reason = reason

    def close(self) -> None:
        self.closed = True


@pytest.fixture(autouse=True)
def no_side_effects(monkeypatch):
    monkeypatch.setattr(sdnotify, "watchdog", lambda: None)
    events = []
    monkeypatch.setattr(WorkerLink, "_log_heartbeat_event", staticmethod(lambda exc: events.append(str(exc))))
    return events


def _runtime(conn):
    return conn.execute("SELECT mode, fail_open_reason FROM interception_runtime WHERE singleton_id = 1").fetchone()


def test_arp_send_health_starts_clean_and_keeps_the_latest_ack():
    arp_health = ArpSendHealth()
    assert arp_health.consecutive_failures == 0
    assert arp_health.snapshot() == {"consecutive_failures": 0, "sent_counters": {}, "sent_counters_at": None}

    arp_health.record(3, {"192.0.2.9": 40})
    snapshot = arp_health.snapshot()
    assert arp_health.consecutive_failures == 3
    assert snapshot["sent_counters"] == {"192.0.2.9": 40}
    assert snapshot["sent_counters_at"] is not None

    snapshot["consecutive_failures"] = 99
    assert arp_health.consecutive_failures == 3


def test_each_heartbeat_has_the_next_sequence_and_records_the_ack(monkeypatch):
    beats = []
    monkeypatch.setattr(sdnotify, "watchdog", lambda: beats.append(True))
    client = FakeClient(failures=2, counters={"192.0.2.9": 7})
    arp_health = ArpSendHealth()
    link = WorkerLink("/run/worker.sock", client, arp_health, None, Newcomers())

    link.heartbeat()
    link.heartbeat()
    assert client.sequences == [1, 2]
    assert arp_health.consecutive_failures == 2
    assert arp_health.snapshot()["sent_counters"] == {"192.0.2.9": 7}
    assert beats == [True, True]


def test_a_dead_socket_is_found_once(no_side_effects):
    link = WorkerLink("/run/worker.sock", FakeClient(), ArpSendHealth(), None, Newcomers())
    assert link.found_dead() is False
    link.heartbeat_failed(WorkerConnectionError("broken pipe"))
    assert link.found_dead() is True
    assert link.found_dead() is False
    assert no_side_effects == ["broken pipe"]


def test_a_lease_expiry_fault_is_reported_on_the_main_thread_once(conn):
    link = WorkerLink("/run/worker.sock", FakeClient(), ArpSendHealth(), conn, Newcomers())
    link.heartbeat_failed(WorkerError("lease expired", action=REPAIR_ONLY_ACTION))
    assert link.found_dead() is False
    assert _runtime(conn) is None

    link.report_repair_only()
    assert _runtime(conn)["mode"] == "repair_only"

    health.report_healthy(conn, 1)
    link.report_repair_only()
    assert _runtime(conn)["mode"] == "running"


def test_other_worker_faults_are_only_logged(conn, no_side_effects):
    link = WorkerLink("/run/worker.sock", FakeClient(), ArpSendHealth(), conn, Newcomers())
    link.heartbeat_failed(WorkerError("bad request", action="reject"))
    link.report_repair_only()
    assert link.found_dead() is False
    assert _runtime(conn) is None
    assert no_side_effects == ["bad request"]


def test_reconnect_replaces_the_client(conn, monkeypatch):
    old = FakeClient()
    new = FakeClient()
    monkeypatch.setattr(worker_link.WorkerClient, "connect", classmethod(lambda cls, path: new))
    link = WorkerLink("/run/worker.sock", old, ArpSendHealth(), conn, Newcomers())

    assert link.reconnect("broken pipe") is True
    assert old.closed and link.client is new
    row = _runtime(conn)
    assert row["mode"] == "fail_open" and row["fail_open_reason"] == "worker connection lost: broken pipe"


def test_a_failed_reconnect_keeps_trying_later(conn, monkeypatch):
    def refuse(cls, path):
        raise FileNotFoundError(path)

    old = FakeClient()
    monkeypatch.setattr(worker_link.WorkerClient, "connect", classmethod(refuse))
    link = WorkerLink("/run/worker.sock", old, ArpSendHealth(), conn, Newcomers())

    assert link.reconnect("eof") is False
    assert old.closed and link.client is old


def test_close_tells_the_worker_then_closes():
    client = FakeClient()
    WorkerLink("/run/worker.sock", client, ArpSendHealth(), None, Newcomers()).close()
    assert client.shutdown_reason == "controller_requested" and client.closed


def test_close_still_closes_a_dead_worker():
    class DeadClient(FakeClient):
        def shutdown(self, reason):
            raise WorkerConnectionError("eof")

    client = DeadClient()
    WorkerLink("/run/worker.sock", client, ArpSendHealth(), None, Newcomers()).close()
    assert client.closed


def test_a_link_needs_the_socket_path():
    with pytest.raises(ValueError):
        WorkerLink("", FakeClient(), ArpSendHealth(), None, Newcomers())


@pytest.mark.parametrize("failures, mode", [(2, "running"), (3, "fail_open")])
def test_three_send_failures_turn_a_healthy_cycle_into_fail_open(conn, failures, mode):
    desired = DesiredState(gateway=Target(ip="192.0.2.1", mac="aa:bb:cc:dd:ee:00"), targets=())
    applied = AppliedState(generation=4, desired=desired)

    result = ReconcileCycle(lambda: desired, conn, None).run(FakeClient(), applied, failures)
    assert result is applied
    row = conn.execute("SELECT mode, applied_generation FROM interception_runtime WHERE singleton_id = 1").fetchone()
    assert (row["mode"], row["applied_generation"]) == (mode, 4)

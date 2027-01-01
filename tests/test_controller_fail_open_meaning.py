"""What a controller failure means for the devices, from the real worker_link code through the stored
row to the Health page's summary (internal #771): "nothing is filtered" only when arp-worker intercepts
nothing."""
from __future__ import annotations

import json
import types

import pytest

import db
import health
import worker_link
from ipc_client import Target, WorkerError
from reconcile import AppliedState, DesiredState
from services.health import health_view
from newcomers import Newcomers
from worker_link import ARP_SEND_FAILURE_THRESHOLD, REPAIR_ONLY_ACTION, ArpSendHealth, ReconcileCycle, WorkerLink

GATEWAY = Target(ip="192.0.2.1", mac="aa:bb:cc:dd:ee:00")
ONE_DEVICE = DesiredState(gateway=GATEWAY, targets=(Target(ip="192.0.2.21", mac="aa:bb:cc:dd:ee:01"),))
TWO_DEVICES = DesiredState(
    gateway=GATEWAY, targets=(*ONE_DEVICE.targets, Target(ip="192.0.2.22", mac="aa:bb:cc:dd:ee:02")))
APPLIED = AppliedState(generation=4, desired=ONE_DEVICE)
NOTHING_APPLIED = AppliedState(generation=4, desired=DesiredState(gateway=GATEWAY, targets=()))
BEFORE_STILL_INTERCEPTING = 10


class FakeClient:
    def __init__(self, fault: WorkerError | None = None) -> None:
        self._fault = fault

    def replace_targets(self, generation, gateway, targets, full_duplex):
        if self._fault is not None:
            raise self._fault
        return types.SimpleNamespace(resolution_failures=[], target_count=len(targets))

    def close(self) -> None:
        pass


def _rejecting() -> FakeClient:
    return FakeClient(WorkerError("gateway_unverified", action="generation_rejected"))


def _unreadable() -> DesiredState:
    raise ValueError("the off setting can't be read")


def _filtering(conn) -> tuple[str, bool | None]:
    """The summary's state, and what the controller's card is told."""
    view = health_view(conn, browser_host="192.168.1.200")
    area = next(a for a in view["summary"] if a["area"] == "filtering")
    return area["state"], view["interception"]["controller"].get("still_intercepting")


def _healthy_others(conn) -> None:
    health.report_sni_router_healthy(conn)
    conn.execute("UPDATE interception_runtime SET nft_mode = 'running', nft_last_healthy_at = ?, "
                 "nft_last_reported_at = ?", (db.iso_secs_ago(0), db.iso_secs_ago(0)))
    conn.commit()


@pytest.fixture
def runtime(conn):
    health.report_healthy(conn, APPLIED.generation)
    _healthy_others(conn)
    assert _filtering(conn) == ("running", None)
    return conn


def _reconnect(conn, monkeypatch, connect) -> None:
    monkeypatch.setattr(worker_link.WorkerClient, "connect", classmethod(connect))
    WorkerLink("/run/worker.sock", FakeClient(), ArpSendHealth(), conn, Newcomers()).reconnect("eof")


@pytest.mark.parametrize("applied, expected", [
    pytest.param(APPLIED, ("fail_open", True), id="keeps-the-last-targets"),
    pytest.param(NOTHING_APPLIED, ("nothing_filtered", False), id="had-no-targets"),
    pytest.param(None, ("maybe_unfiltered", None), id="nothing-applied-on-this-connection"),
])
def test_a_rejected_generation_leaves_the_worker_with_what_it_had(runtime, applied, expected):
    assert ReconcileCycle(lambda: TWO_DEVICES, runtime, None).run(_rejecting(), applied) is applied
    assert _filtering(runtime) == expected


@pytest.mark.parametrize("applied, expected", [
    pytest.param(APPLIED, ("fail_open", True), id="keeps-the-last-targets"),
    pytest.param(None, ("maybe_unfiltered", None), id="nothing-applied-on-this-connection"),
])
def test_a_cycle_that_raises_leaves_the_worker_with_what_it_had(runtime, applied, expected):
    ReconcileCycle(_unreadable, runtime, None).run(FakeClient(), applied)
    assert _filtering(runtime) == expected


def test_a_cycle_that_raises_after_the_worker_took_the_targets_is_still_intercepting(runtime, monkeypatch):
    def fail(self, desired):
        raise ValueError("database is locked")

    monkeypatch.setattr(ReconcileCycle, "_write_policy", fail)
    ReconcileCycle(lambda: ONE_DEVICE, runtime, runtime).run(FakeClient(), None)
    assert _filtering(runtime) == ("fail_open", True)


def test_a_refused_device_list_does_not_hold_back_the_policy(runtime):
    """A pause did nothing while arp-worker refused the router (internal #823)."""
    runtime.execute("INSERT INTO devices (id, mac_address, ignored, created_at) "
                    "VALUES (7, 'aa:bb:cc:dd:ee:02', 1, ?)", (db.now_iso(),))
    runtime.execute("INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, "
                    "source, active) VALUES (7, 'aa:bb:cc:dd:ee:02', '192.0.2.22', ?, ?, 'snapshot', 1)",
                    (db.now_iso(), db.now_iso()))
    runtime.commit()

    assert ReconcileCycle(lambda: TWO_DEVICES, runtime, runtime).run(_rejecting(), APPLIED) is APPLIED

    stored = runtime.execute("SELECT desired_policy_json FROM interception_runtime").fetchone()[0]
    assert json.loads(stored)["bypass"] == ["192.0.2.22"]
    assert _filtering(runtime) == ("fail_open", True)


def test_failing_arp_sends_mean_nothing_is_filtered(runtime):
    ReconcileCycle(lambda: ONE_DEVICE, runtime, None).run(FakeClient(), APPLIED, ARP_SEND_FAILURE_THRESHOLD)
    assert _filtering(runtime) == ("nothing_filtered", False)


def test_failing_arp_sends_still_mean_that_when_the_cycle_fails_too(runtime):
    ReconcileCycle(_unreadable, runtime, None).run(FakeClient(), APPLIED, ARP_SEND_FAILURE_THRESHOLD)
    assert _filtering(runtime) == ("nothing_filtered", False)


def test_a_worker_that_is_gone_means_nothing_is_filtered(runtime, monkeypatch):
    def refuse(cls, path):
        raise ConnectionRefusedError(path)

    _reconnect(runtime, monkeypatch, refuse)
    assert _filtering(runtime) == ("nothing_filtered", False)


def test_a_worker_that_answers_again_may_or_may_not_be_intercepting(runtime, monkeypatch):
    _reconnect(runtime, monkeypatch, lambda cls, path: FakeClient())
    assert _filtering(runtime) == ("maybe_unfiltered", None)


@pytest.mark.parametrize("fault, state", [
    (None, "running"),
    (WorkerError("lease_expired", action=REPAIR_ONLY_ACTION), "degraded"),
])
def test_the_next_report_forgets_the_last_failure(runtime, fault, state):
    health.report_fail_open(runtime, "worker connection lost", still_intercepting=False)
    ReconcileCycle(lambda: TWO_DEVICES, runtime, None).run(FakeClient(fault), APPLIED)
    assert _filtering(runtime) == (state, None)


def test_a_failure_an_older_controller_stored_claims_neither(runtime):
    runtime.execute("ALTER TABLE interception_runtime DROP COLUMN still_intercepting")
    runtime.execute("UPDATE interception_runtime SET mode = 'fail_open', fail_open_reason = 'gateway_unverified'")
    runtime.execute(f"PRAGMA user_version = {BEFORE_STILL_INTERCEPTING}")

    db.init_db(runtime)
    db.init_db(runtime)

    row = runtime.execute("SELECT applied_generation, still_intercepting FROM interception_runtime").fetchone()
    assert (row["applied_generation"], row["still_intercepting"]) == (APPLIED.generation, None)
    assert runtime.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
    assert _filtering(runtime) == ("maybe_unfiltered", None)

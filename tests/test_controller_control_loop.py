"""controller/main.py: ControlLoop's iterations with a fake worker, pacer and clock -- reconnecting after
a cycle or a heartbeat finds the socket dead, starting again from no generation, and reporting a
repair-only fault a heartbeat received. tests/test_controller_run_integration.py runs it against a real
socket where AF_UNIX exists."""
from __future__ import annotations

import signal
import types

import pytest

import main
import worker_link
from controller_options import ControllerOptions
from ipc_client import Target, WorkerConnectionError, WorkerError
from reconcile import DesiredState
from worker_link import REPAIR_ONLY_ACTION

DESIRED = DesiredState(
    gateway=Target(ip="192.0.2.1", mac="aa:bb:cc:dd:ee:00"),
    targets=(Target(ip="192.0.2.21", mac="aa:bb:cc:dd:ee:01"),),
)


class FakeClient:
    def __init__(self, name: str, sent: list, fail_first_send: bool = False) -> None:
        self._name = name
        self._sent = sent
        self._fail_next = fail_first_send
        self.shut_down = False

    def replace_targets(self, generation, gateway, targets, full_duplex):
        if self._fail_next:
            self._fail_next = False
            raise WorkerConnectionError("broken pipe")
        self._sent.append((self._name, generation))
        return types.SimpleNamespace(resolution_failures=[], target_count=len(targets))

    def heartbeat(self, sequence):
        return types.SimpleNamespace(consecutive_send_failures=0, sent_counters={}, unknown_requesters=())

    def shutdown(self, reason):
        self.shut_down = True

    def close(self):
        pass


class Harness:
    """Runs the loop; before_iteration[n] runs during the sleep after iteration n."""

    def __init__(self, monkeypatch, first: FakeClient, second: FakeClient, iterations: int) -> None:
        self.pacer = None
        self.before_iteration: dict[int, object] = {}
        self._iterations = iterations
        self._done = 0
        handlers = {}

        harness = self

        class FakePacer:
            def __init__(self, interval, heartbeat, on_error):
                self.on_error = on_error
                harness.pacer = self

            def start(self):
                pass

            def stop(self):
                pass

        monkeypatch.setattr(main, "HeartbeatPacer", FakePacer)
        monkeypatch.setattr(main.readiness, "wait_for_worker", lambda path, timeout: first)
        monkeypatch.setattr(worker_link.WorkerClient, "connect", classmethod(lambda cls, path: second))
        monkeypatch.setattr(main.sdnotify, "ready", lambda: None)
        monkeypatch.setattr(main, "time", types.SimpleNamespace(sleep=self._sleep))
        monkeypatch.setattr(worker_link.WorkerLink, "_log_heartbeat_event", staticmethod(lambda exc: None))
        monkeypatch.setattr(signal, "signal", lambda number, handler: handlers.setdefault(number, handler))
        self._handlers = handlers

    def _sleep(self, seconds) -> None:
        self._done += 1
        action = self.before_iteration.get(self._done)
        if action is not None:
            action()
        if self._done >= self._iterations:
            self._handlers[signal.SIGTERM](signal.SIGTERM, None)

    def run(self, health_conn=None) -> None:
        main.ControlLoop(ControllerOptions("/run/worker.sock"), lambda: DESIRED, health_conn).run()


def test_a_cycle_that_finds_the_socket_dead_reconnects_and_starts_from_generation_one(monkeypatch):
    sent = []
    first = FakeClient("first", sent, fail_first_send=True)
    second = FakeClient("second", sent)
    harness = Harness(monkeypatch, first, second, iterations=3)
    harness.run()
    assert sent == [("second", 1)]
    assert second.shut_down and not first.shut_down


def test_a_heartbeat_that_finds_the_socket_dead_reconnects_and_resends(monkeypatch):
    sent = []
    first = FakeClient("first", sent)
    second = FakeClient("second", sent)
    harness = Harness(monkeypatch, first, second, iterations=4)
    harness.before_iteration[2] = lambda: harness.pacer.on_error(WorkerConnectionError("eof"))
    harness.run()
    assert sent == [("first", 1), ("second", 1)]


def test_a_repair_only_fault_from_a_heartbeat_is_reported_after_the_cycle(monkeypatch, conn):
    sent = []
    harness = Harness(monkeypatch, FakeClient("first", sent), FakeClient("second", sent), iterations=2)
    harness.before_iteration[1] = lambda: harness.pacer.on_error(
        WorkerError("lease expired", action=REPAIR_ONLY_ACTION)
    )
    harness.run(conn)
    row = conn.execute("SELECT mode FROM interception_runtime WHERE singleton_id = 1").fetchone()
    assert row["mode"] == "repair_only"


def test_the_loop_passes_the_heartbeats_send_failures_to_the_cycle(monkeypatch, conn):
    sent = []
    first = FakeClient("first", sent)
    first.heartbeat = lambda sequence: types.SimpleNamespace(consecutive_send_failures=5, sent_counters={}, unknown_requesters=())
    harness = Harness(monkeypatch, first, FakeClient("second", sent), iterations=2)
    links = []
    real_link = worker_link.WorkerLink

    def keep_link(*args):
        links.append(real_link(*args))
        return links[-1]

    monkeypatch.setattr(main, "WorkerLink", keep_link)
    monkeypatch.setattr(worker_link.sdnotify, "watchdog", lambda: None)
    harness.before_iteration[1] = lambda: links[0].heartbeat()
    harness.run(conn)
    row = conn.execute("SELECT mode, fail_open_reason FROM interception_runtime WHERE singleton_id = 1").fetchone()
    assert row["mode"] == "fail_open" and "5 consecutive ARP send" in row["fail_open_reason"]


@pytest.fixture(autouse=True)
def no_background_tasks(monkeypatch):
    monkeypatch.setattr(main.ControllerTasks, "start", lambda self: None)

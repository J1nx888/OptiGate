"""controller/gateway_keepalive.py: keeps the kernel's own neighbor-table
entry for the LAN gateway resolved. Reuses active_scan.nudge() rather
than re-implementing the UDP-nudge trick, so these tests fake it at that
one seam -- nudge() itself (including the real-socket fire-and-forget
behavior) is already covered by tests/test_controller_active_scan.py.
"""
from __future__ import annotations

import threading
import time

import active_scan
import gateway_keepalive


def test_run_loop_nudges_the_gateway_repeatedly(monkeypatch, wait_until):
    calls = []
    lock = threading.Lock()

    def fake_nudge(ip):
        with lock:
            calls.append(ip)

    monkeypatch.setattr(active_scan, "nudge", fake_nudge)

    task = gateway_keepalive.run_loop("192.168.1.1", interval=0.02)
    try:
        wait_until(lambda: len(calls) >= 2)
    finally:
        task.stop()

    with lock:
        assert len(calls) >= 2, "expected the gateway to be nudged repeatedly on the interval"
        assert all(ip == "192.168.1.1" for ip in calls)


def test_run_loop_nudges_immediately_on_start(monkeypatch, wait_until):
    calls = []
    monkeypatch.setattr(active_scan, "nudge", lambda ip: calls.append(ip))

    task = gateway_keepalive.run_loop("192.168.1.1", interval=10.0)
    try:
        wait_until(lambda: calls)
        assert calls == ["192.168.1.1"], "expected a nudge on the very first tick, not after a full interval"
    finally:
        task.stop()


def test_run_loop_stops_promptly(monkeypatch, wait_until):
    """stop() must interrupt the wait between passes, not sleep it out.
    The interval is long, so a stop that waited it out would take 30s
    against a bound of a few seconds -- no tight wall-clock threshold
    for a loaded CI runner to trip over."""
    monkeypatch.setattr(active_scan, "nudge", lambda ip: None)

    loop_threads = []
    task = gateway_keepalive.run_loop(
        "192.168.1.1", interval=30.0,
        on_success=lambda: loop_threads.append(threading.current_thread()),
    )
    assert wait_until(lambda: loop_threads), "the keepalive loop never finished its first pass"

    started_stop = time.monotonic()
    task.stop()
    elapsed = time.monotonic() - started_stop

    assert not loop_threads[0].is_alive(), "stop() returned with the loop thread still running"
    assert elapsed < 5.0, f"stop() took {elapsed:.3f}s -- it waited out the 30s interval instead of interrupting it"


def test_run_loop_reports_errors_via_on_error_without_dying(monkeypatch, wait_until):
    def _boom(ip):
        raise RuntimeError("no route to host")

    monkeypatch.setattr(active_scan, "nudge", _boom)

    errors = []
    lock = threading.Lock()

    def on_error(exc):
        with lock:
            errors.append(exc)

    task = gateway_keepalive.run_loop("192.168.1.1", interval=0.02, on_error=on_error)
    try:
        wait_until(lambda: len(errors) >= 2)
    finally:
        task.stop()

    with lock:
        assert len(errors) >= 2, "expected the loop to keep retrying after a failing nudge, not die"

"""controller/arp_stall_detector.py: detecting a per-target ARP-
poisoning stall from arp-worker's own sent_counters, relayed via
heartbeat_ack (see OptiGate#25). check_once() is pure enough to drive
directly with a fake clock and a fake snapshot -- no real WorkerClient
or background thread needed for the transition logic itself; run_loop()
wiring is covered separately, at the bottom.
"""
from __future__ import annotations

import threading
import time

import arp_stall_detector
import db
import identity
from desired_state import db_backed_desired_state
from ipc_client import Target
from reconcile import DesiredState

GATEWAY = Target(ip="192.168.1.1", mac="aa:bb:cc:dd:ee:00")
MAC_A = "aa:bb:cc:dd:ee:01"
IP_A = "192.168.1.21"
THRESHOLD = 60.0
INTERVAL = 10.0


def _add_device(conn, mac_address, label=None):
    conn.execute(
        "INSERT INTO devices (mac_address, label, ignored, created_at) VALUES (?, ?, 0, ?)",
        (mac_address, label, db.now_iso()),
    )
    conn.commit()


def _desired_state_with(*macs_ips: tuple[str, str]) -> callable:
    """A desired_state_factory (takes and ignores `conn` -- see
    check_once's own docstring for why the real signature always takes
    one) fixed to a canned DesiredState, for tests that don't need a
    real device_bindings-backed answer."""
    targets = tuple(Target(ip=ip, mac=mac) for mac, ip in macs_ips)
    state = DesiredState(gateway=GATEWAY, targets=targets)
    return lambda conn: state


def _snapshot(sent_counters: dict[str, int], at: float) -> callable:
    return lambda: {"sent_counters": sent_counters, "sent_counters_at": at}


def _open_incidents(conn):
    return conn.execute("SELECT * FROM arp_stall_incidents WHERE ended_at IS NULL").fetchall()


def _all_incidents(conn):
    return conn.execute("SELECT * FROM arp_stall_incidents ORDER BY id").fetchall()


# ============================================================
# check_once -- stall detection
# ============================================================

def test_counter_unchanged_past_threshold_opens_an_incident(conn):
    _add_device(conn, MAC_A, label="Test Tablet")
    identity.record_binding(conn, MAC_A, IP_A, source="rtnetlink")
    desired = _desired_state_with((MAC_A, IP_A))
    state: dict = {}

    arp_stall_detector.check_once(conn, desired, _snapshot({IP_A: 100}, at=0.0), THRESHOLD, INTERVAL, state, now=0.0)
    arp_stall_detector.check_once(conn, desired, _snapshot({IP_A: 100}, at=59.0), THRESHOLD, INTERVAL, state, now=59.0)
    assert _open_incidents(conn) == [], "must not fire before the threshold"

    arp_stall_detector.check_once(conn, desired, _snapshot({IP_A: 100}, at=61.0), THRESHOLD, INTERVAL, state, now=61.0)

    open_rows = _open_incidents(conn)
    assert len(open_rows) == 1
    row = open_rows[0]
    assert row["target_ip"] == IP_A
    assert row["target_mac"] == MAC_A
    assert row["device_label"] == "Test Tablet"
    assert row["stalled_sent_count"] == 100

    events = conn.execute("SELECT * FROM system_events WHERE source = 'arp_stall'").fetchall()
    assert len(events) == 1
    assert events[0]["severity"] == "error"


def test_advancing_counter_never_opens_an_incident(conn):
    """The specific concern raised before approving this plan: an idle
    device (screen off, no traffic) must NOT be mistaken for a stall,
    since arp-worker sends to every target unconditionally every tick
    regardless of the device's own activity -- only the counter matters
    here, and it keeps climbing normally in this test."""
    identity.record_binding(conn, MAC_A, IP_A, source="rtnetlink")
    desired = _desired_state_with((MAC_A, IP_A))
    state: dict = {}

    for i in range(10):
        t = i * 20.0
        arp_stall_detector.check_once(
            conn, desired, _snapshot({IP_A: 100 + i}, at=t), THRESHOLD, INTERVAL, state, now=t
        )

    assert _all_incidents(conn) == []


def test_only_opens_one_incident_for_a_sustained_stall(conn):
    identity.record_binding(conn, MAC_A, IP_A, source="rtnetlink")
    desired = _desired_state_with((MAC_A, IP_A))
    state: dict = {}

    for t in (0.0, 61.0, 71.0, 81.0):
        arp_stall_detector.check_once(conn, desired, _snapshot({IP_A: 100}, at=t), THRESHOLD, INTERVAL, state, now=t)

    assert len(_all_incidents(conn)) == 1, "a still-stalled target must not open a second incident"


# ============================================================
# check_once -- recovery
# ============================================================

def test_counter_resuming_closes_the_incident_as_a_recovery(conn):
    identity.record_binding(conn, MAC_A, IP_A, source="rtnetlink")
    desired = _desired_state_with((MAC_A, IP_A))
    state: dict = {}

    arp_stall_detector.check_once(conn, desired, _snapshot({IP_A: 100}, at=0.0), THRESHOLD, INTERVAL, state, now=0.0)
    arp_stall_detector.check_once(conn, desired, _snapshot({IP_A: 100}, at=61.0), THRESHOLD, INTERVAL, state, now=61.0)
    assert len(_open_incidents(conn)) == 1

    arp_stall_detector.check_once(conn, desired, _snapshot({IP_A: 105}, at=70.0), THRESHOLD, INTERVAL, state, now=70.0)

    assert _open_incidents(conn) == []
    closed = _all_incidents(conn)
    assert len(closed) == 1
    assert closed[0]["ended_at"] is not None
    assert closed[0]["resumed_sent_count"] == 105
    assert closed[0]["note"] is None

    events = conn.execute(
        "SELECT * FROM system_events WHERE source = 'arp_stall' ORDER BY id"
    ).fetchall()
    assert [e["severity"] for e in events] == ["error", "recovery"]


# ============================================================
# check_once -- target leaves the desired set while stalled
# ============================================================

def test_target_removed_from_desired_set_while_stalled_closes_without_a_recovery(conn):
    identity.record_binding(conn, MAC_A, IP_A, source="rtnetlink")
    desired_present = _desired_state_with((MAC_A, IP_A))
    desired_absent = _desired_state_with()
    state: dict = {}

    arp_stall_detector.check_once(conn, desired_present, _snapshot({IP_A: 100}, at=0.0), THRESHOLD, INTERVAL, state, now=0.0)
    arp_stall_detector.check_once(conn, desired_present, _snapshot({IP_A: 100}, at=61.0), THRESHOLD, INTERVAL, state, now=61.0)
    assert len(_open_incidents(conn)) == 1

    arp_stall_detector.check_once(conn, desired_absent, _snapshot({IP_A: 100}, at=70.0), THRESHOLD, INTERVAL, state, now=70.0)

    assert _open_incidents(conn) == []
    closed = _all_incidents(conn)
    assert closed[0]["resumed_sent_count"] is None
    assert closed[0]["note"] is not None

    # No recovery row -- the counter never actually resumed, only the
    # original error row should exist.
    events = conn.execute("SELECT * FROM system_events WHERE source = 'arp_stall'").fetchall()
    assert [e["severity"] for e in events] == ["error"]


# ============================================================
# check_once -- disabled / stale snapshot guard rails
# ============================================================

def test_disabled_setting_skips_detection_entirely(conn):
    identity.record_binding(conn, MAC_A, IP_A, source="rtnetlink")
    db.set_setting(conn, "arp_stall_detector_enabled", "0")
    conn.commit()
    desired = _desired_state_with((MAC_A, IP_A))
    state: dict = {}

    for t in (0.0, 61.0, 62.0):
        arp_stall_detector.check_once(conn, desired, _snapshot({IP_A: 100}, at=t), THRESHOLD, INTERVAL, state, now=t)

    assert _all_incidents(conn) == []
    assert state == {}, "must not even build up tracking state while paused"


def test_stale_snapshot_is_skipped_rather_than_misattributed(conn):
    """A snapshot far older than the check interval means the heartbeat
    pipeline itself is unhealthy (already covered by
    ARP_SEND_FAILURE_THRESHOLD/health.py) -- evaluating a frozen
    snapshot here would wrongly blame a per-target stall instead."""
    identity.record_binding(conn, MAC_A, IP_A, source="rtnetlink")
    desired = _desired_state_with((MAC_A, IP_A))
    state: dict = {}

    # Snapshot last refreshed at t=0; "now" is far beyond
    # INTERVAL * _SNAPSHOT_STALE_MULTIPLE later.
    arp_stall_detector.check_once(
        conn, desired, _snapshot({IP_A: 100}, at=0.0), THRESHOLD, INTERVAL, state, now=1000.0
    )

    assert _all_incidents(conn) == []
    assert state == {}


def test_a_never_heartbeat_snapshot_is_skipped(conn):
    """sent_counters_at is None until the heartbeat pacer has completed
    at least one round-trip (see controller/worker_link.py's ArpSendHealth
    initial value) -- must not be treated as a real, very-stale
    timestamp."""
    identity.record_binding(conn, MAC_A, IP_A, source="rtnetlink")
    desired = _desired_state_with((MAC_A, IP_A))
    state: dict = {}

    arp_stall_detector.check_once(
        conn, desired, lambda: {"sent_counters": {}, "sent_counters_at": None},
        THRESHOLD, INTERVAL, state, now=0.0,
    )

    assert state == {}


# ============================================================
# prune
# ============================================================

def test_prune_removes_only_old_closed_incidents(conn):
    conn.execute(
        "INSERT INTO arp_stall_incidents (target_ip, target_mac, started_at, ended_at, stalled_sent_count) "
        "VALUES (?, ?, ?, ?, ?)",
        (IP_A, MAC_A, db.iso_secs_ago(40 * 86400), db.iso_secs_ago(40 * 86400 - 60), 1),
    )
    conn.execute(
        "INSERT INTO arp_stall_incidents (target_ip, target_mac, started_at, ended_at, stalled_sent_count) "
        "VALUES (?, ?, ?, ?, ?)",
        (IP_A, MAC_A, db.iso_secs_ago(3600), db.iso_secs_ago(3000), 1),
    )
    conn.execute(
        "INSERT INTO arp_stall_incidents (target_ip, target_mac, started_at, stalled_sent_count) "
        "VALUES (?, ?, ?, ?)",
        (IP_A, MAC_A, db.now_iso(), 1),
    )
    conn.commit()

    arp_stall_detector.prune(conn, retention_days=30.0)

    remaining = _all_incidents(conn)
    assert len(remaining) == 2, "the 40-day-old closed incident must be pruned, the ongoing one never is"
    assert all(row["ended_at"] is None or row["ended_at"] > db.iso_secs_ago(30 * 86400) for row in remaining)


def _insert_open(conn, ip, started_at):
    conn.execute(
        "INSERT INTO arp_stall_incidents (target_ip, target_mac, started_at, stalled_sent_count) "
        "VALUES (?, ?, ?, ?)",
        (ip, MAC_A, started_at, 1),
    )
    conn.commit()


def test_close_left_open_closes_what_a_restart_orphaned(conn):
    """The stalled state lives in memory, so an incident open when the
    controller stopped was never closed (the VM had 20, days old)."""
    _insert_open(conn, IP_A, db.iso_secs_ago(3 * 86400))
    _insert_open(conn, "192.168.1.22", db.iso_secs_ago(600))
    conn.execute(
        "INSERT INTO arp_stall_incidents (target_ip, target_mac, started_at, ended_at, stalled_sent_count, "
        "resumed_sent_count) VALUES (?, ?, ?, ?, ?, ?)",
        (IP_A, MAC_A, db.iso_secs_ago(7200), db.iso_secs_ago(7000), 1, 5),
    )
    conn.commit()

    assert arp_stall_detector.close_left_open(conn) == 2
    assert _open_incidents(conn) == []
    rows = _all_incidents(conn)
    assert [r["note"] for r in rows] == [db.ARP_STALL_RESTART_NOTE, db.ARP_STALL_RESTART_NOTE, None]
    assert rows[0]["resumed_sent_count"] is None, "a restart is not a confirmed recovery"
    assert rows[2]["resumed_sent_count"] == 5, "an already-closed incident is left alone"
    assert arp_stall_detector.close_left_open(conn) == 0


def test_a_target_still_stalled_after_the_restart_opens_a_fresh_incident(conn):
    _insert_open(conn, IP_A, db.iso_secs_ago(86400))
    arp_stall_detector.close_left_open(conn)
    state: dict = {}
    desired = _desired_state_with((MAC_A, IP_A))
    for now in (1000.0, 1000.0 + THRESHOLD):
        arp_stall_detector.check_once(conn, desired, _snapshot({IP_A: 7}, now), THRESHOLD, INTERVAL, state, now)
    assert len(_open_incidents(conn)) == 1
    assert len(_all_incidents(conn)) == 2


# ============================================================
# run_loop -- wiring check_once() into a background PeriodicTask
# ============================================================

def test_run_loop_calls_check_once_repeatedly(conn, wait_until):
    identity.record_binding(conn, MAC_A, IP_A, source="rtnetlink")
    desired = _desired_state_with((MAC_A, IP_A))
    calls = []
    lock = threading.Lock()

    def get_snapshot():
        with lock:
            calls.append(1)
        return {"sent_counters": {IP_A: len(calls)}, "sent_counters_at": time.time()}

    task = arp_stall_detector.run_loop(0.02, THRESHOLD, desired, get_snapshot)
    try:
        wait_until(lambda: len(calls) >= 2)
    finally:
        task.stop()

    with lock:
        assert len(calls) >= 2, "expected check_once to run repeatedly on the interval"


def test_run_loop_reports_errors_via_on_error_without_dying(conn, monkeypatch, wait_until):
    def _boom(*a, **k):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(arp_stall_detector, "check_once", _boom)

    errors = []
    lock = threading.Lock()

    def on_error(exc):
        with lock:
            errors.append(exc)

    task = arp_stall_detector.run_loop(
        0.02, THRESHOLD, lambda conn: DesiredState(gateway=GATEWAY, targets=()),
        lambda: {"sent_counters": {}, "sent_counters_at": time.time()},
        on_error=on_error,
    )
    try:
        wait_until(lambda: len(errors) >= 2)
    finally:
        task.stop()

    with lock:
        got = len(errors)
    assert got >= 2, "expected repeated errors, not a dead loop"


def test_run_loop_stops_promptly(conn, wait_until):
    """stop() must interrupt the wait between passes, not sleep it out.
    The interval is long, so a stop that waited it out would take 30s
    against a bound of a few seconds -- no tight wall-clock threshold
    for a loaded CI runner to trip over."""
    loop_threads = []
    task = arp_stall_detector.run_loop(
        30.0, THRESHOLD, lambda conn: DesiredState(gateway=GATEWAY, targets=()),
        lambda: {"sent_counters": {}, "sent_counters_at": time.time()},
        on_success=lambda: loop_threads.append(threading.current_thread()),
    )
    assert wait_until(lambda: loop_threads), "the ARP stall detector loop never finished its first pass"

    started_stop = time.monotonic()
    task.stop()
    elapsed = time.monotonic() - started_stop

    assert not loop_threads[0].is_alive(), "stop() returned with the loop thread still running"
    assert elapsed < 5.0, f"stop() took {elapsed:.3f}s -- it waited out the 30s interval instead of interrupting it"


def test_run_loop_with_a_real_db_backed_factory_never_hits_the_thread_affinity_bug(conn):
    """Regression test for a real bug that shipped to production: the
    first version wired controller/main.py's own desired_state_provider
    (a zero-arg closure bound to the MAIN thread's connection) straight
    into this module, which raised "SQLite objects created in a thread
    can only be used in that same thread" on every single cycle once
    actually deployed -- none of the other tests here caught it, since
    they all used a fake factory instead of the real
    desired_state.db_backed_desired_state wiring. This test uses the
    exact real factory shape controller/main.py builds, driven by
    run_loop's own background thread, and asserts zero errors."""
    identity.record_binding(conn, MAC_A, IP_A, source="rtnetlink")
    factory = lambda c: db_backed_desired_state(c, GATEWAY)  # noqa: E731 -- mirrors main.py's own lambda

    errors = []
    lock = threading.Lock()

    def on_error(exc):
        with lock:
            errors.append(exc)

    task = arp_stall_detector.run_loop(
        0.02, THRESHOLD, factory,
        lambda: {"sent_counters": {IP_A: 1}, "sent_counters_at": time.time()},
        on_error=on_error,
    )
    try:
        time.sleep(0.15)
    finally:
        task.stop()

    with lock:
        assert errors == [], f"expected no errors, got: {errors}"


def test_run_loop_closes_incidents_left_open_before_its_first_check(conn, wait_until):
    _insert_open(conn, IP_A, db.iso_secs_ago(86400))
    task = arp_stall_detector.run_loop(
        0.02, THRESHOLD, lambda conn: DesiredState(gateway=GATEWAY, targets=()),
        lambda: {"sent_counters": {}, "sent_counters_at": time.time()},
    )
    try:
        wait_until(lambda: not _open_incidents(conn))
    finally:
        task.stop()
    assert _all_incidents(conn)[0]["note"] == db.ARP_STALL_RESTART_NOTE

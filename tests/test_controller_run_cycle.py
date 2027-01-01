"""controller/worker_link.py: ReconcileCycle -- the per-iteration reconcile +
health + policy logic, kept apart from ControlLoop so it can be tested
against a fake worker socket without real signal handling (signal.signal()
only works from the main thread in CPython, which ControlLoop.run() needs)."""
from __future__ import annotations

import json
import socket
import threading

import pytest

import db
from ipc_client import Target, WorkerClient, WorkerConnectionError
from reconcile import DesiredState
from worker_link import ARP_SEND_FAILURE_THRESHOLD, ReconcileCycle

af_unix_only = pytest.mark.skipif(
    not hasattr(socket, "AF_UNIX"), reason="AF_UNIX not available on this platform"
)
pytestmark = af_unix_only

GATEWAY = Target(ip="192.168.1.1", mac="aa:bb:cc:dd:ee:00")


def run_cycle(client, provider, applied, health_conn, policy_conn, consecutive_send_failures=0):
    return ReconcileCycle(provider, health_conn, policy_conn).run(client, applied, consecutive_send_failures)


def _make_client():
    client_sock, worker_sock = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    return WorkerClient(client_sock), worker_sock


def _read_line(sock) -> dict:
    buf = b""
    while b"\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            raise AssertionError("peer closed before sending a full line")
        buf += chunk
    line, _, _ = buf.partition(b"\n")
    return json.loads(line)


def _send_line(sock, msg: dict) -> None:
    sock.sendall((json.dumps(msg) + "\n").encode())


def _placeholder_desired_state() -> DesiredState:
    return DesiredState(gateway=GATEWAY, targets=(Target(ip="192.168.1.21", mac="aa:bb:cc:dd:ee:01"),))


def _runtime_row(conn):
    return conn.execute("SELECT * FROM interception_runtime WHERE singleton_id = 1").fetchone()


def test_successful_cycle_reports_healthy(conn):
    client, worker_sock = _make_client()
    try:
        def fake_worker():
            req = _read_line(worker_sock)
            assert req["op"] == "replace_targets"
            _send_line(worker_sock, {
                "v": 1, "op": "generation_applied", "generation": req["generation"],
                "target_count": 1, "resolution_failures": [],
            })

        t = threading.Thread(target=fake_worker)
        t.start()
        applied = run_cycle(client, _placeholder_desired_state, None, health_conn=conn, policy_conn=None)
        t.join(timeout=2)

        assert applied is not None
        assert applied.generation == 1

        row = _runtime_row(conn)
        assert row["mode"] == "running"
        assert row["applied_generation"] == 1
        assert row["fail_open_reason"] is None
    finally:
        client.close()
        worker_sock.close()


def test_lease_expired_fault_reports_repair_only_not_fail_open(conn):
    """A lease_expired/entering_repair_only_mode fault is the worker's
    own controlled, self-limiting self-correction (it already restored
    real MACs and stopped poisoning on its own) -- genuinely different
    from a dead/unreachable worker, and the dashboard has a dedicated
    amber badge for exactly this distinction (see
    dashboard/dashboard.py's HEALTH_MODE_BADGE_CLASS)."""
    client, worker_sock = _make_client()
    try:
        def fake_worker():
            _read_line(worker_sock)
            _send_line(worker_sock, {
                "v": 1, "op": "fault", "reason": "lease_expired",
                "action": "entering_repair_only_mode",
            })

        t = threading.Thread(target=fake_worker)
        t.start()
        applied = run_cycle(client, _placeholder_desired_state, None, health_conn=conn, policy_conn=None)
        t.join(timeout=2)

        assert applied is None, "a failed cycle must not fabricate an AppliedState"

        row = _runtime_row(conn)
        assert row["mode"] == "repair_only"
        assert "lease_expired" in row["fail_open_reason"]
    finally:
        client.close()
        worker_sock.close()


def test_a_fault_with_a_different_action_still_reports_fail_open(conn):
    """Only the specific, documented entering_repair_only_mode action
    gets the amber repair_only treatment -- every other kind of fault
    (a genuinely unexpected one, or any future fault type that isn't a
    controlled self-correction) still reports the red fail_open state,
    same as before this fix."""
    client, worker_sock = _make_client()
    try:
        def fake_worker():
            _read_line(worker_sock)
            _send_line(worker_sock, {
                "v": 1, "op": "fault", "reason": "something_else",
                "action": "connection_closed",
            })

        t = threading.Thread(target=fake_worker)
        t.start()
        applied = run_cycle(client, _placeholder_desired_state, None, health_conn=conn, policy_conn=None)
        t.join(timeout=2)

        assert applied is None

        row = _runtime_row(conn)
        assert row["mode"] == "fail_open"
        assert "something_else" in row["fail_open_reason"]
    finally:
        client.close()
        worker_sock.close()


def test_a_rejected_generation_is_not_recorded_as_applied_and_is_resent_next_cycle(conn):
    """internal #36: when arp-worker can't verify the gateway it answers a
    replace_targets with a generation_rejected fault. The controller must
    not record that generation as applied -- reconcile() only re-sends on
    a desired-state change, so recording it would leave new devices
    un-intercepted indefinitely -- and must re-send it on the next cycle."""
    client, worker_sock = _make_client()
    requests = []
    try:
        def fake_worker():
            for reply in (
                {"v": 1, "op": "fault", "reason": "gateway_unverified", "action": "generation_rejected"},
                None,
            ):
                req = _read_line(worker_sock)
                requests.append(req)
                _send_line(worker_sock, reply or {
                    "v": 1, "op": "generation_applied", "generation": req["generation"],
                    "target_count": 1, "resolution_failures": [],
                })

        t = threading.Thread(target=fake_worker)
        t.start()
        applied = run_cycle(client, _placeholder_desired_state, None, health_conn=conn, policy_conn=None)
        assert applied is None, "a rejected generation must not be recorded as applied"
        row = _runtime_row(conn)
        assert row["mode"] == "fail_open"
        assert "gateway_unverified" in row["fail_open_reason"]

        applied = run_cycle(client, _placeholder_desired_state, applied, health_conn=conn, policy_conn=None)
        t.join(timeout=2)

        assert [r["op"] for r in requests] == ["replace_targets", "replace_targets"]
        assert applied is not None and applied.generation == 1
        assert _runtime_row(conn)["mode"] == "running"
    finally:
        client.close()
        worker_sock.close()


def test_unchanged_desired_state_still_writes_policy_and_health_but_skips_the_worker(conn):
    """The second cycle's reconcile() call correctly returns None (no
    new generation needed -- see reconcile.py's idempotency
    requirement), but policy/health reporting must still happen every
    cycle regardless -- and the worker must NOT be contacted a second
    time for state it already has."""
    client, worker_sock = _make_client()
    try:
        def fake_worker():
            req = _read_line(worker_sock)
            _send_line(worker_sock, {
                "v": 1, "op": "generation_applied", "generation": req["generation"],
                "target_count": 1, "resolution_failures": [],
            })

        # The gateway, discovered like any neighbour, must stay out of
        # every set (it would otherwise land in "unauthenticated").
        import identity
        identity.record_binding(conn, GATEWAY.mac, GATEWAY.ip, source="rtnetlink")

        t = threading.Thread(target=fake_worker)
        t.start()
        first_applied = run_cycle(client, _placeholder_desired_state, None, health_conn=conn, policy_conn=conn)
        t.join(timeout=2)

        row = _runtime_row(conn)
        assert row["mode"] == "running", row["fail_open_reason"]
        assert json.loads(row["desired_policy_json"]) == {
            "authenticated": [], "unauthenticated": [], "bypass": [], "quarantine": [], "bump": [], "pin_enforce": [],
            "pin_expected": sorted(cidr for cidr, _ in db.DNS_PIN_EXPECTED_SEED), "tunnel_pin": [],
        }

        # Second cycle: identical desired state. reconcile() must return
        # None, so no replace_targets call happens -- if it did, this
        # would hang waiting for a reply nothing sends.
        second_applied = run_cycle(
            client, _placeholder_desired_state, first_applied, health_conn=conn, policy_conn=conn
        )
        assert second_applied is first_applied

        row2 = _runtime_row(conn)
        assert row2["mode"] == "running"
        assert row2["applied_generation"] == first_applied.generation
    finally:
        client.close()
        worker_sock.close()


def test_worker_connection_error_propagates_uncaught(conn):
    """run_cycle must NOT swallow WorkerConnectionError -- only the control loop
    (which owns the WorkerClient variable and can build a replacement)
    is able to actually reconnect; see worker_link.py."""
    client, worker_sock = _make_client()
    try:
        def fake_worker():
            _read_line(worker_sock)
            worker_sock.close()  # closes without ever replying

        t = threading.Thread(target=fake_worker)
        t.start()
        with pytest.raises(WorkerConnectionError):
            run_cycle(client, _placeholder_desired_state, None, health_conn=conn, policy_conn=None)
        t.join(timeout=2)

        # A cycle that propagates never reaches run_cycle's own
        # health-reporting code -- that's the control loop's job once it decides
        # how to handle the reconnect, not run_cycle's.
        row = _runtime_row(conn)
        assert row is None
    finally:
        client.close()


def test_sustained_arp_send_failures_report_fail_open_even_though_the_socket_is_fine(conn):
    """A reconcile cycle can succeed completely -- the controller<->worker
    socket is healthy, generation_applied comes back clean -- while the
    worker's actual ARP transmission is failing (the bound interface is
    down). interception_runtime must surface that distinction rather
    than staying "running" throughout a sustained send-failure
    window."""
    client, worker_sock = _make_client()
    try:
        def fake_worker():
            req = _read_line(worker_sock)
            _send_line(worker_sock, {
                "v": 1, "op": "generation_applied", "generation": req["generation"],
                "target_count": 1, "resolution_failures": [],
            })

        t = threading.Thread(target=fake_worker)
        t.start()
        applied = run_cycle(
            client, _placeholder_desired_state, None, health_conn=conn, policy_conn=None,
            consecutive_send_failures=ARP_SEND_FAILURE_THRESHOLD,
        )
        t.join(timeout=2)

        assert applied is not None, "reconciliation itself still succeeded -- only health reporting changes"
        row = _runtime_row(conn)
        assert row["mode"] == "fail_open"
        assert "consecutive ARP send" in row["fail_open_reason"]
        assert row["applied_generation"] == 1, "the last successfully-applied generation is still true"
    finally:
        client.close()
        worker_sock.close()


def test_below_threshold_arp_send_failures_still_report_healthy(conn):
    """A single transient dropped frame (or a count under the
    threshold) must not flap the pipeline to fail_open."""
    client, worker_sock = _make_client()
    try:
        def fake_worker():
            req = _read_line(worker_sock)
            _send_line(worker_sock, {
                "v": 1, "op": "generation_applied", "generation": req["generation"],
                "target_count": 1, "resolution_failures": [],
            })

        t = threading.Thread(target=fake_worker)
        t.start()
        run_cycle(
            client, _placeholder_desired_state, None, health_conn=conn, policy_conn=None,
            consecutive_send_failures=ARP_SEND_FAILURE_THRESHOLD - 1,
        )
        t.join(timeout=2)

        row = _runtime_row(conn)
        assert row["mode"] == "running"
        assert row["fail_open_reason"] is None
    finally:
        client.close()
        worker_sock.close()


def test_none_conns_mean_no_db_writes_at_all(conn):
    """health_conn=None and policy_conn=None (ControlLoop's default when no
    --db-path is given) must leave interception_runtime completely
    untouched -- verified against a real conn that run_cycle is simply
    never given."""
    client, worker_sock = _make_client()
    try:
        def fake_worker():
            req = _read_line(worker_sock)
            _send_line(worker_sock, {
                "v": 1, "op": "generation_applied", "generation": req["generation"],
                "target_count": 1, "resolution_failures": [],
            })

        t = threading.Thread(target=fake_worker)
        t.start()
        run_cycle(client, _placeholder_desired_state, None, health_conn=None, policy_conn=None)
        t.join(timeout=2)

        count = conn.execute("SELECT COUNT(*) AS c FROM interception_runtime").fetchone()["c"]
        assert count == 0
    finally:
        client.close()
        worker_sock.close()


# ---- interception turned off from the dashboard (internal #142) ----

def test_turning_interception_off_sends_an_empty_generation_and_flags_the_policy(conn):
    """The worker gets no targets (its corrective pass restores every
    device), and nftables-manager finds the flag in the desired policy."""
    import interception_off
    from desired_state import db_backed_desired_state

    import identity
    identity.record_binding(conn, "aa:bb:cc:dd:ee:01", "192.168.1.21", source="rtnetlink")
    assert db_backed_desired_state(conn, GATEWAY).targets  # a target until interception is turned off
    interception_off.turn_off(conn, "until_on", by="alex", client_ip="192.168.1.50")

    client, worker_sock = _make_client()
    sent = {}
    try:
        def fake_worker():
            req = _read_line(worker_sock)
            sent.update(req)
            _send_line(worker_sock, {
                "v": 1, "op": "generation_applied", "generation": req["generation"],
                "target_count": 0, "resolution_failures": [],
            })

        t = threading.Thread(target=fake_worker)
        t.start()
        applied = run_cycle(client, lambda: db_backed_desired_state(conn, GATEWAY), None,
                            health_conn=conn, policy_conn=conn)
        t.join(timeout=2)

        assert sent["op"] == "replace_targets" and sent["targets"] == []
        assert applied.desired.targets == ()
        row = _runtime_row(conn)
        assert row["mode"] == "running", row["fail_open_reason"]
        policy = json.loads(row["desired_policy_json"])
        assert policy["interception_off"] is True
        # The sets are still written, so turning back on recomputes nothing.
        assert set(policy) == {"authenticated", "unauthenticated", "bypass", "quarantine", "bump",
                               "pin_enforce", "pin_expected", "tunnel_pin", "interception_off"}
    finally:
        client.close()
        worker_sock.close()


def test_an_ended_timed_off_is_cleared_logged_and_dropped_from_the_policy(conn):
    from datetime import datetime, timedelta, timezone

    import db
    import interception_off

    interception_off.turn_off(conn, "15m", by="alex", client_ip="192.168.1.50",
                              now=datetime.now(timezone.utc) - timedelta(minutes=20))
    client, worker_sock = _make_client()
    try:
        def fake_worker():
            req = _read_line(worker_sock)
            _send_line(worker_sock, {
                "v": 1, "op": "generation_applied", "generation": req["generation"],
                "target_count": 1, "resolution_failures": [],
            })

        t = threading.Thread(target=fake_worker)
        t.start()
        run_cycle(client, _placeholder_desired_state, None, health_conn=conn, policy_conn=conn)
        t.join(timeout=2)

        assert db.get_setting(conn, interception_off.SETTING) is None
        assert "interception_off" not in json.loads(_runtime_row(conn)["desired_policy_json"])
        messages = [r["message"] for r in conn.execute(
            "SELECT message FROM system_events WHERE source = 'interception' AND severity = 'recovery'")]
        assert len(messages) == 1 and messages[0].startswith("Interception turned back on: the off alex set at")
    finally:
        client.close()
        worker_sock.close()


def test_an_off_setting_that_can_not_be_read_keeps_what_was_applied(conn):
    """Fail-safe: a read error never flips interception either way. The
    worker is not contacted (this would hang if it were) and the cycle
    reports fail_open with the reason."""
    import db
    import interception_off
    from desired_state import db_backed_desired_state
    from reconcile import AppliedState

    applied = AppliedState(generation=4, desired=_placeholder_desired_state())
    db.set_setting(conn, interception_off.SETTING, "not json")
    client, worker_sock = _make_client()
    try:
        result = run_cycle(client, lambda: db_backed_desired_state(conn, GATEWAY), applied,
                           health_conn=conn, policy_conn=conn)
        assert result is applied
        row = _runtime_row(conn)
        assert row["mode"] == "fail_open"
        assert "interception_off" in row["fail_open_reason"]
    finally:
        client.close()
        worker_sock.close()

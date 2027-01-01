"""common/periodic.py: the generic background-interval-task
primitive shared by lease.HeartbeatPacer and discovery.run_loop.
lease.HeartbeatPacer's own tests (test_controller_lease.py) already
cover the thread-lifecycle behavior this class provides -- it's now a
thin, same-interface subclass -- so these tests focus on what's
specific to using PeriodicTask directly (a custom thread_name, no
on_error given at all) rather than re-proving the same timing behavior
a second time under a different class name."""
from __future__ import annotations

import threading
import time

from periodic import PeriodicTask


def test_task_runs_on_the_given_thread_name(wait_until):
    seen_name = {}

    def task():
        seen_name["name"] = threading.current_thread().name

    pt = PeriodicTask(0.02, task, thread_name="my-custom-task")
    pt.start()
    wait_until(lambda: "name" in seen_name)
    pt.stop()

    assert seen_name.get("name") == "my-custom-task"


def test_task_runs_immediately_not_after_waiting_a_full_interval(wait_until):
    """The first cycle must run immediately, not after waiting a full
    `interval` -- otherwise a long-interval consumer like
    common/category_fetch.py's 86400s default would never populate
    until controller had run continuously for a full day. A long
    interval here proves the first call happens near-instantly rather
    than just landing inside a short sleep window by chance."""
    calls = []
    lock = threading.Lock()

    def task():
        with lock:
            calls.append(time.monotonic())

    started_at = time.monotonic()
    pt = PeriodicTask(3600.0, task)
    pt.start()
    wait_until(lambda: calls)
    pt.stop()

    with lock:
        count = len(calls)
        first_call_at = calls[0] if calls else None
    assert count == 1, f"expected exactly one immediate call, got {count}"
    assert first_call_at is not None and (first_call_at - started_at) < 1.0, (
        "expected the first call within ~1s of start(), not after waiting the full 3600s interval"
    )


def test_stop_before_start_never_runs_the_task_at_all():
    """Calling stop() before start() sets the same Event a later
    start() would otherwise race against -- without the _stop.is_set()
    guard on the immediate call, the task would run once anyway despite
    being told to stop first."""
    calls = []

    def task():
        calls.append(1)

    pt = PeriodicTask(0.02, task)
    pt.stop()  # before start()
    pt.start()
    time.sleep(0.05)
    pt.stop()

    assert calls == [], f"expected the task to never run at all, got {len(calls)} call(s)"


def test_task_calls_repeatedly_until_stopped(wait_until):
    calls = []
    lock = threading.Lock()

    def task():
        with lock:
            calls.append(time.monotonic())

    pt = PeriodicTask(0.02, task)
    pt.start()
    wait_until(lambda: len(calls) >= 4)
    pt.stop()

    with lock:
        count = len(calls)
    assert count >= 4, f"expected several calls at a 20ms interval, got {count}"


def test_task_with_no_on_error_swallows_exceptions_without_dying(wait_until):
    calls = []
    lock = threading.Lock()

    def task():
        with lock:
            calls.append(1)
        raise RuntimeError("boom")

    # No on_error given at all -- must not raise out of the background
    # thread (which would be silently lost anyway) or stop the loop.
    pt = PeriodicTask(0.02, task)
    pt.start()
    wait_until(lambda: len(calls) >= 2)
    pt.stop()

    with lock:
        count = len(calls)
    assert count >= 2, f"expected the loop to keep calling task() despite errors, got {count}"


def test_on_success_fires_after_every_non_raising_cycle(wait_until):
    successes = []
    lock = threading.Lock()

    def task():
        pass

    def on_success():
        with lock:
            successes.append(1)

    pt = PeriodicTask(0.02, task, on_success=on_success)
    pt.start()
    wait_until(lambda: len(successes) >= 2)
    pt.stop()

    with lock:
        count = len(successes)
    assert count >= 2, f"expected on_success to fire on repeated successful cycles, got {count}"


def test_on_success_is_not_called_when_task_raises():
    successes = []
    lock = threading.Lock()

    def task():
        raise RuntimeError("boom")

    def on_success():
        with lock:
            successes.append(1)

    pt = PeriodicTask(0.02, task, on_success=on_success)
    pt.start()
    time.sleep(0.06)
    pt.stop()

    with lock:
        count = len(successes)
    assert count == 0, "on_success must never fire for a cycle that raised"


def test_on_error_itself_raising_does_not_kill_the_loop(caplog, wait_until):
    """A caller's on_error can itself raise (e.g. writing to the shared
    DB via common/system_events.py's failure_recovery_callbacks() hits
    sqlite3.OperationalError: database is locked). That second
    exception must not escape and kill the whole background thread --
    the loop must survive an on_error that itself raises."""
    task_calls = []
    lock = threading.Lock()

    def task():
        with lock:
            task_calls.append(1)
        raise RuntimeError("original failure")

    def bad_on_error(exc):
        raise RuntimeError("on_error itself blew up")

    pt = PeriodicTask(0.02, task, on_error=bad_on_error)
    pt.start()
    wait_until(lambda: len(task_calls) >= 2)
    pt.stop()

    with lock:
        count = len(task_calls)
    assert count >= 2, f"expected the loop to keep ticking despite on_error raising, got {count}"
    assert "on_error/on_success callback itself raised" in caplog.text


def test_on_success_itself_raising_does_not_kill_the_loop(caplog, wait_until):
    """Same guard as the on_error case above, for symmetry -- on_success
    is called via the exact same _safe_report() path."""
    task_calls = []
    lock = threading.Lock()

    def task():
        with lock:
            task_calls.append(1)

    def bad_on_success():
        raise RuntimeError("on_success itself blew up")

    pt = PeriodicTask(0.02, task, on_success=bad_on_success)
    pt.start()
    wait_until(lambda: len(task_calls) >= 2)
    pt.stop()

    with lock:
        count = len(task_calls)
    assert count >= 2, f"expected the loop to keep ticking despite on_success raising, got {count}"
    assert "on_error/on_success callback itself raised" in caplog.text


def test_on_stop_fires_exactly_once_after_the_loop_exits():
    """on_stop is the one guaranteed place a consumer like
    controller/rtnetlink_listener.py can close a thread-affine
    resource (e.g. its sqlite connection)."""
    events = []
    lock = threading.Lock()

    def task():
        with lock:
            events.append("tick")

    def on_stop():
        with lock:
            events.append("stop")

    pt = PeriodicTask(0.02, task, on_stop=on_stop)
    pt.start()
    time.sleep(0.06)
    pt.stop()

    with lock:
        snapshot = list(events)
    assert snapshot.count("stop") == 1, f"expected on_stop exactly once, got {snapshot.count('stop')}"
    assert snapshot[-1] == "stop", "on_stop must fire after the last tick, not before"


def test_on_stop_fires_even_when_the_final_tick_raised():
    """The whole reason on_stop exists rather than callers wrapping their
    own task in try/finally: stop() can race in during the post-error
    backoff wait, so the very last cycle to actually run may have been a
    raising one. on_stop must still fire so a resource opened by task()
    is never leaked."""
    events = []
    lock = threading.Lock()

    def task():
        with lock:
            events.append("tick")
        raise RuntimeError("boom")

    def on_stop():
        with lock:
            events.append("stop")

    pt = PeriodicTask(0.02, task, on_stop=on_stop)
    pt.start()
    time.sleep(0.05)
    pt.stop()

    with lock:
        snapshot = list(events)
    assert snapshot.count("stop") == 1, f"expected on_stop exactly once even after a raising tick, got {snapshot}"


def test_on_stop_itself_raising_does_not_propagate(caplog):
    """Same guard as on_error/on_success -- on_stop is reported via the
    same _safe_report() path, so a bad on_stop must not raise out of
    stop()."""

    def task():
        pass

    def bad_on_stop():
        raise RuntimeError("on_stop itself blew up")

    pt = PeriodicTask(0.02, task, on_stop=bad_on_stop)
    pt.start()
    time.sleep(0.03)
    pt.stop()  # must not raise

    assert "on_error/on_success callback itself raised" in caplog.text


def test_stop_requested_reflects_whether_stop_has_been_called():
    pt = PeriodicTask(3600.0, lambda: None)
    assert pt.stop_requested is False
    pt.stop()
    assert pt.stop_requested is True


def test_on_success_and_on_error_alternate_correctly_across_a_transition(wait_until):
    """on_success firing for a FAILED cycle (or vice versa) would
    silently corrupt system_events.py's own failure/recovery transition
    tracking."""
    events = []
    lock = threading.Lock()
    should_fail = {"value": True}

    def task():
        if should_fail["value"]:
            raise RuntimeError("boom")

    def on_error(exc):
        with lock:
            events.append(("error", str(exc)))

    def on_success():
        with lock:
            events.append(("success",))

    pt = PeriodicTask(0.02, task, on_error=on_error, on_success=on_success)
    pt.start()
    wait_until(lambda: any(e[0] == "error" for e in list(events)))
    should_fail["value"] = False
    wait_until(lambda: any(e[0] == "success" for e in list(events)))
    pt.stop()

    with lock:
        snapshot = list(events)
    assert any(e[0] == "error" for e in snapshot), "expected at least one error while should_fail was True"
    assert any(e[0] == "success" for e in snapshot), "expected at least one success after should_fail flipped"
    # Every entry logged before the flip must be an error, every entry
    # after must be a success -- no interleaving/misattribution.
    first_success_index = next(i for i, e in enumerate(snapshot) if e[0] == "success")
    assert all(e[0] == "error" for e in snapshot[:first_success_index])
    assert all(e[0] == "success" for e in snapshot[first_success_index:])


def test_throttle_lets_the_first_check_through_then_waits_out_the_interval():
    from periodic import Throttle

    now = [100.0]
    throttle = Throttle(3600.0, clock=lambda: now[0])
    assert throttle.due()
    assert not throttle.due()

    now[0] += 3599.0
    assert not throttle.due()

    now[0] += 1.0
    assert throttle.due()
    assert not throttle.due()


def test_throttle_refuses_a_non_positive_interval():
    import pytest
    from periodic import Throttle

    with pytest.raises(ValueError):
        Throttle(0)


def _counting_connections(monkeypatch):
    import db
    import periodic

    opened = []

    def get_conn():
        opened.append(threading.current_thread().name)
        return f"conn{len(opened)}"

    monkeypatch.setattr(periodic.db, "get_conn", get_conn)
    monkeypatch.setattr(periodic.db, "init_db_once", lambda conn: None)
    assert periodic.db is db
    return opened


def test_a_loop_opens_its_connection_once_on_its_own_thread(monkeypatch, wait_until):
    opened = _counting_connections(monkeypatch)
    seen = []

    pt = PeriodicTask.with_connection(0.01, seen.append, thread_name="conn-loop")
    wait_until(lambda: len(seen) >= 3)
    pt.stop()

    assert opened == ["conn-loop"]
    assert set(seen) == {"conn1"}


def test_built_objects_are_made_once_and_a_failed_build_is_retried_on_the_same_connection(monkeypatch):
    import periodic

    opened = _counting_connections(monkeypatch)
    builds, steps = [], []

    def build(conn):
        builds.append(conn)
        if len(builds) == 1:
            raise RuntimeError("GitHub is slow")
        return {"conn": conn}

    loop = periodic._BuiltOnce(build, steps.append)
    try:
        loop()
    except RuntimeError:
        pass
    loop()
    loop()

    assert builds == ["conn1", "conn1"]
    assert len(opened) == 1
    assert steps == [{"conn": "conn1"}, {"conn": "conn1"}]
    assert steps[0] is steps[1]


def test_a_background_loop_runs_its_first_round_even_when_already_stopped(monkeypatch):
    """The dashboard's loops promise a round at start; their tests set
    the stop first to get exactly that one round."""
    _counting_connections(monkeypatch)
    stop = threading.Event()
    stop.set()
    seen = []

    PeriodicTask.in_background(3600, seen.append, thread_name="one-round", failure="round failed",
                               stop_event=stop).join(timeout=5)

    assert seen == ["conn1"]


def test_a_background_loop_logs_a_failed_round_and_keeps_going(monkeypatch, caplog, wait_until):
    _counting_connections(monkeypatch)
    stop = threading.Event()
    rounds = []

    def step(conn):
        rounds.append(conn)
        if len(rounds) == 1:
            raise RuntimeError("database is locked")

    thread = PeriodicTask.in_background(0.01, step, thread_name="logged-loop", failure="round failed",
                                        stop_event=stop)
    wait_until(lambda: len(rounds) >= 2)
    stop.set()
    thread.join(timeout=5)

    assert "logged-loop: round failed" in caplog.text
    assert "database is locked" in caplog.text

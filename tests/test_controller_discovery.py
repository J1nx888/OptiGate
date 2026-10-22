"""controller/discovery.py: the periodic `ip neigh show` snapshot
discovery source."""
from __future__ import annotations

import shutil
import threading
import time

import pytest

import discovery

requires_ip_command = pytest.mark.skipif(
    shutil.which("ip") is None, reason="the `ip` command (iproute2) is not available on this platform"
)


# A representative real-world `ip neigh show` output, covering the
# shapes that matter: a normal reachable entry, a stale one (still
# trusted -- just not recently confirmed), a permanent/static one, and
# two shapes that must be SKIPPED (FAILED/INCOMPLETE carry no lladdr at
# all, matching iproute2's real documented behavior).
SAMPLE_OUTPUT = """\
192.168.1.1 dev enp1s0 lladdr aa:bb:cc:dd:ee:00 REACHABLE
192.168.1.21 dev enp1s0 lladdr aa:bb:cc:dd:ee:01 STALE
192.168.1.5 dev enp1s0 lladdr aa:bb:cc:dd:ee:05 PERMANENT
192.168.1.99 dev enp1s0  FAILED
192.168.1.100 dev enp1s0  INCOMPLETE
"""


def test_parse_extracts_only_trusted_entries():
    entries = discovery.parse_ip_neigh_output(SAMPLE_OUTPUT)
    assert entries == [
        ("192.168.1.1", "aa:bb:cc:dd:ee:00", "REACHABLE"),
        ("192.168.1.21", "aa:bb:cc:dd:ee:01", "STALE"),
        ("192.168.1.5", "aa:bb:cc:dd:ee:05", "PERMANENT"),
    ]


def test_parse_lowercases_mac_addresses():
    entries = discovery.parse_ip_neigh_output(
        "192.168.1.1 dev enp1s0 lladdr AA:BB:CC:DD:EE:00 REACHABLE\n"
    )
    assert entries[0][1] == "aa:bb:cc:dd:ee:00"


def test_parse_skips_blank_lines_and_whitespace():
    output = "\n  \n192.168.1.1 dev enp1s0 lladdr aa:bb:cc:dd:ee:00 REACHABLE\n\n"
    assert discovery.parse_ip_neigh_output(output) == [
        ("192.168.1.1", "aa:bb:cc:dd:ee:00", "REACHABLE"),
    ]


def test_parse_empty_output_returns_empty_list():
    assert discovery.parse_ip_neigh_output("") == []


def test_parse_ignores_an_unrecognized_state():
    """An explicit allowlist (not a blocklist) means a future/unexpected
    state value is skipped rather than silently trusted."""
    output = "192.168.1.1 dev enp1s0 lladdr aa:bb:cc:dd:ee:00 SOMENEWSTATE\n"
    assert discovery.parse_ip_neigh_output(output) == []


def test_snapshot_once_records_every_trusted_entry(conn, monkeypatch):
    monkeypatch.setattr(discovery, "run_ip_neigh_show", lambda: SAMPLE_OUTPUT)

    count = discovery.snapshot_once(conn)

    assert count == 3
    rows = conn.execute("SELECT mac_address, ipv4_address FROM device_bindings").fetchall()
    got = {(r["mac_address"], r["ipv4_address"]) for r in rows}
    assert got == {
        ("aa:bb:cc:dd:ee:00", "192.168.1.1"),
        ("aa:bb:cc:dd:ee:05", "192.168.1.5"),
        ("aa:bb:cc:dd:ee:01", "192.168.1.21"),
    }


def test_snapshot_once_is_idempotent_across_repeated_runs(conn, monkeypatch):
    monkeypatch.setattr(discovery, "run_ip_neigh_show", lambda: SAMPLE_OUTPUT)

    discovery.snapshot_once(conn)
    discovery.snapshot_once(conn)

    count = conn.execute("SELECT COUNT(*) AS c FROM device_bindings").fetchone()["c"]
    assert count == 3, "a repeated snapshot of the same neighbor table must not create duplicate bindings"


@requires_ip_command
def test_snapshot_once_against_the_real_ip_neigh_command(conn):
    """A light real-subprocess sanity check (no mocking) -- confirms
    run_ip_neigh_show() + the regex actually work against whatever the
    real `ip neigh show` command on this machine prints, not just the
    hand-written sample above. Content is unpredictable (depends on the
    test machine's real neighbor table) so this only asserts it runs
    without raising and returns a sane count, not specific values."""
    count = discovery.snapshot_once(conn)
    assert count >= 0


# ============================================================
# run_loop -- wiring snapshot_once() into a background PeriodicTask
# ============================================================
#
# run_loop() deliberately opens its OWN connection internally, lazily,
# the first time its background thread actually runs -- see its own
# docstring for why (a sqlite3.Connection is only usable from the thread
# that created it, so it can't be handed one built on the test's main
# thread). The `conn` fixture's monkeypatched db.DB_PATH is what lets
# that internal db.get_conn() call land on the same on-disk test DB file
# these tests then read back from via `conn` -- no connection object
# needs to be passed around here at all.

def test_run_loop_calls_snapshot_repeatedly(conn, monkeypatch, wait_until):
    monkeypatch.setattr(discovery, "run_ip_neigh_show", lambda: SAMPLE_OUTPUT)
    task = discovery.run_loop(interval=0.02)
    try:
        wait_until(lambda: conn.execute("SELECT COUNT(*) AS c FROM device_bindings").fetchone()["c"] == 3)
    finally:
        task.stop()

    rows = conn.execute("SELECT COUNT(*) AS c FROM device_bindings").fetchone()
    assert rows["c"] == 3, "expected the snapshot's trusted entries to have been recorded"


def test_run_loop_stops_promptly(conn, monkeypatch, wait_until):
    """stop() must interrupt the wait between passes, not sleep it out.
    The interval is long, so a stop that waited it out would take 30s
    against a bound of a few seconds -- no tight wall-clock threshold
    for a loaded CI runner to trip over."""
    monkeypatch.setattr(discovery, "run_ip_neigh_show", lambda: SAMPLE_OUTPUT)

    loop_threads = []
    task = discovery.run_loop(interval=30.0, on_success=lambda: loop_threads.append(threading.current_thread()))
    assert wait_until(lambda: loop_threads), "the discovery loop never finished its first snapshot"

    started_stop = time.monotonic()
    task.stop()
    elapsed = time.monotonic() - started_stop

    assert not loop_threads[0].is_alive(), "stop() returned with the loop thread still running"
    assert elapsed < 5.0, f"stop() took {elapsed:.3f}s -- it waited out the 30s interval instead of interrupting it"


def test_run_loop_reports_snapshot_errors_via_on_error_without_dying(conn, monkeypatch, wait_until):
    def _boom():
        raise RuntimeError("ip command not found")

    monkeypatch.setattr(discovery, "run_ip_neigh_show", _boom)

    errors = []
    lock = threading.Lock()

    def on_error(exc):
        with lock:
            errors.append(exc)

    task = discovery.run_loop(interval=0.02, on_error=on_error)
    try:
        wait_until(lambda: len(errors) >= 2)
    finally:
        task.stop()

    with lock:
        got = len(errors)
    assert got >= 2, f"expected the loop to keep retrying (and reporting) after failures, got {got}"


def test_snapshot_records_stale_entries_as_unconfirmed(conn, monkeypatch):
    """internal #61: a STALE neighbour entry (e.g. a device's previous address)
    must not take the IP from its current, confirmed holder."""
    import identity
    identity.record_binding(conn, "aa:bb:cc:00:00:01", "192.168.1.48", source="rtnetlink")
    monkeypatch.setattr(
        discovery, "run_ip_neigh_show",
        lambda: "192.168.1.48 dev eth0 lladdr aa:bb:cc:00:00:02 STALE\n",
    )

    discovery.snapshot_once(conn)

    active = conn.execute(
        "SELECT mac_address FROM device_bindings WHERE ipv4_address = '192.168.1.48' AND active = 1"
    ).fetchall()
    assert [r["mac_address"] for r in active] == ["aa:bb:cc:00:00:01"]


def test_parse_ignores_ipv6_neighbours():
    """internal #96: an IPv6 neighbour must never be recorded as ipv4_address."""
    out = (
        "fe80::1c2b:3aff:fe4d:5e6f dev eth0 lladdr aa:bb:cc:00:00:01 REACHABLE\n"
        "192.168.1.21 dev eth0 lladdr aa:bb:cc:00:00:01 REACHABLE\n"
    )
    assert discovery.parse_ip_neigh_output(out) == [("192.168.1.21", "aa:bb:cc:00:00:01", "REACHABLE")]


def test_parse_with_lan_iface_skips_other_interfaces():
    """A neighbour on a Docker bridge is a container, not a household
    device; recording it made every docker build step an unauthenticated
    "device" whose traffic the containment chain dropped (found live on
    the smoke-test VM, 2026-09-27)."""
    output = SAMPLE_OUTPUT + "172.17.0.2 dev docker0 lladdr 02:42:ac:11:00:02 REACHABLE\n"
    ips = [ip for ip, _, _ in discovery.parse_ip_neigh_output(output, lan_iface="enp1s0")]
    assert "172.17.0.2" not in ips
    assert "192.168.1.21" in ips
    # No interface given: no filtering (unchanged behavior).
    assert "172.17.0.2" in [ip for ip, _, _ in discovery.parse_ip_neigh_output(output)]


# ---- internal #189: one MAC seen at two REACHABLE addresses -------------------------------

TABLET = "aa:bb:cc:00:00:07"
TWO_ADDRESSES = (
    "192.168.1.47 dev enp1s0 lladdr aa:bb:cc:00:00:07 REACHABLE\n"
    "192.168.1.49 dev enp1s0 lladdr aa:bb:cc:00:00:07 REACHABLE\n"
)
# the real format: "used a/b/c" = seconds since used / confirmed / updated
STATS = (
    "192.168.1.47 dev enp1s0 lladdr aa:bb:cc:00:00:07  ref 1 used 90/{old}/80probes 1 REACHABLE\n"
    "192.168.1.49 dev enp1s0 lladdr aa:bb:cc:00:00:07  ref 1 used 861/{new}/856probes 1 REACHABLE\n"
)


def _active_ip(conn):
    rows = conn.execute("SELECT ipv4_address FROM device_bindings WHERE mac_address = ? AND active = 1", (TABLET,)).fetchall()
    return [r["ipv4_address"] for r in rows]


def _moved_events(conn):
    return conn.execute("SELECT COUNT(*) AS c FROM system_events WHERE message LIKE '%moved from%'").fetchone()["c"]


def test_parse_confirmed_ages_reads_the_second_used_field():
    ages = discovery.parse_confirmed_ages(STATS.format(old=28, new=7))
    assert ages == {"192.168.1.47": 28, "192.168.1.49": 7}
    assert discovery.parse_confirmed_ages("garbage" + chr(10)) == {}


def test_two_confirmed_addresses_keep_only_the_freshest():
    entries = discovery.parse_ip_neigh_output(TWO_ADDRESSES)
    kept = discovery.keep_one_confirmed_ip_per_mac(entries, {TABLET: "192.168.1.47"}, {"192.168.1.47": 28, "192.168.1.49": 7})
    assert [e[0] for e in kept] == ["192.168.1.49"]


def test_the_bound_address_wins_a_near_tie():
    entries = discovery.parse_ip_neigh_output(TWO_ADDRESSES)
    ages = {"192.168.1.47": 6, "192.168.1.49": 3}
    kept = discovery.keep_one_confirmed_ip_per_mac(entries, {TABLET: "192.168.1.47"}, ages)
    assert [e[0] for e in kept] == ["192.168.1.47"]


def test_without_ages_the_bound_address_stays_or_the_first_is_used():
    entries = discovery.parse_ip_neigh_output(TWO_ADDRESSES)
    assert [e[0] for e in discovery.keep_one_confirmed_ip_per_mac(entries, {TABLET: "192.168.1.49"}, {})] == ["192.168.1.49"]
    assert [e[0] for e in discovery.keep_one_confirmed_ip_per_mac(entries, {}, {})] == ["192.168.1.47"]


def test_other_macs_and_unconfirmed_entries_are_untouched():
    out = TWO_ADDRESSES + "192.168.1.50 dev enp1s0 lladdr aa:bb:cc:00:00:09 REACHABLE" + chr(10) + "192.168.1.51 dev enp1s0 lladdr aa:bb:cc:00:00:07 STALE" + chr(10)
    entries = discovery.parse_ip_neigh_output(out)
    kept = discovery.keep_one_confirmed_ip_per_mac(entries, {}, {"192.168.1.47": 1, "192.168.1.49": 9})
    assert sorted(e[0] for e in kept) == ["192.168.1.47", "192.168.1.50", "192.168.1.51"]


def test_snapshot_does_not_swing_the_binding_between_two_addresses(conn, monkeypatch):
    """Production 2026-10-09 12:51 UTC: both addresses REACHABLE for one tablet, and every pass logged
    '.49 -> .47' then '.47 -> .49'. The binding must stay where the device is and log nothing."""
    import identity
    identity.record_binding(conn, TABLET, "192.168.1.49", source="rtnetlink")
    monkeypatch.setattr(discovery, "run_ip_neigh_show", lambda: TWO_ADDRESSES)
    monkeypatch.setattr(discovery, "run_ip_neigh_show_stats", lambda: STATS.format(old=28, new=7))
    before = _moved_events(conn)

    for _ in range(4):
        discovery.snapshot_once(conn)

    assert _active_ip(conn) == ["192.168.1.49"]
    assert _moved_events(conn) == before


def test_snapshot_still_follows_a_real_move_to_the_fresher_address(conn, monkeypatch):
    import identity
    identity.record_binding(conn, TABLET, "192.168.1.47", source="rtnetlink")
    monkeypatch.setattr(discovery, "run_ip_neigh_show", lambda: TWO_ADDRESSES)
    monkeypatch.setattr(discovery, "run_ip_neigh_show_stats", lambda: STATS.format(old=40, new=2))

    discovery.snapshot_once(conn)

    assert _active_ip(conn) == ["192.168.1.49"]


def test_snapshot_survives_the_stats_command_failing(conn, monkeypatch):
    import identity, subprocess
    identity.record_binding(conn, TABLET, "192.168.1.49", source="rtnetlink")
    monkeypatch.setattr(discovery, "run_ip_neigh_show", lambda: TWO_ADDRESSES)

    def boom():
        raise subprocess.CalledProcessError(1, "ip")
    monkeypatch.setattr(discovery, "run_ip_neigh_show_stats", boom)

    discovery.snapshot_once(conn)

    assert _active_ip(conn) == ["192.168.1.49"]

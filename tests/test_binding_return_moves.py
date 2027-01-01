"""A device's old address can answer ARP long after the device left it. Each answer used to swing the
binding back, taking the real address out of a bedtime quarantine and rewriting the DNS rules. A move
back to an address the device held before is now held and verified first."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

import address_probe
import identity
import move_verifier
from policy_state import compute_desired_policy, write_desired_policy

MAC = "aa:bb:cc:dd:ee:20"
OTHER_MAC = "aa:bb:cc:dd:ee:21"
LEFT_IP = "192.168.1.200"
CURRENT_IP = "192.168.1.201"
NEVER_HELD_IP = "192.168.1.202"
T0 = datetime(2026, 10, 31, 5, 0, 0, tzinfo=timezone.utc)
AFTER_SETTLE = T0 + timedelta(seconds=move_verifier.SETTLE_SECONDS + 1)
AFTER_ANSWER = AFTER_SETTLE + timedelta(seconds=move_verifier.ANSWER_SECONDS + 1)


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeProbe:
    def __init__(self, confirmed=(), echoing=()):
        self._confirmed = set(confirmed)
        self._echoing = set(echoing)

    def confirmed_now(self, ip, mac):
        return ip in self._confirmed

    def still_known(self, ip, mac):
        return ip in self._confirmed

    def answers_echo(self, ip):
        return ip in self._echoing


def _bind(conn, ip, at, mac=MAC, confirmed=True):
    identity.record_binding(conn, mac, ip, source="rtnetlink", seen_at=_iso(at), confirmed=confirmed)


def _active_ips(conn, mac=MAC):
    return [row[0] for row in conn.execute(
        "SELECT ipv4_address FROM device_bindings WHERE mac_address = ? AND active = 1", (mac,))]


def _device_that_moved(conn):
    """Bound at LEFT_IP, then genuinely moved to CURRENT_IP an hour before T0."""
    _bind(conn, LEFT_IP, T0 - timedelta(hours=2))
    _bind(conn, CURRENT_IP, T0 - timedelta(hours=1))
    assert _active_ips(conn) == [CURRENT_IP]


def _verify(conn, probe):
    move_verifier.check_once(conn, now=AFTER_SETTLE, nudge=lambda ip: None, probe=probe)
    move_verifier.check_once(conn, now=AFTER_ANSWER, nudge=lambda ip: None, probe=probe)


def test_a_confirmed_sighting_at_an_address_the_device_left_does_not_move_the_binding(conn):
    _device_that_moved(conn)

    _bind(conn, LEFT_IP, T0)

    assert _active_ips(conn) == [CURRENT_IP]
    check = conn.execute("SELECT old_ipv4, new_ipv4 FROM binding_move_checks").fetchone()
    assert (check["old_ipv4"], check["new_ipv4"]) == (CURRENT_IP, LEFT_IP)


def test_a_move_to_an_address_the_device_never_held_applies_at_once(conn):
    _device_that_moved(conn)

    _bind(conn, NEVER_HELD_IP, T0)

    assert _active_ips(conn) == [NEVER_HELD_IP]
    assert conn.execute("SELECT COUNT(*) FROM binding_move_checks").fetchone()[0] == 0


def test_an_old_address_answering_arp_only_leaves_the_device_where_it_is(conn):
    _device_that_moved(conn)
    _bind(conn, LEFT_IP, T0)

    _verify(conn, FakeProbe(confirmed={CURRENT_IP}, echoing={CURRENT_IP}))

    assert _active_ips(conn) == [CURRENT_IP]
    assert conn.execute("SELECT COUNT(*) FROM binding_move_checks").fetchone()[0] == 0
    event = conn.execute("SELECT payload_json FROM network_events WHERE event_type = 'move_dismissed'").fetchone()
    assert json.loads(event["payload_json"]) == {"new_ipv4_address": LEFT_IP}


def test_a_kept_binding_is_no_spoofing_alarm_for_an_ordinary_device(conn):
    _device_that_moved(conn)
    _bind(conn, LEFT_IP, T0)

    _verify(conn, FakeProbe(confirmed={CURRENT_IP}, echoing={CURRENT_IP}))

    assert conn.execute("SELECT COUNT(*) FROM spoof_quarantine").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM system_events WHERE source = 'mac_spoof'").fetchone()[0] == 0


def test_a_current_address_that_stopped_answering_lets_the_device_go_back(conn):
    _device_that_moved(conn)
    _bind(conn, LEFT_IP, T0)

    _verify(conn, FakeProbe())

    assert _active_ips(conn) == [LEFT_IP]


def test_arp_on_both_with_only_the_new_address_answering_echo_moves_the_device(conn):
    """The binding sits on the address that answers only ARP: the device's real address must not stay
    outside every policy set until that stops."""
    _device_that_moved(conn)
    _bind(conn, LEFT_IP, T0)

    _verify(conn, FakeProbe(confirmed={CURRENT_IP, LEFT_IP}, echoing={LEFT_IP}))

    assert _active_ips(conn) == [LEFT_IP]


@pytest.mark.parametrize("echoing", [set(), {LEFT_IP, CURRENT_IP}])
def test_arp_on_both_with_echo_not_telling_them_apart_keeps_the_binding(conn, echoing):
    _device_that_moved(conn)
    _bind(conn, LEFT_IP, T0)

    _verify(conn, FakeProbe(confirmed={CURRENT_IP, LEFT_IP}, echoing=echoing))

    assert _active_ips(conn) == [CURRENT_IP]


def test_a_current_entry_still_reachable_counts_as_answering_without_a_new_sighting(conn):
    """A nudge sends no ARP for a REACHABLE entry, so no sighting comes after it."""
    _device_that_moved(conn)
    _bind(conn, LEFT_IP, T0)

    _verify(conn, FakeProbe(confirmed={CURRENT_IP}))

    assert _active_ips(conn) == [CURRENT_IP]


def test_an_unreadable_neighbour_table_decides_nothing_and_keeps_the_check(conn):
    class BrokenProbe(FakeProbe):
        def confirmed_now(self, ip, mac):
            raise OSError("ip: command failed")

    _device_that_moved(conn)
    _bind(conn, LEFT_IP, T0)
    move_verifier.check_once(conn, now=AFTER_SETTLE, nudge=lambda ip: None, probe=FakeProbe())

    with pytest.raises(OSError):
        move_verifier.check_once(conn, now=AFTER_ANSWER, nudge=lambda ip: None, probe=BrokenProbe())

    assert _active_ips(conn) == [CURRENT_IP]
    assert conn.execute("SELECT COUNT(*) FROM binding_move_checks").fetchone()[0] == 1


def test_a_lockout_stays_on_the_real_address_through_old_address_answers(conn):
    """No sets change and no stored policy is rewritten, so the DNS App's quarantine rules, read
    from that policy, have nothing to follow."""
    _device_that_moved(conn)
    conn.execute("UPDATE devices SET quarantined_at = ? WHERE mac_address = ?", (_iso(T0), MAC))
    policy_before = compute_desired_policy(conn, now=T0)
    write_desired_policy(conn, policy_before)
    stored_before = conn.execute("SELECT desired_policy_json FROM interception_runtime").fetchone()[0]

    for sweep in range(3):
        at = T0 + timedelta(minutes=10 * sweep)
        _bind(conn, LEFT_IP, at)
        policy = compute_desired_policy(conn, now=at)
        assert CURRENT_IP in policy["quarantine"]
        assert LEFT_IP not in policy["quarantine"]
        write_desired_policy(conn, policy)
        probe = FakeProbe(confirmed={CURRENT_IP}, echoing={CURRENT_IP})
        move_verifier.check_once(conn, now=at + timedelta(seconds=61), nudge=lambda ip: None, probe=probe)
        move_verifier.check_once(conn, now=at + timedelta(seconds=72), nudge=lambda ip: None, probe=probe)
        assert _active_ips(conn) == [CURRENT_IP]

    assert conn.execute("SELECT desired_policy_json FROM interception_runtime").fetchone()[0] == stored_before


def test_an_ignored_device_answering_on_both_addresses_is_still_treated_as_a_mac_copy(conn):
    _device_that_moved(conn)
    conn.execute("UPDATE devices SET ignored = 1 WHERE mac_address = ?", (MAC,))
    _bind(conn, LEFT_IP, T0)

    _verify(conn, FakeProbe(confirmed={CURRENT_IP}, echoing={LEFT_IP}))

    assert _active_ips(conn) == [CURRENT_IP]
    assert conn.execute("SELECT ipv4_address FROM spoof_quarantine").fetchone()[0] == LEFT_IP


def test_a_held_return_for_a_binding_with_no_device_row_still_resolves(conn):
    """A deleted device's binding keeps device_id NULL and must not break the check."""
    _device_that_moved(conn)
    conn.execute("DELETE FROM devices WHERE mac_address = ?", (MAC,))
    _bind(conn, LEFT_IP, T0)

    _verify(conn, FakeProbe(confirmed={CURRENT_IP}, echoing={CURRENT_IP}))

    assert _active_ips(conn) == [CURRENT_IP]
    assert conn.execute("SELECT COUNT(*) FROM binding_move_checks").fetchone()[0] == 0


def test_an_old_address_another_device_now_holds_stays_with_that_device(conn):
    _device_that_moved(conn)
    _bind(conn, LEFT_IP, T0 - timedelta(minutes=30), mac=OTHER_MAC)
    _bind(conn, LEFT_IP, T0)

    _verify(conn, FakeProbe(confirmed={CURRENT_IP}, echoing={CURRENT_IP, LEFT_IP}))

    assert _active_ips(conn) == [CURRENT_IP]
    assert _active_ips(conn, OTHER_MAC) == [LEFT_IP]


def test_a_move_applied_while_a_return_is_held_cancels_the_held_return(conn):
    _device_that_moved(conn)
    _bind(conn, LEFT_IP, T0)

    _bind(conn, NEVER_HELD_IP, T0 + timedelta(seconds=30))

    assert conn.execute("SELECT COUNT(*) FROM binding_move_checks").fetchone()[0] == 0
    _verify(conn, FakeProbe())
    assert _active_ips(conn) == [NEVER_HELD_IP]


def test_an_echo_from_an_address_another_device_holds_does_not_move_this_device(conn):
    """The device is asleep and misses its echo; the old lease now belongs to another device."""
    _device_that_moved(conn)
    _bind(conn, LEFT_IP, T0 - timedelta(minutes=30), mac=OTHER_MAC)
    _bind(conn, LEFT_IP, T0)

    _verify(conn, FakeProbe(confirmed={CURRENT_IP}, echoing={LEFT_IP}))

    assert _active_ips(conn) == [CURRENT_IP]
    assert _active_ips(conn, OTHER_MAC) == [LEFT_IP]


def test_a_hold_for_another_address_written_during_the_echoes_survives_the_verdict(conn):
    class ProbeWithANewerHold(FakeProbe):
        def answers_echo(self, ip):
            conn.execute("UPDATE binding_move_checks SET new_ipv4 = ?, nudged_at = NULL", (NEVER_HELD_IP,))
            return super().answers_echo(ip)

    _device_that_moved(conn)
    _bind(conn, LEFT_IP, T0)

    _verify(conn, ProbeWithANewerHold(confirmed={CURRENT_IP}))

    assert _active_ips(conn) == [CURRENT_IP]
    held = conn.execute("SELECT new_ipv4, nudged_at FROM binding_move_checks").fetchone()
    assert (held["new_ipv4"], held["nudged_at"]) == (NEVER_HELD_IP, None)


def test_an_unconfirmed_sighting_of_an_old_address_holds_nothing(conn):
    _device_that_moved(conn)

    _bind(conn, LEFT_IP, T0, confirmed=False)

    assert conn.execute("SELECT COUNT(*) FROM binding_move_checks").fetchone()[0] == 0


class FakeSocket:
    def __init__(self, reply=None, error=None):
        self._reply = reply
        self._error = error

    def __enter__(self):
        if self._error:
            raise self._error
        return self

    def __exit__(self, *exc):
        return False

    def sendto(self, data, address):
        self.sent = (data, address)

    def recv(self, size):
        return self._reply


def _echo_probe(monkeypatch, sock, ready=True):
    monkeypatch.setattr(address_probe.socket, "socket", lambda *args: sock)
    monkeypatch.setattr(address_probe.select, "select", lambda r, w, x, t: ([sock] if ready else [], [], []))
    return address_probe.AddressProbe()


def test_an_echo_reply_counts_as_an_answer(monkeypatch):
    probe = _echo_probe(monkeypatch, FakeSocket(reply=bytes(8)))
    assert probe.answers_echo(CURRENT_IP) is True


def test_silence_is_not_an_answer(monkeypatch):
    probe = _echo_probe(monkeypatch, FakeSocket(reply=bytes(8)), ready=False)
    assert probe.answers_echo(CURRENT_IP) is False


def test_a_host_refusing_the_socket_is_not_an_answer(monkeypatch):
    probe = _echo_probe(monkeypatch, FakeSocket(error=PermissionError("ping_group_range")))
    assert probe.answers_echo(CURRENT_IP) is False


def test_only_a_confirmed_entry_at_that_mac_counts_as_confirmed_now(monkeypatch):
    table = (
        f"{CURRENT_IP} dev eth0 lladdr {MAC} REACHABLE\n"
        f"{LEFT_IP} dev eth0 lladdr {MAC} STALE\n"
        f"{NEVER_HELD_IP} dev eth0 lladdr {OTHER_MAC} REACHABLE\n"
    )
    monkeypatch.setattr(address_probe.discovery, "run_ip_neigh_show", lambda: table)
    probe = address_probe.AddressProbe()

    assert probe.confirmed_now(CURRENT_IP, MAC) is True
    assert probe.confirmed_now(LEFT_IP, MAC) is False
    assert probe.confirmed_now(NEVER_HELD_IP, MAC) is False


def test_any_state_but_failed_at_that_mac_is_still_known(monkeypatch):
    table = (
        f"{CURRENT_IP} dev eth0 lladdr {MAC} STALE\n"
        f"{LEFT_IP} dev eth0 FAILED\n"
        f"{NEVER_HELD_IP} dev eth0 lladdr {OTHER_MAC} REACHABLE\n"
    )
    monkeypatch.setattr(address_probe.discovery, "run_ip_neigh_show", lambda: table)
    probe = address_probe.AddressProbe()

    assert probe.still_known(CURRENT_IP, MAC) is True
    assert probe.still_known(LEFT_IP, MAC) is False
    assert probe.still_known(NEVER_HELD_IP, MAC) is False


def test_a_probe_needs_a_positive_timeout():
    with pytest.raises(ValueError):
        address_probe.AddressProbe(echo_timeout_seconds=0)

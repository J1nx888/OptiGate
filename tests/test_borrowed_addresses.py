"""internal #823: a computer that takes an address it once had, now bound to a device that is switched off,
kept that device's rules there, even while the computer itself was paused."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import identity
import move_verifier
from policy_state import compute_desired_policy

COMPUTER = "aa:bb:cc:dd:ee:30"
TELEVISION = "aa:bb:cc:dd:ee:31"
OWN_IP = "192.168.1.200"
BORROWED_IP = "192.168.1.201"
SECOND_BORROWED_IP = "192.168.1.202"
T0 = datetime(2026, 12, 27, 20, 0, 0, tzinfo=timezone.utc)


class FakeProbe:
    def __init__(self, confirmed=(), echoing=()):
        self._confirmed = set(confirmed)
        self._echoing = set(echoing)

    def confirmed_now(self, ip, mac):
        return (ip, mac) in self._confirmed

    def still_known(self, ip, mac):
        return self.confirmed_now(ip, mac)

    def answers_echo(self, ip):
        return ip in self._echoing


BOTH_IN_USE = FakeProbe(confirmed={(OWN_IP, COMPUTER), (BORROWED_IP, COMPUTER), (SECOND_BORROWED_IP, COMPUTER)})


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _seen(conn, mac, ip, at, confirmed=True):
    identity.record_binding(conn, mac, ip, source="rtnetlink", seen_at=_iso(at), confirmed=confirmed)


def _check(conn, held_at, probe=BOTH_IN_USE):
    """Both steps of one check of a move held at `held_at`. Returns when it ended."""
    nudged = held_at + timedelta(seconds=move_verifier.SETTLE_SECONDS + 1)
    judged = nudged + timedelta(seconds=move_verifier.ANSWER_SECONDS + 1)
    move_verifier.check_once(conn, now=nudged, nudge=lambda ip: None, probe=probe)
    move_verifier.check_once(conn, now=judged, nudge=lambda ip: None, probe=probe)
    return judged


def _household(conn):
    """The computer once held BORROWED_IP; now the unfiltered television does, and is switched off."""
    _seen(conn, COMPUTER, BORROWED_IP, T0 - timedelta(days=3))
    _seen(conn, COMPUTER, OWN_IP, T0 - timedelta(days=2))
    _seen(conn, TELEVISION, BORROWED_IP, T0 - timedelta(days=1))
    conn.execute("UPDATE devices SET is_authenticated = 1, quarantined_at = ?, label = 'Ava laptop' "
                 "WHERE mac_address = ?", (_iso(T0), COMPUTER))
    conn.execute("UPDATE devices SET ignored = 1, label = 'Television' WHERE mac_address = ?", (TELEVISION,))
    conn.commit()


def _borrow(conn):
    _household(conn)
    _seen(conn, COMPUTER, BORROWED_IP, T0)
    return _check(conn, T0)


def _active_ips(conn, mac):
    return [row[0] for row in conn.execute(
        "SELECT ipv4_address FROM device_bindings WHERE mac_address = ? AND active = 1", (mac,))]


def _quarantined(conn):
    return [row[0] for row in conn.execute("SELECT ipv4_address FROM spoof_quarantine ORDER BY 1")]


def _alerts(conn):
    return [row[0] for row in conn.execute("SELECT message FROM system_events WHERE source = 'mac_spoof'")]


def test_a_borrowed_address_loses_the_other_devices_rules(conn):
    _borrow(conn)

    policy = compute_desired_policy(conn, now=T0)

    assert BORROWED_IP in policy["quarantine"]
    assert all(BORROWED_IP not in ips for name, ips in policy.items() if name != "quarantine")
    assert _active_ips(conn, COMPUTER) == [OWN_IP]
    assert _active_ips(conn, TELEVISION) == []


def test_the_parent_is_told_once_who_took_whose_address(conn):
    judged = _borrow(conn)
    _seen(conn, COMPUTER, BORROWED_IP, judged)
    _check(conn, judged)

    (message,) = _alerts(conn)
    assert "Ava laptop" in message and "Television" in message and BORROWED_IP in message


def test_the_address_goes_back_to_its_device_as_soon_as_that_is_confirmed(conn):
    judged = _borrow(conn)

    _seen(conn, TELEVISION, BORROWED_IP, judged + timedelta(seconds=5), confirmed=False)
    assert _quarantined(conn) == [BORROWED_IP]
    _seen(conn, TELEVISION, BORROWED_IP, judged + timedelta(seconds=10))

    assert _quarantined(conn) == []
    assert _active_ips(conn, TELEVISION) == [BORROWED_IP]
    assert BORROWED_IP in compute_desired_policy(conn, now=T0)["bypass"]


def test_a_returned_device_only_heard_from_is_asked_to_confirm(conn):
    judged = _borrow(conn)
    nudged = []

    move_verifier.check_once(conn, now=judged, nudge=nudged.append, probe=BOTH_IN_USE)
    assert nudged == []
    _seen(conn, TELEVISION, BORROWED_IP, judged, confirmed=False)
    move_verifier.check_once(conn, now=judged, nudge=nudged.append, probe=BOTH_IN_USE)

    assert nudged == [BORROWED_IP]


def test_a_computer_that_really_moved_there_later_is_let_back(conn):
    judged = _borrow(conn)

    _seen(conn, COMPUTER, BORROWED_IP, judged)
    _check(conn, judged, FakeProbe(confirmed={(BORROWED_IP, COMPUTER)}))

    assert _quarantined(conn) == []
    assert _active_ips(conn, COMPUTER) == [BORROWED_IP]


def test_repeated_checks_of_a_caught_address_keep_it_and_record_no_more_events(conn):
    judged = _borrow(conn)
    events = conn.execute("SELECT COUNT(*) FROM network_events").fetchone()[0]

    for _ in range(3):
        _seen(conn, COMPUTER, BORROWED_IP, judged)
        judged = _check(conn, judged)

    assert _quarantined(conn) == [BORROWED_IP]
    assert conn.execute("SELECT COUNT(*) FROM network_events").fetchone()[0] == events


def test_a_device_confirmed_at_its_address_meanwhile_keeps_it(conn):
    _household(conn)
    _seen(conn, COMPUTER, BORROWED_IP, T0)
    _seen(conn, TELEVISION, BORROWED_IP, T0 + timedelta(seconds=30))

    _check(conn, T0)

    assert _quarantined(conn) == []
    assert _active_ips(conn, TELEVISION) == [BORROWED_IP]


def test_an_address_the_computer_no_longer_answers_at_stays_with_its_device(conn):
    _household(conn)
    _seen(conn, COMPUTER, BORROWED_IP, T0)

    _check(conn, T0, FakeProbe(confirmed={(OWN_IP, COMPUTER)}))

    assert _quarantined(conn) == []
    assert _active_ips(conn, TELEVISION) == [BORROWED_IP]
    payload = conn.execute("SELECT payload_json FROM network_events WHERE event_type = 'move_dismissed'").fetchone()
    assert json.loads(payload[0]) == {"new_ipv4_address": BORROWED_IP}


def test_two_borrowed_addresses_seen_in_turn_are_both_caught(conn):
    _seen(conn, COMPUTER, SECOND_BORROWED_IP, T0 - timedelta(days=4))
    _household(conn)
    _seen(conn, "aa:bb:cc:dd:ee:32", SECOND_BORROWED_IP, T0 - timedelta(days=1))

    at = T0
    for _ in range(3):
        for step in range(8):
            _seen(conn, COMPUTER, BORROWED_IP, at + timedelta(seconds=10 * step))
            _seen(conn, COMPUTER, SECOND_BORROWED_IP, at + timedelta(seconds=10 * step + 5))
            move_verifier.check_once(conn, now=at + timedelta(seconds=10 * step + 6), nudge=lambda ip: None,
                                     probe=BOTH_IN_USE)
        at += timedelta(seconds=80)

    assert _quarantined(conn) == [BORROWED_IP, SECOND_BORROWED_IP]


def test_clearing_a_caught_address_gives_nobody_its_rules(conn):
    _borrow(conn)

    conn.execute("DELETE FROM spoof_quarantine")

    assert all(BORROWED_IP not in ips for ips in compute_desired_policy(conn, now=T0).values())

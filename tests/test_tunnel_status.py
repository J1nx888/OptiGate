"""Protection away from home, slice 4 (internal #214, the internal design notes):
each peer's status from its heartbeat, and the parents' alerts
(controller/tunnel_status.py)."""
from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone

import db
import tunnel
from ntfy_sender import NtfyError
from tunnel_status import BACK, CONNECTED, NEEDS_ATTENTION, NOT_SEEN, PENDING, VPN_OFF, PeerStatus, TunnelStatus

_NOW = datetime(2026, 11, 3, 12, 0, tzinfo=timezone.utc)


class _Sender:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.sent = []
        self.clicks = []

    def send(self, message: str, click: str = "") -> None:
        if self.fail:
            raise NtfyError("ntfy alert not delivered: timed out")
        self.sent.append(message)
        self.clicks.append(click)


def _ago(**delta) -> str:
    return PeerStatus.stamp(_NOW - timedelta(**delta))


def _peer(conn, n=1) -> int:
    db.set_setting(conn, tunnel.ENABLED_SETTING, "1")
    device_id = conn.execute(
        "INSERT INTO devices (mac_address, is_authenticated, created_at) VALUES (?, 1, ?)",
        (f"aa:bb:cc:dd:ee:{n:02x}", db.now_iso()),
    ).lastrowid
    tunnel.create_peer(conn, device_id, base64.b64encode(bytes([n]) * 32).decode())
    return device_id


def _heartbeat(conn, device_id, handshake=None, received=None) -> None:
    conn.execute(
        "UPDATE tunnel_peers SET last_handshake_at = ?, rx_changed_at = ? WHERE device_id = ?",
        (handshake, received, device_id),
    )


def _at_home(conn, device_id, seen, confirmed=True) -> None:
    conn.execute(
        "INSERT INTO device_bindings "
        "(device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, last_confirmed_at, source) "
        "VALUES (?, 'aa:bb:cc:dd:ee:01', '192.168.1.200', ?, ?, ?, 'rtnetlink')",
        (device_id, seen, seen, seen if confirmed else None),
    )


def _status(conn, device_id) -> str:
    return conn.execute("SELECT status FROM tunnel_peers WHERE device_id = ?", (device_id,)).fetchone()["status"]


def _sync(conn, sender, now=_NOW) -> None:
    TunnelStatus(lambda _conn: sender).sync(conn, now)


def test_a_peer_that_never_connected_is_pending_and_sends_nothing(conn):
    device_id = _peer(conn)
    sender = _Sender()

    _sync(conn, sender)

    assert _status(conn, device_id) == PENDING
    assert sender.sent == []


def test_a_recent_handshake_or_growing_bytes_is_connected(conn):
    by_handshake = _peer(conn, 1)
    by_bytes = _peer(conn, 2)
    _heartbeat(conn, by_handshake, handshake=_ago(minutes=2, seconds=59))
    _heartbeat(conn, by_bytes, handshake=_ago(minutes=10), received=_ago(seconds=59))

    _sync(conn, _Sender())

    assert _status(conn, by_handshake) == CONNECTED
    assert _status(conn, by_bytes) == CONNECTED


def test_no_handshake_for_the_not_seen_time_is_not_seen_and_alerts_once(conn):
    device_id = _peer(conn)
    _heartbeat(conn, device_id, handshake=_ago(minutes=15))
    sender = _Sender()

    _sync(conn, sender)
    _sync(conn, sender, _NOW + timedelta(seconds=30))

    assert _status(conn, device_id) == NOT_SEEN
    assert sender.sent == [NEEDS_ATTENTION]


def test_an_alert_opens_the_away_from_home_page_on_the_dashboards_port(conn):
    device_id = _peer(conn)
    _heartbeat(conn, device_id, handshake=_ago(minutes=16))
    sender = _Sender()

    TunnelStatus(lambda _conn: sender, dashboard_url="http://192.168.1.200:9000").sync(conn, _NOW)

    assert sender.clicks == ["https://optigate.home:9000/app/integrations/away-from-home"]


def test_between_the_thresholds_the_status_is_kept(conn):
    device_id = _peer(conn)
    _heartbeat(conn, device_id, handshake=_ago(minutes=2))
    _sync(conn, _Sender())

    _sync(conn, _Sender(), _NOW + timedelta(minutes=5))

    assert _status(conn, device_id) == CONNECTED


def test_the_not_seen_time_is_a_setting(conn):
    device_id = _peer(conn)
    db.set_setting(conn, tunnel.NOT_SEEN_SETTING, "30")
    _heartbeat(conn, device_id, handshake=_ago(minutes=20))
    conn.execute("UPDATE tunnel_peers SET status = 'connected' WHERE device_id = ?", (device_id,))

    _sync(conn, _Sender())

    assert _status(conn, device_id) == CONNECTED


def test_at_home_with_the_tunnel_off_is_vpn_off_without_an_alert(conn):
    device_id = _peer(conn)
    _heartbeat(conn, device_id, handshake=_ago(minutes=20))
    _at_home(conn, device_id, _ago(minutes=4))
    sender = _Sender()

    _sync(conn, sender)

    assert _status(conn, device_id) == VPN_OFF
    assert sender.sent == []


def test_an_idle_phone_at_home_stays_connected_for_ten_minutes(conn):
    device_id = _peer(conn)
    _heartbeat(conn, device_id, handshake=_ago(minutes=2))
    _at_home(conn, device_id, _ago(minutes=1))
    _sync(conn, _Sender())

    _heartbeat(conn, device_id, handshake=_ago(minutes=9, seconds=59))
    _sync(conn, _Sender())

    assert _status(conn, device_id) == CONNECTED


def _asleep_at_home(conn, device_id, quiet) -> None:
    """Last checked in from the home network, `quiet` ago, and not seen on
    it since: a phone asleep at home sends nothing."""
    db.set_setting(conn, "local_network", "192.168.1.0/24")
    conn.execute("UPDATE tunnel_peers SET last_endpoint = '192.168.1.200' WHERE device_id = ?", (device_id,))
    _heartbeat(conn, device_id, handshake=_ago(**quiet))


def test_a_phone_asleep_at_home_is_vpn_off_without_an_alert(conn):
    device_id = _peer(conn)
    _asleep_at_home(conn, device_id, {"minutes": 59})
    sender = _Sender()

    _sync(conn, sender)

    assert _status(conn, device_id) == VPN_OFF
    assert sender.sent == []


def test_a_phone_last_seen_at_home_alerts_after_the_asleep_time(conn):
    device_id = _peer(conn)
    _asleep_at_home(conn, device_id, {"minutes": 61})
    sender = _Sender()

    _sync(conn, sender)

    assert _status(conn, device_id) == NOT_SEEN
    assert sender.sent == [NEEDS_ATTENTION]


def test_the_asleep_time_is_a_setting(conn):
    device_id = _peer(conn)
    db.set_setting(conn, tunnel.ASLEEP_SETTING, "120")
    _asleep_at_home(conn, device_id, {"minutes": 90})

    _sync(conn, _Sender())

    assert _status(conn, device_id) == VPN_OFF


def test_a_phone_last_seen_away_alerts_after_the_not_seen_time(conn):
    device_id = _peer(conn)
    db.set_setting(conn, "local_network", "192.168.1.0/24")
    conn.execute("UPDATE tunnel_peers SET last_endpoint = '198.51.100.7' WHERE device_id = ?", (device_id,))
    _heartbeat(conn, device_id, handshake=_ago(minutes=16))
    sender = _Sender()

    _sync(conn, sender)

    assert sender.sent == [NEEDS_ATTENTION]


def test_a_peer_back_after_an_alert_sends_one_back_alert(conn):
    device_id = _peer(conn)
    _heartbeat(conn, device_id, handshake=_ago(minutes=20))
    sender = _Sender()
    _sync(conn, sender)

    _heartbeat(conn, device_id, handshake=_ago(seconds=10))
    _sync(conn, sender, _NOW + timedelta(seconds=30))
    _sync(conn, sender, _NOW + timedelta(seconds=60))

    assert _status(conn, device_id) == CONNECTED
    assert sender.sent == [NEEDS_ATTENTION, BACK]


def test_an_acknowledgement_lasts_until_the_peer_is_connected_again(conn):
    device_id = _peer(conn)
    _heartbeat(conn, device_id, handshake=_ago(minutes=20))
    sender = _Sender()
    _sync(conn, sender)
    assert tunnel.acknowledge(conn, device_id)
    assert tunnel.not_seen_devices(conn) == []

    _asleep_at_home(conn, device_id, {"minutes": 59})
    _sync(conn, sender, _NOW + timedelta(seconds=30))
    assert _status(conn, device_id) == VPN_OFF
    _heartbeat(conn, device_id, handshake=_ago(minutes=61))
    _sync(conn, sender, _NOW + timedelta(seconds=60))
    assert _status(conn, device_id) == NOT_SEEN
    assert tunnel.not_seen_devices(conn) == []

    _heartbeat(conn, device_id, handshake=_ago(seconds=10))
    _sync(conn, sender, _NOW + timedelta(seconds=90))
    conn.execute("UPDATE tunnel_peers SET last_endpoint = '203.0.113.7' WHERE device_id = ?", (device_id,))
    _heartbeat(conn, device_id, handshake=_ago(minutes=20))
    _sync(conn, sender, _NOW + timedelta(minutes=20))

    assert _status(conn, device_id) == NOT_SEEN
    assert [d["device_id"] for d in tunnel.not_seen_devices(conn)] == [device_id]


def test_only_a_not_seen_peer_can_be_acknowledged(conn):
    device_id = _peer(conn)

    assert not tunnel.acknowledge(conn, device_id)
    assert not tunnel.acknowledge(conn, device_id + 1)


def test_several_peers_going_unseen_together_send_one_message(conn):
    for n in (1, 2):
        _heartbeat(conn, _peer(conn, n), handshake=_ago(hours=1))
    sender = _Sender()

    _sync(conn, sender)

    assert sender.sent == [NEEDS_ATTENTION]


def test_a_failed_send_still_updates_the_status_and_is_tried_again(conn):
    device_id = _peer(conn)
    _heartbeat(conn, device_id, handshake=_ago(minutes=20))

    _sync(conn, _Sender(fail=True))

    assert _status(conn, device_id) == NOT_SEEN
    assert conn.execute("SELECT 1 FROM system_events WHERE source = 'tunnel_alerts'").fetchone()
    sender = _Sender()
    _sync(conn, sender, _NOW + timedelta(seconds=30))
    assert sender.sent == [NEEDS_ATTENTION]


def _history(conn, device_id):
    return [
        tuple(row)
        for row in conn.execute(
            "SELECT status, at_home, last_handshake_at, changed_at FROM tunnel_status_history "
            "WHERE device_id = ? ORDER BY id",
            (device_id,),
        )
    ]


def test_each_change_is_kept_with_where_the_device_was_and_its_last_check_in(conn):
    device_id = _peer(conn)
    db.set_setting(conn, "local_network", "192.168.1.0/24")
    conn.execute("UPDATE tunnel_peers SET last_endpoint = '192.168.1.200' WHERE device_id = ?", (device_id,))
    _heartbeat(conn, device_id, handshake=_ago(minutes=1))
    _sync(conn, _Sender())
    _sync(conn, _Sender(), _NOW + timedelta(seconds=30))  # no change, no row

    conn.execute("UPDATE tunnel_peers SET last_endpoint = '198.51.100.7' WHERE device_id = ?", (device_id,))
    _sync(conn, _Sender(), _NOW + timedelta(minutes=17))  # away now: Not seen after 15 minutes

    assert _history(conn, device_id) == [
        (CONNECTED, 1, _ago(minutes=1), _ago()),
        (NOT_SEEN, 0, _ago(minutes=1), PeerStatus.stamp(_NOW + timedelta(minutes=17))),
    ]


def test_vpn_off_is_kept_as_at_home_even_after_a_check_in_from_away(conn):
    device_id = _peer(conn)
    db.set_setting(conn, "local_network", "192.168.1.0/24")
    conn.execute("UPDATE tunnel_peers SET last_endpoint = '198.51.100.7' WHERE device_id = ?", (device_id,))
    _heartbeat(conn, device_id, handshake=_ago(minutes=20))
    _at_home(conn, device_id, _ago(minutes=4))

    _sync(conn, _Sender())

    assert _history(conn, device_id) == [(VPN_OFF, 1, _ago(minutes=20), _ago())]


def test_the_history_keeps_two_weeks(conn):
    device_id = _peer(conn)
    conn.execute(
        "INSERT INTO tunnel_status_history (device_id, status, at_home, changed_at) VALUES (?, 'connected', 0, ?)",
        (device_id, _ago(days=15)),
    )
    _heartbeat(conn, device_id, handshake=_ago(minutes=1))

    _sync(conn, _Sender())

    assert [row[0] for row in _history(conn, device_id)] == [CONNECTED]
    assert _history(conn, device_id)[0][3] == _ago()


def test_nothing_changes_while_the_feature_is_off(conn):
    device_id = _peer(conn)
    _heartbeat(conn, device_id, handshake=_ago(hours=1))
    db.set_setting(conn, tunnel.ENABLED_SETTING, "0")
    sender = _Sender()

    _sync(conn, sender)

    assert _status(conn, device_id) == PENDING
    assert sender.sent == []


def test_an_older_database_gains_the_alert_column(conn):
    conn.execute("DROP TABLE tunnel_peers")
    conn.execute(
        "CREATE TABLE tunnel_peers (id INTEGER PRIMARY KEY, device_id INTEGER NOT NULL UNIQUE, "
        "address TEXT NOT NULL UNIQUE, public_key TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL)"
    )

    conn.execute("PRAGMA user_version = 0")  # an older database
    db.init_db(conn)

    columns = {row["name"] for row in conn.execute("PRAGMA table_info(tunnel_peers)")}
    assert {"alerted_at", "acknowledged_at"} <= columns


# ---- a managed phone's protection (internal #214 Phase 2) ----

def _managed(conn, device_id, always_on=True, lockdown=True) -> None:
    import json

    heartbeat = json.dumps({"always_on": always_on, "lockdown": lockdown})
    conn.execute(
        "INSERT INTO managed_devices (device_id, signing_key, app_version, heartbeat, enrolled_at) VALUES (?, ?, '1', ?, ?) "
        "ON CONFLICT(device_id) DO UPDATE SET heartbeat = excluded.heartbeat",
        (device_id, f"key{device_id}", heartbeat, db.now_iso()),
    )


def _protection_alerted(conn, device_id):
    return conn.execute("SELECT protection_alerted_at FROM managed_devices WHERE device_id = ?",
                        (device_id,)).fetchone()[0]


def test_a_heartbeat_with_lockdown_off_alerts_at_once_and_once(conn):
    from managed_protection import PROTECTION_CHANGED

    device_id = _peer(conn)
    _heartbeat(conn, device_id, handshake=_ago(seconds=10))
    _managed(conn, device_id, lockdown=False)
    sender = _Sender()
    status = TunnelStatus(sender_for=lambda _conn: sender)

    status.sync(conn, _NOW)
    status.sync(conn, _NOW)

    assert sender.sent == [PROTECTION_CHANGED]
    assert _protection_alerted(conn, device_id) is not None


def test_protection_back_on_closes_the_alert(conn):
    from managed_protection import PROTECTION_BACK, PROTECTION_CHANGED

    device_id = _peer(conn)
    _managed(conn, device_id, always_on=False)
    sender = _Sender()
    status = TunnelStatus(sender_for=lambda _conn: sender)
    status.sync(conn, _NOW)

    _managed(conn, device_id)
    status.sync(conn, _NOW)

    assert sender.sent == [PROTECTION_CHANGED, PROTECTION_BACK]
    assert _protection_alerted(conn, device_id) is None


def test_a_protected_phone_sends_nothing(conn):
    device_id = _peer(conn)
    _heartbeat(conn, device_id, handshake=_ago(seconds=10))
    _managed(conn, device_id)
    sender = _Sender()

    TunnelStatus(sender_for=lambda _conn: sender).sync(conn, _NOW)

    assert sender.sent == []


def test_a_parents_bypass_is_not_a_protection_alert(conn):
    import json

    device_id = _peer(conn)
    _heartbeat(conn, device_id, handshake=_ago(seconds=10))
    conn.execute(
        "INSERT INTO managed_devices (device_id, signing_key, app_version, heartbeat, enrolled_at) VALUES (?, ?, '1', ?, ?)",
        (device_id, "key", json.dumps({"always_on": True, "lockdown": False, "bypass_since_ms": 1}), db.now_iso()),
    )
    sender = _Sender()

    TunnelStatus(sender_for=lambda _conn: sender).sync(conn, _NOW)

    assert sender.sent == []


def test_a_bypass_leaves_an_open_protection_alert_open(conn):
    import json

    device_id = _peer(conn)
    _managed(conn, device_id, lockdown=False)
    sender = _Sender()
    status = TunnelStatus(sender_for=lambda _conn: sender)
    status.sync(conn, _NOW)
    conn.execute("UPDATE managed_devices SET heartbeat = ? WHERE device_id = ?",
                 (json.dumps({"always_on": True, "lockdown": False, "bypass_since_ms": 1}), device_id))

    status.sync(conn, _NOW)

    assert len(sender.sent) == 1
    assert _protection_alerted(conn, device_id) is not None


def test_a_failed_protection_alert_is_sent_again(conn):
    from managed_protection import PROTECTION_CHANGED

    device_id = _peer(conn)
    _managed(conn, device_id, lockdown=False)
    sender = _Sender(fail=True)
    status = TunnelStatus(sender_for=lambda _conn: sender)
    status.sync(conn, _NOW)
    assert _protection_alerted(conn, device_id) is None

    sender.fail = False
    status.sync(conn, _NOW)

    assert sender.sent == [PROTECTION_CHANGED]


def test_a_stale_neighbour_entry_doesnt_keep_a_phone_that_left_at_home(conn):
    """internal #463: last_seen_at is refreshed by STALE entries, so a phone
    that left home with its VPN off kept reading as at home, with no alert."""
    device_id = _peer(conn)
    _heartbeat(conn, device_id, handshake=_ago(minutes=90))
    _at_home(conn, device_id, _ago(minutes=1), confirmed=False)
    sender = _Sender()

    _sync(conn, sender)

    assert _status(conn, device_id) == NOT_SEEN
    assert len(sender.sent) == 1


def test_a_phone_confirmed_at_home_within_the_asleep_time_is_still_at_home(conn):
    device_id = _peer(conn)
    _heartbeat(conn, device_id, handshake=_ago(minutes=90))
    _at_home(conn, device_id, _ago(minutes=40))

    _sync(conn, _Sender())

    assert _status(conn, device_id) == VPN_OFF


# ---- a managed phone that stopped checking in (controller/managed_checkins.py) ----

def _checked_in(conn, device_id, at: str) -> None:
    _managed(conn, device_id)
    conn.execute("UPDATE managed_devices SET heartbeat_at = ? WHERE device_id = ?", (at, device_id))


def _connected_for(conn, device_id, **delta) -> None:
    """The tunnel has been up that long, with a handshake just now."""
    _heartbeat(conn, device_id, handshake=_ago(seconds=10))
    conn.execute("UPDATE tunnel_peers SET status = 'connected', status_changed_at = ? WHERE device_id = ?",
                 (_ago(**delta), device_id))


def _checkins_alerted(conn, device_id):
    return conn.execute("SELECT checkins_alerted_at FROM managed_devices WHERE device_id = ?",
                        (device_id,)).fetchone()[0]


def _events(conn, source="managed-checkins"):
    return [(row["severity"], row["message"]) for row in
            conn.execute("SELECT severity, message FROM system_events WHERE source = ? ORDER BY id", (source,))]


def test_a_connected_phone_silent_for_half_an_hour_alerts_once_and_names_it_in_events(conn):
    from managed_checkins import STOPPED

    device_id = _peer(conn)
    conn.execute("UPDATE devices SET label = 'Kid Tablet' WHERE id = ?", (device_id,))
    _connected_for(conn, device_id, hours=3)
    _checked_in(conn, device_id, _ago(minutes=31))
    sender = _Sender()
    status = TunnelStatus(sender_for=lambda _conn: sender)

    status.sync(conn, _NOW)
    status.sync(conn, _NOW + timedelta(seconds=30))

    assert sender.sent == [STOPPED]
    assert "Kid Tablet" not in sender.sent[0]
    assert _checkins_alerted(conn, device_id) == _ago()
    assert _events(conn) == [("error", "Kid Tablet hasn't checked in for 31 minutes, though its VPN is connected: "
                                       "changes from the dashboard won't reach it until it checks in again.")]


def test_a_phone_that_checked_in_within_half_an_hour_sends_nothing(conn):
    device_id = _peer(conn)
    _connected_for(conn, device_id, hours=3)
    _checked_in(conn, device_id, _ago(minutes=29))
    sender = _Sender()

    _sync(conn, sender)

    assert sender.sent == []
    assert _checkins_alerted(conn, device_id) is None


def test_a_phone_whose_tunnel_is_down_is_left_to_the_not_seen_alert(conn):
    device_id = _peer(conn)
    _heartbeat(conn, device_id, handshake=_ago(minutes=20))
    _checked_in(conn, device_id, _ago(minutes=40))
    sender = _Sender()

    _sync(conn, sender)

    assert sender.sent == [NEEDS_ATTENTION]
    assert _checkins_alerted(conn, device_id) is None


def test_a_phone_back_from_out_of_reach_gets_time_for_its_first_check_in(conn):
    device_id = _peer(conn)
    _connected_for(conn, device_id, minutes=29)
    _checked_in(conn, device_id, _ago(hours=20))
    sender = _Sender()

    _sync(conn, sender)

    assert sender.sent == []
    assert _checkins_alerted(conn, device_id) is None


def test_a_tunnel_that_just_connected_is_not_yet_watched(conn):
    device_id = _peer(conn)
    _heartbeat(conn, device_id, handshake=_ago(seconds=10))
    _checked_in(conn, device_id, _ago(hours=20))
    sender = _Sender()

    _sync(conn, sender)

    assert _status(conn, device_id) == CONNECTED
    assert sender.sent == []


def test_the_next_check_in_closes_the_alert(conn):
    from managed_checkins import BACK as CHECKING_IN_AGAIN, STOPPED

    device_id = _peer(conn)
    _connected_for(conn, device_id, hours=3)
    _checked_in(conn, device_id, _ago(minutes=40))
    sender = _Sender()
    status = TunnelStatus(sender_for=lambda _conn: sender)
    status.sync(conn, _NOW)

    conn.execute("UPDATE managed_devices SET heartbeat_at = ? WHERE device_id = ?", (_ago(), device_id))
    status.sync(conn, _NOW)

    assert sender.sent == [STOPPED, CHECKING_IN_AGAIN]
    assert _checkins_alerted(conn, device_id) is None
    assert _events(conn)[-1] == ("recovery", "aa:bb:cc:dd:ee:01 is checking in again.")


def test_a_tunnel_that_drops_hands_the_alert_over_without_a_push(conn):
    from managed_checkins import STOPPED

    device_id = _peer(conn)
    _connected_for(conn, device_id, hours=3)
    _checked_in(conn, device_id, _ago(hours=1))
    sender = _Sender()
    status = TunnelStatus(sender_for=lambda _conn: sender)
    status.sync(conn, _NOW)

    _heartbeat(conn, device_id, handshake=_ago(minutes=20))
    status.sync(conn, _NOW)

    assert sender.sent == [STOPPED, NEEDS_ATTENTION]
    assert _checkins_alerted(conn, device_id) is None
    assert _events(conn)[-1][0] == "info"


def test_the_banner_does_not_wait_for_a_push_that_failed(conn):
    device_id = _peer(conn)
    _connected_for(conn, device_id, hours=3)
    _checked_in(conn, device_id, _ago(hours=2))
    sender = _Sender(fail=True)
    status = TunnelStatus(sender_for=lambda _conn: sender)

    status.sync(conn, _NOW)
    sender.fail = False
    status.sync(conn, _NOW + timedelta(seconds=30))

    assert _checkins_alerted(conn, device_id) == _ago()
    assert sender.sent == []


def test_a_phone_being_removed_is_not_watched(conn):
    device_id = _peer(conn)
    _connected_for(conn, device_id, hours=3)
    _checked_in(conn, device_id, _ago(hours=2))
    conn.execute("UPDATE managed_devices SET removal_requested_at = ? WHERE device_id = ?", (_ago(hours=1), device_id))
    sender = _Sender()

    _sync(conn, sender)

    assert sender.sent == []


BEFORE_CHECKINS_ALERT = 9


def test_a_database_before_it_gains_the_checkins_alert_column(conn):
    conn.execute("ALTER TABLE managed_devices DROP COLUMN checkins_alerted_at")
    conn.execute(f"PRAGMA user_version = {BEFORE_CHECKINS_ALERT}")

    db.init_db(conn)
    db.init_db(conn)

    assert "checkins_alerted_at" in {row["name"] for row in conn.execute("PRAGMA table_info(managed_devices)")}
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)

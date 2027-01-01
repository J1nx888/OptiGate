"""controller/unintercepted_phones.py and its use in desired_state: a managed
phone at home reporting its tunnel locked on (internal #632), or an emergency bypass,
is not ARP-intercepted, on a randomized MAC too."""
from __future__ import annotations

import json

import pytest

import db
import identity
import tunnel
from desired_state import db_backed_desired_state
from ipc_client import Target
from phone_protection import OFF, protection
from unintercepted_phones import HEARTBEAT_FRESH_SECONDS, TUNNEL_ALIVE_SECONDS

GATEWAY = Target(ip="192.168.1.1", mac="aa:bb:cc:dd:ee:00")
PHONE_MAC = "a8:bb:cc:dd:ee:01"
PHONE_IP = "192.168.1.21"
TABLET_MAC = "00:bb:cc:dd:ee:02"
TABLET_IP = "192.168.1.22"
HOME_RANGE = "192.168.1.0/24"
HOME_PUBLIC = "203.0.113.7"
MOBILE_NETWORK = "198.51.100.40"
MARGIN_SECONDS = 60
# Its first byte marks it as made up by the phone, not by its maker.
RANDOM_MAC = "22:bb:cc:dd:ee:03"
RANDOM_MAC_IP = "192.168.1.15"
BYPASS = {"always_on": True, "lockdown": False, "bypass_since_ms": 1, "wifi_address": PHONE_IP}
LOCKED = {"always_on": True, "lockdown": True, "wifi_address": PHONE_IP}
# Where a laptop that copied the phone's MAC gets on.
COPY_IP = "192.168.1.77"
# How far apart Android may space a sleeping phone's reports.
DEEP_SLEEP_SECONDS = 15 * 60


@pytest.fixture
def home(conn):
    db.set_setting(conn, "local_network", HOME_RANGE)
    db.set_setting(conn, tunnel.ENDPOINT_SETTING, f"{HOME_PUBLIC}:51820")
    conn.commit()


def _device(conn, mac: str, ip: str) -> int:
    conn.execute("INSERT INTO devices (mac_address, created_at) VALUES (?, ?)", (mac, db.now_iso()))
    conn.commit()
    identity.record_binding(conn, mac, ip, source="rtnetlink")

    return conn.execute("SELECT id FROM devices WHERE mac_address = ?", (mac,)).fetchone()["id"]


def _managed(conn, device_id: int, *, always_on=True, lockdown=True, age_seconds=0,
             removal_requested=False, heartbeat=True, report=None, endpoint=PHONE_IP, peer=True,
             handshake_age=None) -> None:
    if report is None:
        report = json.dumps({**LOCKED, "always_on": always_on, "lockdown": lockdown})
    stored = report if heartbeat else None
    reported_at = db.iso_secs_ago(age_seconds) if heartbeat else None
    removal = db.now_iso() if removal_requested else None
    handshake = None if handshake_age is None else db.iso_secs_ago(handshake_age)
    conn.execute(
        "INSERT INTO managed_devices (device_id, signing_key, app_version, enrolled_at, heartbeat, heartbeat_at, "
        "removal_requested_at) VALUES (?, ?, '0.1.186', ?, ?, ?, ?)",
        (device_id, f"key-{device_id}", db.now_iso(), stored, reported_at, removal),
    )
    if peer:
        conn.execute(
            "INSERT INTO tunnel_peers (device_id, address, public_key, created_at, last_endpoint, last_handshake_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (device_id, f"10.214.0.{device_id + 1}", f"peer-{device_id}", db.now_iso(), endpoint, handshake),
        )
    conn.commit()


def _target_ips(conn) -> list[str]:
    return sorted(t.ip for t in db_backed_desired_state(conn, GATEWAY).targets)


def test_a_locked_down_phone_at_home_is_not_intercepted_and_other_devices_still_are(conn, home):
    phone = _device(conn, PHONE_MAC, PHONE_IP)
    _device(conn, TABLET_MAC, TABLET_IP)
    _managed(conn, phone)

    assert _target_ips(conn) == [TABLET_IP]


def test_a_phone_looped_back_by_the_router_from_the_home_public_address_counts_as_home(conn, home):
    phone = _device(conn, PHONE_MAC, PHONE_IP)
    _managed(conn, phone, endpoint=HOME_PUBLIC)

    assert _target_ips(conn) == []


@pytest.mark.parametrize(
    "state",
    [
        pytest.param({"lockdown": False}, id="lockdown-off"),
        pytest.param({"always_on": False}, id="always-on-off"),
        pytest.param({"age_seconds": HEARTBEAT_FRESH_SECONDS + MARGIN_SECONDS}, id="heartbeat-stale"),
        pytest.param({"heartbeat": False}, id="no-heartbeat-yet"),
        pytest.param({"removal_requested": True}, id="removal-requested"),
        pytest.param({"endpoint": MOBILE_NETWORK}, id="tunnel-from-away"),
        pytest.param({"endpoint": None}, id="tunnel-never-connected"),
        pytest.param({"peer": False}, id="no-tunnel-peer"),
        pytest.param({"report": "not json"}, id="heartbeat-unreadable"),
        pytest.param({"report": "[]"}, id="heartbeat-not-an-object"),
    ],
)
def test_a_managed_phone_is_intercepted_unless_it_reports_locked_down_from_home_recently(conn, home, state):
    phone = _device(conn, PHONE_MAC, PHONE_IP)
    _managed(conn, phone, **state)

    assert _target_ips(conn) == [PHONE_IP]


def test_a_phone_in_an_emergency_bypass_is_not_intercepted(conn, home):
    phone = _device(conn, PHONE_MAC, PHONE_IP)
    _managed(conn, phone, report=json.dumps(BYPASS))

    assert _target_ips(conn) == []


@pytest.mark.parametrize("report", [LOCKED, BYPASS], ids=["locked-down", "bypass"])
def test_a_phone_on_a_randomized_mac_is_known_by_the_wifi_address_it_reports(conn, home, report):
    phone = _device(conn, PHONE_MAC, PHONE_IP)
    _device(conn, RANDOM_MAC, RANDOM_MAC_IP)
    _device(conn, TABLET_MAC, TABLET_IP)
    _managed(conn, phone, report=json.dumps({**report, "wifi_address": RANDOM_MAC_IP}))

    # Its own MAC's address isn't where it is now, so whatever holds that is no phone of ours.
    assert _target_ips(conn) == [PHONE_IP, TABLET_IP]


def test_the_reported_address_frees_only_an_unassigned_device_with_a_randomized_mac(conn, home):
    phone = _device(conn, PHONE_MAC, PHONE_IP)
    conn.execute("UPDATE device_bindings SET active = 0 WHERE device_id = ?", (phone,))
    _device(conn, TABLET_MAC, TABLET_IP)
    laptop = _device(conn, RANDOM_MAC, RANDOM_MAC_IP)
    conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) VALUES ('kid', 'Kid', 'x', ?)",
                 (db.now_iso(),))
    conn.execute("UPDATE devices SET user_id = (SELECT id FROM users WHERE username = 'kid') WHERE id = ?", (laptop,))
    _managed(conn, phone, report=json.dumps({**LOCKED, "wifi_address": RANDOM_MAC_IP}))

    assert _target_ips(conn) == sorted([TABLET_IP, RANDOM_MAC_IP])

    conn.execute("UPDATE managed_devices SET heartbeat = ?", (json.dumps({**LOCKED, "wifi_address": TABLET_IP}),))
    conn.commit()

    assert _target_ips(conn) == sorted([TABLET_IP, RANDOM_MAC_IP])


@pytest.mark.parametrize(
    "state",
    [
        pytest.param({"report": json.dumps({"always_on": True, "lockdown": False, "wifi_address": RANDOM_MAC_IP})},
                     id="lockdown-off-without-a-bypass"),
        pytest.param({"endpoint": MOBILE_NETWORK}, id="tunnel-from-away"),
        pytest.param({"age_seconds": HEARTBEAT_FRESH_SECONDS + MARGIN_SECONDS}, id="heartbeat-stale"),
        pytest.param({"removal_requested": True}, id="removal-requested"),
    ],
)
def test_the_reported_address_counts_only_while_the_phone_itself_would(conn, home, state):
    phone = _device(conn, PHONE_MAC, PHONE_IP)
    _device(conn, RANDOM_MAC, RANDOM_MAC_IP)
    _managed(conn, phone, **{"report": json.dumps({**BYPASS, "wifi_address": RANDOM_MAC_IP}), **state})

    assert RANDOM_MAC_IP in _target_ips(conn)


@pytest.mark.parametrize("report", [LOCKED, BYPASS], ids=["locked-down", "bypass"])
def test_a_copy_of_the_phones_mac_at_another_address_is_intercepted(conn, home, report):
    """internal #819: the phone is on a randomized MAC, so its own one is free to copy."""
    phone = _device(conn, PHONE_MAC, COPY_IP)
    _device(conn, RANDOM_MAC, RANDOM_MAC_IP)
    _managed(conn, phone, report=json.dumps({**report, "wifi_address": RANDOM_MAC_IP}))

    assert _target_ips(conn) == [COPY_IP]


def test_a_copy_at_the_address_of_a_phone_switched_off_is_intercepted_once_its_tunnel_is_silent(conn, home):
    phone = _device(conn, PHONE_MAC, PHONE_IP)
    silent = TUNNEL_ALIVE_SECONDS + MARGIN_SECONDS
    _managed(conn, phone, age_seconds=silent, handshake_age=silent)

    assert _target_ips(conn) == [PHONE_IP]


@pytest.mark.parametrize(
    "heard",
    [
        pytest.param({"age_seconds": DEEP_SLEEP_SECONDS, "handshake_age": DEEP_SLEEP_SECONDS}, id="deep-sleep"),
        pytest.param({"age_seconds": HEARTBEAT_FRESH_SECONDS - MARGIN_SECONDS, "handshake_age": 0},
                     id="check-ins-fail-but-the-tunnel-is-up"),
        pytest.param({"age_seconds": 0, "handshake_age": HEARTBEAT_FRESH_SECONDS}, id="handshake-not-read-yet"),
    ],
)
def test_a_phone_the_box_still_hears_is_left_alone(conn, home, heard):
    phone = _device(conn, PHONE_MAC, PHONE_IP)
    _managed(conn, phone, **heard)

    assert _target_ips(conn) == []


@pytest.mark.parametrize("report", [LOCKED, BYPASS], ids=["locked-down", "bypass"])
def test_a_phone_that_interception_could_cut_off_is_left_alone_longer(conn, home, report):
    """On a randomized MAC, the box lets it out nowhere."""
    phone = _device(conn, PHONE_MAC, PHONE_IP)
    _device(conn, RANDOM_MAC, RANDOM_MAC_IP)
    conn.execute("UPDATE device_bindings SET active = 0 WHERE device_id = ?", (phone,))
    _managed(conn, phone, report=json.dumps({**report, "wifi_address": RANDOM_MAC_IP}),
             age_seconds=HEARTBEAT_FRESH_SECONDS - MARGIN_SECONDS)

    assert _target_ips(conn) == []


def test_a_bypassed_phone_that_went_quiet_is_left_alone_longer(conn, home):
    phone = _device(conn, PHONE_MAC, PHONE_IP)
    _managed(conn, phone, report=json.dumps(BYPASS), age_seconds=HEARTBEAT_FRESH_SECONDS - MARGIN_SECONDS)

    assert _target_ips(conn) == []


@pytest.mark.parametrize(("report", "targets"), [(LOCKED, [PHONE_IP]), (BYPASS, [])], ids=["locked-down", "bypass"])
def test_an_app_that_reports_no_address_is_known_by_its_mac_only_in_a_bypass(conn, home, report, targets):
    """Locked down, it keeps its internet when it is intercepted."""
    phone = _device(conn, PHONE_MAC, PHONE_IP)
    _managed(conn, phone, report=json.dumps({**report, "wifi_address": None}))

    assert _target_ips(conn) == targets


def test_a_locked_down_phone_with_a_new_address_is_intercepted_until_it_reports_it(conn, home):
    phone = _device(conn, PHONE_MAC, PHONE_IP)
    identity.record_binding(conn, PHONE_MAC, COPY_IP, source="rtnetlink")
    _managed(conn, phone)

    assert _target_ips(conn) == [COPY_IP]

    conn.execute("UPDATE managed_devices SET heartbeat = ?", (json.dumps({**LOCKED, "wifi_address": COPY_IP}),))
    conn.commit()

    assert _target_ips(conn) == []


@pytest.mark.parametrize("heartbeat", ["not json", "[]", "null"], ids=["invalid", "array", "null"])
def test_an_unreadable_heartbeat_reads_as_unprotected_instead_of_raising(heartbeat):
    assert protection(heartbeat) == OFF

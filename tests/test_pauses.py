"""services/pauses.py: whose pause holds a device (internal #771), through the
real actions, and always as controller/policy_state.py enforces it."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from itertools import product

import pytest

import db
from api_factories import make_device, make_group, make_user
from policy_class import PolicyClass
from policy_state import DeviceClassifier
from services import devices, groups, pausing, users
from services.pauses import DEVICE, HOUSE, PERSON, Pauses

NOW = datetime(2026, 9, 14, 12, 0, tzinfo=timezone.utc)
STAMP = "2026-09-14T11:00:00Z"
NONE = {"by": None, "since": None}


@pytest.fixture
def conn(api_app):
    conn = db.get_conn()
    yield conn
    conn.close()


def _row(conn, device_id):
    return conn.execute(
        "SELECT d.*, COALESCE(g.ignored, 0) AS group_ignored, u.paused_at AS user_paused_at FROM devices d "
        "LEFT JOIN groups g ON g.id = d.group_id LEFT JOIN users u ON u.id = d.user_id WHERE d.id = ?", (device_id,)
    ).fetchone()


def _by(conn, device_id) -> str | None:
    row = _row(conn, device_id)
    pause = Pauses(conn).of_device(row, bool(row["group_ignored"]))
    return pause.by if pause else None


def _bind(conn, device_id, address):
    mac = _row(conn, device_id)["mac_address"]
    conn.execute("INSERT INTO device_bindings (mac_address, device_id, ipv4_address, active, first_seen_at, "
                 "last_seen_at, source) VALUES (?, ?, ?, 1, ?, ?, 'snapshot')", (mac, device_id, address, STAMP, STAMP))


@pytest.mark.parametrize("owner", ["child", "paused-child", "group", "unfiltered-group"])
@pytest.mark.parametrize("house, exempt, own, ignored", product([False, True], repeat=4))
def test_a_device_is_held_exactly_when_the_box_holds_it(conn, owner, house, exempt, own, ignored):
    if owner in ("child", "paused-child"):
        device = make_device(user_id=make_user(), ignored=ignored)
    else:
        device = make_device(group_id=make_group("TVs", ignored=int(owner == "unfiltered-group")), ignored=ignored)
    if house:
        db.set_setting(conn, db.HOUSEHOLD_PAUSED_SETTING, STAMP)
    if exempt:
        db.set_setting(conn, db.HOUSEHOLD_PAUSE_EXEMPT_SETTING, str(device))
    if owner == "paused-child":
        conn.execute("UPDATE users SET paused_at = ?", (STAMP,))
    if own:
        conn.execute("UPDATE devices SET quarantined_at = ?", (STAMP,))

    held = DeviceClassifier(conn, NOW).classify(_row(conn, device)) == PolicyClass.QUARANTINE

    assert (_by(conn, device) is not None) == held


def test_the_widest_pause_is_named_since_each_marks_the_device_too(conn):
    ava = make_user("ava", "Ava")
    tablet = make_device(user_id=ava)
    assert _by(conn, tablet) is None

    devices.pause_device(conn, tablet)
    assert _by(conn, tablet) == DEVICE
    pausing.pause_user(conn, ava)
    assert _by(conn, tablet) == PERSON
    devices.pause_all(conn, None)
    assert _by(conn, tablet) == HOUSE

    devices.resume_all(conn)
    assert _by(conn, tablet) is None


def test_a_child_is_paused_with_the_house_on_their_own_or_with_all_their_devices(conn):
    ava = make_user("ava", "Ava")
    tablet, laptop = make_device(user_id=ava), make_device("aa:bb:cc:dd:ee:02", user_id=ava)
    make_device("aa:bb:cc:dd:ee:03", user_id=ava, ignored=1)
    assert Pauses(conn).of_person(ava) == {**NONE, "device_count": 2, "paused_count": 0}

    devices.pause_device(conn, tablet)
    assert Pauses(conn).of_person(ava) == {**NONE, "device_count": 2, "paused_count": 1}
    devices.pause_device(conn, laptop)
    alone = Pauses(conn).of_person(ava)
    assert (alone["by"], alone["paused_count"]) == (DEVICE, 2) and alone["since"]
    pausing.pause_user(conn, ava)
    assert Pauses(conn).of_person(ava)["by"] == PERSON
    devices.pause_all(conn, None)
    assert Pauses(conn).of_person(ava)["by"] == HOUSE


def test_a_child_whose_one_device_paused_the_house_is_not_paused(conn):
    """The device that asks stays online (internal #76)."""
    ava, ben = make_user("ava", "Ava"), make_user("ben", "Ben")
    phone = make_device(user_id=ava)
    _bind(conn, phone, "192.168.1.200")

    devices.pause_all(conn, "192.168.1.200")

    assert Pauses(conn).of_person(ava) == {**NONE, "device_count": 1, "paused_count": 0}
    # No device yet: one that signs in now has no internet.
    assert Pauses(conn).of_person(ben)["by"] == HOUSE


def _held(conn, device_id) -> bool:
    return DeviceClassifier(conn, NOW).classify(_row(conn, device_id)) == PolicyClass.QUARANTINE


def test_deleting_a_paused_child_resumes_their_devices(conn):
    ava, ben = make_user("ava"), make_user("ben")
    tablet = make_device(user_id=ava)
    laptop = make_device("aa:bb:cc:dd:ee:02", user_id=ben)
    pausing.pause_user(conn, ava)
    pausing.pause_user(conn, ben)

    users.delete_user(conn, ava)

    assert not _held(conn, tablet)
    assert _held(conn, laptop), "Ben is still paused"


def test_a_child_who_could_not_be_deleted_stays_paused(conn):
    ava = make_user("ava")
    tablet = make_device(user_id=ava)
    pausing.pause_user(conn, ava)
    conn.execute("CREATE TRIGGER broken BEFORE DELETE ON users BEGIN SELECT RAISE(ABORT, 'disk trouble'); END")

    with pytest.raises(sqlite3.IntegrityError):
        users.delete_user(conn, ava)

    assert _held(conn, tablet)
    assert Pauses(conn).of_person(ava)["by"] == PERSON
    assert _row(conn, tablet)["needs_owner"] == 0


def test_a_group_that_could_not_be_deleted_keeps_its_devices(conn):
    tv = make_device(group_id=make_group("TVs"))
    conn.execute("CREATE TRIGGER broken BEFORE DELETE ON groups BEGIN SELECT RAISE(ABORT, 'disk trouble'); END")

    with pytest.raises(sqlite3.IntegrityError):
        groups.delete_group(conn, _row(conn, tv)["group_id"])

    assert _row(conn, tv)["needs_owner"] == 0


def test_deleting_a_child_whose_devices_were_each_paused_leaves_them_paused(conn):
    ava = make_user()
    each = [make_device(user_id=ava), make_device("aa:bb:cc:dd:ee:02", user_id=ava)]
    for device in each:
        devices.pause_device(conn, device)

    users.delete_user(conn, ava)

    assert [_held(conn, device) for device in each] == [True, True]


def test_deleting_a_child_while_the_house_is_paused_keeps_what_was_paused_on_its_own(conn):
    ava = make_user()
    laptop = make_device(user_id=ava)
    _bind(conn, laptop, "192.168.1.200")
    devices.pause_device(conn, laptop)
    devices.pause_all(conn, "192.168.1.200")

    users.delete_user(conn, ava)

    assert _held(conn, laptop), "the whole house's pause spares it, its own doesn't"


def test_deleting_a_child_who_is_not_paused_leaves_a_device_paused_on_its_own(conn):
    ava = make_user()
    tablet, laptop = make_device(user_id=ava), make_device("aa:bb:cc:dd:ee:02", user_id=ava)
    devices.pause_device(conn, tablet)

    users.delete_user(conn, ava)

    assert _held(conn, tablet) and not _held(conn, laptop)


def test_deleting_a_child_leaves_their_devices_paused_with_the_whole_house(conn):
    ava = make_user()
    tablet, laptop = make_device(user_id=ava), make_device("aa:bb:cc:dd:ee:02", user_id=ava)
    _bind(conn, laptop, "192.168.1.200")
    pausing.pause_user(conn, ava)
    devices.pause_all(conn, "192.168.1.200")

    users.delete_user(conn, ava)

    assert _held(conn, tablet)
    assert not _held(conn, laptop), "the device that paused the house stays online"

    devices.resume_all(conn)
    assert not _held(conn, tablet)


def test_a_group_is_paused_once_all_its_devices_are_and_never_while_it_is_not_filtered(conn):
    tvs = make_group("TVs")
    make_device(group_id=tvs)
    groups.pause_group(conn, tvs)
    assert Pauses(conn).of_group(tvs, False)["by"] == DEVICE
    devices.pause_all(conn, None)
    assert Pauses(conn).of_group(tvs, False)["by"] == HOUSE

    assert Pauses(conn).of_group(tvs, True) == {**NONE, "device_count": 1, "paused_count": 0}


def test_resuming_says_what_still_holds_the_devices(conn):
    ava = make_user("ava", "Ava")
    tablet = make_device(user_id=ava)

    def followups(notice):
        return [] if notice.followup is None else [notice.followup.code, *followups(notice.followup)]

    pausing.pause_user(conn, ava)
    assert followups(devices.resume_device(conn, tablet)) == ["pauses.child_holds"]
    assert followups(devices.bulk_resume(conn, {tablet})) == ["pauses.child_holds"]
    assert followups(pausing.resume_user(conn, ava)) == []

    devices.pause_all(conn, None)
    assert followups(pausing.resume_user(conn, ava)) == ["pauses.house_holds"]
    assert followups(pausing.bulk_resume_users(conn, {ava})) == ["pauses.house_holds"]
    assert followups(devices.resume_device(conn, tablet)) == ["pauses.house_holds"]
    devices.resume_all(conn)
    assert followups(devices.resume_device(conn, tablet)) == []

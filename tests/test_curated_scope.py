"""common/curated_scope.py: the everyone / person / group / device
approval checks, over a table family that is not YouTube's, so another
curated integration gets them by describing its own tables."""
from __future__ import annotations

import pytest

import db
from curated_scope import CuratedScope, ScopeTables

SCOPE = CuratedScope({"item": ScopeTables("ex_items", "item_id", "ex_item_users", "ex_item_groups", "ex_item_devices")})


@pytest.fixture
def family(conn):
    conn.executescript("""
        CREATE TABLE ex_items (item_id TEXT PRIMARY KEY, everyone INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE ex_item_users (item_id TEXT NOT NULL, user_id INTEGER NOT NULL);
        CREATE TABLE ex_item_groups (item_id TEXT NOT NULL, group_id INTEGER NOT NULL);
        CREATE TABLE ex_item_devices (item_id TEXT NOT NULL, device_id INTEGER NOT NULL);
    """)
    return conn


def _device(conn, *, user=False, group=False, mac="aa:bb:cc:dd:30:01"):
    uid = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES ('kid', 'Kid', 'x', ?)",
        (db.now_iso(),),
    ).lastrowid if user else None
    gid = conn.execute(
        "INSERT INTO groups (name, created_at) VALUES ('TVs', ?)", (db.now_iso(),)
    ).lastrowid if group else None
    did = conn.execute(
        "INSERT INTO devices (mac_address, user_id, group_id, created_at) VALUES (?, ?, ?, ?)",
        (mac, uid, gid, db.now_iso()),
    ).lastrowid
    return conn.execute("SELECT * FROM devices WHERE id = ?", (did,)).fetchone()


@pytest.mark.parametrize("axis", ["everyone", "user", "group", "device"])
def test_an_item_approved_on_each_axis_is_approved_for_the_device(family, axis):
    device = _device(family, user=axis == "user", group=axis == "group")
    family.execute("INSERT INTO ex_items (item_id, everyone) VALUES ('a', ?), ('b', 0)", (int(axis == "everyone"),))
    if axis == "user":
        family.execute("INSERT INTO ex_item_users VALUES ('a', ?)", (device["user_id"],))
    if axis == "group":
        family.execute("INSERT INTO ex_item_groups VALUES ('a', ?)", (device["group_id"],))
    if axis == "device":
        family.execute("INSERT INTO ex_item_devices VALUES ('a', ?)", (device["id"],))

    assert SCOPE.approved_for(family, "item", "a", device)
    assert not SCOPE.approved_for(family, "item", "b", device)
    assert SCOPE.approved_ids(family, "item", device) == {"a"}


def test_a_device_with_no_person_or_group_gets_only_what_is_for_everyone(family):
    """Its NULL person and group match no scope row."""
    persons = _device(family, user=True, mac="aa:bb:cc:dd:30:02")
    groups = _device(family, group=True, mac="aa:bb:cc:dd:30:03")
    device = _device(family)
    family.execute("INSERT INTO ex_items (item_id, everyone) VALUES ('all', 1), ('person', 0), ('group', 0)")
    family.execute("INSERT INTO ex_item_users VALUES ('person', ?)", (persons["user_id"],))
    family.execute("INSERT INTO ex_item_groups VALUES ('group', ?)", (groups["group_id"],))
    assert SCOPE.approved_ids(family, "item", device) == {"all"}
    assert not SCOPE.approved_for(family, "item", "person", device)
    assert SCOPE.approved_ids(family, "item", persons) == {"all", "person"}
    assert SCOPE.approved_ids(family, "item", groups) == {"all", "group"}


def test_an_unknown_kind_is_refused(family):
    with pytest.raises(KeyError):
        SCOPE.tables("channel")
    assert SCOPE.tables("item").users == "ex_item_users"

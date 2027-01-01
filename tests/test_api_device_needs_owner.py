"""A device that lost its child or group says so until someone says whose it is (internal #771)."""
from __future__ import annotations

import pytest

import db
from api_factories import make_device, make_group, make_user

BEFORE_NEEDS_OWNER = 11


def _needs_owner(client, device_id) -> bool:
    return client.get(f"/api/v1/devices/{device_id}").get_json()["device"]["needs_owner"]


def _of_a_deleted_child(client) -> int:
    child = make_user("ava")
    device = make_device(user_id=child)
    assert client.delete(f"/api/v1/users/{child}").status_code == 200
    return device


def test_only_the_devices_of_the_deleted_child_need_an_owner(signed_in):
    others = [make_device("aa:bb:cc:dd:ee:02", user_id=make_user("ben")), make_device("aa:bb:cc:dd:ee:03")]
    device = _of_a_deleted_child(signed_in)

    assert _needs_owner(signed_in, device)
    assert [_needs_owner(signed_in, other) for other in others] == [False, False]
    listed = signed_in.get("/api/v1/devices").get_json()["items"]
    assert [item["id"] for item in listed if item["needs_owner"]] == [device]


def test_a_device_paused_on_its_own_stays_paused_and_needs_an_owner(signed_in):
    child = make_user("ava")
    device = make_device(user_id=child)
    make_device("aa:bb:cc:dd:ee:02", user_id=child)
    signed_in.post(f"/api/v1/devices/{device}/pause")

    signed_in.delete(f"/api/v1/users/{child}")

    after = signed_in.get(f"/api/v1/devices/{device}").get_json()["device"]
    assert (after["pause"]["by"], after["needs_owner"]) == ("device", True)


def _said(resp) -> list[tuple]:
    notice, said = resp.get_json()["notice"], []
    while notice:
        said.append((notice["code"], notice["params"].get("names")))
        notice = notice.get("followup")
    return said


def test_deleting_a_child_names_the_devices_without_an_owner_and_the_ones_still_paused(signed_in):
    child = make_user("ava")
    make_device("aa:bb:cc:dd:ee:01", label="Tablet", user_id=child)
    phone = make_device("aa:bb:cc:dd:ee:02", label="Phone", user_id=child)
    make_device("aa:bb:cc:dd:ee:03", label="Unfiltered", user_id=child, ignored=1)
    signed_in.post(f"/api/v1/devices/{phone}/pause")

    assert _said(signed_in.delete(f"/api/v1/users/{child}")) == [
        ("users.delete.done", None), ("devices.left.no_owner", "Phone, Tablet"), ("devices.left.still_paused", "Phone"),
    ]


def test_deleting_a_group_names_its_devices_and_one_without_devices_names_none(signed_in):
    tvs, empty = make_group("TVs"), make_group("Consoles")
    make_device(label="Living room TV", group_id=tvs)

    assert _said(signed_in.delete(f"/api/v1/groups/{tvs}")) == [
        ("groups.delete.done", None), ("devices.left.no_owner", "Living room TV")]
    assert _said(signed_in.delete(f"/api/v1/groups/{empty}")) == [("groups.delete.done", None)]


@pytest.mark.parametrize("path", ["", "/devices/{device}"], ids=["group-deleted", "taken-out-of-it"])
def test_a_device_that_lost_its_group_needs_an_owner(signed_in, path):
    group = make_group("TVs")
    device = make_device(group_id=group)

    assert signed_in.delete(f"/api/v1/groups/{group}{path.format(device=device)}").status_code == 200

    assert _needs_owner(signed_in, device)


@pytest.mark.parametrize("owner", ["child", "group", "whole-house", "not-filtered"])
def test_saying_whose_it_is_settles_it(signed_in, owner):
    device = _of_a_deleted_child(signed_in)
    assignment = {"child": lambda: f"user:{make_user('ben')}", "group": lambda: f"group:{make_group('TVs')}",
                  "whole-house": lambda: "", "not-filtered": lambda: "ignored"}[owner]()

    assert signed_in.patch(f"/api/v1/devices/{device}", json={"assignment": assignment}).status_code == 200

    assert not _needs_owner(signed_in, device)


def test_another_change_does_not_settle_it(signed_in):
    device = _of_a_deleted_child(signed_in)
    signed_in.patch(f"/api/v1/devices/{device}", json={"label": "Tablet"})
    assert _needs_owner(signed_in, device)


def test_changing_several_devices_settles_it(signed_in):
    device = _of_a_deleted_child(signed_in)
    group = make_group("TVs")
    signed_in.post("/api/v1/devices/bulk-assign-group", json={"ids": [device], "group_id": group})
    assert not _needs_owner(signed_in, device)

    signed_in.delete(f"/api/v1/groups/{group}")
    assert _needs_owner(signed_in, device)
    for ignored in (True, False):
        signed_in.post("/api/v1/devices/bulk-ignore", json={"ids": [device], "ignored": ignored})
    assert not _needs_owner(signed_in, device)


def test_one_that_is_not_filtered_does_not_ask(signed_in):
    child = make_user("ava")
    device = make_device(user_id=child, ignored=1)
    signed_in.delete(f"/api/v1/users/{child}")
    assert not _needs_owner(signed_in, device)


def test_a_database_before_it_gains_the_column_and_flags_nothing(conn):
    conn.execute("INSERT INTO devices (mac_address, created_at) VALUES ('aa:bb:cc:dd:ee:01', ?)", (db.now_iso(),))
    conn.execute("ALTER TABLE devices DROP COLUMN needs_owner")
    conn.execute(f"PRAGMA user_version = {BEFORE_NEEDS_OWNER}")

    db.init_db(conn)
    db.init_db(conn)

    assert [row["needs_owner"] for row in conn.execute("SELECT needs_owner FROM devices")] == [0]
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)

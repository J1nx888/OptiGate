"""Parents deleting safety alerts (internal #534, the internal design notes 7.4):
one by one, or the handled ones together; never a new one or one whose photo
is here by accident, and never another phone's."""
from __future__ import annotations

import pytest

import db
from conftest import API_ADMIN_USER
from services import safety_media
from services.result import ServiceError
from services.safety_vault import SafetyVault
from test_managed_devices import KIDS_FRONT, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready  # noqa: F401
from test_safety_findings import _banner, _deletion, _events, _expired, _list, sender  # noqa: F401 -- fixture
from test_safety_media import (  # noqa: F401 -- fixtures
    _announce, _code, _files, _part, _photo, _report, _upload, scanning, volumes,
)
from webapi import remote_policy
from webapi.managed_devices import MAX_ALERTS


def _base(device: int) -> str:
    return f"/api/v1/devices/{device}/managed/safety/alerts"


def _id(phone_id: str) -> int:
    return _with_conn(lambda conn: conn.execute(
        "SELECT id FROM managed_safety_alerts WHERE phone_alert_id = ?", (phone_id,)).fetchone()[0])


def _left() -> set[str]:
    return _with_conn(lambda conn: {r[0] for r in conn.execute("SELECT phone_alert_id FROM managed_safety_alerts")})


def _media_rows() -> int:
    return _with_conn(lambda conn: conn.execute("SELECT COUNT(*) FROM managed_safety_media").fetchone()[0])


def _mark(client, phone_id: str, state: str = "dismissed") -> None:
    assert client.put("/api/v1/safety-alerts/marks", json={"ids": [_id(phone_id)], "state": state}).status_code == 200


def _clear(client, device: int, *phone_ids: str):
    return client.post(f"{_base(device)}/clear", json={"ids": [_id(phone_id) for phone_id in phone_ids]})


def _messages() -> list[str]:
    return [message for _severity, message in _events()]


@pytest.fixture
def with_photo(scanning):
    """(device, phone): alert m-1 has its photo on the box."""
    device, phone = scanning
    _report(phone)
    assert _upload(phone, _photo(parts=2)).get_json()["stored"] is True
    return device, phone


def test_the_list_says_whether_its_photo_is_here_and_never_names_the_file(with_photo, signed_in):
    device, phone = with_photo
    _report(phone, "m-2", category="violence")
    phone.send("POST", "/safety/alerts", {"alerts": [_expired("e-1")]})

    listed = {a["id"]: a for a in _list(signed_in, device)}

    assert {alert_id: (alert["found_in"], alert["has_photo"]) for alert_id, alert in listed.items()} == {
        _id("m-1"): ("picture", True), _id("m-2"): ("picture", False), _id("e-1"): (None, False)}
    assert all(alert.keys().isdisjoint({"record", "name", "folder"}) for alert in listed.values())


def test_a_deleted_photo_is_no_longer_listed(with_photo, signed_in):
    device, _phone = with_photo
    signed_in.delete(f"{_base(device)}/{_id('m-1')}/photo")

    assert _list(signed_in, device)[0]["has_photo"] is False


def test_deleting_one_takes_its_photo_key_and_text(with_photo, signed_in, volumes):
    device, phone = with_photo
    _report(phone, "m-2", category="violence")
    alert = _id("m-1")

    response = signed_in.delete(f"{_base(device)}/{alert}")

    assert (response.status_code, response.get_json()["notice"]["code"]) == (200, "managed.safety.alert_deleted")
    assert _left() == {"m-2"} and _media_rows() == 0
    assert [_files(folder) for folder in volumes] == [[], []]
    assert _messages()[-1] == f"{API_ADMIN_USER} deleted safety alert {alert} of Spare phone."
    assert _code(signed_in.delete(f"{_base(device)}/{alert}")) == "managed.safety.no_such_alert"


def test_a_new_one_can_be_deleted_by_itself_and_leaves_the_banner(scanning, signed_in):
    device, phone = scanning
    _report(phone)
    assert len(_banner(signed_in)) == 1

    signed_in.delete(f"{_base(device)}/{_id('m-1')}")

    assert _left() == set() and _banner(signed_in) == []


def test_a_photo_that_cant_be_destroyed_keeps_its_alert(with_photo, signed_in, monkeypatch):
    device, _phone = with_photo

    def refuse(*_args):
        raise ServiceError("managed.safety.no_vault", "x", status=503)

    monkeypatch.setattr(SafetyVault, "destroy", refuse)

    assert signed_in.delete(f"{_base(device)}/{_id('m-1')}").status_code == 503
    assert _left() == {"m-1"}
    assert not any("deleted safety alert" in message for message in _messages())


def test_the_photo_goes_before_the_text(with_photo, signed_in, monkeypatch):
    device, _phone = with_photo
    there = []
    destroy = SafetyVault.destroy
    monkeypatch.setattr(SafetyVault, "destroy", lambda *args: there.append(_left()) or destroy(*args))

    signed_in.delete(f"{_base(device)}/{_id('m-1')}")

    assert there == [{"m-1"}]


def test_a_photo_still_arriving_is_destroyed_and_refused_after(scanning, signed_in, volumes):
    device, phone = scanning
    photo = _photo(parts=2)
    _report(phone)
    _announce(phone, photo)
    _part(phone, 0, photo[:safety_media.PART_BYTES])

    signed_in.delete(f"{_base(device)}/{_id('m-1')}")

    assert [_files(folder) for folder in volumes] == [[], []]
    assert _code(_part(phone, 1, photo[safety_media.PART_BYTES:])) == "managed.safety.no_media_wanted"
    assert _code(_announce(phone, photo)) == "managed.safety.no_media_wanted"


@pytest.mark.parametrize("state", ["reviewed", "talked", "dismissed"])
def test_clearing_deletes_every_handled_kind(scanning, signed_in, state):
    device, phone = scanning
    _report(phone, "m-1", category="violence")
    phone.send("POST", "/safety/alerts", {"alerts": [_deletion("d-1"), _expired("e-1")]})
    _report(phone, "s-1", kind="sexual_path", category="nudity")
    for phone_id in ("m-1", "d-1", "e-1", "s-1"):
        _mark(signed_in, phone_id, state)

    notice = _clear(signed_in, device, "m-1", "d-1", "e-1", "s-1").get_json()["notice"]

    assert (notice["code"], notice["params"]) == ("managed.safety.alerts_cleared", {"cleared": 4})
    assert _left() == set()
    assert _messages()[-1] == f"{API_ADMIN_USER} cleared 4 handled safety alert(s) of Spare phone."


def test_clearing_leaves_new_ones_even_when_listed(scanning, signed_in):
    device, phone = scanning
    _report(phone, "m-1", category="violence")
    _report(phone, "m-2", category="violence")
    _mark(signed_in, "m-1")
    signed_in.post(f"{_base(device)}/{_id('m-2')}/open")

    _clear(signed_in, device, "m-1", "m-2")

    assert _left() == {"m-2"}


def test_clearing_leaves_what_the_page_didnt_list(scanning, signed_in):
    device, phone = scanning
    for phone_id in ("m-1", "m-2"):
        _report(phone, phone_id, category="violence")
        _mark(signed_in, phone_id)

    _clear(signed_in, device, "m-1")

    assert _left() == {"m-2"}


def test_clearing_leaves_one_whose_photo_is_here_or_on_its_way(with_photo, signed_in, volumes):
    device, phone = with_photo
    photo = _photo(parts=2)
    _report(phone, "m-2")
    _announce(phone, photo, "m-2")
    for phone_id in ("m-1", "m-2"):
        _mark(signed_in, phone_id)

    notice = _clear(signed_in, device, "m-1", "m-2").get_json()["notice"]

    assert notice["params"] == {"cleared": 0}
    assert _left() == {"m-1", "m-2"} and len(_files(volumes[1])) == 2
    assert not any("cleared" in message for message in _messages())


def test_clearing_takes_one_whose_photo_was_deleted(with_photo, signed_in):
    device, _phone = with_photo
    signed_in.delete(f"{_base(device)}/{_id('m-1')}/photo")

    _clear(signed_in, device, "m-1")

    assert _left() == set() and _media_rows() == 0


def test_nothing_of_another_phone_is_deleted(scanning, signed_in):
    device, phone = scanning
    _report(phone, category="violence")
    _mark(signed_in, "m-1")
    other = _with_conn(lambda conn: conn.execute(
        "INSERT INTO devices (mac_address, created_at) VALUES ('02:00:00:00:00:77', ?)", (db.now_iso(),)).lastrowid)

    assert signed_in.delete(f"{_base(other)}/{_id('m-1')}").status_code == 404
    assert _clear(signed_in, other, "m-1").get_json()["notice"]["params"] == {"cleared": 0}
    assert _left() == {"m-1"}


@pytest.mark.parametrize("body", [
    pytest.param({}, id="no-ids"),
    pytest.param({"ids": []}, id="empty"),
])
def test_no_ids_clear_nothing(scanning, signed_in, body):
    device, phone = scanning
    _report(phone, category="violence")
    _mark(signed_in, "m-1")

    response = signed_in.post(f"{_base(device)}/clear", json=body)

    assert response.status_code in (200, 400)
    assert _left() == {"m-1"}


@pytest.mark.parametrize("ids", [
    pytest.param(["x"], id="a-word"),
    pytest.param("1", id="not-a-list"),
    pytest.param(list(range(1, MAX_ALERTS + 2)), id="too-many"),
])
def test_ids_that_arent_are_refused(scanning, signed_in, ids):
    device, _phone = scanning

    assert signed_in.post(f"{_base(device)}/clear", json={"ids": ids}).status_code == 400


def test_as_many_as_fit_are_taken(scanning, signed_in):
    device, _phone = scanning

    assert signed_in.post(f"{_base(device)}/clear", json={"ids": list(range(1, MAX_ALERTS + 1))}).status_code == 200


def test_only_a_signed_in_admin_and_never_on_the_kids_front(scanning, signed_in, api_app):
    device, phone = scanning
    _report(phone, category="violence")
    _mark(signed_in, "m-1")
    alert, stranger = _id("m-1"), api_app.test_client()

    assert stranger.delete(f"{_base(device)}/{alert}").status_code == 401
    assert stranger.post(f"{_base(device)}/clear", json={"ids": [alert]}).status_code == 401
    assert signed_in.delete(f"{_base(device)}/{alert}", headers=KIDS_FRONT).status_code == 404
    assert signed_in.post(f"{_base(device)}/clear", json={"ids": [alert]}, headers=KIDS_FRONT).status_code == 404
    assert _left() == {"m-1"}


def test_both_work_from_away_like_marking():
    assert {"delete_device_managed_safety_alert", "post_device_managed_safety_alerts_clear",
            "put_safety_alert_marks"} <= set(remote_policy.REMOTE_OK)

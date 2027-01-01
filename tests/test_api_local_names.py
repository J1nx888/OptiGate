"""Local DNS names API: GET/POST /api/v1/local-names and DELETE /api/v1/local-names/<id>
(dashboard/services/local_names.py)."""
from __future__ import annotations

import pytest

import db


def _set(key, value):
    conn = db.get_conn()
    try:
        db.set_setting(conn, key, value)
    finally:
        conn.close()


def _add(signed_in, name, answer, note=""):
    return signed_in.post("/api/v1/local-names", json={"name": name, "answer": answer, "note": note})


def _error(resp, status=400):
    assert resp.status_code == status, resp.get_json()
    return resp.get_json()["error"]


def _items(signed_in):
    return signed_in.get("/api/v1/local-names").get_json()["items"]


def test_needs_a_session(api_client):
    assert api_client.get("/api/v1/local-names").status_code == 401


def test_the_list_starts_empty_and_names_optigates_own_address(signed_in, monkeypatch):
    assert signed_in.get("/api/v1/local-names").get_json() == {
        "items": [], "optigate_hostname": "optigate.home", "optigate_address": None}
    monkeypatch.setenv("DASHBOARD_URL", "http://192.168.1.200:8787")
    assert signed_in.get("/api/v1/local-names").get_json()["optigate_address"] == "192.168.1.200"


def test_add_an_address_an_alias_and_a_wildcard(signed_in):
    resp = _add(signed_in, " Printer.HOME. ", "192.168.1.50", " Hall printer ")
    assert resp.status_code == 201
    notice = resp.get_json()["notice"]
    assert (notice["code"], notice["params"]) == ("local_names.added", {"name": "printer.home"})
    assert notice["followup"]["code"] == "dns.apply.not_running"
    assert _add(signed_in, "nas.home", "192.168.1.60").status_code == 201
    assert _add(signed_in, "*.lab.home", "NAS.home.").status_code == 201

    assert [(i["name"], i["answer"], i["note"]) for i in _items(signed_in)] == [
        ("*.lab.home", "nas.home", ""), ("nas.home", "192.168.1.60", ""), ("printer.home", "192.168.1.50", "Hall printer"),
    ]


@pytest.mark.parametrize("name, answer, code, field", [
    ("printer", "192.168.1.50", "local_names.bad_name", "name"),
    ("*.home", "192.168.1.50", "local_names.bad_name", "name"),
    ("lab.*.home", "192.168.1.50", "local_names.bad_name", "name"),
    ("a..home", "192.168.1.50", "local_names.bad_name", "name"),
    ("printer.home", "fd00::50", "local_names.ipv6", "answer"),
    ("printer.home", "192.168.001.050", "local_names.bad_answer", "answer"),
    ("printer.home", "http://nas.home", "local_names.bad_answer", "answer"),
    ("optigate.home", "192.168.1.50", "local_names.reserved", "name"),
    ("nas.home", "NAS.home", "local_names.self", "answer"),
    ("*.lab.home", "x.lab.home", "local_names.self", "answer"),
    ("printer.home", "", "validation.required", "answer"),
])
def test_refusals_save_nothing(signed_in, name, answer, code, field):
    error = _error(_add(signed_in, name, answer))
    assert (error["code"], error["field"]) == (code, field)
    assert _items(signed_in) == []


def test_a_name_listed_twice_is_a_conflict(signed_in):
    _add(signed_in, "nas.home", "192.168.1.60")
    error = _error(_add(signed_in, "NAS.home", "192.168.1.61"), 409)
    assert (error["code"], error["params"], error["field"]) == ("local_names.duplicate", {"name": "nas.home"}, "name")


def test_the_reserved_name_follows_the_troubleshooting_prefix(signed_in):
    _set("optigate_hostname_prefix", "gate")
    assert _error(_add(signed_in, "gate.home", "192.168.1.9"))["code"] == "local_names.reserved"
    assert _add(signed_in, "optigate.home", "192.168.1.9").status_code == 201


def test_delete_then_delete_again_is_not_found(signed_in):
    _add(signed_in, "nas.home", "192.168.1.60")
    name_id = _items(signed_in)[0]["id"]
    notice = signed_in.delete(f"/api/v1/local-names/{name_id}").get_json()["notice"]
    assert (notice["code"], notice["params"]) == ("local_names.deleted", {"name": "nas.home"})
    assert _items(signed_in) == []
    assert _error(signed_in.delete(f"/api/v1/local-names/{name_id}"), 404)["code"] == "local_names.not_found"

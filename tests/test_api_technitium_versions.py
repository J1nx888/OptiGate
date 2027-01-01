"""GET /api/v1/dns/versions, POST /dns/versions/check and /dns/versions/switch
(dashboard/webapi/technitium_versions.py)."""
from __future__ import annotations

import db
import dns_versions


def _catalog() -> None:
    conn = db.get_conn()
    try:
        dns_versions.CATALOG.save(conn, {"bundled": "15.6.0", "floor": "15.6.0", "versions": [
            {"version": "16.0.0", "server_commit": "a" * 40, "library_commit": "b" * 40, "archive_sha256": None,
             "known": False, "problem": None},
            {"version": "15.6.0", "server_commit": "c" * 40, "library_commit": "d" * 40, "archive_sha256": "1" * 64,
             "known": True, "problem": None},
        ]})
    finally:
        conn.close()


def test_the_versions_routes_need_a_session(api_client):
    assert api_client.get("/api/v1/dns/versions").status_code == 401
    assert api_client.post("/api/v1/dns/versions/switch", json={"version": "16.0.0"}).status_code == 401
    assert api_client.post("/api/v1/dns/versions/check", json={}).status_code == 401


def test_the_view_and_a_switch_through_the_api(signed_in):
    _catalog()
    body = signed_in.get("/api/v1/dns/versions").get_json()
    assert set(body) == {"bundled_version", "running", "selected", "previous", "versions", "checked_at",
                         "check_error", "check_requested_at", "job", "busy", "last_switch", "controller_up"}
    assert [row["version"] for row in body["versions"]] == ["16.0.0", "15.6.0"]
    resp = signed_in.post("/api/v1/dns/versions/switch", json={"version": "16.0.0", "from_source": True})
    assert resp.status_code == 200
    assert resp.get_json()["notice"]["code"] == "dns_versions.requested"
    assert signed_in.get("/api/v1/dns/versions").get_json()["job"]["phase"] == "queued"
    conn = db.get_conn()
    try:
        assert dns_versions.VersionRequest.load(conn).from_source is True
    finally:
        conn.close()
    conn = db.get_conn()
    try:
        request_id = dns_versions.VersionRequest.load(conn).id
        dns_versions.STATUS.save(conn, {"taken_request_id": request_id, "job": {"phase": "building", "log_tail": []}})
    finally:
        conn.close()
    again = signed_in.post("/api/v1/dns/versions/switch", json={"version": "bundled"})
    assert (again.status_code, again.get_json()["error"]["code"]) == (409, "dns_versions.busy")


def test_a_bad_version_or_from_source_is_a_field_error(signed_in):
    _catalog()
    for body, code, field in (({"version": "latest"}, "dns_versions.bad_version", "version"),
                              ({}, "validation.required", "version"),
                              ({"version": "16.0.0", "from_source": "yes"}, "validation.invalid", "from_source")):
        resp = signed_in.post("/api/v1/dns/versions/switch", json=body)
        assert resp.status_code == 400
        assert (resp.get_json()["error"]["code"], resp.get_json()["error"]["field"]) == (code, field)


def test_check_needs_the_csrf_header_and_records_the_press(signed_in):
    assert signed_in.client.post("/api/v1/dns/versions/check", json={}).status_code == 403
    resp = signed_in.post("/api/v1/dns/versions/check")
    assert (resp.status_code, resp.get_json()["notice"]["code"]) == (200, "dns_versions.check_requested")
    conn = db.get_conn()
    try:
        assert db.get_setting(conn, dns_versions.CHECK_REQUESTED_SETTING).endswith("Z")
    finally:
        conn.close()

"""Request body limits (internal #463): waitress stored any body up to 1 GiB before
Flask's own limit applied, and no front refused a large one, so any LAN
device could fill the dashboard's memory or disk through a path that needs
no sign-in. Both HAProxy fronts now refuse a body larger than its path
takes, the dashboard checks the same limits itself, and the OptiGate app's
largest request still fits."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from flask import Flask, request

import admin_sessions
from kids_front import KidsFront
from services.managed_app import UPLOAD_LIMIT_BYTES
from services.safety_media import PART_BYTES
from services.settings_backup import RESTORE_REQUEST_MAX_BYTES

REPO = Path(__file__).resolve().parent.parent
KIDS_CFG = (REPO / "dashboard-tls" / "kids.cfg").read_text()
ADMIN_CFG = (REPO / "dashboard-tls" / "haproxy.cfg").read_text()
CHUNKED_REFUSED = "http-request deny deny_status 400 if { req.hdr(transfer-encoding) -m found }"
ADMIN_MAX_BODY_BYTES = 8 * 1024 * 1024


def _section(config: str, name: str, kind: str = "frontend") -> list[str]:
    match = re.search(rf"^{kind} {name}\n(.*?)(?=^\S|\Z)", config, re.M | re.S)
    assert match, f"no {kind} {name}"
    lines = (line.strip() for line in match.group(1).splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def _flat_cap(front: list[str]) -> int:
    rule = next(line for line in front if "req.hdr_val(content-length) gt" in line)
    return int(re.search(r"gt (\d+) \}$", rule).group(1))


def _caps(front: list[str]) -> dict[str, int]:
    """Each set-var(txn.body_cap) line: its condition (or "" for the default) and its cap."""
    caps = {}
    for line in front:
        match = re.fullmatch(r"http-request set-var\(txn\.body_cap\) int\((\d+)\)(?: if (.+))?", line)
        if match:
            caps[match.group(2) or ""] = int(match.group(1))
    return caps


# ---- the fronts ----

def test_the_kids_port_refuses_chunked_bodies_and_any_larger_than_a_kids_path_takes():
    front = _section(KIDS_CFG, "kids_in")

    assert CHUNKED_REFUSED in front
    assert _flat_cap(front) == KidsFront.MAX_BODY_BYTES


def test_the_admin_ports_plain_http_front_takes_no_large_body():
    front = _section(ADMIN_CFG, "dashboard_http")

    assert CHUNKED_REFUSED in front
    assert _flat_cap(front) == KidsFront.MAX_BODY_BYTES


def test_the_admin_port_gives_each_path_the_dashboards_own_limit():
    front = _section(ADMIN_CFG, "dashboard_https")

    assert CHUNKED_REFUSED in front
    assert _caps(front) == {
        "": ADMIN_MAX_BODY_BYTES,
        "kid_path": KidsFront.MAX_BODY_BYTES,
        "restore_upload has_session": RESTORE_REQUEST_MAX_BYTES,
        "app_upload has_session": UPLOAD_LIMIT_BYTES,
    }
    assert front[-3] == "http-request deny deny_status 413 if { req.hdr_val(content-length),sub(txn.body_cap) gt 0 }"


def test_a_body_only_an_upload_may_send_goes_one_at_a_time():
    """Its session cookie can be made up, and waitress stores the body before the dashboard sees it (internal #823)."""
    front = _section(ADMIN_CFG, "dashboard_https")
    uploads = _section(ADMIN_CFG, "dashboard_uploads", "backend")

    assert front[-2:] == [
        f"use_backend dashboard_uploads if {{ req.hdr_val(content-length) gt {ADMIN_MAX_BODY_BYTES} }}",
        "default_backend dashboard",
    ]
    assert "server app 127.0.0.1:8788 maxconn 1" in uploads


def test_an_upload_that_waited_too_long_gets_an_answer_the_web_app_can_show():
    uploads = _section(ADMIN_CFG, "dashboard_uploads", "backend")
    answer = next(line for line in uploads if line.startswith("http-error status 503 "))
    error = json.loads(re.search(r"string '(.+)'$", answer).group(1))["error"]
    strings = json.loads((REPO / "spa/src/i18n/locales/en/server.json").read_text(encoding="utf-8"))

    group, _, name = error["code"].partition(".")
    assert strings[group][name] == error["text"]


def test_the_admin_ports_path_lists_are_the_dashboards_own():
    front = _section(ADMIN_CFG, "dashboard_https")

    def paths(acl: str) -> tuple[str, ...]:
        return tuple(next(line for line in front if line.startswith(f"acl {acl} ")).split()[3:])

    assert paths("kid_path path") == KidsFront.EXACT
    assert paths("kid_path path_beg") == KidsFront.PREFIXES
    assert paths("restore_upload") == ("/api/v1/settings/backup/restore/preview", "/api/v1/settings/backup/restore")
    assert paths("app_upload") == ("/api/v1/away-from-home/app",)
    assert f"acl has_session req.cook({admin_sessions.COOKIE_NAME}) -m found" in front


def test_waitress_stores_no_body_larger_than_the_largest_upload(conn):
    import dashboard

    assert dashboard.ADMIN_MAX_BODY_BYTES == ADMIN_MAX_BODY_BYTES
    assert dashboard._waitress_options("127.0.0.1", 8788)["max_request_body_size"] == UPLOAD_LIMIT_BYTES
    assert max(_caps(_section(ADMIN_CFG, "dashboard_https")).values()) == UPLOAD_LIMIT_BYTES


# ---- the OptiGate app still fits ----

def test_every_request_the_optigate_app_sends_fits_a_kids_path():
    import managed_api

    for largest in (PART_BYTES, managed_api.MAX_ALERTS_BYTES, managed_api.MAX_CONVERSATION_BYTES):
        assert largest <= KidsFront.MAX_BODY_BYTES


def test_a_phones_app_list_at_its_largest_fits_a_kids_path():
    import managed_api

    longest_package, long_label = 255, 100
    one_app = len('{"package":"","label":"","preloaded":false,"pausable":false},') + longest_package + long_label

    assert managed_api.MAX_APPS * one_app <= KidsFront.MAX_BODY_BYTES


# ---- the dashboard's own check ----

def _reads_its_body() -> Flask:
    app = Flask(__name__)
    KidsFront().guard(app)

    @app.post("/<path:path>")
    def read(path):
        return {"read": len(request.get_data())}

    return app


@pytest.mark.parametrize("path", ["managed/api/v1/heartbeat", "kids/api/v1/requests", "watch/api/v1/ask"])
def test_the_dashboard_refuses_a_kids_path_body_over_its_limit(path):
    client = _reads_its_body().test_client()

    over = client.post(f"/{path}", data=b"x" * (KidsFront.MAX_BODY_BYTES + 1))
    under = client.post(f"/{path}", data=b"x" * KidsFront.MAX_BODY_BYTES)

    assert (over.status_code, under.status_code) == (413, 200)


def test_the_public_approval_form_refuses_a_body_over_the_kids_limit(api_client):
    resp = api_client.post("/blocked/request-approval", data=b"x" * (KidsFront.MAX_BODY_BYTES + 1),
                           content_type="application/x-www-form-urlencoded")

    assert resp.status_code == 413


def test_an_admin_route_refuses_a_body_over_the_admin_limit(signed_in):
    resp = signed_in.put("/api/v1/settings/filtering", data=b"x" * (ADMIN_MAX_BODY_BYTES + 1),
                         content_type="application/json")

    assert resp.status_code == 413


def test_a_backup_larger_than_the_admin_limit_still_reaches_the_restore(signed_in):
    import io

    big = io.BytesIO(b"x" * (ADMIN_MAX_BODY_BYTES + 1))
    resp = signed_in.post("/api/v1/settings/backup/restore/preview", data={"backup_file": (big, "b.zip")},
                          content_type="multipart/form-data")

    assert resp.get_json()["error"]["code"] == "settings.restore.not_zip"

"""A refused Discord server on the Kids Dashboard, step B5a of internal #140
(design Q5; mockup approved 2026-11-27): "Blocked lately" lists it with
Ask until it is approved for the child, the ask is the Report's own
request mark, and its server id is never looked up as a Crunchyroll show."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from services import report
from services.kid_home import KidDevice, KidRequests, ServiceTiles

import db
import identity
import integration_switch as switch
from og_integrations.discord import decision

IP = "127.0.0.1"
MAC = "aa:bb:cc:dd:41:01"
SERVER = "1000000000000000001"


@pytest.fixture(autouse=True)
def no_crunchyroll(monkeypatch):
    """A Discord server id must never be asked of Crunchyroll."""
    def refuse(series_id):
        raise AssertionError(f"asked Crunchyroll for {series_id}")
    monkeypatch.setattr(report.cr_api, "series_title", refuse)


@pytest.fixture
def kid(conn):
    """Discord on for a kid with one tablet."""
    user_id = conn.execute("INSERT INTO users (username, password_hash, display_name, created_at) "
                           "VALUES ('kid1', 'x', 'Alex', ?)", (db.now_iso(),)).lastrowid
    device_id = conn.execute(
        "INSERT INTO devices (mac_address, label, user_id, bump_enabled, is_authenticated, created_at) "
        "VALUES (?, 'Tablet', ?, 1, 1, ?)", (MAC, user_id, db.now_iso())).lastrowid
    identity.record_binding(conn, MAC, IP, source="rtnetlink")
    with db.transaction(conn):
        switch.set_enabled(conn, "discord", True)
        switch.set_person(conn, "discord", user_id, True)
    return {"user_id": user_id, "device_id": device_id}


def _refused(conn, kid, *, reason=decision.SERVER_NOT_APPROVED, server=SERVER, name="Pixel Club"):
    stamp = (datetime.now(timezone.utc) - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    row_id = conn.execute(
        "INSERT INTO access_log (ts, user_id, device_id, username, domain, path, series_id, series_name, allowed, "
        "reason, ip_address) VALUES (?, ?, ?, 'kid1', 'discord.com', '/api/v9/invites/ab…', ?, ?, 0, ?, ?)",
        (stamp, kid["user_id"], kid["device_id"], server, name, reason, IP)).lastrowid
    conn.commit()
    return row_id


def _kid_requests(conn):
    return KidRequests(conn, KidDevice.at(conn, IP), IP)


def _approve(conn, kid):
    conn.execute("INSERT OR IGNORE INTO dc_servers (server_id, name, first_seen_at) VALUES (?, 'Pixel Club', ?)",
                 (SERVER, db.now_iso()))
    conn.execute("INSERT INTO dc_approvals (user_id, server_id, approved_at) VALUES (?, ?, ?)",
                 (kid["user_id"], SERVER, db.now_iso()))
    conn.commit()


def test_a_refused_server_is_listed_by_its_name_with_ask(conn, kid):
    row_id = _refused(conn, kid)
    assert _kid_requests(conn).to_json()["recent"] == [{
        "id": row_id, "site": "discord.com", "show": "Pixel Club",
        "cause": {"kind": "integration", "integration": "discord", "name": "Pixel Club",
                  "detail": "join"}, "ask": "can",
    }]


def test_a_server_known_only_by_its_id_is_listed_without_a_name(conn, kid):
    _refused(conn, kid, reason=decision.PREVIEW_NOT_APPROVED, name=None)
    [item] = _kid_requests(conn).to_json()["recent"]
    assert item["show"] is None and item["cause"]["name"] == ""
    assert item["cause"]["detail"] == "preview"


def test_an_approved_server_leaves_the_list(conn, kid):
    _refused(conn, kid)
    _approve(conn, kid)
    assert _kid_requests(conn).to_json()["recent"] == []


def test_switched_off_nothing_is_listed(conn, kid):
    _refused(conn, kid)
    with db.transaction(conn):
        switch.set_person(conn, "discord", kid["user_id"], False)
    assert _kid_requests(conn).to_json()["recent"] == []


@pytest.mark.parametrize("reason", [decision.INVITE_UNKNOWN, decision.LOOKUP_FAILED, decision.UNKNOWN_JOIN_ROUTE])
def test_a_refusal_with_nothing_to_approve_is_not_listed(conn, kid, reason):
    _refused(conn, kid, reason=reason, server=None, name=None)
    assert _kid_requests(conn).to_json()["recent"] == []


def test_asking_is_the_reports_request_and_its_answer_comes_back(conn, kid):
    row_id = _refused(conn, kid)
    _kid_requests(conn).ask_for_recent(row_id)
    [request] = _kid_requests(conn).to_json()["requests"]
    assert (request["state"], request["show"], request["integration"]) == ("waiting", "Pixel Club", "discord")
    assert _kid_requests(conn).to_json()["recent"][0]["ask"] == "waiting"

    outcome = report.approve(conn, row_id, "user")
    assert outcome.notice.code == "discord.server.approved"
    [request] = _kid_requests(conn).to_json()["requests"]
    assert request["state"] == "approved"
    assert _kid_requests(conn).to_json()["recent"] == []


def test_the_report_never_looks_a_server_id_up_as_a_show(conn, kid):
    rows = conn.execute("SELECT * FROM access_log WHERE id = ?", (_refused(conn, kid, name=None),)).fetchall()
    assert report.resolve_series_names(conn, rows) == {}


def _discord_tile(conn):
    [tile] = [tile for tile in ServiceTiles(conn, KidDevice.at(conn, IP)).to_json() if tile["key"] == "discord"]
    return tile


def test_the_tile_counts_the_servers_approved_for_the_child(conn, kid):
    assert _discord_tile(conn)["count"] == 0
    _approve(conn, kid)
    assert _discord_tile(conn)["count"] == 1

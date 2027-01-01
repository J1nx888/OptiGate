"""The Report's Approve on a refused Discord join, step B4c of internal #140
(report_approve.py through dashboard/services/report.py). Discord's API is
faked: no test here reaches it."""
from __future__ import annotations

import pytest
from services import report
from services.result import ServiceError

import db
import integration_registry as registry
import integration_switch as switch
from og_integrations.discord import decision, lookup

SERVER = "1000000000000000001"


@pytest.fixture(autouse=True)
def no_discord(monkeypatch):
    """Nothing reaches Discord; an unknown server stays unnamed."""
    monkeypatch.setattr(lookup.DiscordApi, "get", lambda self, path, headers=None: lookup._Answer(404, b"{}"))


def _user(conn, name):
    return conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
                        (name, name.title(), db.now_iso())).lastrowid


def _refused(conn, user_id, reason=decision.SERVER_NOT_APPROVED, server=SERVER, name="Example Server"):
    return conn.execute(
        "INSERT INTO access_log (ts, user_id, username, domain, path, series_id, series_name, allowed, reason) "
        "VALUES (?, ?, 'kid', 'discord.com', '/api/v9/invites/ab…', ?, ?, 0, ?)",
        (db.now_iso(), user_id, server, name, reason)).lastrowid


def _approvals(conn):
    return sorted(tuple(row) for row in conn.execute("SELECT user_id, server_id FROM dc_approvals"))


@pytest.fixture
def kids(conn):
    """Discord on for two kids; a third person it isn't on for."""
    kid, sibling, parent = _user(conn, "kid"), _user(conn, "sibling"), _user(conn, "parent")
    with db.transaction(conn):
        switch.set_enabled(conn, "discord", True)
        switch.set_person(conn, "discord", kid, True)
        switch.set_person(conn, "discord", sibling, True)
    return kid, sibling, parent


@pytest.mark.parametrize("reason", [decision.SERVER_NOT_APPROVED, decision.PREVIEW_NOT_APPROVED])
def test_a_refused_join_or_preview_is_approved_for_that_person(conn, kids, reason):
    kid, _, _ = kids
    outcome = report.approve(conn, _refused(conn, kid, reason), "user")
    assert isinstance(outcome, report.Approved) and outcome.notice.code == "discord.server.approved"
    assert _approvals(conn) == [(kid, SERVER)]
    # Never read as a Crunchyroll show.
    assert conn.execute("SELECT COUNT(*) FROM user_shows").fetchone()[0] == 0


def test_for_everyone_is_everyone_discord_is_switched_on_for(conn, kids):
    kid, sibling, parent = kids
    report.approve(conn, _refused(conn, kid), "global")
    assert _approvals(conn) == sorted([(kid, SERVER), (sibling, SERVER)])
    assert parent not in dict(_approvals(conn))


def test_a_server_known_only_by_its_id_is_approved_by_its_id(conn, kids):
    kid, _, _ = kids
    outcome = report.approve(conn, _refused(conn, kid, name=None), "user")
    assert outcome.notice.params["title"] == f"Server {SERVER}"
    assert _approvals(conn) == [(kid, SERVER)]


def test_a_device_has_no_discord_approval(conn, kids):
    kid, _, _ = kids
    # A device in a group belongs to no person (the devices table allows one or the other).
    group = conn.execute("INSERT INTO groups (name, created_at) VALUES ('Tablets', ?)", (db.now_iso(),)).lastrowid
    device = conn.execute("INSERT INTO devices (mac_address, group_id, created_at) VALUES ('aa:bb:cc:00:00:01', ?, ?)",
                          (group, db.now_iso())).lastrowid
    log_id = _refused(conn, kid)
    conn.execute("UPDATE access_log SET device_id = ? WHERE id = ?", (device, log_id))
    with pytest.raises(ServiceError) as refused:
        report.approve(conn, log_id, "device")
    assert refused.value.code == "discord.report.needs_person" and _approvals(conn) == []


def test_a_refusal_without_a_server_names_nothing_to_approve(conn, kids):
    kid, _, _ = kids
    with pytest.raises(ServiceError) as refused:
        report.approve(conn, _refused(conn, kid, server=None), "user")
    assert refused.value.code == "discord.report.no_server"


@pytest.mark.parametrize("reason", [decision.INVITE_UNKNOWN, decision.LOOKUP_FAILED, decision.UNKNOWN_JOIN_ROUTE])
def test_the_other_refusals_stay_unapprovable(conn, kids, reason):
    kid, _, _ = kids
    with pytest.raises(ServiceError) as refused:
        report.approve(conn, _refused(conn, kid, reason, server=None), "user")
    assert refused.value.code == "report.approve.unapprovable"


def test_the_report_offers_approve_on_exactly_the_approvable_refusals():
    assert set(report.FOLDER_APPROVERS) >= {decision.SERVER_NOT_APPROVED, decision.PREVIEW_NOT_APPROVED}
    assert not set(report.FOLDER_APPROVERS) & set(report.UNAPPROVABLE_REASONS)


def test_a_discord_row_links_the_server_not_another_service(conn, kids):
    kid, _, _ = kids
    row = conn.execute("SELECT * FROM access_log WHERE id = ?", (_refused(conn, kid),)).fetchone()
    assert report.item_of(row) == {"integration": "discord", "kind": "server", "name": "Discord"}
    assert registry.admin_links()["discord"]["server"] == "https://discord.com/channels/{id}"

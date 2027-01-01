"""Integrations > Discord, step B4a of internal #140: the admin service
(admin.py) and its API (webapi.py). The switches, approvals per person
(by a pasted invite, by a server's id, "Change who"), kids' requests and
the credentials. Discord's API is faked: no test here reaches it."""
from __future__ import annotations

import json

import pytest
from services.result import ServiceError

import db
import integration_registry as registry
import stored_secrets
from og_integrations.discord import admin, config, lookup
from og_integrations.discord.admin import DiscordAdmin, InviteText

DISCORD = "discord"
SERVER = "1000000000000000001"
CODE = "abcdefgh"
CLIENT_ID = "1000000000000000009"
SECRET = "client-secret-0000000000000000"
BOT_TOKEN = "bot.token-" + "x" * 60


class FakeDiscord:
    """Discord's API: answers by path, and what was asked (paths only)."""

    def __init__(self) -> None:
        self.answers: dict[str, lookup._Answer] = {}
        self.asked: list[str] = []

    def get(self, path, headers=None):
        self.asked.append(path)
        key = path.split("?", 1)[0]
        return self.answers.get(key, lookup._Answer(404, b'{"code": 10006}'))

    def invite(self, code=CODE, server=SERVER, name="Example Server", nsfw_level=0):
        self.answers[f"/invites/{code}"] = lookup._Answer(200, json.dumps({
            "type": 0, "code": code, "expires_at": None,
            "guild": {"id": server, "name": name, "icon": "a1", "nsfw_level": nsfw_level}}).encode())

    def preview(self, server=SERVER, name="Previewed Server"):
        self.answers[f"/guilds/{server}/preview"] = lookup._Answer(
            200, json.dumps({"id": server, "name": name, "icon": "b2"}).encode())


@pytest.fixture
def discord(monkeypatch) -> FakeDiscord:
    fake = FakeDiscord()
    monkeypatch.setattr(lookup.DiscordApi, "get", fake.get)
    return fake


def _user(conn, name):
    return conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
                        (name, name.title(), db.now_iso())).lastrowid


def _approvals(conn):
    return sorted(tuple(row) for row in conn.execute("SELECT user_id, server_id FROM dc_approvals"))


def _service(conn):
    return DiscordAdmin(conn)


# ---- pasted invites ----

@pytest.mark.parametrize("text", [
    f"https://discord.gg/{CODE}", f"discord.gg/{CODE}", f"https://discord.com/invite/{CODE}",
    f"https://www.discord.com/invite/{CODE}?event=1", f"https://discordapp.com/invite/{CODE}", CODE, f"  {CODE} ",
])
def test_an_invite_is_read_from_every_link_shape(text):
    assert InviteText.code(text).value == CODE


@pytest.mark.parametrize("text", [
    "", "https://evil.example/invite/abcdefgh", "https://discord.com/channels/1/2", "https://discord.gg/",
    "https://discord.gg/abc/def", "https://discord.com/invite/a.b", "not a code at all",
    "https://[x/invite/abcdefgh",
])
def test_anything_else_is_not_an_invite(text):
    assert InviteText.code(text) is None


# ---- the page ----

def test_the_view_never_carries_a_secret(conn):
    db.set_setting(conn, config.CLIENT_ID_SETTING, CLIENT_ID)
    stored_secrets.set_secret(conn, config.CLIENT_SECRET_SETTING, SECRET)
    stored_secrets.set_secret(conn, config.BOT_TOKEN_SETTING, BOT_TOKEN)
    view = _service(conn).view()
    assert (view["enabled"], view["credentials_set"], view["bot_token_set"]) == (False, True, True)
    text = json.dumps(view)
    assert SECRET not in text and BOT_TOKEN not in text and CLIENT_ID not in text


def test_people_show_who_is_on_and_which_devices_cannot_be_checked(conn):
    kid = _user(conn, "kid")
    conn.execute("INSERT INTO devices (mac_address, user_id, label, bump_enabled, is_authenticated, created_at) "
                 "VALUES ('aa:bb:cc:00:00:01', ?, 'Tablet', 0, 1, ?)", (kid, db.now_iso()))
    service = _service(conn)
    service.set_enabled(True)
    service.update_person(kid, True)
    [person] = service.view()["people"]
    assert person["enabled"] is True and person["approved_servers"] == 0
    assert person["devices"] == [{"id": person["devices"][0]["id"], "label": "Tablet", "bump_eligible": False}]


# ---- the switches ----

def test_discord_switches_on_without_credentials(conn):
    """Join control needs no login: the invite lookup is Discord's
    no-login one."""
    _service(conn).set_enabled(True)
    assert registry.enabled(conn, DISCORD)


def test_a_person_is_switched_only_while_discord_is_on(conn):
    kid = _user(conn, "kid")
    with pytest.raises(ServiceError) as refused:
        _service(conn).update_person(kid, True)
    assert refused.value.code == "discord.disabled"
    _service(conn).set_enabled(True)
    _service(conn).update_person(kid, True)
    assert registry.enabled_for_user(conn, DISCORD, kid)


# ---- approving by invite ----

def test_a_pasted_invite_approves_its_server_for_the_chosen_people(conn, discord):
    discord.invite(nsfw_level=3)
    kid, sibling, other = _user(conn, "kid"), _user(conn, "sibling"), _user(conn, "other")
    notice = _service(conn).approve_invite(f"https://discord.gg/{CODE}", {kid, sibling})
    assert notice.code == "discord.server.approved"
    assert notice.params == {"title": "Example Server", "names": "Kid, Sibling"}
    assert _approvals(conn) == [(kid, SERVER), (sibling, SERVER)]
    [server] = _service(conn).view()["servers"]
    assert server["name"] == "Example Server" and server["age_restricted"] is True
    assert [p["id"] for p in server["people"]] == [kid, sibling] and other not in [p["id"] for p in server["people"]]


@pytest.mark.parametrize("text, code", [
    ("https://evil.example/x", "discord.invite.bad"),
    (f"https://discord.gg/{CODE}", "discord.invite.unknown"),
])
def test_an_invite_that_names_no_server_approves_nothing(conn, discord, text, code):
    kid = _user(conn, "kid")
    with pytest.raises(ServiceError) as refused:
        _service(conn).approve_invite(text, {kid})
    assert refused.value.code == code and _approvals(conn) == []


def test_an_approval_needs_someone(conn, discord):
    discord.invite()
    with pytest.raises(ServiceError) as refused:
        _service(conn).approve_invite(CODE, set())
    assert refused.value.code == "discord.access.required"
    with pytest.raises(ServiceError) as refused:
        _service(conn).approve_invite(CODE, {999})
    assert refused.value.code == "discord.person.not_found"


# ---- approving by id, changing who, removing ----

def test_a_server_known_only_by_its_id_is_named_by_the_bot_when_there_is_one(conn, discord):
    kid = _user(conn, "kid")
    notice = _service(conn).approve_server(SERVER, {kid})
    assert notice.params["title"] == f"Server {SERVER}" and discord.asked == []
    assert _service(conn).view()["servers"][0]["name"] is None

    other = "1000000000000000002"
    stored_secrets.set_secret(conn, config.BOT_TOKEN_SETTING, BOT_TOKEN)
    discord.preview(server=other)
    assert _service(conn).approve_server(other, {kid}).params["title"] == "Previewed Server"


def test_change_who_sets_exactly_those_people_and_none_removes_it(conn, discord):
    discord.invite()
    kid, sibling = _user(conn, "kid"), _user(conn, "sibling")
    service = _service(conn)
    service.approve_invite(CODE, {kid})
    service.set_server_people(SERVER, {sibling})
    assert _approvals(conn) == [(sibling, SERVER)]
    assert service.set_server_people(SERVER, set()).code == "discord.server.removed"
    assert _approvals(conn) == [] and service.view()["servers"] == []


def test_an_unknown_server_cannot_be_changed(conn):
    for call in (lambda s: s.set_server_people(SERVER, {1}), lambda s: s.remove_server(SERVER),
                 lambda s: s.approve_server("../x", {1})):
        with pytest.raises(ServiceError) as refused:
            call(_service(conn))
        assert refused.value.code == "discord.server.not_found"


# ---- requests ----

def _ask(conn, user_id, server=SERVER, name="Asked Server", reason="dc_server_not_approved"):
    """A refused join the child asked about: the Report's request mark."""
    return conn.execute(
        "INSERT INTO access_log (ts, user_id, username, domain, path, series_id, series_name, allowed, reason, "
        "approval_requested_at) VALUES (?, ?, 'kid', 'discord.com', '/api/v9/invites/ab…', ?, ?, 0, ?, ?)",
        (db.now_iso(), user_id, server, name, reason, db.now_iso())).lastrowid


def test_approving_a_request_approves_the_server_for_the_child_who_asked(conn, discord):
    kid, sibling = _user(conn, "kid"), _user(conn, "sibling")
    conn.execute("INSERT INTO dc_servers (server_id, name, first_seen_at) VALUES (?, 'Asked Server', ?)",
                 (SERVER, db.now_iso()))
    log_id = _ask(conn, kid)
    service = _service(conn)
    service.set_enabled(True)
    assert service.pending_request_count() == 1
    [listed] = service.view()["requests"]
    assert (listed["id"], listed["name"], listed["requester"]["name"]) == (log_id, "Asked Server", "Kid")

    assert service.decide_request(log_id, "approve").code == "discord.server.approved"
    assert _approvals(conn) == [(kid, SERVER)] and sibling not in dict(_approvals(conn))
    assert service.pending_request_count() == 0
    # The Report's own request is answered too: the Kids Dashboard says yes.
    row = conn.execute("SELECT approval_requested_at, approval_answer FROM access_log WHERE id = ?",
                       (log_id,)).fetchone()
    assert (row["approval_requested_at"], row["approval_answer"]) == (None, "approved")
    with pytest.raises(ServiceError) as refused:
        service.decide_request(log_id, "decline")
    assert refused.value.code == "discord.request.already_decided"


def test_declining_a_request_approves_nothing_and_dismisses_it_in_the_report(conn):
    kid = _user(conn, "kid")
    log_id = _ask(conn, kid, reason="dc_preview_not_approved")
    assert _service(conn).decide_request(log_id, "decline").code == "discord.request.declined"
    assert _approvals(conn) == []
    answer = conn.execute("SELECT approval_answer FROM access_log WHERE id = ?", (log_id,)).fetchone()[0]
    assert answer == "dismissed"


def test_only_discords_own_asks_are_listed(conn):
    kid = _user(conn, "kid")
    conn.execute("INSERT INTO access_log (ts, user_id, username, domain, path, allowed, reason, "
                 "approval_requested_at) VALUES (?, ?, 'kid', 'games.example', '/', 0, 'category', ?)",
                 (db.now_iso(), kid, db.now_iso()))
    _ask(conn, kid, reason="dc_invite_unknown")
    assert _service(conn).view()["requests"] == []
    with pytest.raises(ServiceError) as refused:
        _service(conn).decide_request(1, "approve")
    assert refused.value.code == "discord.request.not_found"


# ---- credentials ----

def test_the_client_id_and_secret_are_checked_for_shape_and_stored_encrypted(conn):
    service = _service(conn)
    for client_id, secret, code in (("abc", SECRET, "discord.credentials.bad_client_id"),
                                    (CLIENT_ID, "short", "discord.credentials.bad_secret")):
        with pytest.raises(ServiceError) as refused:
            service.set_credentials(client_id, secret)
        assert refused.value.code == code
    service.set_credentials(CLIENT_ID, SECRET)
    assert SECRET not in db.get_setting(conn, config.CLIENT_SECRET_SETTING)
    assert service.view()["credentials_set"] is True
    service.remove_credentials()
    assert service.view()["credentials_set"] is False


def test_the_bot_token_is_kept_only_once_discord_accepts_it(conn, discord):
    service = _service(conn)
    discord.answers["/users/@me"] = lookup._Answer(401, b"{}")
    with pytest.raises(ServiceError) as refused:
        service.set_bot_token(BOT_TOKEN)
    assert refused.value.code == "discord.bot_token.rejected"
    assert service.view()["bot_token_set"] is False

    discord.answers["/users/@me"] = lookup._Answer(200, b'{"id": "1", "bot": true}')
    assert service.set_bot_token(BOT_TOKEN).code == "discord.bot_token.saved"
    assert BOT_TOKEN not in db.get_setting(conn, config.BOT_TOKEN_SETTING)
    assert stored_secrets.get_secret(conn, config.BOT_TOKEN_SETTING) == BOT_TOKEN
    service.remove_bot_token()
    assert service.view()["bot_token_set"] is False


# ---- the API ----

def test_the_api_round_trip_never_answers_with_a_secret(signed_in, discord):
    base = "/api/v1/integrations/discord"
    assert signed_in.put(base + "/enabled", json={"enabled": True}).status_code == 200
    assert signed_in.put(base + "/credentials",
                         json={"client_id": CLIENT_ID, "client_secret": SECRET}).status_code == 200
    discord.answers["/users/@me"] = lookup._Answer(200, b'{"id": "1"}')
    resp = signed_in.put(base + "/bot-token", json={"token": BOT_TOKEN})
    assert resp.status_code == 200 and BOT_TOKEN not in resp.get_data(as_text=True)

    view = signed_in.get(base)
    assert view.status_code == 200
    text = view.get_data(as_text=True)
    assert SECRET not in text and BOT_TOKEN not in text and CLIENT_ID not in text
    assert view.get_json()["enabled"] is True


def test_the_api_approves_a_pasted_invite_and_changes_who(signed_in, discord):
    discord.invite()
    kid = _user(db.get_conn(), "kid")  # the API app's own database
    base = "/api/v1/integrations/discord"
    resp = signed_in.post(base + "/servers/invite", json={"invite": f"https://discord.gg/{CODE}", "user_ids": [kid]})
    assert resp.status_code == 201, resp.get_json()
    assert signed_in.get(base).get_json()["servers"][0]["server_id"] == SERVER
    assert signed_in.put(f"{base}/servers/{SERVER}/people", json={"user_ids": []}).status_code == 200
    assert signed_in.get(base).get_json()["servers"] == []


def test_a_request_answer_is_one_of_two_actions(signed_in):
    resp = signed_in.post("/api/v1/integrations/discord/requests/1/decision", json={"action": "join_for_them"})
    assert resp.status_code == 400


def test_the_sidebar_counts_waiting_requests_only_while_discord_is_on(conn):
    from og_integrations.discord import webapi
    kid = _user(conn, "kid")
    _ask(conn, kid)
    assert webapi.pending_requests(conn) == 0
    _service(conn).set_enabled(True)
    assert webapi.pending_requests(conn) == 1

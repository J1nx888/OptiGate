"""A child's connected Discord account, step B6a of internal #140 (accounts.py,
kids_api.py, controller.py, and the admin page's part in admin.py).
Discord's API is faked: no test here reaches it, and no real code, token
or account is used."""
from __future__ import annotations

import json
import logging
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import API_ADMIN_PASSWORD, API_ADMIN_USER, ApiSession

import db
import integration_switch as switch
import stored_secrets
from og_integrations.discord import config, lookup
from og_integrations.discord.accounts import CALLBACK_PATH, CONNECT_PATH, Accounts, ConnectStates
from og_integrations.discord.controller import AccountCheck
from og_integrations.discord.lookup import UtcTime

IP = "127.0.0.1"
OTHER_IP = "127.0.0.2"
CLIENT_ID = "1000000000000000009"
SECRET = "client-secret-0000000000000000"
CODE = "code-from-discord"
SERVER_A, SERVER_B, SERVER_C = "1000000000000000001", "1000000000000000002", "1000000000000000003"


def _answer(status, body):
    return lookup._Answer(status, json.dumps(body).encode())


class FakeDiscord:
    """Discord's OAuth2 endpoints and the account's two reads."""

    def __init__(self) -> None:
        self.forms: list[tuple[str, dict]] = []
        self.servers = [{"id": SERVER_A, "name": "Pixel Club", "icon": "a1"},
                        {"id": SERVER_B, "name": "Gaming Hub", "icon": None}]
        self.scope = "identify guilds"
        self.refresh_status = 200
        self.revoke_status = 200
        self.issued = 0

    def get(self, path, headers=None):
        assert headers["Authorization"].startswith("Bearer access-")
        if path == "/users/@me":
            return _answer(200, {"id": "2000000000000000001", "username": "pixelfan"})
        if path.startswith("/users/@me/guilds"):
            return _answer(200, self.servers)
        return _answer(404, {})

    def post_form(self, path, form, headers=None):
        assert headers["Authorization"].startswith("Basic ")
        self.forms.append((path, dict(form)))
        if path == "/oauth2/token/revoke":
            return _answer(self.revoke_status, {})
        if form["grant_type"] == "authorization_code" and form["code"] != CODE:
            return _answer(400, {"error": "invalid_grant"})
        if form["grant_type"] == "refresh_token" and self.refresh_status != 200:
            return _answer(self.refresh_status, {"error": "invalid_grant"})
        self.issued += 1
        return _answer(200, {"access_token": f"access-{self.issued}", "refresh_token": f"refresh-{self.issued}",
                             "token_type": "Bearer", "expires_in": 604800, "scope": self.scope})


@pytest.fixture
def discord(monkeypatch) -> FakeDiscord:
    fake = FakeDiscord()
    monkeypatch.setattr(lookup.DiscordApi, "get", lambda self, path, headers=None: fake.get(path, headers))
    monkeypatch.setattr(lookup.DiscordApi, "post_form",
                        lambda self, path, form, headers=None: fake.post_form(path, form, headers))
    return fake


def _device(conn, user_id, mac, ip):
    device_id = conn.execute(
        "INSERT INTO devices (mac_address, label, user_id, bump_enabled, is_authenticated, created_at) "
        "VALUES (?, 'Tablet', ?, 1, 1, ?)", (mac, user_id, db.now_iso())).lastrowid
    conn.execute(
        "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, "
        "active) VALUES (?, ?, ?, ?, ?, 'snapshot', 1)", (device_id, mac, ip, db.now_iso(), db.now_iso()))
    return device_id


@pytest.fixture
def kid():
    """Discord on and set up for a kid with a tablet at IP, a sibling's
    laptop at OTHER_IP. Committed: the app's own connections read it."""
    conn = db.get_conn()
    user_id = conn.execute("INSERT INTO users (username, password_hash, display_name, created_at) "
                           "VALUES ('kid1', 'x', 'Alex', ?)", (db.now_iso(),)).lastrowid
    sibling = conn.execute("INSERT INTO users (username, password_hash, display_name, created_at) "
                           "VALUES ('kid2', 'x', 'Sam', ?)", (db.now_iso(),)).lastrowid
    device_id = _device(conn, user_id, "aa:bb:cc:dd:42:01", IP)
    _device(conn, sibling, "aa:bb:cc:dd:42:02", OTHER_IP)
    conn.commit()
    with db.transaction(conn):
        switch.set_enabled(conn, "discord", True)
        switch.set_person(conn, "discord", user_id, True)
        switch.set_person(conn, "discord", sibling, True)
        db.set_setting(conn, config.CLIENT_ID_SETTING, CLIENT_ID)
        stored_secrets.set_secret(conn, config.CLIENT_SECRET_SETTING, SECRET)
    conn.commit()
    conn.close()
    return {"user_id": user_id, "device_id": device_id, "sibling": sibling}


def _start(client, ip=IP):
    return client.get(CONNECT_PATH, environ_base={"REMOTE_ADDR": ip})


def _state_of(response) -> str:
    return parse_qs(urlsplit(response.headers["Location"]).query)["state"][0]


def _back(response) -> str:
    assert response.status_code == 302
    location = response.headers["Location"]
    assert CODE not in location and "state" not in location
    return parse_qs(urlsplit(location).query)["discord"][0]


def _connect(client, ip=IP, code=CODE):
    state = _state_of(_start(client, ip))
    return client.get(CALLBACK_PATH, query_string={"code": code, "state": state}, environ_base={"REMOTE_ADDR": ip})


def _account(user_id):
    conn = db.get_conn()
    try:
        return conn.execute("SELECT * FROM dc_accounts WHERE user_id = ?", (user_id,)).fetchone()
    finally:
        conn.close()


def _memberships(user_id):
    conn = db.get_conn()
    try:
        return {row["server_id"]: row["gone_since"] for row in conn.execute(
            "SELECT * FROM dc_memberships WHERE user_id = ?", (user_id,))}
    finally:
        conn.close()


# ---- connecting ----

def test_connect_sends_the_browser_to_discords_consent_screen_for_two_scopes(api_client, kid, discord):
    response = _start(api_client)
    assert response.status_code == 302, response.data
    sent = urlsplit(response.headers["Location"])
    asked = parse_qs(sent.query)
    assert f"{sent.scheme}://{sent.netloc}{sent.path}" == config.OAUTH_AUTHORIZE_URL
    assert asked["client_id"] == [CLIENT_ID] and asked["scope"] == ["identify guilds"]
    assert asked["redirect_uri"][0].endswith(CALLBACK_PATH) and asked["redirect_uri"][0].startswith("https://")
    assert SECRET not in response.headers["Location"]
    assert discord.forms == []


def test_the_code_is_exchanged_on_the_box_and_the_token_kept_encrypted(api_client, kid, discord):
    assert _back(_connect(api_client)) == "connected"

    [(path, form)] = [sent for sent in discord.forms if sent[0] == "/oauth2/token"]
    assert form["code"] == CODE and form["redirect_uri"].endswith(CALLBACK_PATH)
    account = _account(kid["user_id"])
    assert account["discord_name"] == "pixelfan" and not account["reconnect_needed"]
    assert stored_secrets.is_encrypted(account["refresh_token"]) and "refresh-1" not in account["refresh_token"]
    assert _memberships(kid["user_id"]) == {SERVER_A: None, SERVER_B: None}


def test_the_account_status_says_who_is_connected_and_never_the_token(api_client, kid, discord):
    before = api_client.get("/kids/api/v1/discord/account").get_json()
    assert before == {"available": True, "account": None}
    _connect(api_client)
    after = api_client.get("/kids/api/v1/discord/account")
    assert after.get_json()["account"]["name"] == "pixelfan"
    assert b"refresh" not in after.data and b"access-" not in after.data


def test_a_state_is_used_once(api_client, kid, discord):
    state = _state_of(_start(api_client))
    first = api_client.get(CALLBACK_PATH, query_string={"code": CODE, "state": state})
    again = api_client.get(CALLBACK_PATH, query_string={"code": CODE, "state": state})
    assert (_back(first), _back(again)) == ("connected", "failed")


def test_an_unknown_state_never_reaches_discord(api_client, kid, discord):
    response = api_client.get(CALLBACK_PATH, query_string={"code": CODE, "state": "made-up"})
    assert _back(response) == "failed" and discord.forms == [] and _account(kid["user_id"]) is None


def test_another_device_cannot_finish_a_childs_connect(api_client, kid, discord):
    state = _state_of(_start(api_client))
    response = api_client.get(CALLBACK_PATH, query_string={"code": CODE, "state": state},
                              environ_base={"REMOTE_ADDR": OTHER_IP})
    assert _back(response) == "failed"
    assert discord.forms == [] and _account(kid["user_id"]) is None and _account(kid["sibling"]) is None


def test_a_state_older_than_the_connect_window_is_refused(conn, kid):
    states = ConnectStates(conn)
    then = UtcTime.now() - config.CONNECT_KEEP - timedelta(seconds=1)
    state = states.start(kid["user_id"], kid["device_id"], then)
    assert states.finish(state, kid["device_id"], UtcTime.now()) is None


def test_a_device_has_only_a_few_connects_on_their_way(api_client, kid, discord):
    for _ in range(config.CONNECTS_PER_DEVICE):
        assert _start(api_client).headers["Location"].startswith(config.OAUTH_AUTHORIZE_URL)
    assert _back(_start(api_client)) == "busy"


def test_saying_no_at_discord_keeps_nothing(api_client, kid, discord):
    state = _state_of(_start(api_client))
    response = api_client.get(CALLBACK_PATH, query_string={"error": "access_denied", "state": state})
    assert _back(response) == "declined" and discord.forms == [] and _account(kid["user_id"]) is None


def test_without_the_server_list_scope_nothing_is_kept(api_client, kid, discord):
    discord.scope = "identify"
    assert _back(_connect(api_client)) == "failed" and _account(kid["user_id"]) is None


def test_a_refused_code_is_not_logged(api_client, kid, discord, caplog):
    caplog.set_level(logging.DEBUG)
    assert _back(_connect(api_client, code="wrong-code-xyz")) == "failed"
    assert "wrong-code-xyz" not in caplog.text and _account(kid["user_id"]) is None


@pytest.mark.parametrize("ready", ["discord_off", "person_off", "no_credentials"])
def test_nothing_to_connect_to_when_discord_isnt_on_or_set_up(api_client, kid, discord, ready):
    conn = db.get_conn()
    with db.transaction(conn):
        if ready == "discord_off":
            switch.set_enabled(conn, "discord", False)
        elif ready == "person_off":
            switch.set_person(conn, "discord", kid["user_id"], False)
        else:
            conn.execute("DELETE FROM settings WHERE key = ?", (config.CLIENT_SECRET_SETTING,))
    conn.commit()
    conn.close()
    assert _back(_start(api_client)) == "unavailable"
    assert api_client.get("/kids/api/v1/discord/account").get_json()["available"] is False


def test_an_unknown_device_cannot_connect(api_client, kid, discord):
    assert _start(api_client, ip="127.0.0.9").status_code == 403


# ---- the daily check ----

def _connected(conn, kid, discord, *, hours_ago=25):
    Accounts(conn).connect(kid["user_id"], CODE, UtcTime.now() - timedelta(hours=hours_ago))


def test_the_daily_check_records_servers_joined_and_left_and_keeps_the_new_token(conn, kid, discord):
    _connected(conn, kid, discord)
    discord.servers = [{"id": SERVER_B, "name": "Gaming Hub"}, {"id": SERVER_C, "name": "Art Corner"}]
    assert AccountCheck(conn).tick() == 1

    left = _memberships(kid["user_id"])
    assert left[SERVER_A] is not None and left[SERVER_B] is None and left[SERVER_C] is None
    account = _account(kid["user_id"])
    assert stored_secrets.reveal(config.REFRESH_TOKEN_SECRET, account["refresh_token"]) == "refresh-2"
    # Checked: not due again today.
    assert AccountCheck(conn).tick() == 0


def test_a_server_joined_again_is_in_again(conn, kid, discord):
    _connected(conn, kid, discord)
    discord.servers = [{"id": SERVER_B, "name": "Gaming Hub"}]
    Accounts(conn).check(kid["user_id"], UtcTime.now())
    discord.servers.append({"id": SERVER_A, "name": "Pixel Club"})
    Accounts(conn).check(kid["user_id"], UtcTime.now())
    assert _memberships(kid["user_id"]) == {SERVER_A: None, SERVER_B: None}


def test_a_token_discord_refuses_shows_reconnect_needed(conn, kid, discord):
    _connected(conn, kid, discord)
    discord.refresh_status = 400
    assert AccountCheck(conn).tick() == 1
    assert _account(kid["user_id"])["reconnect_needed"] == 1
    assert AccountCheck(conn).tick() == 0


def test_the_check_skips_people_discord_is_off_for_and_does_nothing_while_off(conn, kid, discord):
    _connected(conn, kid, discord)
    with db.transaction(conn):
        switch.set_person(conn, "discord", kid["user_id"], False)
    assert AccountCheck(conn).tick() == 0
    with db.transaction(conn):
        switch.set_person(conn, "discord", kid["user_id"], True)
        switch.set_enabled(conn, "discord", False)
    assert AccountCheck(conn).tick() == 0


def test_discord_unreachable_postpones_the_check(conn, kid, discord, monkeypatch):
    _connected(conn, kid, discord)

    def unreachable(self, path, form, headers=None):
        raise lookup.LookupFailed("could not reach Discord (URLError)")

    monkeypatch.setattr(lookup.DiscordApi, "post_form", unreachable)
    assert AccountCheck(conn).tick() == 0
    assert _account(kid["user_id"])["reconnect_needed"] == 0


# ---- the admin page ----

@pytest.fixture
def signed_in(api_client):
    resp = api_client.post("/api/v1/auth/login", json={"username": API_ADMIN_USER, "password": API_ADMIN_PASSWORD})
    assert resp.status_code == 200, resp.get_json()
    return ApiSession(api_client, resp.get_json()["csrf_token"])


def test_the_admin_page_lists_servers_in_approved_or_not_and_left(api_client, signed_in, kid, discord):
    _connect(api_client)
    conn = db.get_conn()
    conn.execute("INSERT INTO dc_approvals (user_id, server_id, approved_at) VALUES (?, ?, ?)",
                 (kid["user_id"], SERVER_A, db.now_iso()))
    conn.execute("UPDATE dc_memberships SET gone_since = ? WHERE server_id = ?", (db.now_iso(), SERVER_B))
    conn.commit()
    conn.close()

    response = signed_in.get("/api/v1/integrations/discord")
    view = response.get_json()
    [alex] = [person for person in view["people"] if person["id"] == kid["user_id"]]
    assert alex["account"]["name"] == "pixelfan"
    assert {(s["name"], s["approved"], s["gone_since"] is not None) for s in alex["servers_in"]} == {
        ("Pixel Club", True, False), ("Gaming Hub", False, True)}
    assert view["redirect_uri"].endswith(CALLBACK_PATH)
    assert b"refresh-" not in response.data and b"access-" not in response.data


def test_disconnect_revokes_at_discord_and_forgets_the_account(api_client, signed_in, kid, discord):
    _connect(api_client)
    response = signed_in.delete(f"/api/v1/integrations/discord/people/{kid['user_id']}/account")
    assert response.get_json()["notice"]["code"] == "discord.account.disconnected"
    [(_, form)] = [sent for sent in discord.forms if sent[0] == "/oauth2/token/revoke"]
    assert form == {"token": "refresh-1", "token_type_hint": "refresh_token"}
    assert _account(kid["user_id"]) is None and _memberships(kid["user_id"]) == {}


def test_disconnect_forgets_the_account_even_when_discord_cant_confirm(api_client, signed_in, kid, discord):
    _connect(api_client)
    discord.revoke_status = 503
    response = signed_in.delete(f"/api/v1/integrations/discord/people/{kid['user_id']}/account")
    assert response.get_json()["notice"]["code"] == "discord.account.disconnected_unconfirmed"
    assert _account(kid["user_id"]) is None


def test_disconnecting_nobody_is_not_found(signed_in, kid, discord):
    response = signed_in.delete(f"/api/v1/integrations/discord/people/{kid['user_id']}/account")
    assert response.status_code == 404

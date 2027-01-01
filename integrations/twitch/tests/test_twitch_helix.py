"""Twitch's API client, step B2 of internal #152: the app access token, its
renewal, Twitch's rate limit, the call log, and that the secret and the
token never show anywhere they could leak. Twitch is faked by fake_twitch.py
(tests/conftest.py blocks every opener)."""
from __future__ import annotations

import io
import json
import logging
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs

import pytest

import backup
import db
import stored_secrets
from fake_twitch import CLIENT_ID, SECRET, TOKEN, TOKEN_ANSWER, FakeTwitch
from og_integrations.twitch import config, helix
from og_integrations.twitch.helix import HelixClient
from test_api_no_secrets import _parameterless_get_urls

TOKEN_2 = "testtoken000000000000000000dd"
NOW = 1_800_000_000

# Recorded from Twitch's API reference: Get Streams (the token answer is
# fake_twitch.TOKEN_ANSWER).
STREAMS_ANSWER = {
    "data": [{"id": "40952121085", "user_id": "101051819", "user_login": "afro", "user_name": "Afro",
              "game_id": "32982", "game_name": "Grand Theft Auto V", "type": "live", "title": "Speedrun practice",
              "viewer_count": 1490, "started_at": "2021-03-31T20:57:26Z", "language": "en",
              "content_classification_labels": [], "is_mature": False}],
    "pagination": {},
}
BUCKET = {"Ratelimit-Limit": "800", "Ratelimit-Remaining": "799", "Ratelimit-Reset": str(NOW + 60)}


@pytest.fixture
def twitch(conn, monkeypatch):
    fake = FakeTwitch()
    monkeypatch.setattr(helix._OPENER, "open", fake.open)
    return fake


@pytest.fixture
def configured(conn):
    db.set_setting(conn, config.CLIENT_ID_SETTING, CLIENT_ID)
    stored_secrets.set_secret(conn, config.CLIENT_SECRET_SETTING, SECRET)


def _client(conn, now=NOW):
    return HelixClient(conn, now=lambda: now)


def _calls(conn):
    return [tuple(r) for r in conn.execute("SELECT method, units, purpose, outcome FROM tw_api_calls ORDER BY id")]


def _form(request):
    return {key: values[0] for key, values in parse_qs(request.data.decode()).items()}


# ---- credentials and the token ----

def test_without_credentials_nothing_is_sent(conn, twitch):
    with pytest.raises(helix.NotConfigured):
        _client(conn).get("streams", {"user_id": "1"}, purpose="poll")
    db.set_setting(conn, config.CLIENT_ID_SETTING, CLIENT_ID)
    assert not _client(conn).is_configured()
    with pytest.raises(helix.NotConfigured):
        _client(conn).get("streams", {"user_id": "1"}, purpose="poll")
    assert twitch.seen == [] and _calls(conn) == []


def test_the_secret_goes_in_a_post_body_and_the_token_in_a_header(conn, twitch, configured):
    twitch.answer(200, TOKEN_ANSWER)
    twitch.answer(200, STREAMS_ANSWER, BUCKET)
    answer = _client(conn).get("streams", [("user_id", "101051819"), ("user_id", "2")], purpose="poll")
    assert answer["data"][0]["user_login"] == "afro"

    token_request, streams_request = twitch.seen
    assert (token_request.get_method(), token_request.full_url) == ("POST", helix.TOKEN_URL)
    assert _form(token_request) == {"client_id": CLIENT_ID, "client_secret": SECRET,
                                    "grant_type": "client_credentials"}
    assert streams_request.full_url == helix.API_BASE + "streams?user_id=101051819&user_id=2"
    assert streams_request.get_header("Authorization") == f"Bearer {TOKEN}"
    assert streams_request.get_header("Client-id") == CLIENT_ID
    for request in twitch.seen:
        assert SECRET not in request.full_url and TOKEN not in request.full_url
    assert _calls(conn) == [("oauth2/token", 0, "poll", "ok"), ("streams", 1, "poll", "ok")]


def test_the_token_is_stored_encrypted_and_reused_by_the_next_process(conn, twitch, configured):
    twitch.answer(200, TOKEN_ANSWER)
    twitch.answer(200, STREAMS_ANSWER)
    twitch.answer(200, STREAMS_ANSWER)
    _client(conn).get("streams", {"user_id": "1"}, purpose="poll")
    stored = db.get_setting(conn, config.APP_TOKEN_SETTING)
    assert stored_secrets.is_encrypted(stored) and TOKEN not in stored
    _client(conn, NOW + 3600).get("streams", {"user_id": "1"}, purpose="poll")
    assert [r.full_url for r in twitch.seen].count(helix.TOKEN_URL) == 1


def test_a_token_is_renewed_before_it_expires(conn, twitch, configured):
    twitch.answer(200, {**TOKEN_ANSWER, "expires_in": 3600})
    twitch.answer(200, STREAMS_ANSWER)
    _client(conn).get("streams", {"user_id": "1"}, purpose="poll")
    twitch.answer(200, {**TOKEN_ANSWER, "access_token": TOKEN_2})
    twitch.answer(200, STREAMS_ANSWER)
    _client(conn, NOW + 3600 - helix.RENEW_MARGIN_SECONDS).get("streams", {"user_id": "1"}, purpose="poll")
    assert twitch.seen[-1].get_header("Authorization") == f"Bearer {TOKEN_2}"


def test_a_new_client_id_gets_its_own_token(conn, twitch, configured):
    twitch.answer(200, TOKEN_ANSWER)
    twitch.answer(200, STREAMS_ANSWER)
    _client(conn).get("streams", {"user_id": "1"}, purpose="poll")
    db.set_setting(conn, config.CLIENT_ID_SETTING, "otherclientid")
    twitch.answer(200, {**TOKEN_ANSWER, "access_token": TOKEN_2})
    twitch.answer(200, STREAMS_ANSWER)
    _client(conn).get("streams", {"user_id": "1"}, purpose="poll")
    assert _form(twitch.seen[2])["client_id"] == "otherclientid"
    assert twitch.seen[3].get_header("Authorization") == f"Bearer {TOKEN_2}"


def test_a_refused_token_is_renewed_once_and_the_call_repeated(conn, twitch, configured):
    twitch.answer(200, TOKEN_ANSWER)
    twitch.answer(401, {"error": "Unauthorized", "status": 401, "message": "Invalid OAuth token"})
    twitch.answer(200, {**TOKEN_ANSWER, "access_token": TOKEN_2})
    twitch.answer(200, STREAMS_ANSWER)
    assert _client(conn).get("streams", {"user_id": "1"}, purpose="poll")["data"]
    assert twitch.seen[-1].get_header("Authorization") == f"Bearer {TOKEN_2}"
    assert _calls(conn) == [("oauth2/token", 0, "poll", "ok"), ("streams", 1, "poll", "http_401"),
                            ("oauth2/token", 0, "poll", "ok"), ("streams", 1, "poll", "ok")]


def test_a_token_refused_twice_is_an_error_and_is_not_kept(conn, twitch, configured):
    twitch.answer(200, TOKEN_ANSWER)
    twitch.answer(401, {"message": "Invalid OAuth token"})
    twitch.answer(200, {**TOKEN_ANSWER, "access_token": TOKEN_2})
    twitch.answer(401, {"message": "Invalid OAuth token"})
    with pytest.raises(helix.ApiHttpError) as raised:
        _client(conn).get("streams", {"user_id": "1"}, purpose="poll")
    assert raised.value.status == 401 and str(raised.value) == helix.TOKEN_REFUSED_MESSAGE
    assert db.get_setting(conn, config.APP_TOKEN_SETTING) is None


@pytest.mark.parametrize("status, message", [(400, "invalid client secret"), (403, "invalid client")])
def test_a_wrong_id_or_secret_says_so_plainly(conn, twitch, configured, status, message):
    twitch.answer(status, {"status": status, "message": message})
    with pytest.raises(helix.BadCredentials) as raised:
        _client(conn).get("streams", {"user_id": "1"}, purpose="setup")
    assert str(raised.value) == helix.BAD_CREDENTIALS_MESSAGE
    assert _calls(conn) == [("oauth2/token", 0, "setup", "bad_credentials")]
    assert len(twitch.seen) == 1


def test_a_malformed_token_answer_is_refused(conn, twitch, configured):
    twitch.answer(200, {"access_token": "", "expires_in": 0})
    with pytest.raises(helix.HelixError):
        _client(conn).get("streams", {"user_id": "1"}, purpose="poll")
    assert db.get_setting(conn, config.APP_TOKEN_SETTING) is None


def test_forgetting_the_token_revokes_it_with_the_token_in_the_body(conn, twitch, configured):
    twitch.answer(200, TOKEN_ANSWER)
    _client(conn).token(purpose="setup")
    twitch.answer(200, {})
    _client(conn).forget_token()
    revoke = twitch.seen[-1]
    assert revoke.full_url == helix.REVOKE_URL and _form(revoke) == {"client_id": CLIENT_ID, "token": TOKEN}
    assert db.get_setting(conn, config.APP_TOKEN_SETTING) is None
    twitch.answers.append(URLError("down"))
    _client(conn).forget_token()  # nothing stored: nothing sent
    assert len(twitch.seen) == 2


# ---- Twitch's rate limit ----

def test_the_bucket_is_read_from_twitchs_headers(conn, twitch, configured):
    twitch.answer(200, TOKEN_ANSWER)
    twitch.answer(200, STREAMS_ANSWER, BUCKET)
    client = _client(conn)
    client.get("streams", {"user_id": "1"}, purpose="poll")
    assert client.rate_limit() == helix.RateLimit(800, 799, NOW + 60)


def test_a_429_stops_every_call_until_the_reset(conn, twitch, configured):
    twitch.answer(200, TOKEN_ANSWER)
    twitch.answer(429, {"message": "Too Many Requests"},
                  {"Ratelimit-Limit": "800", "Ratelimit-Remaining": "0", "Ratelimit-Reset": str(NOW + 30)})
    with pytest.raises(helix.RateLimited) as raised:
        _client(conn).get("streams", {"user_id": "1"}, purpose="poll")
    assert raised.value.reset_at == NOW + 30
    sent = len(twitch.seen)
    with pytest.raises(helix.RateLimited):
        _client(conn, NOW + 29).get("streams", {"user_id": "1"}, purpose="poll")
    assert len(twitch.seen) == sent
    twitch.answer(200, STREAMS_ANSWER, BUCKET)
    assert _client(conn, NOW + 30).get("streams", {"user_id": "1"}, purpose="poll")["data"]
    assert ("streams", 1, "poll", "rate_limited") in _calls(conn)


def test_a_429_without_headers_waits_a_minute(conn, twitch, configured):
    twitch.answer(200, TOKEN_ANSWER)
    twitch.answer(429, {"message": "Too Many Requests"})
    with pytest.raises(helix.RateLimited) as raised:
        _client(conn).get("streams", {"user_id": "1"}, purpose="poll")
    assert raised.value.reset_at == NOW + helix.DEFAULT_WAIT_SECONDS


# ---- other failures ----

def test_unreachable_twitch_is_an_error_and_logged(conn, twitch, configured):
    twitch.answers.append(URLError("no route"))
    with pytest.raises(helix.HelixError) as raised:
        _client(conn).get("streams", {"user_id": "1"}, purpose="poll")
    assert "URLError" in str(raised.value) and raised.value.__cause__ is None
    assert _calls(conn) == [("oauth2/token", 0, "poll", "network_error")]


def test_another_http_error_is_an_error(conn, twitch, configured):
    twitch.answer(200, TOKEN_ANSWER)
    twitch.answer(500, {"message": "Internal Server Error"})
    with pytest.raises(helix.ApiHttpError) as raised:
        _client(conn).get("streams", {"user_id": "1"}, purpose="poll")
    assert raised.value.status == 500


def test_an_error_whose_body_cannot_be_read_is_still_that_error(conn, configured, monkeypatch):
    class Reset(io.BytesIO):
        def read(self, *_args):
            raise ConnectionResetError("reset")

    def refuse(request, timeout=None):
        raise HTTPError(request.full_url, 503, "Unavailable", {}, Reset())

    monkeypatch.setattr(helix._OPENER, "open", refuse)

    with pytest.raises(helix.HelixError):
        _client(conn).get("streams", {"user_id": "1"}, purpose="poll")

    assert _calls(conn) == [("oauth2/token", 0, "poll", "http_503")]


def test_a_redirect_is_never_followed():
    assert any(isinstance(h, helix._NoRedirect) for h in helix._OPENER.handlers)
    assert helix._NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://elsewhere.test/") is None


def test_only_known_endpoints_and_purposes(conn, configured):
    with pytest.raises(ValueError):
        _client(conn).get("users/follows", {}, purpose="poll")
    with pytest.raises(ValueError):
        _client(conn).get("streams", {}, purpose="sync")


# ---- the secret and the token never leak ----

def test_the_secret_and_the_token_appear_in_no_log_error_call_row_or_backup(conn, twitch, configured, caplog):
    caplog.set_level(logging.DEBUG)
    errors = []
    twitch.answer(200, TOKEN_ANSWER)
    twitch.answer(401, {"message": f"Invalid OAuth token {TOKEN} for {CLIENT_ID}"})
    twitch.answer(200, {**TOKEN_ANSWER, "access_token": TOKEN_2})
    twitch.answer(500, {"message": f"echo {TOKEN_2}"})
    twitch.answer(400, {"message": f"invalid client secret {SECRET}"})
    for _ in range(2):
        try:
            _client(conn).get("streams", {"user_id": "1"}, purpose="poll")
        except helix.HelixError as exc:
            errors.append(repr(exc) + str(exc))
    assert len(errors) == 2
    twitch.answer(200, {**TOKEN_ANSWER, "access_token": TOKEN_2})
    _client(conn).token(purpose="setup")

    rows = json.dumps([dict(r) for r in conn.execute("SELECT * FROM tw_api_calls")])
    readable = json.dumps(backup.export_config(conn))
    envelope = json.dumps(backup.export_secrets(conn))
    logs = "\n".join(record.getMessage() for record in caplog.records)
    for value in (SECRET, TOKEN, TOKEN_2):
        for where, text in (("errors", "\n".join(errors)), ("call log", rows), ("logs", logs),
                            ("backup", readable)):
            assert value not in text, f"{where} contains a secret"
    # The encrypted envelope carries the secret, as for YouTube's key, but
    # never a token.
    assert SECRET in envelope and TOKEN not in envelope and TOKEN_2 not in envelope


def test_no_dashboard_answer_carries_the_secret_or_the_token(api_app, signed_in, twitch):
    conn = db.get_conn()
    db.set_setting(conn, config.CLIENT_ID_SETTING, CLIENT_ID)
    stored_secrets.set_secret(conn, config.CLIENT_SECRET_SETTING, SECRET)
    twitch.answer(200, TOKEN_ANSWER)
    HelixClient(conn).token(purpose="setup")
    conn.close()
    urls = _parameterless_get_urls(api_app)
    assert urls
    for url in urls:
        text = signed_in.get(url).get_data(as_text=True)
        assert SECRET not in text and TOKEN not in text, url

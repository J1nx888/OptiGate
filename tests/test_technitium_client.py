"""common/technitium_client.py: Technitium's HTTP API client. Every request
goes through technitium_client._OPENER.open, which each test replaces with
a fake. The token comes from a
file, as Technitium's entrypoint writes it to /auth/api-token."""
from __future__ import annotations

import json
import urllib.parse
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError

import pytest

import technitium_client
from technitium_client import MISSING_TOKEN, TechnitiumClient, TechnitiumError
from technitium_fakes import FakeResponse

TOKEN = "0123456789abcdef" * 4
BASE = "http://127.0.0.1:5380"


@pytest.fixture
def token_file(tmp_path) -> str:
    path = tmp_path / "api-token"
    path.write_text(TOKEN, encoding="ascii")
    return str(path)


def _ok(payload: dict) -> FakeResponse:
    return FakeResponse(json.dumps({**payload, "server": "optigate-dns", "status": "ok"}).encode("utf-8"))


def _reply(payload: dict) -> FakeResponse:
    return FakeResponse(json.dumps(payload).encode("utf-8"))


def _capture(monkeypatch, reply: FakeResponse) -> dict:
    """Replaces the opener with one answering `reply`; returns what the request carried."""
    seen: dict = {}

    def fake_open(request, timeout=None):
        seen["url"] = request.full_url
        seen["method"] = request.get_method()
        seen["auth"] = request.get_header("Authorization")
        seen["content_type"] = request.get_header("Content-type")
        seen["form"] = dict(urllib.parse.parse_qsl((request.data or b"").decode("ascii")))
        seen["timeout"] = timeout
        return reply

    monkeypatch.setattr(technitium_client._OPENER, "open", fake_open)
    return seen


def test_get_settings_sends_the_bearer_token_and_returns_the_response_object(monkeypatch, token_file):
    seen = _capture(monkeypatch, _ok({"response": {"recursion": "AllowOnlyForPrivateNetworks"}}))
    assert TechnitiumClient(BASE + "/", token_file).get_settings() == {"recursion": "AllowOnlyForPrivateNetworks"}
    assert seen["url"] == BASE + "/api/settings/get"
    assert seen["method"] == "POST"
    assert seen["auth"] == f"Bearer {TOKEN}"
    assert seen["timeout"] == 5.0


def test_set_settings_posts_the_params_form_encoded(monkeypatch, token_file):
    seen = _capture(monkeypatch, _ok({"response": {"logQueries": False}}))
    params = {
        "logQueries": "false",
        "forwarders": "https://dns10.quad9.net/dns-query (9.9.9.10)",
        "forwarderProtocol": "Https",
    }
    assert TechnitiumClient(BASE, token_file).set_settings(params) == {"logQueries": False}
    assert seen["url"] == BASE + "/api/settings/set"
    assert seen["content_type"] == "application/x-www-form-urlencoded"
    assert seen["form"] == params


def test_health_check_sends_no_token(monkeypatch, token_file):
    client = TechnitiumClient(BASE, token_file)
    seen = _capture(monkeypatch, _ok({}))
    assert client.health_check()["status"] == "ok"
    assert (seen["url"], seen["auth"]) == (BASE + "/api/dnsClient/healthCheck", None)


def test_get_stats_between_asks_for_a_custom_utc_range(monkeypatch, token_file):
    seen = _capture(monkeypatch, _ok({"response": {"stats": {"totalQueries": 12}}}))
    start = datetime(2026, 11, 14, 13, 5, 9, 250, tzinfo=timezone.utc)
    end = datetime(2026, 11, 15, 13, 0, tzinfo=timezone.utc)

    assert TechnitiumClient(BASE, token_file).get_stats_between(start, end) == {"stats": {"totalQueries": 12}}
    assert seen["url"] == BASE + "/api/dashboard/stats/get"
    assert seen["form"] == {"type": "Custom", "start": "2026-11-14T13:05:09Z", "end": "2026-11-15T13:00:00Z",
                            "utc": "true"}


def test_flush_cache_and_delete_cached_post_to_the_cache_endpoints(monkeypatch, token_file):
    client = TechnitiumClient(BASE, token_file)
    seen = _capture(monkeypatch, _ok({"response": {}}))
    assert client.flush_cache() is None
    assert seen["url"] == BASE + "/api/cache/flush"
    seen = _capture(monkeypatch, _ok({"response": {}}))
    assert client.delete_cached("example.com") is None
    assert (seen["url"], seen["form"]) == (BASE + "/api/cache/delete", {"domain": "example.com"})


def test_an_error_status_raises_with_technitiums_message(monkeypatch, token_file):
    """Technitium answers errors with HTTP 200; only the JSON status tells."""
    _capture(monkeypatch, _reply({"server": "optigate-dns", "status": "error", "errorMessage": "Parameter 'x' missing."}))
    with pytest.raises(TechnitiumError, match="Parameter 'x' missing.") as excinfo:
        TechnitiumClient(BASE, token_file).set_settings({"x": "1"})
    assert excinfo.value.status == "error"


def test_an_invalid_token_status_raises_with_that_status(monkeypatch, token_file):
    _capture(monkeypatch, _reply({"status": "invalid-token", "errorMessage": "Invalid token or session expired."}))
    with pytest.raises(TechnitiumError) as excinfo:
        TechnitiumClient(BASE, token_file).get_settings()
    assert excinfo.value.status == "invalid-token"


def test_an_unreachable_api_raises_technitium_error(monkeypatch, token_file):
    def refused(request, timeout=None):
        raise URLError(ConnectionRefusedError(111, "Connection refused"))

    monkeypatch.setattr(technitium_client._OPENER, "open", refused)
    with pytest.raises(TechnitiumError, match="could not reach") as excinfo:
        TechnitiumClient(BASE, token_file).get_settings()
    assert excinfo.value.status is None


def test_an_http_error_raises_technitium_error(monkeypatch, token_file):
    def server_error(request, timeout=None):
        raise HTTPError(request.full_url, 500, "Internal Server Error", {}, None)

    monkeypatch.setattr(technitium_client._OPENER, "open", server_error)
    with pytest.raises(TechnitiumError, match="HTTP 500"):
        TechnitiumClient(BASE, token_file).get_settings()


def test_a_reply_over_the_size_cap_raises(monkeypatch, token_file):
    oversized = b'{"response": {"x": "' + b"a" * technitium_client.MAX_RESPONSE_BYTES + b'"}, "status": "ok"}'
    _capture(monkeypatch, FakeResponse(oversized))
    with pytest.raises(TechnitiumError, match="exceeded"):
        TechnitiumClient(BASE, token_file).get_settings()


def test_a_malformed_or_non_object_reply_raises(monkeypatch, token_file):
    client = TechnitiumClient(BASE, token_file)
    _capture(monkeypatch, FakeResponse(b"<html>"))
    with pytest.raises(TechnitiumError, match="malformed JSON"):
        client.get_settings()
    _capture(monkeypatch, FakeResponse(b'["ok"]'))
    with pytest.raises(TechnitiumError, match="not a JSON object"):
        client.get_settings()
    _capture(monkeypatch, _ok({}))
    with pytest.raises(TechnitiumError, match="no response object"):
        client.get_settings()


@pytest.mark.parametrize("content", [None, "", "0123", TOKEN.upper(), TOKEN + "0"])
def test_a_missing_or_damaged_token_file_fails_closed_before_sending(monkeypatch, tmp_path, content):
    path = tmp_path / "api-token"
    if content is not None:
        path.write_text(content, encoding="ascii")
    seen = _capture(monkeypatch, _ok({"response": {}}))
    with pytest.raises(TechnitiumError, match="API token is missing or unreadable") as excinfo:
        TechnitiumClient(BASE, str(path)).get_settings()
    assert excinfo.value.status == MISSING_TOKEN
    assert seen == {}


def test_health_check_needs_no_token_file(monkeypatch, tmp_path):
    client = TechnitiumClient(BASE, str(tmp_path / "missing"))
    _capture(monkeypatch, _ok({}))
    assert client.health_check()["status"] == "ok"


def test_the_token_is_read_once_while_it_works(monkeypatch, token_file):
    client = TechnitiumClient(BASE, token_file)
    _capture(monkeypatch, _ok({"response": {}}))
    client.get_settings()
    with open(token_file, "w", encoding="ascii") as f:
        f.write("f" * 64)
    seen = _capture(monkeypatch, _ok({"response": {}}))
    client.get_settings()
    assert seen["auth"] == f"Bearer {TOKEN}"


def test_a_rotated_token_is_read_again_and_the_call_retried_once(monkeypatch, token_file):
    """Deleting the file and restarting Technitium rotates the token; the
    first call after that gets invalid-token and retries with the new one."""
    client = TechnitiumClient(BASE, token_file)
    _capture(monkeypatch, _ok({"response": {}}))
    client.get_settings()
    rotated = "f" * 64
    with open(token_file, "w", encoding="ascii") as f:
        f.write(rotated + "\n")
    sent: list[str] = []

    def fake_open(request, timeout=None):
        sent.append(request.get_header("Authorization"))
        if request.get_header("Authorization") == f"Bearer {rotated}":
            return _ok({"response": {"logQueries": False}})
        return _reply({"status": "invalid-token", "errorMessage": "Invalid token or session expired."})

    monkeypatch.setattr(technitium_client._OPENER, "open", fake_open)
    assert client.get_settings() == {"logQueries": False}
    assert sent == [f"Bearer {TOKEN}", f"Bearer {rotated}"]


def test_an_invalid_token_with_an_unchanged_file_is_not_retried(monkeypatch, token_file):
    sent: list[str] = []

    def fake_open(request, timeout=None):
        sent.append(request.get_header("Authorization"))
        return _reply({"status": "invalid-token", "errorMessage": "Invalid token or session expired."})

    monkeypatch.setattr(technitium_client._OPENER, "open", fake_open)
    with pytest.raises(TechnitiumError) as excinfo:
        TechnitiumClient(BASE, token_file).get_settings()
    assert excinfo.value.status == "invalid-token"
    assert sent == [f"Bearer {TOKEN}"]


def test_the_token_never_appears_in_an_error_message(monkeypatch, token_file):
    client = TechnitiumClient(BASE, token_file)
    _capture(monkeypatch, _reply({"status": "error", "errorMessage": "Access was denied."}))
    with pytest.raises(TechnitiumError) as excinfo:
        client.get_settings()
    assert TOKEN not in str(excinfo.value)

    def refused(request, timeout=None):
        raise URLError("refused")

    monkeypatch.setattr(technitium_client._OPENER, "open", refused)
    with pytest.raises(TechnitiumError) as excinfo:
        client.get_settings()
    assert TOKEN not in str(excinfo.value)


def test_the_constructor_rejects_a_non_http_url_and_a_bad_timeout(token_file):
    with pytest.raises(ValueError):
        TechnitiumClient("127.0.0.1:5380", token_file)
    with pytest.raises(ValueError):
        TechnitiumClient(BASE, token_file, timeout=0)

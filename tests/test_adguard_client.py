"""common/adguard_client.py: the REST client for AdGuard Home's `/control`
API. All network access goes through adguard_client._OPENER.open, which
every test here replaces with a fake -- same pattern as test_cr_api.py.
"""
from __future__ import annotations

import base64
import json

import pytest
from urllib.error import HTTPError, URLError

import adguard_client


class FakeResponse:
    """Minimal stand-in for the context-manager object urlopen()/opener.open()
    returns -- only `.read(n)` and context-manager protocol are used by
    adguard_client._request."""

    def __init__(self, body: bytes):
        self._body = body

    def read(self, n: int = -1) -> bytes:
        return self._body if n is None or n < 0 else self._body[:n]

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _json_response(payload) -> FakeResponse:
    return FakeResponse(json.dumps(payload).encode("utf-8"))


class StatefulFakeResponse(FakeResponse):
    """Like FakeResponse, but tracks a read position -- matching real
    http.client.HTTPResponse semantics, where successive .read(n) calls
    continue from where the last one left off. adguard_client._request's
    truncation check relies on a second .read(1) call seeing whatever
    comes AFTER the first MAX_RESPONSE_BYTES, so the plain stateless
    FakeResponse (which always slices from byte 0) can't exercise it."""

    def __init__(self, body: bytes):
        super().__init__(body)
        self._pos = 0

    def read(self, n: int = -1) -> bytes:
        chunk = self._body[self._pos:] if n is None or n < 0 else self._body[self._pos:self._pos + n]
        self._pos += len(chunk)
        return chunk


def test_get_custom_rules_returns_user_rules(monkeypatch):
    captured = {}

    def fake_open(request, timeout=None):
        captured["url"] = request.full_url
        captured["method"] = request.get_method()
        captured["auth"] = request.get_header("Authorization")
        return _json_response({"enabled": True, "user_rules": ["||example.com^", "@@||ok.com^"]})

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)

    rules = adguard_client.get_custom_rules("http://127.0.0.1:3000", "admin", "hunter2")

    assert rules == ["||example.com^", "@@||ok.com^"]
    assert captured["url"] == "http://127.0.0.1:3000/control/filtering/status"
    assert captured["method"] == "GET"
    assert captured["auth"] == "Basic " + base64.b64encode(b"admin:hunter2").decode()


def test_get_custom_rules_strips_trailing_slash_from_base_url(monkeypatch):
    captured = {}

    def fake_open(request, timeout=None):
        captured["url"] = request.full_url
        return _json_response({"user_rules": []})

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)
    adguard_client.get_custom_rules("http://127.0.0.1:3000/", "admin", "x")
    assert captured["url"] == "http://127.0.0.1:3000/control/filtering/status"


def test_get_custom_rules_rejects_missing_user_rules_key(monkeypatch):
    # A key entirely missing (wrong endpoint, incompatible AdGuard version)
    # is more anomalous than the null case below and must still raise and
    # fail closed, rather than letting sync_once() proceed to a destructive
    # full-replace write on a malformed read.
    monkeypatch.setattr(adguard_client._OPENER, "open", lambda r, timeout=None: _json_response({}))
    with pytest.raises(adguard_client.AdGuardError, match="user_rules"):
        adguard_client.get_custom_rules("http://127.0.0.1:3000", "admin", "x")


def test_get_custom_rules_treats_null_user_rules_as_empty(monkeypatch):
    # A freshly-configured AdGuard Home instance with no custom rule set
    # yet reports `"user_rules": null` (key present, value null), not `[]`.
    # This must NOT raise, or sync_once() could never complete its first
    # cycle against a brand-new instance (it always reads before it writes).
    monkeypatch.setattr(adguard_client._OPENER, "open", lambda r, timeout=None: _json_response({"user_rules": None}))
    assert adguard_client.get_custom_rules("http://127.0.0.1:3000", "admin", "x") == []


def test_get_custom_rules_rejects_non_dict_top_level_response(monkeypatch):
    # A bare JSON array/scalar at the top level (wrong endpoint, a proxy/
    # auth error page that happens to be valid JSON) is a different,
    # more anomalous failure than the null-on-fresh-install case and must
    # still raise rather than being silently swallowed as "no rules yet".
    monkeypatch.setattr(adguard_client._OPENER, "open", lambda r, timeout=None: _json_response(["not", "a", "dict"]))
    with pytest.raises(adguard_client.AdGuardError, match="JSON object"):
        adguard_client.get_custom_rules("http://127.0.0.1:3000", "admin", "x")


def test_get_custom_rules_rejects_non_list_user_rules(monkeypatch):
    monkeypatch.setattr(
        adguard_client._OPENER, "open", lambda r, timeout=None: _json_response({"user_rules": "not-a-list"})
    )
    with pytest.raises(adguard_client.AdGuardError, match="user_rules"):
        adguard_client.get_custom_rules("http://127.0.0.1:3000", "admin", "x")


def test_get_custom_rules_rejects_malformed_json(monkeypatch):
    monkeypatch.setattr(adguard_client._OPENER, "open", lambda r, timeout=None: FakeResponse(b"not json"))
    with pytest.raises(adguard_client.AdGuardError, match="malformed JSON"):
        adguard_client.get_custom_rules("http://127.0.0.1:3000", "admin", "x")


def test_set_custom_rules_posts_the_full_list(monkeypatch):
    captured = {}

    def fake_open(request, timeout=None):
        captured["url"] = request.full_url
        captured["method"] = request.get_method()
        captured["body"] = json.loads(request.data.decode())
        captured["content_type"] = request.get_header("Content-type")
        return FakeResponse(b"")

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)

    adguard_client.set_custom_rules(
        "http://127.0.0.1:3000", "admin", "hunter2", ["||crunchyroll.com^$client=192.168.1.10"]
    )

    assert captured["url"] == "http://127.0.0.1:3000/control/filtering/set_rules"
    assert captured["method"] == "POST"
    assert captured["body"] == {"rules": ["||crunchyroll.com^$client=192.168.1.10"]}
    assert captured["content_type"] == "application/json"


def test_set_custom_rules_with_empty_list_is_a_valid_full_replace(monkeypatch):
    captured = {}

    def fake_open(request, timeout=None):
        captured["body"] = json.loads(request.data.decode())
        return FakeResponse(b"")

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)
    adguard_client.set_custom_rules("http://127.0.0.1:3000", "admin", "x", [])
    assert captured["body"] == {"rules": []}


def test_http_error_is_wrapped_with_status_and_detail(monkeypatch):
    def fake_open(request, timeout=None):
        raise HTTPError(request.full_url, 401, "Unauthorized", None, FakeResponse(b"bad credentials"))

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)
    with pytest.raises(adguard_client.AdGuardError, match="HTTP 401") as excinfo:
        adguard_client.get_custom_rules("http://127.0.0.1:3000", "admin", "wrong")
    # Callers need to tell a stale-credentials 401 apart from AdGuard being
    # genuinely unreachable (status_code is None for that case, see the
    # test right below) -- see dashboard.py's _optigate_rewrite_status().
    assert excinfo.value.status_code == 401


def test_url_error_is_wrapped_as_unreachable(monkeypatch):
    def fake_open(request, timeout=None):
        raise URLError("connection refused")

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)
    with pytest.raises(adguard_client.AdGuardError, match="could not reach") as excinfo:
        adguard_client.get_custom_rules("http://127.0.0.1:3000", "admin", "x")
    assert excinfo.value.status_code is None


def test_timeout_is_wrapped(monkeypatch):
    def fake_open(request, timeout=None):
        raise TimeoutError()

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)
    with pytest.raises(adguard_client.AdGuardError, match="timed out"):
        adguard_client.get_custom_rules("http://127.0.0.1:3000", "admin", "x")


def test_set_filters_update_interval_posts_the_right_body(monkeypatch):
    captured = {}

    def fake_open(request, timeout=None):
        captured["url"] = request.full_url
        captured["body"] = json.loads(request.data.decode())
        return FakeResponse(b"")

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)
    adguard_client.set_filters_update_interval("http://127.0.0.1:3000", "admin", "x", 168)

    assert captured["url"] == "http://127.0.0.1:3000/control/filtering/config"
    assert captured["body"] == {"enabled": True, "interval": 168}


def test_refresh_filters_returns_the_updated_count(monkeypatch):
    monkeypatch.setattr(
        adguard_client._OPENER, "open", lambda r, timeout=None: _json_response({"updated": 3})
    )
    assert adguard_client.refresh_filters("http://127.0.0.1:3000", "admin", "x") == 3


def test_refresh_filters_zero_updated_is_a_valid_result(monkeypatch):
    monkeypatch.setattr(
        adguard_client._OPENER, "open", lambda r, timeout=None: _json_response({"updated": 0})
    )
    assert adguard_client.refresh_filters("http://127.0.0.1:3000", "admin", "x") == 0


def test_refresh_filters_posts_to_the_right_url_with_whitelist_false(monkeypatch):
    captured = {}

    def fake_open(request, timeout=None):
        captured["url"] = request.full_url
        captured["body"] = json.loads(request.data.decode())
        return _json_response({"updated": 0})

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)
    adguard_client.refresh_filters("http://127.0.0.1:3000", "admin", "x")

    assert captured["url"] == "http://127.0.0.1:3000/control/filtering/refresh"
    assert captured["body"] == {"whitelist": False}


def test_refresh_filters_rejects_a_response_with_no_updated_count(monkeypatch):
    monkeypatch.setattr(adguard_client._OPENER, "open", lambda r, timeout=None: _json_response({}))
    with pytest.raises(adguard_client.AdGuardError, match="updated"):
        adguard_client.refresh_filters("http://127.0.0.1:3000", "admin", "x")


# ============================================================
# normalize_query_log_time
# ============================================================

def test_normalize_query_log_time_truncates_nanosecond_fraction():
    # Matches the shape of a real AdGuard Home /control/querylog response.
    assert (
        adguard_client.normalize_query_log_time("2026-08-31T13:17:13.089285447Z")
        == "2026-08-31T13:17:13Z"
    )


def test_normalize_query_log_time_handles_no_fractional_seconds_at_all():
    assert adguard_client.normalize_query_log_time("2026-08-31T13:17:13Z") == "2026-08-31T13:17:13Z"


def test_normalize_query_log_time_handles_short_fractional_seconds():
    assert adguard_client.normalize_query_log_time("2026-08-31T13:17:13.5Z") == "2026-08-31T13:17:13Z"


def test_normalize_query_log_time_rejects_unexpected_shape():
    with pytest.raises(adguard_client.AdGuardError, match="timestamp shape"):
        adguard_client.normalize_query_log_time("not-a-timestamp")


def test_normalize_query_log_time_rejects_missing_z_suffix():
    with pytest.raises(adguard_client.AdGuardError, match="timestamp shape"):
        adguard_client.normalize_query_log_time("2026-08-31T13:17:13.089285447+00:00")


# ============================================================
# get_query_log
# ============================================================

def test_get_query_log_returns_the_data_list(monkeypatch):
    entries = [
        {"client": "192.168.1.10", "time": "2026-08-31T13:17:13.089285447Z"},
        {"client": "192.168.1.11", "time": "2026-08-31T13:17:12Z"},
    ]
    monkeypatch.setattr(
        adguard_client._OPENER, "open", lambda r, timeout=None: _json_response({"data": entries, "oldest": ""})
    )
    assert adguard_client.get_query_log("http://127.0.0.1:3000", "admin", "x") == entries


def test_get_query_log_uses_the_limit_query_param(monkeypatch):
    captured = {}

    def fake_open(request, timeout=None):
        captured["url"] = request.full_url
        return _json_response({"data": [], "oldest": ""})

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)
    adguard_client.get_query_log("http://127.0.0.1:3000", "admin", "x", limit=25)

    assert captured["url"] == "http://127.0.0.1:3000/control/querylog?limit=25"


def test_get_query_log_rejects_a_response_missing_the_data_list(monkeypatch):
    monkeypatch.setattr(adguard_client._OPENER, "open", lambda r, timeout=None: _json_response({"oldest": ""}))
    with pytest.raises(adguard_client.AdGuardError, match="data"):
        adguard_client.get_query_log("http://127.0.0.1:3000", "admin", "x")


def test_get_query_log_rejects_a_non_dict_top_level_response(monkeypatch):
    monkeypatch.setattr(adguard_client._OPENER, "open", lambda r, timeout=None: _json_response(["not", "a", "dict"]))
    with pytest.raises(adguard_client.AdGuardError, match="data"):
        adguard_client.get_query_log("http://127.0.0.1:3000", "admin", "x")


# ---------------------------- native filter-list subscriptions ------------

def test_get_filters_status_returns_the_filters_list(monkeypatch):
    monkeypatch.setattr(
        adguard_client._OPENER, "open",
        lambda r, timeout=None: _json_response({"filters": [{"id": 1, "enabled": True, "name": "Gambling", "url": "https://x"}]}),
    )
    filters = adguard_client.get_filters_status("http://127.0.0.1:3000", "admin", "x")
    assert filters == [{"id": 1, "enabled": True, "name": "Gambling", "url": "https://x"}]


def test_get_filters_status_rejects_a_response_missing_the_filters_list(monkeypatch):
    monkeypatch.setattr(adguard_client._OPENER, "open", lambda r, timeout=None: _json_response({}))
    with pytest.raises(adguard_client.AdGuardError, match="filters"):
        adguard_client.get_filters_status("http://127.0.0.1:3000", "admin", "x")


def test_request_raises_a_clear_error_on_a_truncated_response(monkeypatch):
    """A response body exceeding MAX_RESPONSE_BYTES must raise a clear
    "too large" error, not get silently truncated and fed to json.loads()
    as a confusing "Unterminated string" failure."""
    oversized_body = b'{"filters": [' + b"1" * adguard_client.MAX_RESPONSE_BYTES + b"]}"
    monkeypatch.setattr(adguard_client._OPENER, "open", lambda r, timeout=None: StatefulFakeResponse(oversized_body))
    with pytest.raises(adguard_client.AdGuardError, match="exceeded"):
        adguard_client.get_filters_status("http://127.0.0.1:3000", "admin", "x")


def test_request_does_not_false_positive_on_a_response_exactly_at_the_cap(monkeypatch):
    exact_body = json.dumps({"filters": []}).encode("utf-8")
    padded = exact_body + b" " * (adguard_client.MAX_RESPONSE_BYTES - len(exact_body))
    monkeypatch.setattr(adguard_client._OPENER, "open", lambda r, timeout=None: StatefulFakeResponse(padded))
    # Trailing whitespace inside the cap is valid JSON and must not raise.
    filters = adguard_client.get_filters_status("http://127.0.0.1:3000", "admin", "x")
    assert filters == []


def test_add_filter_url_posts_the_expected_body(monkeypatch):
    captured = {}

    def fake_open(request, timeout=None):
        captured["url"] = request.full_url
        captured["method"] = request.get_method()
        captured["body"] = json.loads(request.data)
        return FakeResponse(b"")

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)
    adguard_client.add_filter_url("http://127.0.0.1:3000", "admin", "x", "Gambling", "https://example.invalid/gambling.txt")

    assert captured["url"] == "http://127.0.0.1:3000/control/filtering/add_url"
    assert captured["method"] == "POST"
    assert captured["body"] == {"name": "Gambling", "url": "https://example.invalid/gambling.txt", "whitelist": False}


def test_remove_filter_url_posts_the_expected_body(monkeypatch):
    captured = {}

    def fake_open(request, timeout=None):
        captured["url"] = request.full_url
        captured["body"] = json.loads(request.data)
        return FakeResponse(b"")

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)
    adguard_client.remove_filter_url("http://127.0.0.1:3000", "admin", "x", "https://example.invalid/gambling.txt")

    assert captured["url"] == "http://127.0.0.1:3000/control/filtering/remove_url"
    assert captured["body"] == {"url": "https://example.invalid/gambling.txt", "whitelist": False}


def test_set_filter_url_enabled_posts_the_expected_body(monkeypatch):
    captured = {}

    def fake_open(request, timeout=None):
        captured["url"] = request.full_url
        captured["body"] = json.loads(request.data)
        return FakeResponse(b"")

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)
    adguard_client.set_filter_url_enabled(
        "http://127.0.0.1:3000", "admin", "x", "https://example.invalid/gambling.txt", "Gambling", False
    )

    assert captured["url"] == "http://127.0.0.1:3000/control/filtering/set_url"
    assert captured["body"] == {
        "url": "https://example.invalid/gambling.txt",
        "whitelist": False,
        "data": {"enabled": False, "name": "Gambling", "url": "https://example.invalid/gambling.txt"},
    }


# ---------------------------- SafeSearch / Restricted Mode ----------------

def test_get_safesearch_status_returns_the_config(monkeypatch):
    config = {
        "enabled": True, "bing": True, "duckduckgo": True, "ecosia": True,
        "google": True, "pixabay": True, "yandex": True, "youtube": True,
    }
    monkeypatch.setattr(adguard_client._OPENER, "open", lambda r, timeout=None: _json_response(config))
    result = adguard_client.get_safesearch_status("http://127.0.0.1:3000", "admin", "x")
    assert result == config


def test_get_safesearch_status_rejects_a_response_missing_enabled(monkeypatch):
    monkeypatch.setattr(adguard_client._OPENER, "open", lambda r, timeout=None: _json_response({}))
    with pytest.raises(adguard_client.AdGuardError, match="enabled"):
        adguard_client.get_safesearch_status("http://127.0.0.1:3000", "admin", "x")


def test_set_safesearch_settings_puts_the_expected_body(monkeypatch):
    captured = {}

    def fake_open(request, timeout=None):
        captured["url"] = request.full_url
        captured["method"] = request.get_method()
        captured["body"] = json.loads(request.data)
        return FakeResponse(b"")

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)
    config = {
        "enabled": True, "bing": True, "duckduckgo": False, "ecosia": True,
        "google": True, "pixabay": False, "yandex": True, "youtube": True,
    }
    adguard_client.set_safesearch_settings("http://127.0.0.1:3000", "admin", "x", config)

    assert captured["url"] == "http://127.0.0.1:3000/control/safesearch/settings"
    assert captured["method"] == "PUT"
    assert captured["body"] == config


# ============================================================
# DNS rewrites (optigate.home memorable-URL feature)
# ============================================================

def test_get_rewrites_returns_the_plain_list(monkeypatch):
    captured = {}

    def fake_open(request, timeout=None):
        captured["url"] = request.full_url
        captured["method"] = request.get_method()
        return _json_response([{"domain": "optigate.home", "answer": "192.168.1.200", "enabled": True}])

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)

    rewrites = adguard_client.get_rewrites("http://127.0.0.1:3000", "admin", "hunter2")

    assert rewrites == [{"domain": "optigate.home", "answer": "192.168.1.200", "enabled": True}]
    assert captured["url"] == "http://127.0.0.1:3000/control/rewrite/list"
    assert captured["method"] == "GET"


def test_get_rewrites_handles_a_fresh_instances_empty_list(monkeypatch):
    monkeypatch.setattr(adguard_client._OPENER, "open", lambda r, timeout=None: _json_response([]))
    assert adguard_client.get_rewrites("http://127.0.0.1:3000", "admin", "x") == []


def test_get_rewrites_rejects_non_list_response(monkeypatch):
    monkeypatch.setattr(adguard_client._OPENER, "open", lambda r, timeout=None: _json_response({"not": "a list"}))
    with pytest.raises(adguard_client.AdGuardError):
        adguard_client.get_rewrites("http://127.0.0.1:3000", "admin", "x")


def test_get_rewrites_rejects_malformed_json(monkeypatch):
    monkeypatch.setattr(adguard_client._OPENER, "open", lambda r, timeout=None: FakeResponse(b"not json"))
    with pytest.raises(adguard_client.AdGuardError):
        adguard_client.get_rewrites("http://127.0.0.1:3000", "admin", "x")


def test_add_rewrite_posts_domain_and_answer(monkeypatch):
    captured = {}

    def fake_open(request, timeout=None):
        captured["url"] = request.full_url
        captured["method"] = request.get_method()
        captured["body"] = json.loads(request.data.decode())
        return FakeResponse(b"")

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)

    adguard_client.add_rewrite("http://127.0.0.1:3000", "admin", "hunter2", "optigate.home", "192.168.1.200")

    assert captured["url"] == "http://127.0.0.1:3000/control/rewrite/add"
    assert captured["method"] == "POST"
    assert captured["body"] == {"domain": "optigate.home", "answer": "192.168.1.200"}


def test_delete_rewrite_posts_domain_and_answer(monkeypatch):
    captured = {}

    def fake_open(request, timeout=None):
        captured["url"] = request.full_url
        captured["method"] = request.get_method()
        captured["body"] = json.loads(request.data.decode())
        return FakeResponse(b"")

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)

    adguard_client.delete_rewrite("http://127.0.0.1:3000", "admin", "hunter2", "optigate.home", "192.168.1.200")

    assert captured["url"] == "http://127.0.0.1:3000/control/rewrite/delete"
    assert captured["method"] == "POST"
    assert captured["body"] == {"domain": "optigate.home", "answer": "192.168.1.200"}


def test_a_credential_source_replaces_the_passed_credential(monkeypatch):
    """internal #81: the controller reads the stored AdGuard credential on every
    call, so a switch to a new generated account takes effect at once."""
    captured = {}

    def fake_open(request, timeout=None):
        captured["auth"] = request.get_header("Authorization")
        return _json_response({"user_rules": []})

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)
    monkeypatch.setattr(adguard_client, "_credential_source", lambda: ("optigate-api", "fresh"))

    adguard_client.get_custom_rules("http://127.0.0.1:3000", "admin", "stale")

    assert captured["auth"] == "Basic " + base64.b64encode(b"optigate-api:fresh").decode()


# ---- check_host (internal #208) ----

def test_check_host_asks_for_one_name_as_one_client(monkeypatch):
    seen = {}

    def fake_open(request, timeout=None):
        seen["url"] = request.full_url
        seen["method"] = request.get_method()
        seen["timeout"] = timeout
        return _json_response({"reason": "FilteredBlackList", "rules": [{"text": "||x^", "filter_list_id": 1}]})

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)
    answer = adguard_client.check_host("http://adguard:3000/", "admin", "pw", "ads.example", client="192.168.1.200",
                                       timeout=2.0)

    assert answer["reason"] == "FilteredBlackList"
    assert seen == {
        "url": "http://adguard:3000/control/filtering/check_host?name=ads.example&client=192.168.1.200",
        "method": "GET", "timeout": 2.0,
    }


def test_check_host_escapes_what_it_is_given_and_may_leave_the_client_out(monkeypatch):
    seen = {}

    def fake_open(request, timeout=None):
        seen["url"] = request.full_url
        return _json_response({"reason": "NotFilteredNotFound"})

    monkeypatch.setattr(adguard_client._OPENER, "open", fake_open)
    adguard_client.check_host("http://adguard:3000", "admin", "pw", "a&client=10.0.0.1")

    assert seen["url"] == "http://adguard:3000/control/filtering/check_host?name=a%26client%3D10.0.0.1"


@pytest.mark.parametrize("body", [b"not json", b"[]", b"{}", b'{"reason": 3}'])
def test_check_host_rejects_an_answer_without_a_reason(monkeypatch, body):
    monkeypatch.setattr(adguard_client._OPENER, "open", lambda r, timeout=None: FakeResponse(body))

    with pytest.raises(adguard_client.AdGuardError):
        adguard_client.check_host("http://adguard:3000", "admin", "pw", "ads.example")

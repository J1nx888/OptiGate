"""The endpoint's name on deSEC (common/ddns.py, internal #214)."""
from __future__ import annotations

import io
import ipaddress
from http.client import BadStatusLine
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import pytest

import db
import stored_secrets
import tunnel
from ddns import STATUS_SETTING, TOKEN_SETTING, DdnsError, DdnsSettings, DdnsStatus, DesecClient

_TOKEN = "example-desec-token-0001"


class _Opener:
    """Answers each request with the next outcome: bytes for a body, or an
    exception to raise."""

    def __init__(self, *outcomes) -> None:
        self.outcomes = list(outcomes)
        self.requests = []

    def open(self, request, timeout):
        self.requests.append(request)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return io.BytesIO(outcome)


def _http_error(code: int) -> HTTPError:
    return HTTPError("https://update.dedyn.io/", code, "error", {}, None)


def _setup(conn, endpoint="home.example.net:51820", enabled=True) -> None:
    db.set_setting(conn, tunnel.ENABLED_SETTING, "1" if enabled else "0")
    db.set_setting(conn, tunnel.ENDPOINT_SETTING, endpoint)


def test_the_name_is_the_endpoints_host_while_the_feature_is_on(conn):
    _setup(conn)
    assert DdnsSettings(conn).name() == "home.example.net"

    _setup(conn, enabled=False)
    assert DdnsSettings(conn).name() is None


def test_an_address_or_no_endpoint_has_no_name_to_update(conn):
    _setup(conn, endpoint="203.0.113.7:51820")
    assert DdnsSettings(conn).name() is None

    _setup(conn, endpoint="")
    assert DdnsSettings(conn).name() is None


def test_the_token_is_stored_encrypted(conn):
    stored_secrets.set_secret(conn, TOKEN_SETTING, _TOKEN)

    assert DdnsSettings(conn).token() == _TOKEN
    assert _TOKEN not in db.get_setting(conn, TOKEN_SETTING)


def test_a_token_is_printable_text_without_spaces():
    assert DdnsSettings.valid_token(_TOKEN)
    assert not DdnsSettings.valid_token("short")
    assert not DdnsSettings.valid_token("has a space in it, so no")
    assert not DdnsSettings.valid_token("line-break-inside\r\nX-Header: 1")


def test_the_status_round_trips_and_a_damaged_one_reads_as_never_checked(conn):
    status = DdnsStatus().updated("home.example.net", "203.0.113.7", "2026-11-03T12:00:00Z")
    status.save(conn)
    assert DdnsStatus.load(conn) == status

    db.set_setting(conn, STATUS_SETTING, "not json")
    assert DdnsStatus.load(conn) == DdnsStatus()

    DdnsStatus.forget(conn)
    assert DdnsStatus.load(conn) == DdnsStatus()


def test_the_public_address_comes_from_the_check_service():
    opener = _Opener(b"203.0.113.7\n")

    address = DesecClient(_TOKEN, opener=opener).public_address()

    assert address == ipaddress.ip_address("203.0.113.7")
    assert opener.requests[0].full_url == "https://checkipv4.dedyn.io/"
    assert opener.requests[0].get_header("Authorization") is None


@pytest.mark.parametrize("answer", [b"<html>", b"2001:db8::1", b"192.168.1.200", b"100.64.0.9"])
def test_an_answer_that_isnt_a_reachable_ipv4_address_is_refused(answer):
    with pytest.raises(DdnsError):
        DesecClient(_TOKEN, opener=_Opener(answer)).public_address()


def test_an_update_sets_the_ipv4_address_and_clears_ipv6_with_the_token():
    opener = _Opener(b"good")

    DesecClient(_TOKEN, opener=opener).update("home.example.net", ipaddress.ip_address("203.0.113.7"))

    request = opener.requests[0]
    parts = urlsplit(request.full_url)
    assert f"{parts.scheme}://{parts.netloc}/" == "https://update.dedyn.io/"
    assert parse_qs(parts.query, keep_blank_values=True) == {
        "hostname": ["home.example.net"], "myipv4": ["203.0.113.7"], "myipv6": [""],
    }
    assert request.get_header("Authorization") == f"Token {_TOKEN}"


@pytest.mark.parametrize("outcome, reason", [
    (b"badauth", "answered"),
    (_http_error(401), "refused the token"),
    (_http_error(404), "no such name"),
    (_http_error(429), "rate limit"),
    (URLError("timed out"), "timed out"),
    (BadStatusLine("garbage"), "garbage"),
])
def test_a_failed_update_names_the_reason_and_never_the_token(outcome, reason):
    with pytest.raises(DdnsError) as caught:
        DesecClient(_TOKEN, opener=_Opener(outcome)).update("home.example.net", ipaddress.ip_address("203.0.113.7"))

    assert reason in str(caught.value)
    assert _TOKEN not in str(caught.value)


def test_a_client_needs_a_token():
    with pytest.raises(ValueError):
        DesecClient("")

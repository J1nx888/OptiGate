"""The parents' push alerts (common/ntfy_sender.py, internal #214)."""
from __future__ import annotations

import io
from http.client import BadStatusLine
from urllib.error import HTTPError, URLError

import pytest

import db
import stored_secrets
from ntfy_sender import NtfyError, NtfySender, SERVER_SETTING, TOKEN_SETTING, TOPIC_SETTING


class _Opener:
    """Answers each request with the next outcome: None for success, or an
    exception to raise."""

    def __init__(self, *outcomes) -> None:
        self.outcomes = list(outcomes)
        self.requests = []

    def open(self, request, timeout):
        self.requests.append(request)
        outcome = self.outcomes.pop(0)
        if outcome is not None:
            raise outcome
        return io.BytesIO(b"{}")


def _http_error(code: int) -> HTTPError:
    return HTTPError("https://ntfy.example.net/topic", code, "error", {}, None)


def _sender(opener, token="tk_example") -> NtfySender:
    return NtfySender("https://ntfy.example.net/", "household-alerts", token, opener=opener, sleep=lambda _: None)


def test_a_message_is_posted_to_the_topic_with_the_token():
    opener = _Opener(None)

    _sender(opener).send("OptiGate: a protected device needs attention.")

    request = opener.requests[0]
    assert request.full_url == "https://ntfy.example.net/household-alerts"
    assert request.get_method() == "POST"
    assert request.data == b"OptiGate: a protected device needs attention."
    assert request.get_header("Authorization") == "Bearer tk_example"


def test_an_alert_can_open_a_page_when_tapped():
    opener = _Opener(None, None)

    _sender(opener).send("hello", click="https://optigate.home:8787/app/integrations/away-from-home")
    _sender(opener).send("hello")

    assert opener.requests[0].get_header("Click") == "https://optigate.home:8787/app/integrations/away-from-home"
    assert opener.requests[1].get_header("Click") is None


def test_no_token_sends_no_authorization_header():
    opener = _Opener(None)

    _sender(opener, token="").send("hello")

    assert opener.requests[0].get_header("Authorization") is None


def test_a_network_failure_or_server_error_is_tried_once_more():
    _sender(_Opener(URLError("timed out"), None)).send("hello")
    _sender(_Opener(_http_error(503), None)).send("hello")
    _sender(_Opener(BadStatusLine("garbage"), None)).send("hello")


def test_a_refused_token_is_not_tried_again():
    opener = _Opener(_http_error(403), None)

    with pytest.raises(NtfyError, match="HTTP 403"):
        _sender(opener).send("hello")

    assert len(opener.requests) == 1


def test_every_attempt_failing_raises():
    with pytest.raises(NtfyError, match="timed out"):
        _sender(_Opener(URLError("timed out"), URLError("timed out"))).send("hello")


@pytest.mark.parametrize("server, topic", [("https://ntfy.example.net", ""), ("ftp://ntfy.example.net", "t"),
                                           ("https://ntfy.example.net", "bad/topic"), ("https://[x", "t"),
                                           ("https://ntfy.example.net:99999", "t")])
def test_an_unusable_server_or_topic_sends_nothing(server, topic):
    opener = _Opener()
    sender = NtfySender(server, topic, "", opener=opener)

    assert not sender.configured()
    with pytest.raises(NtfyError):
        sender.send("hello")
    assert opener.requests == []


def test_settings_supply_the_server_topic_and_stored_token(conn):
    db.set_setting(conn, SERVER_SETTING, "https://ntfy.example.net")
    stored_secrets.set_secret(conn, TOPIC_SETTING, "household-alerts")
    stored_secrets.set_secret(conn, TOKEN_SETTING, "tk_example")
    opener = _Opener(None)

    NtfySender.from_settings(conn, opener=opener).send("hello")

    assert opener.requests[0].full_url == "https://ntfy.example.net/household-alerts"
    assert opener.requests[0].get_header("Authorization") == "Bearer tk_example"
    assert db.get_setting(conn, TOPIC_SETTING).startswith(stored_secrets.PREFIX)
    assert db.get_setting(conn, TOKEN_SETTING).startswith(stored_secrets.PREFIX)

"""common/http_errors.py: an error reply whose body can't be read is still
the refusal it says it is, in every client that reads one."""
from __future__ import annotations

import http.client
import io
from urllib.error import HTTPError

import pytest

import cr_api
import db
import yt_api
import yt_policy
from http_errors import error_body

UNREADABLE = [TimeoutError("timed out"), ConnectionResetError("reset"), http.client.IncompleteRead(b"")]


class BrokenBody(io.BytesIO):
    """An error reply that stops part way."""

    def __init__(self, failure: Exception) -> None:
        super().__init__()
        self._failure = failure

    def read(self, *_args) -> bytes:
        raise self._failure


@pytest.fixture(params=UNREADABLE, ids=lambda failure: type(failure).__name__)
def refusal(request) -> HTTPError:
    return HTTPError("https://service.example/x", 403, "Forbidden", {}, BrokenBody(request.param))


def _refusing(refusal):
    def refuse(request, timeout=None):
        raise refusal

    return refuse


def test_the_body_is_read_up_to_the_limit():
    exc = HTTPError("https://service.example/x", 403, "Forbidden", {}, io.BytesIO(b"no such key"))

    assert error_body(exc, 7) == b"no such"


def test_an_unreadable_body_is_empty(refusal):
    assert error_body(refusal, 100) == b""


def test_the_youtube_client_reports_the_status(conn, monkeypatch, refusal):
    db.set_setting(conn, yt_policy.API_KEY_SETTING, "key")
    monkeypatch.setattr(yt_api._OPENER, "open", _refusing(refusal))

    with pytest.raises(yt_api.ApiHttpError) as raised:
        yt_api.call(conn, "videos", {"id": "dQw4w9WgXcQ"}, purpose="sync")

    assert raised.value.status == 403
    assert conn.execute("SELECT outcome FROM yt_api_calls").fetchone()[0] == "http_403"


def test_the_crunchyroll_client_reports_the_status(monkeypatch, refusal):
    monkeypatch.setattr(cr_api._OPENER, "open", _refusing(refusal))

    with pytest.raises(cr_api.ResolutionError, match="HTTP 403"):
        cr_api.TokenManager().token()

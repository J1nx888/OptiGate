"""common/timed_download.py: a download ends after a total time, whatever the server's pace."""
from __future__ import annotations

import io
import socket
import threading
import time
from urllib.request import OpenerDirector, ProxyHandler, build_opener

import pytest

import category_fetch
import timed_download
from timed_download import DeadlineReader, TimedHTTPHandler, TimedHTTPSHandler

# conftest blocks every opener; these tests only reach a server of their own on this machine.
_REAL_OPEN = OpenerDirector.open

HEADERS = b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n"


class DripServer:
    """Answers one request with `first`, then one byte every 20 ms until the client leaves."""

    PACE_SECONDS = 0.02

    def __init__(self, first: bytes, drips: bool = True) -> None:
        self._first = first
        self._drips = drips
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self._listener.getsockname()[1]}/list.txt"
        self._thread = threading.Thread(target=self._answer, daemon=True)

    def __enter__(self) -> DripServer:
        self._thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        self._listener.close()
        self._thread.join(timeout=5)

    def _answer(self) -> None:
        client, _address = self._listener.accept()
        with client:
            client.recv(4096)
            try:
                client.sendall(self._first)
                while self._drips:
                    client.sendall(b"x")
                    time.sleep(self.PACE_SECONDS)
            except OSError:
                pass  # the client gave up, as it should


@pytest.fixture
def opener(monkeypatch):
    monkeypatch.setattr(OpenerDirector, "open", _REAL_OPEN)
    return build_opener(ProxyHandler({}), TimedHTTPHandler(), TimedHTTPSHandler())


@pytest.mark.parametrize("first", [HEADERS, b"HTTP/1.1 200 OK\r\nX-Slow: "], ids=["body", "headers"])
def test_a_server_that_sends_a_byte_at_a_time_is_left_after_the_total_time(monkeypatch, opener, first):
    monkeypatch.setattr(timed_download, "MAX_SECONDS", 0.5)
    started = time.monotonic()
    with DripServer(first) as server, pytest.raises(TimeoutError, match="took more than"):
        with opener.open(server.url, timeout=5) as response:
            response.read()
    assert time.monotonic() - started < 4


def test_an_ordinary_answer_is_read_whole(opener):
    with DripServer(b"HTTP/1.1 200 OK\r\nContent-Length: 14\r\n\r\n||ads.example^", drips=False) as server:
        with opener.open(server.url, timeout=5) as response:
            assert response.read() == b"||ads.example^"


def test_the_reader_stops_at_its_deadline_and_closes_what_it_reads():
    now = [0.0]
    raw = io.BytesIO(b"abcdef")
    reader = DeadlineReader(raw, 10, clock=lambda: now[0])
    assert reader.read(3) == b"abc"

    now[0] = 10.0
    with pytest.raises(TimeoutError):
        reader.read(3)
    reader.close()
    assert raw.closed


def test_the_list_downloads_use_the_timed_handlers():
    used = {type(handler) for handler in category_fetch._OPENER.handlers}
    assert {TimedHTTPHandler, TimedHTTPSHandler} <= used


def test_the_list_downloads_never_connect_to_a_private_address():
    with pytest.raises(OSError, match="private address"):
        category_fetch._CONNECT(("127.0.0.1", 9), 1)

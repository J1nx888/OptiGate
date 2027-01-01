"""urllib handlers that end a download after a total time, headers included. A socket's own timeout only limits
each wait, so a server that sends one byte at a time held the thread for as long as it liked (internal #823)."""
from __future__ import annotations

import functools
import http.client
import io
import socket
import time
from typing import Callable
from urllib.request import HTTPHandler, HTTPSHandler

# The largest lists are tens of MB: enough on a slow line.
MAX_SECONDS = 300.0


class DeadlineReader(io.RawIOBase):
    """Reads `raw` until `seconds` have passed since it was made, then raises TimeoutError."""

    def __init__(self, raw: io.RawIOBase, seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        super().__init__()
        self._raw = raw
        self._seconds = seconds
        self._clock = clock
        self._ends_at = clock() + seconds

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int | None:
        if self._clock() >= self._ends_at:
            raise TimeoutError(f"it took more than {self._seconds:.0f} seconds")
        return self._raw.readinto(buffer)

    def close(self) -> None:
        if not self.closed:
            self._raw.close()
        super().close()


class _TimedResponse(http.client.HTTPResponse):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.fp = io.BufferedReader(DeadlineReader(self.fp.detach(), MAX_SECONDS))


class _TimedHTTPConnection(http.client.HTTPConnection):
    response_class = _TimedResponse

    def __init__(self, *args, connect: Callable, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._create_connection = connect


class _TimedHTTPSConnection(http.client.HTTPSConnection):
    response_class = _TimedResponse

    def __init__(self, *args, connect: Callable, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._create_connection = connect


class TimedHTTPHandler(HTTPHandler):
    """`connect` opens the socket, with socket.create_connection()'s signature."""

    def __init__(self, connect: Callable = socket.create_connection) -> None:
        super().__init__()
        self._connection = functools.partial(_TimedHTTPConnection, connect=connect)

    def http_open(self, req):
        return self.do_open(self._connection, req)


class TimedHTTPSHandler(HTTPSHandler):
    """TimedHTTPHandler for https."""

    def __init__(self, connect: Callable = socket.create_connection) -> None:
        super().__init__()
        self._connection = functools.partial(_TimedHTTPSConnection, connect=connect)

    def https_open(self, req):
        return self.do_open(self._connection, req, context=self._context)

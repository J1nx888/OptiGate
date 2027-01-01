"""What API modules need from dashboard.py, without importing it (that
would be a cycle: dashboard.py imports webapi). dashboard.py builds one
Deps and stores it in app.extensions["optigate"]."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from flask import current_app, g

import db


@dataclass(frozen=True)
class Deps:
    # webapi.sign_in_limits.AdminSignInLimits: per address and for the account.
    sign_in_limits: Any
    # dashboard._log_failed_admin_login(client_ip, username)
    log_failed_login: Callable[[str, str], None]
    # Read at call time (not captured at import), so tests that
    # monkeypatch dashboard.CA_CERT_PATH still take effect.
    ca_paths: Callable[[], tuple[Path, Path]]
    # Returns the current admin session row or None (step 04).
    current_session: Callable[[], Any]


def deps() -> Deps:
    return current_app.extensions["optigate"]


class RequestConnection:
    """One DB connection per request, opened on first use and kept on
    flask.g as `name`; a blueprint registers close() as its
    teardown_request."""

    def __init__(self, name: str, *, durable: bool = False) -> None:
        self._name = name
        self._durable = durable

    def get(self):
        if self._name not in g:
            setattr(g, self._name, db.get_conn(durable=self._durable))

        return g.get(self._name)

    def close(self, _exc: BaseException | None = None) -> None:
        connection = g.pop(self._name, None)
        if connection is not None:
            connection.close()


# The admin API's: durable, since it holds the admin's own changes.
_API_CONNECTION = RequestConnection("api_conn", durable=True)
conn = _API_CONNECTION.get
close_conn = _API_CONNECTION.close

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
    # dashboard._ADMIN_LOGIN_LIMITER: one budget per client IP (the
    # classic Basic-auth check shared it until the internal planning notes).
    login_limiter: Any
    # dashboard._log_failed_admin_login(client_ip, username)
    log_failed_login: Callable[[str, str], None]
    # Read at call time (not captured at import), so tests that
    # monkeypatch dashboard.CA_CERT_PATH still take effect.
    ca_paths: Callable[[], tuple[Path, Path]]
    # Returns the current admin session row or None (step 04).
    current_session: Callable[[], Any]


def deps() -> Deps:
    return current_app.extensions["optigate"]


def conn():
    """One DB connection per API request, closed at teardown (the legacy
    get_db() never closes its connections explicitly)."""
    if "api_conn" not in g:
        g.api_conn = db.get_conn(durable=True)
    return g.api_conn


def close_conn(_exc: BaseException | None = None) -> None:
    connection = g.pop("api_conn", None)
    if connection is not None:
        connection.close()

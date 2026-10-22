"""Server-side admin sessions for the dashboard's SPA login
(spa/steps/04-auth-sessions.md).

The browser holds a random token in the HttpOnly `og_session` cookie; the
admin_sessions table holds only its SHA-256, the session's CSRF token and
its timestamps. Timestamps use db.now_iso()'s fixed-width UTC format, so
they compare correctly as strings.

Connections from db.get_conn() run in autocommit mode
(isolation_level=None), so single statements outside db.transaction() are
committed immediately."""
from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import db

COOKIE_NAME = "og_session"
IDLE_TIMEOUT = timedelta(hours=12)
ABSOLUTE_LIFETIME = timedelta(days=7)
# last_seen_at is written at most this often, so reading pages doesn't turn
# every request into a database write.
TOUCH_INTERVAL = timedelta(minutes=1)
MAX_SESSIONS = 50
_MAX_TOKEN_LEN = 100
_USER_AGENT_MAX_LEN = 200


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Session:
    token_hash: str
    csrf_token: str
    created_at: str
    last_seen_at: str
    expires_at: str

    def __getitem__(self, key: str):
        # webapi.guards reads session["csrf_token"]
        return getattr(self, key)


def _expired(row, now: datetime) -> bool:
    return row["expires_at"] <= _iso(now) or row["last_seen_at"] <= _iso(now - IDLE_TIMEOUT)


def create(conn, *, client_ip: str | None, user_agent: str | None) -> tuple[str, Session]:
    """A new session. Returns (raw token for the cookie, stored session)."""
    token = secrets.token_urlsafe(32)
    now = _now()
    session = Session(
        token_hash=_hash(token),
        csrf_token=secrets.token_urlsafe(32),
        created_at=_iso(now),
        last_seen_at=_iso(now),
        expires_at=_iso(now + ABSOLUTE_LIFETIME),
    )
    with db.transaction(conn):
        conn.execute(
            "DELETE FROM admin_sessions WHERE expires_at <= ? OR last_seen_at <= ?",
            (_iso(now), _iso(now - IDLE_TIMEOUT)),
        )
        conn.execute(
            "INSERT INTO admin_sessions (token_hash, csrf_token, created_at, last_seen_at, expires_at, "
            "client_ip, user_agent) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (session.token_hash, session.csrf_token, session.created_at, session.last_seen_at,
             session.expires_at, client_ip, (user_agent or "")[:_USER_AGENT_MAX_LEN]),
        )
        conn.execute(
            "DELETE FROM admin_sessions WHERE token_hash IN ("
            "SELECT token_hash FROM admin_sessions ORDER BY last_seen_at DESC LIMIT -1 OFFSET ?)",
            (MAX_SESSIONS,),
        )
    return token, session


def lookup(conn, token: str | None) -> Session | None:
    """The live session for a cookie value, or None. Deletes it if it has
    expired; refreshes last_seen_at at most once per TOUCH_INTERVAL."""
    if not token or len(token) > _MAX_TOKEN_LEN:
        return None
    row = conn.execute("SELECT * FROM admin_sessions WHERE token_hash = ?", (_hash(token),)).fetchone()
    if row is None:
        return None
    now = _now()
    if _expired(row, now):
        conn.execute("DELETE FROM admin_sessions WHERE token_hash = ?", (row["token_hash"],))
        return None
    last_seen = row["last_seen_at"]
    if last_seen <= _iso(now - TOUCH_INTERVAL):
        last_seen = _iso(now)
        conn.execute(
            "UPDATE admin_sessions SET last_seen_at = ? WHERE token_hash = ?", (last_seen, row["token_hash"])
        )
    return Session(row["token_hash"], row["csrf_token"], row["created_at"], last_seen, row["expires_at"])


def revoke(conn, token: str | None) -> None:
    if token and len(token) <= _MAX_TOKEN_LEN:
        conn.execute("DELETE FROM admin_sessions WHERE token_hash = ?", (_hash(token),))


def revoke_all(conn, *, keep_token: str | None = None) -> int:
    """Deletes every session, except keep_token's (the admin who just
    changed the password stays signed in). Returns how many were removed."""
    if keep_token:
        return conn.execute(
            "DELETE FROM admin_sessions WHERE token_hash != ?", (_hash(keep_token),)
        ).rowcount
    return conn.execute("DELETE FROM admin_sessions").rowcount


def set_cookie(response, token: str, *, secure: bool) -> None:
    response.set_cookie(
        COOKIE_NAME, token, max_age=int(ABSOLUTE_LIFETIME.total_seconds()),
        path="/", secure=secure, httponly=True, samesite="Strict",
    )


def clear_cookie(response, *, secure: bool) -> None:
    response.delete_cookie(COOKIE_NAME, path="/", secure=secure, httponly=True, samesite="Strict")

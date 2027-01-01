"""Managing OptiGate from away from home over the tunnel (internal #247,
the internal design notes): who is calling from an admin phone,
the sign-in alert, and the Events entries for what a phone did.

A request whose address is inside the tunnel range comes from an admin
phone. It is served only while away from home and remote admin are both
on, and only from an address in admin_peers. tunnel-manager's rules stop
every other tunnel address before it reaches the dashboard; this is the
second line. Every other address is at home, as before.

The same phone is used at home and away (owner, 2026-11-07), with one
bookmark. It counts as at home while its tunnel connects from inside the
home network (admin_peers.last_endpoint, written by tunnel-manager every
10 seconds; the same reading away from home uses for a child's phone):
then nothing is greyed out. Away, the at-home-only list is refused, and
the first use of a session away from home alerts the admin.
"""
from __future__ import annotations

import ipaddress
import logging
import sqlite3
import threading
from dataclasses import dataclass
from typing import Callable

import admin_sessions
import db
import system_events
import tunnel
from ntfy_sender import NtfyError, NtfySender

log = logging.getLogger("dashboard.remote_admin")

ENABLED_SETTING = "admin_tunnel_enabled"
EVENT_SOURCE = "remote_admin"
# No names: ntfy's server sees the message (as for away from home's alerts).
AWAY_ALERT = "One of your own phones is using OptiGate from away from home."


@dataclass(frozen=True)
class AdminPhone:
    """The admin phone a remote request came from."""

    id: int
    name: str
    # Its tunnel connects from inside the home network.
    at_home: bool = False

    @property
    def away(self) -> bool:
        return not self.at_home


class RemoteRefused(Exception):
    """A tunnel address that may not use the dashboard: not an admin
    phone, or remote admin is off."""


def enabled(conn: sqlite3.Connection) -> bool:
    return db.get_setting(conn, ENABLED_SETTING, "0") == "1"


def caller(conn: sqlite3.Connection, client_ip: str | None) -> AdminPhone | None:
    """None for a caller at home, the admin phone for a remote one.
    Raises RemoteRefused for any other address in the tunnel range, and
    for an address that doesn't parse while the tunnel is on (the front
    always sends a real one)."""
    network = tunnel.configured_range(conn)
    if network is None:
        return None  # away from home is off: there is no tunnel to come from
    try:
        address = ipaddress.ip_address(client_ip or "")
    except ValueError as exc:
        raise RemoteRefused from exc
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped  # ::ffff:10.214.0.5 is 10.214.0.5
    if address not in network:
        return None
    if not enabled(conn):
        raise RemoteRefused
    row = conn.execute(
        "SELECT id, name, last_endpoint FROM admin_peers WHERE address = ?", (str(address),)
    ).fetchone()
    if row is None:
        raise RemoteRefused
    return AdminPhone(row["id"], row["name"], tunnel.at_home(conn, row["last_endpoint"]))


def is_away(phone: AdminPhone | None) -> bool:
    """Whether a request comes from an admin phone away from home."""
    return phone is not None and phone.away


def _start_in_background(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="remote-admin-alert", daemon=True).start()


class RemoteActivity:
    """What an admin phone did, for the Events page and the sign-in alert."""

    def __init__(self, conn: sqlite3.Connection, phone: AdminPhone) -> None:
        self._conn = conn
        self._phone = phone

    def signed_in(self, token_hash: str) -> None:
        """Records a sign-in from the phone; away from home, also alerts."""
        self._conn.execute(
            "UPDATE admin_peers SET last_sign_in_at = ? WHERE id = ?", (db.now_iso(), self._phone.id)
        )
        where = "at home" if self._phone.at_home else "away from home"
        system_events.log_event(self._conn, EVENT_SOURCE, "info", f"Signed in on {self._phone.name}, {where}.")
        if self._phone.away:
            self.used_away(token_hash, logged=True)

    def used_away(self, token_hash: str, *, logged: bool = False) -> None:
        """The first use of a session away from home, whether it was signed
        in there or the phone left home signed in: one alert per session.
        The alert goes out on its own thread: ntfy can take seconds, and
        the request must not wait for it."""
        if not admin_sessions.mark_away(self._conn, token_hash):
            return
        if not logged:
            system_events.log_event(
                self._conn, EVENT_SOURCE, "info", f"{self._phone.name} is being used away from home.",
            )
        sender = NtfySender.from_settings(self._conn)
        if not sender.configured():
            system_events.log_event(
                self._conn, EVENT_SOURCE, "error",
                "No alert was sent for one of your own phones away from home: ntfy alerts aren't set up.",
            )
            return
        _start_in_background(lambda: _deliver(sender))

    def changed(self, what: str) -> None:
        system_events.log_event(
            self._conn, EVENT_SOURCE, "info", f"{what} (from {self._phone.name}, away from home)",
        )

    def refused(self, what: str) -> None:
        system_events.log_event(
            self._conn, EVENT_SOURCE, "info",
            f"Refused from {self._phone.name}, away from home: {what} works only from the home network.",
        )


def _deliver(sender: NtfySender) -> None:
    try:
        sender.send(AWAY_ALERT)
    except NtfyError as exc:
        log.warning("admin phone alert not delivered: %s", exc)
        conn = db.get_conn()
        try:
            system_events.log_event(
                conn, EVENT_SOURCE, "error",
                "The alert for one of your own phones away from home wasn't delivered.", detail=str(exc),
            )
        finally:
            conn.close()

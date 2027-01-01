"""The alert when wrong admin passwords lock the account (internal #463): until
then a device sending them kept the admin out with nothing but Events rows
to show for it, which the admin couldn't open."""
from __future__ import annotations

import logging
import sqlite3
import threading

import db
import system_events
from ntfy_sender import NtfyError, NtfySender

log = logging.getLogger("dashboard.sign_in_alert")

EVENT_SOURCE = "dashboard_admin_login"
# No addresses or names: ntfy's server sees the message.
LOCKED_ALERT = ("Too many wrong OptiGate admin passwords. For 15 minutes only a browser that has "
                "signed in before can sign in.")


class AccountLockAlert:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def send(self) -> None:
        """An Events row now; the ntfy alert on its own thread, as ntfy can take seconds."""
        system_events.log_event(self._conn, EVENT_SOURCE, "error", LOCKED_ALERT)
        sender = NtfySender.from_settings(self._conn)
        if not sender.configured():
            return
        threading.Thread(target=_deliver, args=(sender,), name="sign-in-alert", daemon=True).start()


def _deliver(sender: NtfySender) -> None:
    try:
        sender.send(LOCKED_ALERT)
    except NtfyError as exc:
        log.warning("admin sign-in lock alert not delivered: %s", exc)
        conn = db.get_conn()
        try:
            system_events.log_event(conn, EVENT_SOURCE, "error",
                                    "The alert for too many wrong admin passwords wasn't delivered.", detail=str(exc))
        finally:
            conn.close()

"""Messages from a parent to a child's phone (internal #532, the internal design notes).

A parent types a short message and the name it is from, and sends it to
one phone, to all of a person's phones, or to every phone the OptiGate app
manages. The box wakes each phone through its held connection
(services/phone_wake.py); the phone fetches its messages with a signed
request, shows each one as a notification, and says when it was
delivered and when the child opened or dismissed it. Plain text only,
kept 30 days for the parents' log, never in a backup.
"""
from __future__ import annotations

import secrets
import sqlite3
import time
import unicodedata
from dataclasses import dataclass

import db
import system_events
from services.phone_wake import PHONE_WAKE
from services.result import Notice, ServiceError

EVENT_SOURCE = "managed-messages"

MAX_TEXT = 280
MAX_SENDER = 30

# Kept this long for the log, then deleted.
RETENTION_DAYS = 30
_DAY_SECONDS = 24 * 60 * 60

# A bug or a stuck button can't flood a phone: at most this many messages
# reach one phone in the window.
MAX_PER_WINDOW = 10
WINDOW_SECONDS = 10 * 60

# What the phone fetches, and the log shows: the newest first.
MAX_LISTED = 50
_BATCH_BYTES = 8
_NEWLINE = "\n"
_CONTROL = "Cc"


class MessageText:
    """A message's text or its sender's name: plain text, no control
    characters (a newline is kept in a message), never empty, never too long."""

    def __init__(self, text: str, sender: str) -> None:
        self.text = self._clean(text, MAX_TEXT, keep_newlines=True, field="text")
        self.sender = self._clean(sender, MAX_SENDER, keep_newlines=False, field="sender")

    @staticmethod
    def _clean(value: str, max_len: int, keep_newlines: bool, field: str) -> str:
        kept = "".join(
            c for c in value
            if unicodedata.category(c) != _CONTROL or (keep_newlines and c == _NEWLINE)
        ).strip()
        if not kept:
            raise ServiceError(f"managed.messages.no_{field}", f"The message needs a {field}.", field=field)
        if len(kept) > max_len:
            raise ServiceError(f"managed.messages.long_{field}",
                               f"The {field} is too long ({max_len} characters at most).", field=field,
                               params={"max": max_len})
        return kept


@dataclass(frozen=True)
class MessageReceipt:
    """What the phone did with its messages: showed them, the child opened
    or dismissed them, or it couldn't show them because its notifications
    are off."""

    delivered: frozenset[int] = frozenset()
    opened: frozenset[int] = frozenset()
    blocked: frozenset[int] = frozenset()


class PhoneMessages:
    """Sending, the phone's fetch and acknowledgement, and the parents' log."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    # -- who a message goes to -------------------------------------------

    def to_device(self, device_id: int, message: MessageText) -> Notice:
        row = self._conn.execute(
            "SELECT id FROM managed_devices WHERE device_id = ? AND removal_requested_at IS NULL", (device_id,),
        ).fetchone()
        if row is None:
            raise ServiceError("managed.not_managed", "The OptiGate app doesn't manage this phone.", status=404)
        return self._send([row["id"]], message)

    def to_person(self, user_id: int, message: MessageText) -> Notice:
        return self._send(self._phones("WHERE d.user_id = ?", (user_id,)), message)

    def to_everyone(self, message: MessageText) -> Notice:
        return self._send(self._phones("", ()), message)

    def person_reaches(self, user_id: int) -> int:
        """How many phones a message to this person reaches, for the page to offer one."""
        return len(self._phones("WHERE d.user_id = ?", (user_id,)))

    def everyone_reaches(self) -> int:
        return len(self._phones("", ()))

    def _phones(self, where: str, args: tuple) -> list[int]:
        """The managed phones a message can reach: management isn't being removed."""
        rows = self._conn.execute(
            "SELECT m.id FROM managed_devices m JOIN devices d ON d.id = m.device_id "
            f"{where} {'AND' if where else 'WHERE'} m.removal_requested_at IS NULL ORDER BY m.id",
            args,
        ).fetchall()
        return [r["id"] for r in rows]

    def _send(self, phones: list[int], message: MessageText) -> Notice:
        """Phones that got too many messages lately are skipped; the rest
        get it. Refused only when none can."""
        if not phones:
            raise ServiceError("managed.messages.no_phones",
                               "No phone with the OptiGate app can get this message.", status=409)

        sent_at = db.now_iso()
        sent_ms = self._now_ms()
        batch = secrets.token_hex(_BATCH_BYTES)
        with db.transaction(self._conn):
            self._prune()
            busy = [p for p in phones if self._recent(p) >= MAX_PER_WINDOW]
            reached = [p for p in phones if p not in busy]
            if not reached:
                raise ServiceError("managed.messages.busy",
                                   "Too many messages in the last few minutes. Wait a little.", status=429)
            self._conn.executemany(
                "INSERT INTO managed_messages (managed_device_id, batch, sender, body, sent_at, sent_ms) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [(p, batch, message.sender, message.text, sent_at, sent_ms) for p in reached],
            )

        for phone in reached:
            PHONE_WAKE.call(phone)

        system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                f"A parent sent a message from \u201c{message.sender}\u201d to {self._labels(reached)}.")
        if busy:
            skipped = self._labels(busy)
            return Notice("managed.messages.sent_some",
                          f"Message sent, but not to {skipped}: too many messages there in the last few minutes.",
                          params={"phones": skipped}, level="warning")
        return Notice("managed.messages.sent", "Message sent. It shows on the phone within seconds while it is on.")

    def _recent(self, managed_id: int) -> int:
        return self._conn.execute(
            "SELECT COUNT(*) FROM managed_messages WHERE managed_device_id = ? AND sent_at >= ?",
            (managed_id, db.iso_secs_ago(WINDOW_SECONDS)),
        ).fetchone()[0]

    # -- the phone ---------------------------------------------------------

    # Waiting for the phone: within the 30 days, neither shown nor refused
    # because its notifications are off. The same rows the phone is sent.
    _WAITING = "delivered_at IS NULL AND blocked_at IS NULL AND sent_at >= ?"

    def waiting(self, managed_id: int) -> bool:
        """Whether the phone has messages to fetch: its policy carries this."""
        return self._conn.execute(
            f"SELECT 1 FROM managed_messages WHERE managed_device_id = ? AND {self._WAITING} LIMIT 1",
            (managed_id, self._oldest()),
        ).fetchone() is not None

    def wanted(self, managed_id: int) -> int:
        """When the newest message waiting was sent, or 0: what the held connection compares."""
        row = self._conn.execute(
            f"SELECT MAX(sent_ms) FROM managed_messages WHERE managed_device_id = ? AND {self._WAITING}",
            (managed_id, self._oldest()),
        ).fetchone()
        return row[0] or 0

    def for_phone(self, managed_id: int) -> list[dict]:
        """The phone's recent messages, newest first, for its notifications
        and its Messages screen. Those still waiting come in first, so a
        phone that missed more than fit gets the rest at its next fetch."""
        rows = self._conn.execute(
            "SELECT id, sender, body, sent_ms, delivered_at, blocked_at FROM managed_messages "
            "WHERE managed_device_id = ? AND sent_at >= ? "
            "ORDER BY (delivered_at IS NULL AND blocked_at IS NULL) DESC, id DESC LIMIT ?",
            (managed_id, self._oldest(), MAX_LISTED),
        ).fetchall()
        return [
            {"id": r["id"], "sender": r["sender"], "text": r["body"], "sent_ms": r["sent_ms"],
             "delivered": r["delivered_at"] is not None or r["blocked_at"] is not None}
            for r in sorted(rows, key=lambda r: r["id"], reverse=True)
        ]

    def acknowledge(self, managed_id: int, receipt: MessageReceipt) -> None:
        """What the phone did with its messages. Ids of another phone's messages change nothing."""
        now = db.now_iso()
        with db.transaction(self._conn):
            self._conn.executemany(
                "UPDATE managed_messages SET delivered_at = ?, blocked_at = NULL "
                "WHERE id = ? AND managed_device_id = ? AND delivered_at IS NULL",
                [(now, i, managed_id) for i in receipt.delivered | receipt.opened],
            )
            self._conn.executemany(
                "UPDATE managed_messages SET opened_at = ? WHERE id = ? AND managed_device_id = ? AND opened_at IS NULL",
                [(now, i, managed_id) for i in receipt.opened],
            )
            self._conn.executemany(
                "UPDATE managed_messages SET blocked_at = ? "
                "WHERE id = ? AND managed_device_id = ? AND delivered_at IS NULL AND blocked_at IS NULL",
                [(now, i, managed_id) for i in receipt.blocked],
            )

    # -- the parents' log --------------------------------------------------

    def log_for_device(self, device_id: int) -> list[dict]:
        return self._log("WHERE m.device_id = ?", (device_id,))

    def log_for_person(self, user_id: int) -> list[dict]:
        return self._log("WHERE d.user_id = ?", (user_id,))

    def log_for_everyone(self) -> list[dict]:
        return self._log("", ())

    def _log(self, where: str, args: tuple) -> list[dict]:
        """The newest MAX_LISTED sendings, newest first, each whole, with each phone's state."""
        with db.transaction(self._conn):
            self._prune()
        joined = ("FROM managed_messages g JOIN managed_devices m ON m.id = g.managed_device_id "
                  f"JOIN devices d ON d.id = m.device_id {where}")
        rows = self._conn.execute(
            "SELECT g.batch, g.sender, g.body, g.sent_at, g.delivered_at, g.opened_at, g.blocked_at, m.device_id, "
            f"COALESCE(NULLIF(d.label, ''), d.mac_address) AS label {joined} "
            f"{'AND' if where else 'WHERE'} g.batch IN "
            f"(SELECT g.batch {joined} GROUP BY g.batch ORDER BY MAX(g.id) DESC LIMIT ?) "
            "ORDER BY g.id DESC",
            (*args, *args, MAX_LISTED),
        ).fetchall()

        sendings: dict[str, dict] = {}
        for r in rows:
            sending = sendings.setdefault(r["batch"], {
                "id": r["batch"], "sender": r["sender"], "text": r["body"], "sent_at": r["sent_at"], "phones": [],
            })
            sending["phones"].append({
                "device_id": r["device_id"], "label": r["label"], "state": self._state(r),
                "delivered_at": r["delivered_at"], "opened_at": r["opened_at"],
            })
        return list(sendings.values())

    @staticmethod
    def _state(row) -> str:
        if row["opened_at"]:
            return "opened"
        if row["delivered_at"]:
            return "delivered"
        if row["blocked_at"]:
            return "blocked"
        return "sent"

    # -- housekeeping ------------------------------------------------------

    def _prune(self) -> None:
        self._conn.execute("DELETE FROM managed_messages WHERE sent_at < ?", (self._oldest(),))

    @staticmethod
    def _oldest() -> str:
        return db.iso_secs_ago(RETENTION_DAYS * _DAY_SECONDS)

    @staticmethod
    def _now_ms() -> int:
        return int(time.time() * 1000)

    def _labels(self, phones: list[int]) -> str:
        placeholders = ",".join("?" * len(phones))
        rows = self._conn.execute(
            "SELECT COALESCE(NULLIF(d.label, ''), d.mac_address) FROM managed_devices m "
            f"JOIN devices d ON d.id = m.device_id WHERE m.id IN ({placeholders}) ORDER BY m.id",
            tuple(phones),
        ).fetchall()
        return ", ".join(r[0] for r in rows)

"""Safety scanning on a managed phone (internal #534, the internal design notes).

A parent turns scanning on per phone, at home. The phone hears at once
through its held connection (services/phone_wake.py), and as device owner
grants itself access to the phone's photos and videos; turning it off
denies that access again. Every check-in says how scanning stands on the
phone (`STATES`), so a grant that silently failed shows on the device
page instead of failing quietly, and how each model stands
(`MODEL_STATES`). Every change is an Events entry.

What the phone finds comes as alerts (services/safety_findings.py).
"""
from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass

import db
import system_events
from services.device_label import DeviceLabel
from services.phone_wake import PHONE_WAKE
from services.result import Notice, ServiceError

EVENT_SOURCE = "managed-safety"

# What the phone says about scanning (design note 4.1). `off` comes from
# an app that has the scanner while a parent has it off.
STATES = ("scanning", "degraded", "waiting", "no_permission", "off")

# Why scanning is degraded: all-files access was switched off on the
# phone, so hidden folders can't be read (4.1), or a model failed its
# check (4.9); or, for texts (internal #535, 11.1), the SMS access isn't there,
# or the screen reader or the notification listener for Google Messages
# was switched off.
REASONS = ("no_all_files", "model_failed", "no_texts", "no_screen", "no_notifications")

# Each model's state on the phone (4.9): its files checked against the
# app's manifest and its self-check run (`checking`), a box file on its
# way (`downloading`), loaded and passed (`ready`), or not (`failed`, why
# in MODEL_REASONS): a file not as pinned, a self-check that gave other
# values, or a model ONNX Runtime couldn't load.
MODEL_STATES = ("checking", "downloading", "ready", "failed")
MODEL_REASONS = ("mismatch", "self_check", "unloadable")

# Why the 60-day setup scan (slice 3e) is waiting: it runs only while the
# phone charges (owner, 2026-12-02), and only while the flagged photos to
# send leave room for another.
SETUP_WAITING = ("charging", "room")


@dataclass(frozen=True)
class ModelReport:
    """One model's state in a heartbeat; `received` and `size` (bytes) while downloading."""

    model: str
    state: str
    reason: str | None = None
    received: int | None = None
    size: int | None = None

    def __post_init__(self) -> None:
        if self.state not in MODEL_STATES:
            raise ValueError(f"unknown model state {self.state}")
        if (self.reason is not None) != (self.state == "failed"):
            raise ValueError("a failed model says why, and only a failed one")
        if (self.received is not None) != (self.state == "downloading") or (self.size is None) != (self.received is None):
            raise ValueError("a download says how far it got, and only a download")

# What reads texts and searches on the phone (internal #535, design note 11.3):
# the SMS and MMS databases, Google Messages' screen and notifications,
# and searches in Chrome and the Google app.
# The texts' readers, the browsers, and the conversations the phone filter sent to be judged (internal #535 step 7).
READERS = ("sms", "mms", "screen", "notification", "chrome", "google_app", "conversation")


@dataclass(frozen=True)
class ReadReport:
    """One reader's count since scanning was turned on, and when it last
    read one (the phone's epoch ms), None before its first. Counts only:
    never what was read."""

    reader: str
    count: int
    last_ms: int | None = None

    def __post_init__(self) -> None:
        if self.reader not in READERS:
            raise ValueError(f"unknown reader {self.reader}")
        if (self.last_ms is None) != (self.count == 0):
            raise ValueError("a reader says when it last read, and only once it read one")


# A change the phone hasn't checked in after by then is dropped from the
# held connection's mark: the phone was offline, and hears it at its next
# check-in anyway.
CHANGE_EXPIRY_MS = 10 * 60 * 1000


class PhoneSafety:
    """A parent turning a phone's safety scanning on or off, and what the phone says about it."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def set(self, device_id: int, scanning: bool) -> Notice:
        """Wakes the phone when the switch changes; the same value again changes nothing."""
        with db.transaction(self._conn):
            row = self._conn.execute(
                "SELECT id, safety_scan FROM managed_devices WHERE device_id = ?", (device_id,),
            ).fetchone()
            if row is None:
                raise ServiceError("managed.not_managed", "The OptiGate app doesn't manage this phone.", status=404)

            changed = bool(row["safety_scan"]) != scanning
            if changed:
                self._conn.execute(
                    "UPDATE managed_devices SET safety_scan = ?, safety_changed_ms = ? WHERE id = ?",
                    (int(scanning), self._now_ms(), row["id"]),
                )
            if changed and not scanning:
                # Off ends the parents' alert (services/safety_alerts.py) too.
                self._conn.execute(
                    "UPDATE managed_devices SET safety_alerted_at = NULL, safety_acknowledged_at = NULL WHERE id = ?",
                    (row["id"],),
                )

        if changed:
            PHONE_WAKE.call(row["id"])
            verb = "on" if scanning else "off"
            label = DeviceLabel(self._conn).of(device_id)
            system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                    f"A parent turned {verb} safety scanning for {label}.")

        if scanning:
            return Notice("managed.safety.on",
                          "Safety scanning is on. The phone gets access to its photos and videos within seconds "
                          "while it is on, and checks new photos on the phone.")
        return Notice("managed.safety.off",
                      "Safety scanning is off. The phone gives up access to its photos and videos within seconds "
                      "while it is on.")

    def changed(self, managed_id: int) -> None:
        """Something else the phone applies changed (services/safety_categories.py): it hears now, if it scans."""
        with db.transaction(self._conn):
            woken = self._conn.execute(
                "UPDATE managed_devices SET safety_changed_ms = ? WHERE id = ? AND safety_scan = 1",
                (self._now_ms(), managed_id),
            ).rowcount
        if woken:
            PHONE_WAKE.call(managed_id)

    def policy(self, managed_id: int) -> dict:
        """What the phone applies: whether to scan."""
        row = self._conn.execute(
            "SELECT safety_scan FROM managed_devices WHERE id = ?", (managed_id,),
        ).fetchone()
        return {"safety_scan": bool(row and row["safety_scan"])}

    def wanted(self, managed_id: int) -> int:
        """The change the phone hasn't checked in after, or 0: what its held connection compares."""
        row = self._conn.execute(
            "SELECT safety_changed_ms FROM managed_devices WHERE id = ?", (managed_id,),
        ).fetchone()
        changed_ms = row["safety_changed_ms"] if row else None
        if changed_ms is None or self._now_ms() - changed_ms > CHANGE_EXPIRY_MS:
            return 0
        return changed_ms

    def heard(self, managed_id: int, changed_ms: int) -> None:
        """The phone checked in and was sent the switch as it stood at
        `changed_ms`; a newer change stays waiting."""
        with db.transaction(self._conn):
            self._conn.execute(
                "UPDATE managed_devices SET safety_changed_ms = NULL WHERE id = ? AND safety_changed_ms = ?",
                (managed_id, changed_ms),
            )

    def status(self, device_id: int) -> dict:
        """For the device page: whether a parent has scanning on."""
        row = self._conn.execute(
            "SELECT safety_scan FROM managed_devices WHERE device_id = ?", (device_id,),
        ).fetchone()
        return {"scanning": bool(row and row["safety_scan"])}

    @staticmethod
    def _now_ms() -> int:
        return int(time.time() * 1000)

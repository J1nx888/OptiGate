"""What the managed-phone plans share (internal #463): the version a phone
compares to know a plan changed, and the person a phone belongs to.
Install approvals, screen time and screen limits each belong to a
person, so a phone without one has none."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass

from services.result import ServiceError

VERSION_LENGTH = 16


def plan_version(data: object) -> str:
    """A short hash that changes whenever `data` (JSON-able) does."""
    text = json.dumps(data, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:VERSION_LENGTH]


@dataclass(frozen=True)
class PhonePerson:
    """A phone's person (`id`, `display_name`), and the caller's own
    refusal for a phone that has none."""

    conn: sqlite3.Connection
    refusal_code: str
    refusal_message: str

    def of(self, device_id: int) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT u.id, u.display_name FROM devices d JOIN users u ON u.id = d.user_id WHERE d.id = ?",
            (device_id,),
        ).fetchone()

    def required(self, device_id: int) -> sqlite3.Row:
        person = self.of(device_id)
        if person is None:
            raise ServiceError(self.refusal_code, self.refusal_message, status=409)

        return person

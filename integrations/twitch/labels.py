"""Twitch's content classification labels as OptiGate stores and allows
them (design "Mature labels"). No imports from the rest of the folder, so
every module can use it."""
from __future__ import annotations

import json
import sqlite3


def stored_labels(text: str | None) -> set[str]:
    """A stored JSON list of label ids; anything else reads as none."""
    try:
        value = json.loads(text or "[]")
    except ValueError:
        return set()
    return {v for v in value if isinstance(v, str)} if isinstance(value, list) else set()


def allowed_labels(conn: sqlite3.Connection, user_id: int, channel_id: str) -> set[str]:
    """The person's allowed labels and this channel's standing exceptions
    for them."""
    return {row[0] for row in conn.execute(
        "SELECT label_id FROM tw_user_labels WHERE user_id = ? "
        "UNION SELECT label_id FROM tw_label_exceptions WHERE user_id = ? AND channel_id = ?",
        (user_id, user_id, channel_id))}

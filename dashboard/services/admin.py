"""The admin account as Events rows name it."""
from __future__ import annotations

import db


def display_name(conn) -> str:
    """The admin's username, for Events text and the "by" columns an
    admin's change stamps; "the admin" before one is set."""
    return db.get_setting(conn, "admin_username", "") or "the admin"

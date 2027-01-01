"""The Discord tile's count on the Kids Dashboard (internal #140 step B5;
dashboard/services/kid_home.py's ServiceTiles): how many servers a parent
has approved for the child. The folder's text.json "kids" section words it,
with the note that Discord works only in Chrome."""
from __future__ import annotations

from og_integrations.discord.decision import Approvals


def count(conn, user_id: int | None) -> int:
    return 0 if user_id is None else Approvals(conn).count(user_id)

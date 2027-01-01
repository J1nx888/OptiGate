"""The Amazon Kindle tile's count on the Kids Dashboard
(dashboard/services/kid_home.py's ServiceTiles): how many books a parent
has approved for the child."""
from __future__ import annotations

from og_integrations.kindle.decision import Approvals


def count(conn, user_id: int | None) -> int:
    return Approvals(conn).count(user_id)

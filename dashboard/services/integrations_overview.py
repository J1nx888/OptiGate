"""Every integration as a list (internal #771): whether it is on, who it is on for
and how many of the children's requests wait on it. Read-only."""
from __future__ import annotations

import sqlite3

import integration_registry
import tunnel
from services import youtube
from services.folder_requests import FolderRequests

# Protection away from home (internal #214). It has a switch and a page like the
# others, but approves nothing, so it isn't in the registry.
AWAY_FROM_HOME = "away-from-home"
AWAY_FROM_HOME_NAME = "Away from home"


class IntegrationsOverview:
    """GET /integrations, and the menu's On and Off."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def switched_on(self) -> dict[str, bool]:
        """Whether each integration is on, by key."""
        return {
            AWAY_FROM_HOME: tunnel.enabled(self._conn),
            **{
                entry.key: integration_registry.enabled(self._conn, entry.key)
                for entry in integration_registry.all_integrations()
            },
        }

    def to_json(self) -> dict:
        names = {
            AWAY_FROM_HOME: AWAY_FROM_HOME_NAME,
            **{entry.key: entry.name for entry in integration_registry.all_integrations()},
        }
        waiting = {
            integration_registry.YOUTUBE: youtube.pending_request_count(self._conn),
            **FolderRequests(self._conn).counts(),
        }
        children = {
            row["id"]: row["display_name"]
            for row in self._conn.execute("SELECT id, display_name FROM users")
        }

        return {
            "items": [
                {
                    "key": key,
                    "name": names[key],
                    "enabled": enabled,
                    "people": self._people(key, children) if enabled else [],
                    "waiting": waiting.get(key, 0),
                }
                for key, enabled in self.switched_on().items()
            ],
        }

    def _people(self, key: str, children: dict[int, str]) -> list[str]:
        """The names it is on for."""
        if key == AWAY_FROM_HOME:
            on = self._protected_children()
        else:
            on = integration_registry.people_switched_on(self._conn, key)

        return sorted((children[user_id] for user_id in on if user_id in children), key=str.casefold)

    def _protected_children(self) -> list[int]:
        """Whose devices have a tunnel."""
        rows = self._conn.execute(
            "SELECT DISTINCT d.user_id FROM tunnel_peers p JOIN devices d ON d.id = p.device_id "
            "WHERE d.user_id IS NOT NULL"
        )

        return [row["user_id"] for row in rows]

"""Who a rule applies to, by name: what a list on the Rules page shows
("Ava, Ben" or "Everyone"). Read once for a whole list, from the same
link tables enforcement reads."""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from typing import Callable

from services.access import AccessLinks

EVERYONE = "Everyone"
NO_ONE = "No one yet"


def is_global(item) -> bool:
    return bool(item["is_global"])


class AppliesTo:
    """The people, groups and devices each item of one kind names.
    `for_everyone` says which items reach everyone whoever they name."""

    def __init__(self, conn: sqlite3.Connection, links: AccessLinks,
                 for_everyone: Callable[[sqlite3.Row], bool] = is_global) -> None:
        self._for_everyone = for_everyone
        self._users = self._names(conn, links, links.users_table, "user_id", "users", "display_name")
        self._groups = self._names(conn, links, links.groups_table, "group_id", "groups", "name")
        self._devices = self._names(conn, links, links.devices_table, "device_id", "devices",
                                    "COALESCE(label, mac_address)")

    @staticmethod
    def _names(conn, links: AccessLinks, link_table: str, column: str, table: str, name_sql: str) -> dict:
        names: dict[int, list[str]] = defaultdict(list)
        for row in conn.execute(
            f"SELECT l.{links.key} AS item_id, t.name FROM {link_table} l "
            f"JOIN (SELECT id, {name_sql} AS name FROM {table}) t ON t.id = l.{column} "
            "ORDER BY t.name COLLATE NOCASE"
        ):
            names[row["item_id"]].append(row["name"])
        return names

    def of(self, item) -> dict:
        """`item` is its row, with `id` and `is_global`."""
        return {"is_global": self._for_everyone(item), "users": self._users.get(item["id"], []),
                "groups": self._groups.get(item["id"], []), "devices": self._devices.get(item["id"], [])}

    def names(self, item_id: int) -> list[str]:
        """People, then groups, then devices."""
        return [*self._users.get(item_id, []), *self._groups.get(item_id, []), *self._devices.get(item_id, [])]

    def text(self, item) -> str:
        """For a CSV cell."""
        return EVERYONE if self._for_everyone(item) else ", ".join(self.names(item["id"])) or NO_ONE

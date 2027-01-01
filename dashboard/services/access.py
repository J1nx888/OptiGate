"""The access / "applies to" / "blocked for" selection (ACCESS_SELECTS and
BLOCK_ACCESS_SELECTS in the legacy templates)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AccessSelection:
    is_global: bool
    user_ids: frozenset[int] = frozenset()
    group_ids: frozenset[int] = frozenset()
    device_ids: frozenset[int] = frozenset()

    @property
    def is_scoped(self) -> bool:
        """Names at least one specific user/group/device and isn't Everyone."""
        return not self.is_global and bool(self.user_ids or self.group_ids or self.device_ids)

    def merged_with(self, other: "AccessSelection") -> "AccessSelection":
        """Everyone either selection names: used to add to a scope
        without taking anyone out of it."""
        return AccessSelection(
            self.is_global or other.is_global,
            self.user_ids | other.user_ids,
            self.group_ids | other.group_ids,
            self.device_ids | other.device_ids,
        )

    def to_json(self) -> dict:
        return {
            "is_global": self.is_global,
            "user_ids": sorted(self.user_ids),
            "group_ids": sorted(self.group_ids),
            "device_ids": sorted(self.device_ids),
        }


@dataclass(frozen=True)
class AccessLinks:
    """Where one kind of item (a domain, category, schedule or Always Allow
    entry) keeps who it applies to: an is_global column on its own table, then one link table
    each for users, groups and devices, keyed by `key`."""
    table: str
    key: str
    users_table: str
    groups_table: str
    devices_table: str

    def replace(self, conn, item_id, access: AccessSelection) -> None:
        """Replaces the item's whole set (Everyone + users + groups +
        devices) with exactly `access`. No commit, so a bulk caller can
        make one transaction."""
        conn.execute(f"UPDATE {self.table} SET is_global = ? WHERE id = ?", (int(access.is_global), item_id))
        for links, column, ids in ((self.users_table, "user_id", access.user_ids),
                                   (self.groups_table, "group_id", access.group_ids),
                                   (self.devices_table, "device_id", access.device_ids)):
            conn.execute(f"DELETE FROM {links} WHERE {self.key} = ?", (item_id,))
            conn.executemany(f"INSERT OR IGNORE INTO {links} ({self.key}, {column}) VALUES (?, ?)",
                             [(item_id, i) for i in sorted(ids)])

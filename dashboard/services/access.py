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

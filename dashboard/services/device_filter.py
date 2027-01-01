"""Which devices the Devices page lists (internal #771): what a parent typed, and
whose devices they picked."""
from __future__ import annotations

import sqlite3

import oui_lookup
import plain_number
from services.patterns import like_contains


class DeviceFilter:
    """The WHERE clause over DEVICE_LIST_SELECT's tables (d, u, g)."""

    GROUPS = "groups"
    NOBODY = "none"
    _PERSON = "user:"

    # A device is found by its name, maker, any address it had, or whose it is.
    _TEXT_SQL = (
        "(d.mac_address LIKE :like ESCAPE '\\' OR d.label LIKE :like ESCAPE '\\' "
        "OR u.display_name LIKE :like ESCAPE '\\' OR g.name LIKE :like ESCAPE '\\' "
        "OR maker_of(d.mac_address) LIKE :like ESCAPE '\\' "
        "OR EXISTS (SELECT 1 FROM device_bindings b WHERE b.mac_address = d.mac_address "
        "AND (b.ipv4_address LIKE :like ESCAPE '\\' OR b.hostname LIKE :like ESCAPE '\\')))"
    )

    def __init__(self, conn: sqlite3.Connection, text: str, owner: str, hidden_ids: set[int]) -> None:
        """`owner`: "user:<id>", `GROUPS`, `NOBODY`, or anything else for everyone's."""
        self._clauses: list[str] = []
        self.params: dict[str, object] = {}
        if text:
            conn.create_function("maker_of", 1, oui_lookup.vendor_for_mac, deterministic=True)
            self._add(self._TEXT_SQL, like=like_contains(text))
        self._add_owner(owner)
        if hidden_ids:
            self._clauses.append(f"d.id NOT IN ({','.join(str(device_id) for device_id in sorted(hidden_ids))})")

    @property
    def where(self) -> str:
        return f"WHERE {' AND '.join(self._clauses)} " if self._clauses else ""

    def _add_owner(self, owner: str) -> None:
        person = plain_number.parse(owner.removeprefix(self._PERSON)) if owner.startswith(self._PERSON) else None
        if person is not None:
            self._add("d.user_id = :person", person=person)
        elif owner == self.GROUPS:
            self._add("d.group_id IS NOT NULL")
        elif owner == self.NOBODY:
            self._add("d.user_id IS NULL AND d.group_id IS NULL")

    def _add(self, clause: str, **params: object) -> None:
        self._clauses.append(clause)
        self.params.update(params)

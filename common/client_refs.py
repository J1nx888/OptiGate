#!/usr/bin/env python3
"""Filter-list rules for some devices ($client, docs/features/filter-lists.md "Rules for some devices"):
a list compiles its $client names into references to OptiGate's devices, people and groups
(ClientDirectory), and every policy.json carries the IPv4 addresses each reference holds at that moment
(ClientRefAddresses), so a device that moves keeps its rules without the list compiling again.
"""
from __future__ import annotations

import ipaddress
import sqlite3
from typing import Iterable, Mapping

DEVICE_PREFIX = "device:"
PERSON_PREFIX = "person:"
GROUP_PREFIX = "group:"


class ClientDirectory:
    """$client names to references: a device by its name, a person after "person:" by username or display
    name, a group after "group:" by its name; without regard to case, every holder of a shared name."""

    def __init__(
        self,
        devices: Mapping[str, Iterable[int]],
        people: Mapping[str, Iterable[int]],
        groups: Mapping[str, Iterable[int]],
    ) -> None:
        self._devices = self._normalized(devices)
        self._people = self._normalized(people)
        self._groups = self._normalized(groups)

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> ClientDirectory:
        devices = cls._names(conn.execute("SELECT id, label AS name FROM devices WHERE label IS NOT NULL"))
        people = cls._names(conn.execute(
            "SELECT id, username AS name FROM users UNION SELECT id, display_name FROM users WHERE display_name IS NOT NULL"
        ))
        groups = cls._names(conn.execute("SELECT id, name FROM groups"))
        return cls(devices, people, groups)

    def refs(self, name: str) -> tuple[str, ...]:
        """The references a name holds, in id order; () for a name nobody has."""
        name = name.strip().lower()
        if name.startswith(PERSON_PREFIX):
            return self._refs(PERSON_PREFIX, self._people, name.removeprefix(PERSON_PREFIX))
        if name.startswith(GROUP_PREFIX):
            return self._refs(GROUP_PREFIX, self._groups, name.removeprefix(GROUP_PREFIX))
        return self._refs(DEVICE_PREFIX, self._devices, name)

    def names(self) -> frozenset[str]:
        """Every name refs() knows, as a rule writes it."""
        return frozenset(
            f"{prefix}{name}"
            for prefix, held in (("", self._devices), (PERSON_PREFIX, self._people), (GROUP_PREFIX, self._groups))
            for name in held
        )

    @staticmethod
    def _refs(prefix: str, names: Mapping[str, tuple[int, ...]], name: str) -> tuple[str, ...]:
        return tuple(f"{prefix}{ident}" for ident in names.get(name.strip(), ()))

    @staticmethod
    def _names(rows: Iterable[sqlite3.Row]) -> dict[str, list[int]]:
        names: dict[str, list[int]] = {}
        for row in rows:
            names.setdefault(row["name"], []).append(row["id"])
        return names

    @staticmethod
    def _normalized(names: Mapping[str, Iterable[int]]) -> dict[str, tuple[int, ...]]:
        normalized: dict[str, set[int]] = {}
        for name, ids in names.items():
            normalized.setdefault(name.strip().lower(), set()).update(ids)
        return {name: tuple(sorted(ids)) for name, ids in normalized.items() if name}


class ClientRefAddresses:
    """policy.json's client_refs: every device, person and group's reference, holding the IPv4 addresses of
    its devices that DNS filtering applies to now (the policy's `devices`), sorted. Every reference has a key,
    so a rules file names none the policy lacks unless it was deleted after its list compiled."""

    def __init__(self, refs: Mapping[str, Iterable[str]]) -> None:
        self._refs = {ref: tuple(sorted(set(addresses))) for ref, addresses in refs.items()}
        for ref, addresses in self._refs.items():
            for address in addresses:
                if str(ipaddress.IPv4Address(address)) != address:
                    raise ValueError(f"{ref}: {address!r} isn't an IPv4 address in dotted-quad form")

    @classmethod
    def load(cls, conn: sqlite3.Connection, devices: Iterable[sqlite3.Row]) -> ClientRefAddresses:
        """`devices` are the rows the policy's devices come from (controller/dns_rules.EligibleDevices): each
        with its id, user_id, group_id and ipv4_address."""
        refs: dict[str, list[str]] = {}
        for table, prefix in (("devices", DEVICE_PREFIX), ("users", PERSON_PREFIX), ("groups", GROUP_PREFIX)):
            for row in conn.execute(f"SELECT id FROM {table}"):
                refs[f"{prefix}{row['id']}"] = []

        for row in devices:
            owners = ((DEVICE_PREFIX, row["id"]), (PERSON_PREFIX, row["user_id"]), (GROUP_PREFIX, row["group_id"]))
            for prefix, ident in owners:
                ref = f"{prefix}{ident}"
                if ident is not None and ref in refs:
                    refs[ref].append(row["ipv4_address"])
        return cls(refs)

    def to_json(self) -> dict[str, list[str]]:
        return {ref: list(self._refs[ref]) for ref in sorted(self._refs)}

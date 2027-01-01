"""The sites one person or one group can open, for their own page: those they
or one of their devices are named on, and those everyone can open."""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from typing import Literal

import db
from services.access import AccessLinks
from services.allowlist import ENTRY_ACCESS, GROUP_ACCESS
from services.domains import DOMAIN_ACCESS, reaches_everyone
from services.filters import TargetFilter, target_filter
from services.pagination import PageInfo
from services.result import Notice, ServiceError, not_found
from services.sites import ALWAYS_ALLOW, ALWAYS_ALLOW_GROUP, SITE, SitesList

NAMED = "named"
EVERYONE = "everyone"
WHO = (NAMED, EVERYONE)

_LINKS = {SITE: DOMAIN_ACCESS, ALWAYS_ALLOW: ENTRY_ACCESS, ALWAYS_ALLOW_GROUP: GROUP_ACCESS}


def _named_in(target: TargetFilter, links: AccessLinks) -> str:
    """The table that names people, or the one that names groups."""
    return links.users_table if target.kind == "user" else links.groups_table


class _Routes:
    """How the items of one kind reach a person or a group: by name, or
    through one of their devices. Neither is ever reached through the other:
    a device has a person or a group, never both."""

    def __init__(self, conn: sqlite3.Connection, target: TargetFilter, links: AccessLinks) -> None:
        target_id = target.row["id"]
        self._by_name = {row[0] for row in conn.execute(
            f"SELECT {links.key} FROM {_named_in(target, links)} WHERE {target.kind}_id = ?", (target_id,))}
        self._devices: dict[int, list[str]] = defaultdict(list)
        for row in conn.execute(
            f"SELECT l.{links.key} AS item_id, COALESCE(d.label, d.mac_address) AS name FROM {links.devices_table} l "
            f"JOIN devices d ON d.id = l.device_id WHERE d.{target.kind}_id = ? ORDER BY name COLLATE NOCASE",
            (target_id,)
        ):
            self._devices[row["item_id"]].append(row["name"])

    def of(self, item_id: int) -> list[dict]:
        """In the words of schedule_reach.Target.via."""
        named = [{"kind": "assigned"}] if item_id in self._by_name else []
        return named + [{"kind": "device", "device_name": name} for name in self._devices.get(item_id, [])]


class TargetSites(SitesList):
    """Rules > Sites' rows for one person ("user") or "group". Unlike its
    filter, this counts what only one of their devices can open."""

    def __init__(self, conn: sqlite3.Connection, kind: Literal["user", "group"], target_id: int) -> None:
        target = target_filter(conn, kind, target_id)
        super().__init__(conn, target)
        self._routes = {links: _Routes(conn, target, links) for links in _LINKS.values()}

    def page(self, page: int, per_page: int, who: str) -> tuple[list[dict], PageInfo]:
        """NAMED: the sites that open for them and not for everyone, each
        with `via`, how it reaches them. EVERYONE: the rest."""
        rows = self._sorted(self._open_for(who))
        info = PageInfo.clamp(page, per_page, len(rows))
        shown = rows[info.offset: info.offset + info.per_page]
        return [{**row, "via": self._routes[_LINKS[row["type"]]].of(row["id"])} for row in shown], info

    def count(self, who: str) -> int:
        """How many `page` lists in all."""
        return len(self._open_for(who))

    def _open_for(self, who: str) -> list[dict]:
        return [row for row in self._rules() + self._always_allowed()
                if row["applies_to"]["is_global"] == (who == EVERYONE)]

    def remove(self, domain_id: int) -> Notice:
        """Takes this person or group, and nobody else, off a site's own rule.
        Refused where they could still open it, on every device or on one."""
        site = self._conn.execute(
            "SELECT * FROM domains WHERE id = ? AND protected = 0", (domain_id,)
        ).fetchone()
        if site is None:
            raise not_found("domains.not_found", "That domain no longer exists.")

        name = self._target.label
        via = self._routes[DOMAIN_ACCESS].of(domain_id)
        if reaches_everyone(site) or any(route["kind"] == "device" for route in via):
            raise ServiceError(
                "domains.take_off.still_open",
                f"{name} could still open this site, so nothing was changed. "
                "Change who it is for on the site's own page.",
                params={"name": name}, status=409)
        if not via:
            raise ServiceError("domains.take_off.not_named", f"{name} is no longer on this site's list.",
                               params={"name": name}, status=404)

        with db.transaction(self._conn):
            self._conn.execute(
                f"DELETE FROM {_named_in(self._target, DOMAIN_ACCESS)} WHERE {self._target.kind}_id = ? AND domain_id = ?",
                (self._target.row["id"], domain_id))
        return Notice("domains.take_off.done", f"Removed {name} from the site.", {"name": name})

    def _reaches(self, links: AccessLinks, row, everyone: bool) -> bool:
        return everyone or bool(self._routes[links].of(row["id"]))

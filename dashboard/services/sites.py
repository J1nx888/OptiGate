"""Rules > Sites: every site with a rule of its own and every Always Allow
entry, as one list. An Always Allow group is one row, and a search that
finds a site inside it finds the group. The rows are only described here;
services/domains.py and services/allowlist.py change them."""
from __future__ import annotations

from collections import defaultdict

import matching
from services import patterns
from services.access import AccessLinks
from services.allowlist import ENTRY_ACCESS, GROUP_ACCESS
from services.applies_to import AppliesTo, is_global
from services.domains import DOMAIN_ACCESS, reaches_everyone, row_json
from services.filters import TargetFilter
from services.pagination import PageInfo

SITE = "site"
ALWAYS_ALLOW = "always_allow"
ALWAYS_ALLOW_GROUP = "always_allow_group"

# Whether one person, group or device is named on a site or an entry.
_IS_NAMED = {
    DOMAIN_ACCESS: {"user": matching.user_has_domain, "group": matching.group_has_domain,
                    "device": matching.device_has_domain},
    ENTRY_ACCESS: {"user": matching.user_has_allowlist_entry, "group": matching.group_has_allowlist_entry,
                   "device": matching.device_has_allowlist_entry},
}


class SitesList:
    """The list as one parent asked for it: for everyone or for one person,
    group or device (`target`), and with what they searched for (`q`)."""

    def __init__(self, conn, target: TargetFilter | None = None, q: str = "") -> None:
        self._conn = conn
        self._target = target
        self._q = q

    def view(self, page: int, per_page: int, *, rules_only: bool = False) -> dict:
        """One page of it, Everyone's rows first, then by name. `rules_only`
        leaves Always Allow out: changing several at once is for rules."""
        rules = self._rules()
        rows = self._sorted(rules if rules_only else rules + self._always_allowed())
        info = PageInfo.clamp(page, per_page, len(rows))
        return {"items": rows[info.offset: info.offset + info.per_page], "page": info,
                "any_exist": self._any_exist(), "any_rules": bool(rules)}

    def _sorted(self, rows: list[dict]) -> list[dict]:
        return sorted(rows, key=lambda row: (not row["applies_to"]["is_global"], self._name(row).lower()))

    @staticmethod
    def _name(row: dict) -> str:
        return row["name"] if row["type"] == ALWAYS_ALLOW_GROUP else row["pattern_display"]

    def _reaches(self, links: AccessLinks, row, everyone: bool) -> bool:
        if self._target is None or everyone:
            return True
        return _IS_NAMED[links][self._target.kind](self._conn, self._target.row["id"], row["id"])

    def _found(self, row) -> bool:
        """The site as shown or as stored (internal #196), or its note."""
        return (not self._q or patterns.pattern_matches_search(row["pattern"], self._q)
                or self._q.lower() in (row["note"] or "").lower())

    def _rules(self) -> list[dict]:
        """protected = 0: an integration's own rows are on its page."""
        applies_to = AppliesTo(self._conn, DOMAIN_ACCESS, reaches_everyone)
        pages = {row["domain_id"]: row["n"] for row in self._conn.execute(
            "SELECT domain_id, COUNT(*) AS n FROM domain_paths GROUP BY domain_id")}
        return [
            {"type": SITE, **row_json(row), "applies_to": applies_to.of(row), "page_count": pages.get(row["id"], 0)}
            for row in self._conn.execute("SELECT * FROM domains WHERE protected = 0").fetchall()
            if self._found(row) and self._reaches(DOMAIN_ACCESS, row, reaches_everyone(row))
        ]

    def _always_allowed(self) -> list[dict]:
        applies_to = AppliesTo(self._conn, ENTRY_ACCESS)
        members: dict[int, list] = defaultdict(list)
        rows = []
        for entry in self._conn.execute("SELECT * FROM adguard_allowlist ORDER BY pattern").fetchall():
            if entry["allowlist_group_id"] is not None:
                members[entry["allowlist_group_id"]].append(entry)
            elif self._found(entry) and self._reaches(ENTRY_ACCESS, entry, is_global(entry)):
                rows.append({"type": ALWAYS_ALLOW, "id": entry["id"], **patterns.pattern_json(entry["pattern"]),
                             "note": entry["note"], "applies_to": applies_to.of(entry)})
        return rows + self._groups(members)

    def _groups(self, members: dict[int, list]) -> list[dict]:
        applies_to = AppliesTo(self._conn, GROUP_ACCESS)
        rows = []
        for group in self._conn.execute("SELECT * FROM allowlist_groups").fetchall():
            sites = members[group["id"]]
            # A group's sites carry its access (common/allowlist_groups.py).
            if self._target is not None and not any(
                self._reaches(ENTRY_ACCESS, site, is_global(site)) for site in sites
            ):
                continue
            named = self._q.lower() in group["name"].lower()
            found = [] if named else [site for site in sites if self._found(site)]
            if named or found:
                rows.append({
                    "type": ALWAYS_ALLOW_GROUP, "id": group["id"], "name": group["name"],
                    "site_count": len(sites), "applies_to": applies_to.of(group),
                    "found": [patterns.pattern_json(site["pattern"])["pattern_display"] for site in found],
                })
        return rows

    def _any_exist(self) -> bool:
        return bool(self._conn.execute(
            "SELECT EXISTS(SELECT 1 FROM domains WHERE protected = 0) "
            "OR EXISTS(SELECT 1 FROM adguard_allowlist)").fetchone()[0])

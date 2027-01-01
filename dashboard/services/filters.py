"""The Domains page's "whose domains" filter (the internal planning notes §2c; the Report
reuses the target encoding in step 18). Moved from dashboard.py's
_parse_filter_target / _get_filtered_target."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Literal

from services.result import not_found


def parse_filter_target(raw: str) -> dict:
    """'user:5' / 'group:2' / 'device:7' (the combined picker's value, the
    same encoding as device assignment) -> {"user_id": "5"} etc.; {} for
    anything else."""
    if raw.startswith("user:"):
        return {"user_id": raw[len("user:"):]}
    if raw.startswith("group:"):
        return {"group_id": raw[len("group:"):]}
    if raw.startswith("device:"):
        return {"device_id": raw[len("device:"):]}
    return {}


@dataclass(frozen=True)
class TargetFilter:
    kind: Literal["user", "group", "device"]
    row: sqlite3.Row

    @property
    def label(self) -> str:
        if self.kind == "user":
            return self.row["display_name"]
        if self.kind == "group":
            return self.row["name"]
        return self.row["label"] or self.row["mac_address"]

    def to_json(self) -> dict:
        return {"kind": self.kind, "id": self.row["id"], "label": self.label,
                "target": f"{self.kind}:{self.row['id']}"}


def _gone(kind: str):
    if kind == "user":
        return not_found("users.not_found", "That child no longer exists.")
    if kind == "group":
        return not_found("groups.not_found", "That group no longer exists.")
    return not_found("devices.not_found", "That device no longer exists.")


_TABLES = {"user": "users", "group": "groups", "device": "devices"}


def target_filter(conn, kind: str, target_id) -> TargetFilter:
    """404 for one that is gone."""
    row = conn.execute(f"SELECT * FROM {_TABLES[kind]} WHERE id = ?", (target_id,)).fetchone()
    if row is None:
        raise _gone(kind)
    return TargetFilter(kind, row)


def resolve_target_filter(conn, args) -> TargetFilter | None:
    """?target= (kind:id) wins; else the older ?user_id= / ?group_id= /
    ?device_id= (still used by links elsewhere, and by the classic forms'
    hidden fields). A stale id raises ServiceError(404)."""
    target = args.get("target", "")
    ids = parse_filter_target(target) if target else {
        "user_id": args.get("user_id", ""), "group_id": args.get("group_id", ""),
        "device_id": args.get("device_id", ""),
    }
    for kind in _TABLES:
        value = ids.get(f"{kind}_id", "")
        if value:
            return target_filter(conn, kind, value)
    return None

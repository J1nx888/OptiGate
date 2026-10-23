"""Global Always Allow entries and their groups (the internal planning notes §2e). Moved
from dashboard.py's adguard-allowlist and allowlist-groups routes with the
same checks and wording. Every write is one transaction; the group logic
itself stays in common/allowlist_groups.py. Changes only reach AdGuard via
controller/adguard_sync.py, so each notice carries apply_note() as its
follow-up."""
from __future__ import annotations

import sqlite3

import allowlist_groups
import db
import matching
from services import patterns
from services.access import AccessSelection
from services.adguard_apply import apply_note
from services.pausing import STALE_SELECTION_MESSAGE
from services.result import Notice, ServiceError, not_found


def _scope(access: AccessSelection) -> allowlist_groups.Scope:
    return allowlist_groups.Scope(access.is_global, frozenset(access.user_ids), frozenset(access.group_ids),
                                  frozenset(access.device_ids))


def _access_json(scope: allowlist_groups.Scope) -> dict:
    return AccessSelection(scope.is_global, scope.user_ids, scope.group_ids, scope.device_ids).to_json()


def _shown(pattern: str) -> str:
    return matching.pattern_to_wildcard(pattern) or pattern


def _stale(exc: Exception) -> ServiceError:
    err = ServiceError("common.stale_selection", STALE_SELECTION_MESSAGE, status=409)
    err.__cause__ = exc
    return err


def _with_note(conn, notice: Notice) -> Notice:
    return Notice(notice.code, notice.text, notice.params, notice.level, followup=apply_note(conn))


def scope_json(conn, is_global, table_suffix: str, key_column: str, key) -> dict:
    """Who an entry or group applies to, as data: {"is_global", "users",
    "groups", "devices"} (names), read from user_/group_/device_<suffix>.
    The SPA renders "Everyone", the names, or "Not granted to anyone yet"."""
    def names(sql):
        return [r[0] for r in conn.execute(sql, (key,))]
    return {
        "is_global": bool(is_global),
        "users": names(f"SELECT u.display_name FROM user_{table_suffix} a JOIN users u ON u.id = a.user_id "
                       f"WHERE a.{key_column} = ?"),
        "groups": names(f"SELECT g.name FROM group_{table_suffix} a JOIN groups g ON g.id = a.group_id "
                        f"WHERE a.{key_column} = ?"),
        "devices": names(f"SELECT COALESCE(d.label, d.mac_address) FROM device_{table_suffix} a "
                         f"JOIN devices d ON d.id = a.device_id WHERE a.{key_column} = ?"),
    }


def _entry_json(conn, entry) -> dict:
    return {"id": entry["id"], **patterns.pattern_json(entry["pattern"]), "note": entry["note"],
            "scope": scope_json(conn, entry["is_global"], "adguard_allowlist", "allowlist_id", entry["id"])}


def overview(conn) -> dict:
    """The Domains page's Global Always Allow card: groups (by name) with
    their members, then the entries in no group."""
    entries = conn.execute("SELECT * FROM adguard_allowlist ORDER BY pattern").fetchall()
    groups = []
    for grp in conn.execute("SELECT * FROM allowlist_groups ORDER BY name").fetchall():
        groups.append({
            "id": grp["id"], "name": grp["name"],
            "scope": scope_json(conn, grp["is_global"], "allowlist_groups", "allowlist_group_id", grp["id"]),
            "members": [{"id": e["id"], **patterns.pattern_json(e["pattern"]), "note": e["note"]}
                        for e in entries if e["allowlist_group_id"] == grp["id"]],
        })
    return {
        "groups": groups,
        "ungrouped": [_entry_json(conn, e) for e in entries if e["allowlist_group_id"] is None],
        "group_names": [g["name"] for g in groups],
    }


def add_entry(conn, *, pattern: str, is_regex: bool, note: str, group_name: str,
              access: AccessSelection) -> Notice:
    """Same shape as adding a domain, minus the mode. An existing group
    decides who the new entry applies to (the form's "who" is ignored); a
    new group name creates that group with the form's "who"."""
    stored = patterns.parse_domain_pattern(pattern, is_regex)
    duplicate = patterns.find_duplicate_pattern(
        [r["pattern"] for r in conn.execute("SELECT pattern FROM adguard_allowlist")], stored)
    if duplicate is not None:
        raise ServiceError(
            "allowlist.add.duplicate", f"{duplicate!r} already covers this domain -- no need to add it again.",
            params={"existing": duplicate}, status=409, field="pattern",
        )
    curated = patterns.find_duplicate_pattern([r["pattern"] for r in conn.execute("SELECT pattern FROM domains")],
                                              stored)
    if curated is not None:
        # Its Domains-page entry controls access on both tiers; an Always
        # Allow entry would be ignored for it (internal #45).
        raise ServiceError(
            "allowlist.add.has_domain_row",
            f"{curated!r} has its own entry on this page. Give people access there (its Applies to), "
            "not in Always Allow.",
            params={"existing": curated}, status=409, field="pattern",
        )
    group_name = " ".join((group_name or "").split())[:80]
    scope = _scope(access)
    where = ""
    try:
        with db.transaction(conn):
            allowlist_id = conn.execute(
                "INSERT INTO adguard_allowlist (pattern, is_global, note, created_at) VALUES (?,?,?,?)",
                (stored, int(scope.is_global), (note or "").strip() or None, db.now_iso()),
            ).lastrowid
            allowlist_groups.write_entry_scope(conn, allowlist_id, scope)
            if group_name:
                existing = allowlist_groups.find_group(conn, group_name)
                if existing is None:
                    group_id = allowlist_groups.create_group(conn, group_name, scope)
                else:
                    group_id, group_name = existing["id"], existing["name"]
                allowlist_groups.add_to_group(conn, allowlist_id, group_id)
                where = f" (group “{group_name}”)"
    except sqlite3.IntegrityError as exc:
        if "UNIQUE" in str(exc):
            raise ServiceError("allowlist.add.already_present", f"{stored!r} is already in Global Always Allow.",
                               params={"pattern": stored}, status=409, field="pattern") from exc
        raise _stale(exc) from exc
    shown = _shown(stored)
    return _with_note(conn, Notice(
        "allowlist.add.done" if not where else "allowlist.add.done_in_group",
        f"Added {shown} to Global Always Allow{where}.",
        {"pattern": shown, "group": group_name} if where else {"pattern": shown},
    ))


def _entry_or_404(conn, entry_id):
    row = conn.execute("SELECT * FROM adguard_allowlist WHERE id = ?", (entry_id,)).fetchone()
    if row is None:
        raise not_found("allowlist.not_found", "That entry no longer exists.")
    return row


def _drop_group_if_empty(conn, group_id) -> None:
    """An emptied group has nothing left to hold or apply; don't leave it
    behind as a heading with no domains."""
    if group_id is not None and not allowlist_groups.member_ids(conn, group_id):
        conn.execute("DELETE FROM allowlist_groups WHERE id = ?", (group_id,))


def delete_entry(conn, entry_id) -> Notice:
    row = _entry_or_404(conn, entry_id)
    with db.transaction(conn):
        conn.execute("DELETE FROM adguard_allowlist WHERE id = ?", (entry_id,))
        _drop_group_if_empty(conn, row["allowlist_group_id"])
    shown = _shown(row["pattern"])
    return _with_note(conn, Notice("allowlist.delete.done", f"Removed {shown} from Global Always Allow.",
                                   {"pattern": shown}))


def entry_detail(conn, entry_id) -> dict:
    row = _entry_or_404(conn, entry_id)
    group = None
    if row["allowlist_group_id"] is not None:
        g = conn.execute("SELECT id, name FROM allowlist_groups WHERE id = ?", (row["allowlist_group_id"],)).fetchone()
        group = {"id": g["id"], "name": g["name"]} if g else None
    return {
        "entry": {"id": row["id"], **patterns.pattern_json(row["pattern"]), "note": row["note"]},
        "group": group,
        "all_groups": [{"id": g["id"], "name": g["name"]}
                       for g in conn.execute("SELECT id, name FROM allowlist_groups ORDER BY name")],
        "access": _access_json(allowlist_groups.entry_scope(conn, row["id"])),
    }


def update_entry(conn, entry_id, *, pattern: str, is_regex: bool, note: str) -> Notice:
    """Re-runs the URL/regex/duplicate checks: the pattern itself is
    editable here, not just the note."""
    row = _entry_or_404(conn, entry_id)
    stored = patterns.parse_domain_pattern(pattern, is_regex)
    note_value = (note or "").strip() or None
    if stored != row["pattern"]:
        duplicate = patterns.find_duplicate_pattern(
            [r["pattern"] for r in conn.execute("SELECT pattern FROM adguard_allowlist WHERE id != ?", (entry_id,))],
            stored,
        )
        if duplicate is not None:
            raise ServiceError("allowlist.update.duplicate", f"{duplicate!r} already covers this domain.",
                               params={"existing": duplicate}, status=409, field="pattern")
        try:
            conn.execute("UPDATE adguard_allowlist SET pattern = ?, note = ? WHERE id = ?",
                         (stored, note_value, entry_id))
        except sqlite3.IntegrityError as exc:
            if "UNIQUE" in str(exc):
                raise ServiceError("allowlist.update.already_present",
                                   f"{stored!r} is already in Global Always Allow.",
                                   params={"pattern": stored}, status=409, field="pattern") from exc
            raise
    else:
        conn.execute("UPDATE adguard_allowlist SET note = ? WHERE id = ?", (note_value, entry_id))
    conn.commit()
    return _with_note(conn, Notice("allowlist.update.done", "Saved."))


def update_entry_access(conn, entry_id, access: AccessSelection) -> Notice:
    row = _entry_or_404(conn, entry_id)
    if row["allowlist_group_id"] is not None:
        # The group owns who its members apply to (internal #27); a per-entry
        # change would silently diverge from it.
        raise ServiceError("allowlist.access.in_group",
                           "This domain is in a group -- change who it applies to on the group's page.", status=409)
    try:
        with db.transaction(conn):
            allowlist_groups.write_entry_scope(conn, row["id"], _scope(access))
    except sqlite3.IntegrityError as exc:
        raise _stale(exc) from exc
    return _with_note(conn, Notice("allowlist.access.done", "Access updated."))


def put_in_group(conn, entry_id, group_id) -> Notice:
    """It then applies to whoever the group applies to."""
    entry = conn.execute("SELECT id FROM adguard_allowlist WHERE id = ?", (entry_id,)).fetchone()
    group = conn.execute("SELECT * FROM allowlist_groups WHERE id = ?", (group_id,)).fetchone()
    if entry is None or group is None:
        raise not_found("allowlist.group.gone", "That entry or group no longer exists.")
    with db.transaction(conn):
        allowlist_groups.add_to_group(conn, entry["id"], group["id"])
    return _with_note(conn, Notice("allowlist.group.joined", f"Now in {group['name']}.", {"name": group["name"]}))


def take_out_of_group(conn, entry_id) -> Notice:
    """It keeps applying to the same people, as its own setting."""
    row = _entry_or_404(conn, entry_id)
    with db.transaction(conn):
        allowlist_groups.remove_from_group(conn, entry_id)
        _drop_group_if_empty(conn, row["allowlist_group_id"])
    return Notice("allowlist.group.left", "Taken out of the group.")


def _group_or_404(conn, group_id):
    row = conn.execute("SELECT * FROM allowlist_groups WHERE id = ?", (group_id,)).fetchone()
    if row is None:
        raise not_found("allowlist_groups.not_found", "That group no longer exists.")
    return row


def group_detail(conn, group_id) -> dict:
    grp = _group_or_404(conn, group_id)
    return {
        "group": {"id": grp["id"], "name": grp["name"]},
        "access": _access_json(allowlist_groups.group_scope(conn, grp["id"])),
        "members": [
            {"id": m["id"], **patterns.pattern_json(m["pattern"]), "note": m["note"]}
            for m in conn.execute("SELECT * FROM adguard_allowlist WHERE allowlist_group_id = ? ORDER BY pattern",
                                  (grp["id"],))
        ],
    }


def rename_group(conn, group_id, name: str) -> Notice:
    grp = _group_or_404(conn, group_id)
    name = " ".join((name or "").split())[:80]
    if not name:
        raise ServiceError("allowlist_groups.rename.required", "A group needs a name.", field="name")
    clash = allowlist_groups.find_group(conn, name)
    if clash is not None and clash["id"] != grp["id"]:
        raise ServiceError("allowlist_groups.rename.taken", f"There's already a group called {clash['name']}.",
                           params={"name": clash["name"]}, status=409, field="name")
    conn.execute("UPDATE allowlist_groups SET name = ? WHERE id = ?", (name, grp["id"]))
    conn.commit()
    return Notice("allowlist_groups.rename.done", "Saved.")


def update_group_access(conn, group_id, access: AccessSelection) -> Notice:
    """The group's "applies to", copied onto every member in the same
    transaction (common/allowlist_groups.py)."""
    grp = _group_or_404(conn, group_id)
    try:
        with db.transaction(conn):
            count = allowlist_groups.set_group_scope(conn, grp["id"], _scope(access))
    except sqlite3.IntegrityError as exc:
        raise _stale(exc) from exc
    return _with_note(conn, Notice(
        "allowlist_groups.access.done",
        f"Updated who this applies to, for all {count} domain{'' if count == 1 else 's'}.", {"count": count},
    ))


def delete_group(conn, group_id) -> Notice:
    """The group and every domain in it (the pages confirm first, naming
    how many)."""
    grp = _group_or_404(conn, group_id)
    with db.transaction(conn):
        count = allowlist_groups.delete_group_and_entries(conn, grp["id"])
    return _with_note(conn, Notice(
        "allowlist_groups.delete.done",
        f"Removed the group {grp['name']} and its {count} domain{'' if count == 1 else 's'} from Global Always Allow.",
        {"name": grp["name"], "count": count},
    ))

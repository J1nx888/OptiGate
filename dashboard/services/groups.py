"""Device groups: the group page and the group actions (the internal planning notes). Moved
from dashboard.py's group routes with the same checks and wording."""
from __future__ import annotations

from datetime import datetime

import db
import schedule_eval
from services import pausing
from services.devices import batch_assign_devices_to_group
from services.pagination import PageInfo
from services.patterns import pattern_json
from services.result import Notice, ServiceError, not_found
from services.schedule_reach import Target, blocking
from services.timefmt import iso_utc
from services.users import global_domains


def group_or_404(conn, group_id):
    row = conn.execute("SELECT * FROM groups WHERE id = ?", (group_id,)).fetchone()
    if row is None:
        raise not_found("groups.not_found", "That group no longer exists.")
    return row


def add_group(conn, name: str) -> Notice:
    name = (name or "").strip()
    if not name:
        raise ServiceError("groups.name.required", "Group name is required.", field="name")
    if len(name) > 100:
        raise ServiceError("groups.name.too_long", "Group name too long (100 characters max).", field="name")
    try:
        conn.execute("INSERT INTO groups (name, created_at) VALUES (?,?)", (name, db.now_iso()))
        conn.commit()
    except Exception as exc:
        if "UNIQUE" in str(exc):
            raise ServiceError("groups.add.duplicate", f"A group named {name!r} already exists.",
                               params={"name": name}, status=409, field="name") from exc
        raise
    return Notice("groups.add.done", f"Added group {name}.", {"name": name})


def delete_group(conn, group_id) -> Notice:
    conn.execute("DELETE FROM groups WHERE id = ?", (group_id,))
    conn.commit()
    return Notice("groups.delete.done", "Group removed.")


def detail(conn, group_id, now_utc: datetime) -> dict:
    g = group_or_404(conn, group_id)
    # Pausable members only: an individually ignored device can't be paused.
    pausable = conn.execute("SELECT quarantined_at FROM devices WHERE group_id = ? AND ignored = 0",
                            (group_id,)).fetchall()
    members = conn.execute(
        "SELECT id, mac_address, label, quarantined_at, ignored, bypass_login FROM devices "
        "WHERE group_id = ? ORDER BY COALESCE(label, mac_address)",
        (group_id,),
    ).fetchall()
    override = conn.execute(
        "SELECT so.id, so.expires_at, s.name AS schedule_name FROM schedule_overrides so "
        "JOIN schedules s ON s.id = so.schedule_id WHERE so.group_id = ? AND so.expires_at > ?",
        (group_id, db.now_iso()),
    ).fetchone()
    blocked = blocking(conn, Target.group(conn, group_id), now_utc)
    return {
        "group": {"id": g["id"], "name": g["name"], "ignored": bool(g["ignored"]),
                  "bypass_login": bool(g["bypass_login"])},
        "active_schedules": [
            {"id": s["id"], "name": s["name"], "lockout_all": bool(s["lockout_all"])}
            for s in schedule_eval.active_schedules_for_target(conn, now_utc, group_id=group_id)
        ],
        "active_override": (
            {"id": override["id"], "schedule_name": override["schedule_name"],
             "expires_at": iso_utc(override["expires_at"])} if override else None
        ),
        # Every schedule that reaches the group, and every category blocked
        # for it and through what (internal #256).
        "schedules": blocked["schedules"],
        "blocked_categories": blocked["rows"],
        # Shift mode now: schedules for Everyone or assigned to this group.
        "override_schedules": [
            {"id": s["id"], "name": s["name"]} for s in conn.execute(
                "SELECT s.id, s.name FROM schedules s WHERE s.is_global = 1 OR EXISTS ("
                "SELECT 1 FROM schedule_groups sg WHERE sg.schedule_id = s.id AND sg.group_id = ?) ORDER BY s.name",
                (group_id,))
        ],
        "pause": {"device_count": len(pausable), "paused_count": sum(1 for r in pausable if r["quarantined_at"])},
        "members": [
            {"id": m["id"], "mac_address": m["mac_address"], "label": m["label"], "ignored": bool(m["ignored"]),
             "bypass_login": bool(m["bypass_login"]), "paused_at": iso_utc(m["quarantined_at"])}
            for m in members
        ],
        # Not already in this group: nothing useful about re-picking one.
        "addable_devices": [
            {"id": d["id"], "label": d["label"] or d["mac_address"]} for d in conn.execute(
                "SELECT id, mac_address, label FROM devices WHERE group_id IS NULL OR group_id != ? "
                "ORDER BY label IS NULL, label, mac_address", (group_id,))
        ],
        "global_domains": [
            {**pattern_json(d["pattern"]), "mode": d["mode"], "note": d["note"]} for d in global_domains(conn)
        ],
    }


def assigned_domains_page(conn, group_id, page: int, per_page: int) -> tuple[list[dict], PageInfo]:
    group_or_404(conn, group_id)
    total = conn.execute("SELECT COUNT(*) c FROM group_domains WHERE group_id = ?", (group_id,)).fetchone()["c"]
    info = PageInfo.clamp(page, per_page, total)
    rows = conn.execute(
        "SELECT d.pattern, d.mode FROM domains d JOIN group_domains gd ON gd.domain_id = d.id "
        "WHERE gd.group_id = ? ORDER BY d.pattern LIMIT ? OFFSET ?",
        (group_id, info.per_page, info.offset),
    ).fetchall()
    return [{**pattern_json(r["pattern"]), "mode": r["mode"]} for r in rows], info


def remove_device(conn, group_id, device_id) -> Notice:
    """Takes the device out of this group and nothing else; it then follows
    its own settings (back to the login page unless it has logged in or has
    its own Bypass login)."""
    device = conn.execute(
        "SELECT COALESCE(label, mac_address) AS name FROM devices WHERE id = ? AND group_id = ?",
        (device_id, group_id),
    ).fetchone()
    if device is None:
        raise ServiceError("groups.remove_device.not_member", "That device isn't in this group anymore.",
                           status=404)
    conn.execute("UPDATE devices SET group_id = NULL WHERE id = ? AND group_id = ?", (device_id, group_id))
    conn.commit()
    return Notice("groups.remove_device.done", f"Removed {device['name']} from this group.",
                  {"name": device["name"]})


def set_bypass_login(conn, group_id, enabled: bool) -> Notice:
    """Every device in the group skips the login but stays filtered; a
    device's own setting is untouched."""
    updated = conn.execute("UPDATE groups SET bypass_login = ? WHERE id = ?", (int(enabled), group_id)).rowcount
    conn.commit()
    if not updated:
        raise not_found("groups.not_found", "That group no longer exists.")
    if enabled:
        return Notice("groups.bypass.on",
                      "Skip login turned on: devices in this group go online without logging in, and are still filtered.")
    return Notice("groups.bypass.off", "Skip login turned off: devices in this group need to log in again.")


def set_ignored(conn, group_id, enabled: bool) -> Notice:
    """Additive with each member's own `ignored` flag, not a replacement."""
    conn.execute("UPDATE groups SET ignored = ? WHERE id = ?", (int(enabled), group_id))
    conn.commit()
    if enabled:
        return Notice("groups.ignored.on", "Ignore mode enabled for this group.")
    return Notice("groups.ignored.off", "Ignore mode disabled for this group.")


def pause_group(conn, group_id) -> Notice:
    """An Ignore-mode group's devices are never filtered (BYPASS outranks
    QUARANTINE): refuse and say so rather than report a pause that isn't."""
    group = conn.execute("SELECT ignored FROM groups WHERE id = ?", (group_id,)).fetchone()
    if group is not None and group["ignored"]:
        return Notice("groups.pause.ignored", "This group is in Ignore mode -- pausing it would have no effect.",
                      level="error")
    n = pausing.set_quarantine(conn, "group_id = ? AND ignored = 0", (group_id,), paused=True)
    return Notice("groups.pause.done", f"Paused the internet for {n} device{'s' if n != 1 else ''}.", {"count": n})


def resume_group(conn, group_id) -> Notice:
    n = pausing.set_quarantine(conn, "group_id = ? AND quarantined_at IS NOT NULL", (group_id,), paused=False)
    return Notice("groups.resume.done", f"Resumed {n} device{'s' if n != 1 else ''}.", {"count": n})


def add_devices(conn, group_id, device_ids: set[int]) -> Notice:
    g = group_or_404(conn, group_id)
    if not device_ids:
        raise ServiceError("common.no_selection", "No devices selected.", params={"what": "devices"})
    batch_assign_devices_to_group(conn, device_ids, group_id)
    n = len(device_ids)
    return Notice("groups.add_devices.done", f"Added {n} device{'s' if n != 1 else ''} to {g['name']}.",
                  {"count": n, "group": g["name"]})

"""Device groups: the group page and the group actions (the internal planning notes). Moved
from dashboard.py's group routes with the same checks and wording."""
from __future__ import annotations

from datetime import datetime

import db
from services import pausing
from services.devices import DEVICE_LIST_SELECT, batch_assign_devices_to_group, device_json, refuse_unfiltered
from services.left_devices import LeftDevices
from services.pauses import Pauses
from services.presence import Presence
from services.result import Notice, ServiceError, chain, not_found
from services.schedule_reach import Target, TargetNow, blocking
from services.timefmt import iso_utc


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
    with db.transaction(conn):
        left = LeftDevices(conn, "group_id", group_id)
        conn.execute("DELETE FROM groups WHERE id = ?", (group_id,))
    return chain(Notice("groups.delete.done", "Group removed."), left.notices())


def detail(conn, group_id, now_utc: datetime) -> dict:
    g = group_or_404(conn, group_id)
    pauses = Pauses(conn)
    members = conn.execute(
        DEVICE_LIST_SELECT + "WHERE d.group_id = ? ORDER BY COALESCE(d.label, d.mac_address)", (group_id,)
    ).fetchall()
    override = conn.execute(
        "SELECT so.id, so.expires_at, s.name AS schedule_name FROM schedule_overrides so "
        "JOIN schedules s ON s.id = so.schedule_id WHERE so.group_id = ? AND so.expires_at > ?",
        (group_id, db.now_iso()),
    ).fetchone()
    target = Target.group(conn, group_id)
    blocked = blocking(conn, target, now_utc)
    presence = Presence(now_utc)
    return {
        "group": {"id": g["id"], "name": g["name"], "ignored": bool(g["ignored"]),
                  "bypass_login": bool(g["bypass_login"])},
        "on_now": TargetNow(conn, target, now_utc).all(),
        "active_override": (
            {"id": override["id"], "schedule_name": override["schedule_name"],
             "expires_at": iso_utc(override["expires_at"])} if override else None
        ),
        # Every schedule that reaches the group, and every category blocked
        # for it and through what (internal #256).
        "schedules": blocked["schedules"],
        "blocked_categories": blocked["rows"],
        "holiday": blocked["holiday"],
        # Shift mode now: schedules for Everyone or assigned to this group.
        "override_schedules": [
            {"id": s["id"], "name": s["name"]} for s in conn.execute(
                "SELECT s.id, s.name FROM schedules s WHERE s.is_global = 1 OR EXISTS ("
                "SELECT 1 FROM schedule_groups sg WHERE sg.schedule_id = s.id AND sg.group_id = ?) ORDER BY s.name",
                (group_id,))
        ],
        "pause": pauses.of_group(group_id, bool(g["ignored"])),
        "members": [device_json(m, presence, pauses) for m in members],
        # Not already in this group: nothing useful about re-picking one.
        "addable_devices": [
            {"id": d["id"], "label": d["label"] or d["mac_address"]} for d in conn.execute(
                "SELECT id, mac_address, label FROM devices WHERE group_id IS NULL OR group_id != ? "
                "ORDER BY label IS NULL, label, mac_address", (group_id,))
        ],
    }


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
    conn.execute("UPDATE devices SET group_id = NULL, needs_owner = 1 WHERE id = ? AND group_id = ?",
                 (device_id, group_id))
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
                      "Devices in this group go online without signing in. They are still filtered.")
    return Notice("groups.bypass.off", "Each device in this group signs in by its own setting again.")


def set_ignored(conn, group_id, enabled: bool) -> Notice:
    """Additive with each member's own `ignored` flag, not a replacement."""
    with db.transaction(conn):
        if enabled:
            members = {row["id"] for row in conn.execute("SELECT id FROM devices WHERE group_id = ?", (group_id,))}
            refuse_unfiltered(conn, members)
        conn.execute("UPDATE groups SET ignored = ? WHERE id = ?", (int(enabled), group_id))
    if enabled:
        return Notice("groups.ignored.on", "OptiGate no longer filters the devices in this group.")
    return Notice("groups.ignored.off", "OptiGate filters the devices in this group again.")


def pause_group(conn, group_id) -> Notice:
    """An Ignore-mode group's devices are never filtered (BYPASS outranks
    QUARANTINE): refuse and say so rather than report a pause that isn't."""
    group = conn.execute("SELECT ignored FROM groups WHERE id = ?", (group_id,)).fetchone()
    if group is not None and group["ignored"]:
        return Notice("groups.pause.ignored", "This group isn't filtered, so pausing it would have no effect.",
                      level="error")
    n = pausing.set_quarantine(conn, "group_id = ? AND ignored = 0", (group_id,), paused=True)
    return Notice("groups.pause.done", f"Paused the internet for {n} device{'s' if n != 1 else ''}.", {"count": n})


def resume_group(conn, group_id) -> Notice:
    members = [row["id"] for row in conn.execute("SELECT id FROM devices WHERE group_id = ?", (group_id,))]
    n = pausing.set_quarantine(conn, "group_id = ? AND quarantined_at IS NOT NULL", (group_id,), paused=False)
    resumed = Notice("groups.resume.done", f"Resumed {n} device{'s' if n != 1 else ''}.", {"count": n})
    return Pauses(conn).after_resuming(resumed, members)


def add_devices(conn, group_id, device_ids: set[int]) -> Notice:
    g = group_or_404(conn, group_id)
    if not device_ids:
        raise ServiceError("common.no_selection", "No devices selected.", params={"what": "devices"})
    batch_assign_devices_to_group(conn, device_ids, group_id)
    n = len(device_ids)
    return Notice("groups.add_devices.done", f"Added {n} device{'s' if n != 1 else ''} to {g['name']}.",
                  {"count": n, "group": g["name"]})

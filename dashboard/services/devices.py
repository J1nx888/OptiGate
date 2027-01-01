"""The Devices page: who gets filtered at all (the internal planning notes). Moved from
dashboard.py's device routes with the same checks, order and wording;
dashboard.py keeps the old names as aliases. Several rules here were written
after real lock-outs -- keep every one.

The device pause routes live here (and the group ones in groups.py), each
calling pausing.set_quarantine."""
from __future__ import annotations

import csv
import io
import ipaddress
import re
import sqlite3
from datetime import datetime, timezone

import db
import oui_lookup
import system_events
from services import csvexport, pausing
from services.away_from_home import ProtectedDevices
from services.device_filter import DeviceFilter
from services.kids_alerts import DeviceAlerts
from services.pagination import PageInfo
from services.pauses import Pauses
from services.presence import Presence
from services.result import Notice, ServiceError, chain, not_found
from services.schedule_reach import Target, TargetNow, blocking
from services.target_sites import NAMED, TargetSites
from services.timefmt import iso_utc

MAC_ADDRESS_RE = re.compile(r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")


def normalize_mac(value: str) -> str | None:
    """Accepts colon- or hyphen-separated hex pairs, returns lowercase
    colon-separated form, or None if it isn't a MAC address at all."""
    value = (value or "").strip().lower().replace("-", ":")
    return value if MAC_ADDRESS_RE.match(value) else None


PREVIEW_LIST_MAX = 10


def preview_list(items: list[str]) -> str:
    """A short comma-separated preview of skipped import items -- capped so a
    real 50+ device router export doesn't make an unreadable message."""
    shown = items[:PREVIEW_LIST_MAX]
    text = ", ".join(shown)
    remaining = len(items) - len(shown)
    if remaining > 0:
        text += f", and {remaining} more"
    return text


def device_assignment_value(d) -> str:
    """The composite assignment value for a devices row -- inverse of
    parse_device_assignment()."""
    if d["ignored"]:
        return "ignored"
    if d["user_id"]:
        return f"user:{d['user_id']}"
    if d["group_id"]:
        return f"group:{d['group_id']}"
    return ""


def parse_device_assignment(raw: str) -> tuple[int | None, int | None, int]:
    """The composite assignment value -> (user_id, group_id, ignored).
    Anything unrecognised (including a malformed id) falls back to
    unassigned rather than raising."""
    raw = raw or ""
    try:
        if raw == "ignored":
            return None, None, 1
        if raw.startswith("user:"):
            return int(raw[len("user:"):]), None, 0
        if raw.startswith("group:"):
            return None, int(raw[len("group:"):]), 0
    except ValueError:
        pass
    return None, None, 0


def assignment_options(conn) -> list[dict]:
    """Unassigned / Ignore, then every kid and group, encoded the way
    parse_device_assignment() decodes them. The SPA translates the first
    two by `kind`."""
    items = [{"id": "", "kind": "none", "label": None}, {"id": "ignored", "kind": "ignored", "label": None}]
    items += [{"id": f"user:{u['id']}", "kind": "user", "label": u["display_name"]}
              for u in conn.execute("SELECT id, display_name FROM users ORDER BY username")]
    items += [{"id": f"group:{g['id']}", "kind": "group", "label": g["name"]}
              for g in conn.execute("SELECT id, name FROM groups ORDER BY name")]
    return items


def failed_login_attempts(conn, mac_address: str) -> dict | None:
    """How many times this MAC failed the captive-portal kid login, and when
    last (system_events.detail holds the MAC for source
    captive_portal_login). None when there's nothing to report."""
    row = conn.execute(
        "SELECT COUNT(*) AS c, MAX(ts) AS last_ts FROM system_events "
        "WHERE source = 'captive_portal_login' AND detail = ?",
        (mac_address,),
    ).fetchone()
    if not row["c"]:
        return None
    return {"count": row["c"], "last_attempt": row["last_ts"]}


def out_of_lan_device_ids(conn) -> set:
    """Device ids whose only network bindings sit outside `local_network`
    (e.g. a 172.17.x Docker-bridge address discovery picked up). Hidden from
    the Devices page as a stopgap until discovery rejects them. Empty when
    `local_network` is unset."""
    raw = (db.get_setting(conn, "local_network") or "").strip()
    nets = []
    for cidr in raw.split():
        try:
            nets.append(ipaddress.ip_network(cidr, strict=False))
        except ValueError:
            pass
    if not nets:
        return set()
    has_lan_binding: dict = {}
    for b in conn.execute("SELECT device_id, ipv4_address FROM device_bindings").fetchall():
        did = b["device_id"]
        if did is None:
            continue
        try:
            ip = ipaddress.ip_address(b["ipv4_address"])
        except (ValueError, TypeError):
            continue
        has_lan_binding[did] = has_lan_binding.get(did, False) or any(ip in n for n in nets)
    return {did for did, ok in has_lan_binding.items() if not ok}


DEVICE_LIST_SELECT = (
    "SELECT d.*, u.display_name, g.name AS group_name, COALESCE(g.ignored, 0) AS group_ignored, "
    "COALESCE(g.bypass_login, 0) AS group_bypass_login, "
    "COALESCE(u.dns_pin_enforce, 0) AS user_dns_pin_enforce, "
    # Both d.ignored and the device's group being in Ignore mode: a device
    # ignored only via its group must not read as pending.
    "(d.ignored = 0 AND COALESCE(g.ignored, 0) = 0 "
    " AND d.bypass_login = 0 AND COALESCE(g.bypass_login, 0) = 0 AND d.is_authenticated = 0) AS pending, "
    # devices.last_seen_at is never populated; the most recent binding
    # (active or not) carries the network's view of the device.
    "(SELECT ipv4_address FROM device_bindings WHERE mac_address = d.mac_address "
    " ORDER BY last_seen_at DESC LIMIT 1) AS current_ip, "
    "(SELECT last_seen_at FROM device_bindings WHERE mac_address = d.mac_address "
    " ORDER BY last_seen_at DESC LIMIT 1) AS network_last_seen, "
    "(SELECT source FROM device_bindings WHERE mac_address = d.mac_address "
    " ORDER BY last_seen_at DESC LIMIT 1) AS binding_source, "
    # Best-effort mDNS name for that binding (display only).
    "(SELECT hostname FROM device_bindings WHERE mac_address = d.mac_address "
    " ORDER BY last_seen_at DESC LIMIT 1) AS current_hostname, "
    "m.id IS NOT NULL AS has_app, m.heartbeat_at "
    "FROM devices d "
    "LEFT JOIN users u ON u.id = d.user_id "
    "LEFT JOIN groups g ON g.id = d.group_id "
    "LEFT JOIN managed_devices m ON m.device_id = d.id "
)


def _assignment_json(d) -> dict:
    if d["ignored"]:
        return {"kind": "ignored", "id": None, "label": None}
    if d["user_id"]:
        return {"kind": "user", "id": d["user_id"], "label": d["display_name"]}
    if d["group_id"]:
        return {"kind": "group", "id": d["group_id"], "label": d["group_name"]}
    return {"kind": "none", "id": None, "label": None}


def device_json(d, presence: Presence, pauses: Pauses) -> dict:
    pause = pauses.of_device(d, bool(d["group_ignored"]))
    return {
        "id": d["id"], "mac_address": d["mac_address"], "label": d["label"],
        "manufacturer": oui_lookup.vendor_for_mac(d["mac_address"]),
        "current_hostname": d["current_hostname"], "current_ip": d["current_ip"],
        "network_last_seen": iso_utc(d["network_last_seen"]), "binding_source": d["binding_source"],
        # The OptiGate app's check-ins count too: away from home the network doesn't see the phone.
        **presence.of(d["heartbeat_at"], d["network_last_seen"]), "has_app": bool(d["has_app"]),
        "created_at": iso_utc(d["created_at"]),
        "assignment": _assignment_json(d),
        "ignored": bool(d["ignored"]), "group_ignored": bool(d["group_ignored"]),
        "effective_ignored": bool(d["ignored"] or d["group_ignored"]),
        "bump_enabled": bool(d["bump_enabled"]), "bypass_login": bool(d["bypass_login"]),
        "group_bypass_login": bool(d["group_bypass_login"]),
        # DNS-pinned connections' blocking (internal #134 phase 2): its own switch,
        # and its person's, which covers it too.
        "dns_pin_enforce": bool(d["dns_pin_enforce"]), "user_dns_pin_enforce": bool(d["user_dns_pin_enforce"]),
        "pause": pause.to_json() if pause else None, "pending": bool(d["pending"]),
        "needs_owner": bool(d["needs_owner"] and not d["ignored"]),
    }


class AwaitingLogin:
    """Devices nobody signed in or assigned yet: the Devices page's
    "New on the network" card and Home's new devices."""

    # "Dismiss" hides a device only until something newer happens to it (a
    # fresh sighting or login attempt): self-expiring.
    _WHERE = (
        "WHERE d.ignored = 0 AND COALESCE(g.ignored, 0) = 0 "
        "AND d.bypass_login = 0 AND COALESCE(g.bypass_login, 0) = 0 AND d.is_authenticated = 0 "
        "AND (d.pending_dismissed_at IS NULL "
        "     OR EXISTS (SELECT 1 FROM device_bindings b WHERE b.mac_address = d.mac_address "
        "                AND b.last_seen_at > d.pending_dismissed_at) "
        "     OR EXISTS (SELECT 1 FROM system_events e WHERE e.source = 'captive_portal_login' "
        "                AND e.detail = d.mac_address AND e.ts > d.pending_dismissed_at)) "
    )

    def __init__(self, conn, hidden_ids: set | None = None) -> None:
        self._conn = conn
        self._hidden = out_of_lan_device_ids(conn) if hidden_ids is None else hidden_ids

    def all(self) -> list[dict]:
        """Newest first, each with its failed logins."""
        rows = self._conn.execute(DEVICE_LIST_SELECT + self._WHERE + "ORDER BY d.created_at DESC").fetchall()
        presence, pauses = Presence(datetime.now(timezone.utc)), Pauses(self._conn)
        return [{**device_json(row, presence, pauses), "login_attempts": self._attempts(row["mac_address"])}
                for row in rows if row["id"] not in self._hidden]

    def count(self) -> int:
        rows = self._conn.execute("SELECT d.id FROM devices d LEFT JOIN groups g ON g.id = d.group_id " + self._WHERE)
        return sum(row["id"] not in self._hidden for row in rows)

    def _attempts(self, mac_address: str) -> dict | None:
        attempts = failed_login_attempts(self._conn, mac_address)
        if attempts is None:
            return None
        return {"count": attempts["count"], "last_attempt": iso_utc(attempts["last_attempt"])}


class WithoutOwner:
    """Devices that lost their child or group, until a parent says whose they
    are: a card on the Devices page, and named on Home. One that waits for a
    login is among the new devices instead."""

    _WHERE = "WHERE d.needs_owner = 1 AND d.ignored = 0 AND NOT pending "

    def __init__(self, conn, hidden_ids: set | None = None) -> None:
        self._conn = conn
        self._hidden = out_of_lan_device_ids(conn) if hidden_ids is None else hidden_ids

    def all(self) -> list[dict]:
        """In name order."""
        presence, pauses = Presence(datetime.now(timezone.utc)), Pauses(self._conn)
        return [device_json(row, presence, pauses) for row in self._rows()]

    def count(self) -> int:
        return len(self._rows())

    def _rows(self) -> list:
        rows = self._conn.execute(
            DEVICE_LIST_SELECT + self._WHERE + "ORDER BY COALESCE(d.label, d.mac_address) COLLATE NOCASE")
        return [row for row in rows if row["id"] not in self._hidden]


def group_rows(conn) -> list[dict]:
    """Every group, with how many devices and sites of its own it has. Only a
    device that isn't ignored itself can be paused with its group."""
    rows = conn.execute(
        "SELECT g.id, g.name, g.ignored, g.bypass_login, COUNT(d.id) AS device_count "
        "FROM groups g LEFT JOIN devices d ON d.group_id = g.id GROUP BY g.id ORDER BY g.name COLLATE NOCASE"
    )
    pauses = Pauses(conn)
    return [
        {"id": g["id"], "name": g["name"], "ignored": bool(g["ignored"]), "bypass_login": bool(g["bypass_login"]),
         "device_count": g["device_count"],
         # The number its own page lists.
         "site_count": TargetSites(conn, "group", g["id"]).count(NAMED),
         "pause": pauses.of_group(g["id"], bool(g["ignored"]))}
        for g in rows
    ]


def list_view(conn, q: str, owner: str, page: int, per_page: int) -> dict:
    """The roster is paginated and searchable, in name order with nameless
    devices last; the "New on the network" card is its own unpaginated query,
    independent of the search and the page. `owner`: see DeviceFilter."""
    hidden_ids = out_of_lan_device_ids(conn)
    listed = DeviceFilter(conn, q, owner, hidden_ids)
    total = conn.execute(
        "SELECT COUNT(*) AS c FROM devices d "
        "LEFT JOIN users u ON u.id = d.user_id LEFT JOIN groups g ON g.id = d.group_id " + listed.where, listed.params,
    ).fetchone()["c"]
    info = PageInfo.clamp(page, per_page, total)
    rows = conn.execute(
        DEVICE_LIST_SELECT + listed.where
        + "ORDER BY d.label IS NULL, d.label COLLATE NOCASE, d.mac_address LIMIT :per_page OFFSET :offset",
        {**listed.params, "per_page": info.per_page, "offset": info.offset},
    ).fetchall()
    presence, pauses = Presence(datetime.now(timezone.utc)), Pauses(conn)
    return {
        "pending": AwaitingLogin(conn, hidden_ids).all(),
        "without_owner": WithoutOwner(conn, hidden_ids).all(),
        "items": [device_json(r, presence, pauses) for r in rows],
        "page": info,
        "spoof_quarantine": [
            {"ipv4_address": s["ipv4_address"], "mac_address": s["mac_address"], "label": s["label"],
             "detected_at": iso_utc(s["detected_at"]), "last_seen_at": iso_utc(s["last_seen_at"])}
            for s in conn.execute(
                "SELECT q.ipv4_address, q.mac_address, q.detected_at, q.last_seen_at, d.label "
                "FROM spoof_quarantine q LEFT JOIN devices d ON d.id = q.device_id ORDER BY q.detected_at DESC")
        ],
        "groups": group_rows(conn),
        "household_paused_at": iso_utc(db.get_setting(conn, db.HOUSEHOLD_PAUSED_SETTING, "")),
        "any_devices_exist": bool(conn.execute("SELECT EXISTS(SELECT 1 FROM devices) AS c").fetchone()["c"]),
        "assignment_options": assignment_options(conn),
    }


def add_device(conn, mac: str, label: str, assignment: str) -> Notice:
    """Deliberately does NOT set is_authenticated -- it falls through to the
    schema default of 1. An admin typing a MAC IS the vouching act, and it's
    the only way a browser-less device (smart plug, thermostat) can ever get
    online. Auto-discovered = unknown = gated; admin-entered = trusted. Do
    not "fix" this without reading docs/database/schema.md's devices
    section -- it would lock out real household IoT devices."""
    normalized = normalize_mac(mac)
    if normalized is None:
        raise ServiceError("devices.mac.invalid", "Enter a valid MAC address, e.g. aa:bb:cc:dd:ee:ff.",
                           field="mac_address")
    user_id, group_id, ignored = parse_device_assignment(assignment)
    try:
        conn.execute(
            "INSERT INTO devices (mac_address, label, user_id, group_id, ignored, created_at) VALUES (?,?,?,?,?,?)",
            (normalized, (label or "").strip() or None, user_id, group_id, ignored, db.now_iso()),
        )
        db.relink_orphaned_bindings(conn)  # a previously deleted device's bindings (internal #40)
        conn.commit()
    except sqlite3.IntegrityError as exc:
        if "UNIQUE" in str(exc):
            raise ServiceError("devices.add.duplicate", f"{normalized} is already tracked.",
                               params={"mac": normalized}, status=409, field="mac_address") from exc
        raise ServiceError("common.stale_selection", pausing.STALE_SELECTION_MESSAGE, status=409) from exc
    return Notice("devices.add.done", f"Added {normalized}.", {"mac": normalized})


def import_csv(conn, data: bytes) -> Notice:
    """`mac_address,label` per row; a header is detected when the first
    cell isn't a MAC. Rows land Unassigned and authenticated (schema
    default), like add_device. An already-known MAC is skipped, not
    overwritten -- and named, with the cells that weren't a MAC."""
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ServiceError("devices.import.not_text", "Couldn't read that file as text -- is it really a CSV?",
                           field="csv_file") from exc
    rows = [row for row in csv.reader(io.StringIO(content)) if row and any(cell.strip() for cell in row)]
    if not rows:
        raise ServiceError("devices.import.empty", "That CSV had no rows.", field="csv_file")
    # A malformed first data row is indistinguishable from a header (known,
    # capped at that one row).
    start = 1 if normalize_mac(rows[0][0]) is None else 0
    added = 0
    duplicate_macs: list[str] = []
    invalid_cells: list[str] = []
    now = db.now_iso()
    for row in rows[start:]:
        mac = normalize_mac(row[0]) if row else None
        if mac is None:
            invalid_cells.append(row[0] if row else "")
            continue
        label = row[1].strip() if len(row) > 1 and row[1].strip() else None
        cur = conn.execute("INSERT OR IGNORE INTO devices (mac_address, label, created_at) VALUES (?, ?, ?)",
                           (mac, label, now))
        if cur.rowcount:
            added += 1
        else:
            duplicate_macs.append(mac)
    db.relink_orphaned_bindings(conn)  # previously deleted devices' bindings (internal #40)
    conn.commit()
    level = "error" if added == 0 else "success"
    main = Notice("devices.import.done", f"Imported {added} device{'s' if added != 1 else ''}.", {"count": added}, level)
    extra = []
    if duplicate_macs:
        names = preview_list(duplicate_macs)
        extra.append(Notice("devices.import.duplicates", f" Already known ({names}).", {"names": names}, level))
    if invalid_cells:
        names = preview_list(invalid_cells)
        extra.append(Notice("devices.import.invalid", f" No valid MAC address ({names}).", {"names": names}, level))
    return chain(main, extra)


def device_or_404(conn, device_id):
    row = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
    if row is None:
        raise not_found("devices.not_found", "That device no longer exists.")
    return row


def bypass_login(conn, device_id) -> Notice:
    """bypass_login=1 and nothing else: the device skips the login and is
    still filtered by its assignment. (Until 2026-10-02 this also set Ignore
    on a device with no kid or group, which turned filtering off entirely;
    the owner asked for Bypass to mean only "skip the login".)"""
    conn.execute("UPDATE devices SET bypass_login = 1, needs_owner = 0 WHERE id = ?", (device_id,))
    conn.commit()
    return Notice("devices.bypass.done", "This device goes online without signing in.")


def dismiss_pending(conn, device_id) -> Notice:
    """Display-only: hides the device from "New on the network" until it's
    active again; grants nothing."""
    conn.execute("UPDATE devices SET pending_dismissed_at = ? WHERE id = ?", (db.now_iso(), device_id))
    conn.commit()
    return Notice("devices.dismiss.done", "Dismissed -- it'll reappear here on its own if it's active again.")


def pause_device(conn, device_id) -> Notice:
    """An ignored device, or one in an Ignore-mode group, stays unfiltered
    whatever quarantined_at says (BYPASS outranks QUARANTINE): saying
    "Paused." for it was false (internal #77)."""
    n = pausing.set_quarantine(conn, f"id = ? AND ignored = 0 AND {pausing.NOT_GROUP_IGNORED_SQL}", (device_id,),
                               paused=True)
    if not n:
        return Notice("devices.pause.ignored",
                      "This device isn't filtered, so pausing it would have no effect.",
                      level="error")
    return Notice("devices.pause.done", "Paused.")


def resume_device(conn, device_id) -> Notice:
    pausing.set_quarantine(conn, "id = ?", (device_id,), paused=False)
    return Pauses(conn).after_resuming(Notice("devices.resume.done", "Resumed."), [device_id])


def clear_spoof_quarantine(conn, ipv4_address: str) -> Notice:
    """Releases an address quarantined for MAC spoofing (internal #39); a machine
    still copying the MAC is caught again on the next check."""
    removed = conn.execute("DELETE FROM spoof_quarantine WHERE ipv4_address = ?", (ipv4_address,)).rowcount
    conn.commit()
    if not removed:
        raise ServiceError("devices.spoof.not_found", "That address isn't quarantined any more.", status=404)
    system_events.log_event(conn, "mac_spoof", "recovery", f"Admin cleared the MAC-spoofing quarantine on {ipv4_address}.")
    return Notice("devices.spoof.cleared",
                  f"Cleared the quarantine on {ipv4_address}; it takes effect within a few seconds.",
                  {"ip": ipv4_address})


def _home_address(conn, client_ip: str | None) -> str | None:
    """The home-network address a request came from. An admin phone at home
    on the tunnel calls from its tunnel address, which no device is bound
    to; its tunnel connects from its own home address (admin_peers.
    last_endpoint), so that device is the one exempted (internal #463)."""
    try:
        address = ipaddress.ip_address(client_ip or "")
    except ValueError:
        return client_ip
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    peer = conn.execute("SELECT last_endpoint FROM admin_peers WHERE address = ?", (str(address),)).fetchone()
    return peer["last_endpoint"] if peer is not None else str(address)


def pause_all(conn, client_ip: str | None) -> Notice:
    """The whole-house pause is a household state, so a device that joins
    during it is paused too (internal #42). The device doing the pausing stays
    online, or the admin loses this page and its Resume button (internal #76)."""
    db.set_setting_if_absent(conn, db.HOUSEHOLD_PAUSED_SETTING, db.now_iso())
    own = conn.execute(
        "SELECT device_id FROM device_bindings WHERE ipv4_address = ? AND active = 1 AND device_id IS NOT NULL "
        "ORDER BY last_seen_at DESC LIMIT 1",
        (_home_address(conn, client_ip),),
    ).fetchone()
    own_id = own["device_id"] if own else None
    db.set_setting(conn, db.HOUSEHOLD_PAUSE_EXEMPT_SETTING, str(own_id) if own_id else "")
    n = pausing.set_quarantine(conn, f"ignored = 0 AND {pausing.NOT_GROUP_IGNORED_SQL} AND id IS NOT ?", (own_id,),
                               paused=True)
    note = " This device stays online so you can resume." if own_id else ""
    main = Notice("devices.pause_all.done", f"Paused the internet for {n} device{'s' if n != 1 else ''}.",
                  {"count": n})
    if own_id:
        return Notice(main.code, main.text, main.params,
                      followup=Notice("devices.pause_all.exempt", note))
    return main


def resume_all(conn) -> Notice:
    conn.execute("DELETE FROM settings WHERE key IN (?, ?)",
                 (db.HOUSEHOLD_PAUSED_SETTING, db.HOUSEHOLD_PAUSE_EXEMPT_SETTING))
    conn.execute("UPDATE users SET paused_at = NULL")
    n = pausing.set_quarantine(conn, "quarantined_at IS NOT NULL", (), paused=False)
    return Notice("devices.resume_all.done", f"Resumed {n} device{'s' if n != 1 else ''}.", {"count": n})


def detail(conn, device_id, now_utc: datetime | None = None) -> dict:
    d = conn.execute(DEVICE_LIST_SELECT + "WHERE d.id = ?", (device_id,)).fetchone()
    if d is None:
        raise not_found("devices.not_found", "That device no longer exists.")
    # Every schedule that reaches the device, and every category blocked
    # for it and through what (internal #256).
    device = conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
    now = now_utc or datetime.now(timezone.utc)
    target = Target.device(conn, device)
    blocked = blocking(conn, target, now)
    return {"device": device_json(d, Presence(now), Pauses(conn)), "assignment": device_assignment_value(d),
            "assignment_options": assignment_options(conn),
            "on_now": TargetNow(conn, target, now).all(),
            "schedules": blocked["schedules"], "blocked_categories": blocked["rows"],
            "holiday": blocked["holiday"], "alerts": DeviceAlerts(conn, device_id).to_json(),
            # Whether its blocking switch takes effect now (internal #134 phase 2).
            "dns_pinning_checking": db.get_setting(conn, "dns_pinning_mode", "off") == "report",
            "away": ProtectedDevices(conn).for_device(device_id)}


def update_device(conn, device_id, *, label: str | None = None, assignment: str | None = None,
                  bump_enabled: bool | None = None, bypass_login_on: bool | None = None) -> Notice:
    """Writes only what is given: another page may have changed the rest (internal #771)."""
    changes = {}
    if label is not None:
        changes["label"] = label.strip() or None
    # Bypass login only skips the login; Ignore is chosen in the assignment
    # (no longer defaulted when Bypass is turned on, owner 2026-10-02).
    if assignment is not None:
        user_id, group_id, ignored = parse_device_assignment(assignment)
        changes.update(user_id=user_id, group_id=group_id, ignored=ignored, needs_owner=0)
        # Picking a kid or group is the same vouching act as typing the MAC:
        # it sets is_authenticated, and nothing here ever clears it.
        if user_id is not None or group_id is not None:
            changes["is_authenticated"] = 1
    if bump_enabled is not None:
        changes["bump_enabled"] = int(bump_enabled)
    if bypass_login_on is not None:
        changes["bypass_login"] = int(bypass_login_on)

    if changes:
        columns = ", ".join(f"{column} = ?" for column in changes)
        try:
            with db.transaction(conn):
                if changes.get("ignored") or _is_unfiltered_group(conn, changes.get("group_id")):
                    refuse_unfiltered(conn, {device_id})
                conn.execute(f"UPDATE devices SET {columns} WHERE id = ?", (*changes.values(), device_id))
        except sqlite3.IntegrityError as exc:
            raise ServiceError("common.stale_selection", pausing.STALE_SELECTION_MESSAGE, status=409) from exc
    return Notice("devices.update.done", "Saved.")


def _names_in(conn, device_ids: set[int], table: str) -> str:
    """Those of them with a row in `table`, by name; "" when none has one."""
    placeholders = ",".join("?" * len(device_ids))
    rows = conn.execute(
        f"SELECT COALESCE(d.label, d.mac_address) AS name FROM devices d JOIN {table} t ON t.device_id = d.id "
        f"WHERE d.id IN ({placeholders}) ORDER BY name COLLATE NOCASE", tuple(device_ids),
    )
    return ", ".join(row["name"] for row in rows)


def refuse_unfiltered(conn, device_ids: set[int]) -> None:
    """Raises if one of them is on the tunnel, which carries only filtered devices (tunnel.create_peer()
    refuses the others): left unfiltered, it would have no internet (internal #823)."""
    names = _names_in(conn, device_ids, "tunnel_peers")
    if names:
        raise ServiceError(
            "devices.unfiltered.tunnel",
            f"Nothing was changed: {names} would have no internet. A device protected away from home is always "
            "filtered. On its page, remove management or turn off protection away from home first.",
            params={"names": names}, status=409)


def _is_unfiltered_group(conn, group_id) -> bool:
    return conn.execute("SELECT 1 FROM groups WHERE id = ? AND ignored = 1", (group_id,)).fetchone() is not None


def _delete(conn, device_ids: set[int], refusal_code: str) -> None:
    """All of them or none. A managed phone's tunnel would go with its device and leave the phone with no
    internet and no way to reach the box, so its management is removed first (internal #819)."""
    placeholders = ",".join("?" * len(device_ids))
    with db.transaction(conn):
        managed = _names_in(conn, device_ids, "managed_devices")
        if managed:
            raise ServiceError(
                refusal_code,
                f"The OptiGate app manages {managed}, so nothing was deleted: a managed phone would have no "
                "internet. Remove management on its page first, or choose Forget this phone there if it is lost or wiped.",
                params={"names": managed}, status=409)
        conn.execute(f"DELETE FROM devices WHERE id IN ({placeholders})", tuple(device_ids))


def delete_device(conn, device_id) -> Notice:
    _delete(conn, {device_id}, "devices.delete.managed")
    return Notice("devices.delete.done", "Device removed.")


def _no_devices() -> ServiceError:
    return ServiceError("common.no_selection", "No devices selected.", params={"what": "devices"})


def batch_assign_devices_to_group(conn, device_ids: set[int], group_id) -> None:
    """Like picking "group:<id>" on a device: user cleared, ignored
    cleared (an explicit un-ignore), is_authenticated set; label, bump and
    bypass untouched. One transaction."""
    with db.transaction(conn):
        if _is_unfiltered_group(conn, group_id):
            refuse_unfiltered(conn, device_ids)
        conn.executemany(
            "UPDATE devices SET user_id = NULL, group_id = ?, ignored = 0, is_authenticated = 1, needs_owner = 0 "
            "WHERE id = ?",
            [(group_id, device_id) for device_id in device_ids],
        )


def bulk_assign_group(conn, device_ids: set[int], group_id) -> Notice:
    if not group_id:
        raise ServiceError("devices.bulk_group.no_group", "Pick a group first.", field="group_id")
    g = conn.execute("SELECT name FROM groups WHERE id = ?", (group_id,)).fetchone()
    if g is None:
        raise not_found("groups.not_found", "That group no longer exists.")
    if not device_ids:
        raise _no_devices()
    batch_assign_devices_to_group(conn, device_ids, group_id)
    n = len(device_ids)
    return Notice("devices.bulk_group.done", f"Added {n} device{'s' if n != 1 else ''} to {g['name']}.",
                  {"count": n, "group": g["name"]})


def bulk_set_ignored(conn, device_ids: set[int], ignored: bool) -> Notice:
    """Ignore clears any user/group (they're exclusive in the UI);
    un-ignore leaves the device Unassigned rather than guessing."""
    if not device_ids:
        raise _no_devices()
    placeholders = ",".join("?" * len(device_ids))
    n = len(device_ids)
    if ignored:
        with db.transaction(conn):
            refuse_unfiltered(conn, device_ids)
            conn.execute(f"UPDATE devices SET ignored = 1, user_id = NULL, group_id = NULL, needs_owner = 0 "
                         f"WHERE id IN ({placeholders})",
                         tuple(device_ids))
        notice = Notice("devices.bulk_ignore.on", f"OptiGate no longer filters {n} device{'s' if n != 1 else ''}.", {"count": n})
    else:
        conn.execute(f"UPDATE devices SET ignored = 0 WHERE id IN ({placeholders})", tuple(device_ids))
        notice = Notice("devices.bulk_ignore.off", f"OptiGate filters {n} device{'s' if n != 1 else ''} again.",
                        {"count": n})
    conn.commit()
    return notice


def bulk_pause(conn, device_ids: set[int]) -> Notice:
    """Excludes ignored and Ignore-mode-group devices (pausing them would
    do nothing)."""
    if not device_ids:
        raise _no_devices()
    placeholders = ",".join("?" * len(device_ids))
    n = pausing.set_quarantine(
        conn, f"id IN ({placeholders}) AND ignored = 0 AND {pausing.NOT_GROUP_IGNORED_SQL}", tuple(device_ids),
        paused=True,
    )
    return Notice("devices.bulk_pause.done", f"Paused {n} device{'s' if n != 1 else ''}.", {"count": n})


def bulk_resume(conn, device_ids: set[int]) -> Notice:
    if not device_ids:
        raise _no_devices()
    placeholders = ",".join("?" * len(device_ids))
    n = pausing.set_quarantine(conn, f"id IN ({placeholders}) AND quarantined_at IS NOT NULL", tuple(device_ids),
                               paused=False)
    resumed = Notice("devices.bulk_resume.done", f"Resumed {n} device{'s' if n != 1 else ''}.", {"count": n})
    return Pauses(conn).after_resuming(resumed, device_ids)


def bulk_delete(conn, device_ids: set[int]) -> Notice:
    if not device_ids:
        raise _no_devices()
    _delete(conn, device_ids, "devices.bulk_delete.managed")
    n = len(device_ids)
    return Notice("devices.bulk_delete.done", f"Deleted {n} device{'s' if n != 1 else ''}.", {"count": n})


def export_csv(conn) -> str:
    """Every device; last seen from the bindings (internal #114), formula-safe."""
    rows = conn.execute(
        "SELECT d.*, u.display_name, g.name AS group_name, "
        "COALESCE(g.ignored, 0) AS group_ignored, "
        "(SELECT MAX(b.last_seen_at) FROM device_bindings b WHERE b.mac_address = d.mac_address) AS network_last_seen "
        "FROM devices d LEFT JOIN users u ON u.id = d.user_id LEFT JOIN groups g ON g.id = d.group_id "
        "ORDER BY d.mac_address"
    ).fetchall()
    pauses = Pauses(conn)
    return csvexport.csv_response_text(
        ["MAC address", "Label", "Whose it is", "Not filtered", "Single pages and shows",
         "Goes online without signing in", "Paused", "Last seen"],
        [[d["mac_address"], d["label"] or "",
          d["display_name"] or d["group_name"] or "",
          "yes" if d["ignored"] else "no", "yes" if d["bump_enabled"] else "no",
          "yes" if d["bypass_login"] else "no", "yes" if pauses.of_device(d, bool(d["group_ignored"])) else "no",
          d["network_last_seen"] or ""] for d in rows],
    )


def stale_devices(conn, days: int) -> list:
    """Devices whose real last-seen time (device_bindings) is older than
    `days` -- never-seen devices are excluded. So are the phones the
    OptiGate app manages: one away from home isn't on this network, and
    deleting it would cut it off (internal #819). Shared by the Settings review
    table and the cleanup, so they can't disagree."""
    cutoff = db.iso_secs_ago(days * 86400)
    return conn.execute(
        "SELECT d.*, u.display_name, g.name AS group_name, "
        "(SELECT MAX(last_seen_at) FROM device_bindings WHERE mac_address = d.mac_address) AS network_last_seen "
        "FROM devices d LEFT JOIN users u ON u.id = d.user_id LEFT JOIN groups g ON g.id = d.group_id "
        "WHERE (SELECT MAX(last_seen_at) FROM device_bindings WHERE mac_address = d.mac_address) < ? "
        "AND NOT EXISTS (SELECT 1 FROM managed_devices m WHERE m.device_id = d.id) "
        "ORDER BY network_last_seen",
        (cutoff,),
    ).fetchall()

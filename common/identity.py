#!/usr/bin/env python3
"""Identity model: recording observed MAC<->IPv4 bindings and the
network/identity event log that feeds them.

See db.py's device_bindings/network_events schema comments and
the internal design notes section 7 for the design this
implements. common/device_identity.py's resolve_device()/
resolve_user_for_device() (used by every proxy helper and the
dashboard's own Report page) read device_bindings directly, and
controller/desired_state.py is a real, running consumer of it too.
"""
from __future__ import annotations

import json
import logging
import sqlite3

import db
import system_events
import tunnel

log = logging.getLogger(__name__)


def record_binding(
    conn: sqlite3.Connection,
    mac_address: str,
    ipv4_address: str,
    source: str,
    seen_at: str | None = None,
    confirmed: bool = True,
    allow_held_move: bool = False,
) -> None:
    """Record one MAC<->IP observation.

    **Held moves (internal #39):** a confirmed sighting of an Ignore/Bypass
    device's MAC at a new IP, while that MAC still holds another, is not
    applied here. A copy of that MAC on a second machine would otherwise
    move the device's unfiltered access to it. The move is recorded in
    `binding_move_checks` for controller/move_verifier.py, which applies
    it (calling back with `allow_held_move=True`) once the old address
    stops answering, or quarantines the new IP if both answer at once.
    An IP in `spoof_quarantine` is never bound to such a device's MAC; an
    ordinary device's is checked again on each sighting, so one that really
    moved there is let back. A different MAC confirmed there clears the
    quarantine.

    **Returns to an old address:** any device's confirmed sighting at an
    address it held before is held the same way. A device's old address
    can answer ARP long after it left, and each such answer used to swing
    the binding back, taking the real address out of quarantine and
    rewriting every DNS rule set. controller/move_verifier.py applies the
    move only if the old binding really is gone.

    `confirmed=False` is for a neighbour entry the kernel hasn't verified
    (STALE, DELAY, PROBE): it may refresh the matching binding, or create
    one where neither the IP nor the MAC is actively bound elsewhere, but
    it never takes an IP or MAC away from another active binding (internal #61).
    The kernel keeps a device's previous address as STALE long after a
    DHCP change, and creates STALE entries from any ARP request it
    receives, including forged ones -- one such sighting used to
    deactivate the real holder's binding and hand its IP (and policy) to
    another device. A genuine move still happens as soon as the kernel
    confirms the new address (REACHABLE).

    Idempotent for a repeated (mac, ip) pair -- just bumps last_seen_at.
    Handles two conflict shapes, deactivating whichever prior binding
    is now stale and logging a network_events row for each:

      - IP reassigned: this ipv4_address was actively bound to a
        DIFFERENT mac_address (e.g. a departed device's DHCP lease
        reused by a new one).
      - Device moved: this mac_address was actively bound to a
        DIFFERENT ipv4_address (e.g. a normal DHCP lease renewal).

    Reuses whatever device_id (if any) an existing binding for the same
    mac_address already carries, or a `devices` row whose mac_address
    already matches -- this is never a heuristic guess (hostname/vendor
    matching is deliberately never used to auto-merge devices), only an
    exact mac_address match.

    A MAC this function has genuinely NEVER seen before (no `devices`
    row, and no `device_bindings` row of any kind -- active or inactive
    -- has ever existed for it either) gets a brand-new, unassociated
    `devices` row auto-created for it (`is_authenticated = 0`,
    `ignored = 0`, no `user_id`) rather than being left with a dangling
    `device_id = NULL` binding requiring a human to notice and manually
    associate it: a `device_id = NULL` binding is invisible to
    `controller/desired_state.py`'s own `JOIN`, so a brand-new device
    would otherwise get NO interception of any kind (full, unfiltered
    access) until someone happened to visit the dashboard and create it
    manually. `is_authenticated = 0` (not the `devices` table's own
    schema default of `1`) is deliberate: that default exists for a
    device an admin creates directly through today's dashboard (an
    admin manually adding a device already implies trust), not for a
    MAC nobody has looked at yet -- see `common/policy_class.py`'s
    `classify_device()`, which puts a device with `is_authenticated = 0`
    into `PREAUTH`.

    This auto-create only ever fires the FIRST time a given MAC is ever
    recorded -- once any `device_bindings` row exists for a MAC (even
    an inactive, long-superseded one), this function never auto-creates
    a `devices` row for it again, so an already-known-but-unassociated
    device from before this feature shipped is deliberately left alone
    (no retroactive backfill, only newly-observed MACs going forward)
    even across a later DHCP renewal.

    **Off-LAN guard:** discovery watches every interface's neighbour
    table, including the host's `docker0` bridge, so it can observe
    172.17.x container addresses. Any IP outside the configured
    `local_network` is dropped here, at the one chokepoint every
    binding-creating discovery source (`controller/discovery.py`
    snapshots, `controller/rtnetlink_listener.py`) funnels through. An
    unset `local_network` means the operator has turned the LAN check
    off (see `matching.ip_in_configured_lan`); in that mode nothing is
    dropped, same as everywhere else that helper is consulted.
    """
    import matching  # local: keep common/identity import-light, mirror ip_in_configured_lan's own style

    if not matching.ip_in_configured_lan(conn, ipv4_address):
        log.debug("record_binding: ignoring off-LAN %s for %s (source=%s)", ipv4_address, mac_address, source)
        return
    # A tunnel address (internal #214) belongs to tunnel_peers alone, even when
    # the LAN check is off and would let it through.
    if tunnel.in_range(conn, ipv4_address):
        log.debug("record_binding: ignoring tunnel address %s for %s (source=%s)", ipv4_address, mac_address, source)
        return

    seen_at = seen_at or db.now_iso()

    # Wrapped in an explicit transaction: without this, every statement
    # in _record_binding_locked() below would run as its own independent
    # autocommit (common/db.py opens connections with
    # isolation_level=None), so two near-simultaneous record_binding()
    # calls for the same IP with different MACs (e.g. the rtnetlink
    # listener and a periodic discovery snapshot both observing at once)
    # could each read "no active conflict" before either wrote its own
    # INSERT, leaving TWO active=1 device_bindings rows for the same IP
    # -- device_identity.resolve_device()'s `ORDER BY last_seen_at DESC
    # LIMIT 1` would then pick one nondeterministically, attributing
    # traffic to the wrong device. `BEGIN IMMEDIATE` acquires SQLite's
    # write lock up front (not deferred to the first write inside), so
    # a second concurrent caller blocks here for the whole check-then-
    # act sequence rather than racing it -- relying on db.get_conn()'s
    # own `busy_timeout=5000` to wait rather than fail outright.
    conn.execute("BEGIN IMMEDIATE")
    try:
        _record_binding_locked(
            conn, mac_address, ipv4_address, source, seen_at, confirmed, allow_held_move
        )
    except BaseException:
        conn.rollback()
        raise
    else:
        conn.commit()


def _record_binding_locked(
    conn: sqlite3.Connection,
    mac_address: str,
    ipv4_address: str,
    source: str,
    seen_at: str,
    confirmed: bool = True,
    allow_held_move: bool = False,
) -> None:
    """The actual body of record_binding() -- assumed to already be
    running inside the BEGIN IMMEDIATE transaction that function opens,
    so every early `return` here is safe: the caller commits (or, on an
    exception, rolls back) uniformly regardless of how this exits."""
    existing = conn.execute(
        "SELECT id, active, device_id FROM device_bindings WHERE mac_address = ? AND ipv4_address = ?",
        (mac_address, ipv4_address),
    ).fetchone()
    confirmed_at = seen_at if confirmed else None

    quarantined = conn.execute(
        "SELECT mac_address FROM spoof_quarantine WHERE ipv4_address = ?", (ipv4_address,)
    ).fetchone()
    caught_here = quarantined is not None and quarantined["mac_address"] == mac_address
    if caught_here and not allow_held_move:
        conn.execute(
            "UPDATE spoof_quarantine SET last_seen_at = ? WHERE ipv4_address = ?", (seen_at, ipv4_address)
        )
        if confirmed:
            _recheck_caught_device(conn, mac_address, ipv4_address, seen_at)
        return
    if quarantined is not None and confirmed:
        # The address belongs to a different machine, or this one really moved here.
        conn.execute("DELETE FROM spoof_quarantine WHERE ipv4_address = ?", (ipv4_address,))

    if existing is not None and existing["active"]:
        # A binding orphaned by a device delete/restore (device_id NULL)
        # re-attaches to the device with its MAC on the next sighting
        # (internal #40); COALESCE keeps an existing link untouched.
        conn.execute(
            "UPDATE device_bindings SET last_seen_at = ?, source = ?, "
            "last_confirmed_at = COALESCE(?, last_confirmed_at), "
            "device_id = COALESCE(device_id, (SELECT id FROM devices WHERE mac_address = ?)) WHERE id = ?",
            (seen_at, source, confirmed_at, mac_address, existing["id"]),
        )
        return

    if not confirmed:
        # An unverified sighting never displaces an active binding (see
        # record_binding's docstring, internal #61).
        held = conn.execute(
            "SELECT 1 FROM device_bindings WHERE active = 1 AND (ipv4_address = ? OR mac_address = ?) LIMIT 1",
            (ipv4_address, mac_address),
        ).fetchone()
        if held is not None:
            return

    returning = existing is not None
    if confirmed and not allow_held_move and _hold_move(conn, mac_address, ipv4_address, source, seen_at, returning):
        return

    # Conflict 1: someone else currently holds this IP. (Also reached when
    # this exact MAC+IP row exists but was deactivated -- reactivating it
    # must displace the row that took over meanwhile, or two rows stay
    # active=1 for one IP.) Every such row, not just one: a duplicate left
    # by an older version is cleaned up here too (internal #61).
    displace_holders(conn, mac_address, ipv4_address, source, seen_at)

    # The binding is changing, so a move still held for this MAC is out of
    # date: applying it later would take the device off this address.
    conn.execute("DELETE FROM binding_move_checks WHERE mac_address = ?", (mac_address,))

    # Conflict 2: this MAC currently holds a different IP.
    mac_conflict = conn.execute(
        "SELECT id, ipv4_address, device_id FROM device_bindings "
        "WHERE mac_address = ? AND active = 1",
        (mac_address,),
    ).fetchone()
    device_id = mac_conflict["device_id"] if mac_conflict is not None else None
    if mac_conflict is not None and mac_conflict["ipv4_address"] != ipv4_address:
        conn.execute("UPDATE device_bindings SET active = 0 WHERE id = ?", (mac_conflict["id"],))
        _record_event(
            conn,
            "ip_changed",
            device_id=device_id,
            mac_address=mac_address,
            ipv4_address=mac_conflict["ipv4_address"],
            source=source,
            observed_at=seen_at,
            payload={"new_ipv4_address": ipv4_address},
        )
        # Visible on the Events page: a device's address change is when
        # its policy has to follow it (internal #131).
        label = None
        if device_id is not None:
            row = conn.execute("SELECT label FROM devices WHERE id = ?", (device_id,)).fetchone()
            label = row["label"] if row is not None else None
        system_events.log_event(
            conn, "device_discovery", "info",
            f"{label or mac_address} moved from {mac_conflict['ipv4_address']} to {ipv4_address}, via {source}.",
        )

    if existing is not None:
        conn.execute(
            "UPDATE device_bindings SET last_seen_at = ?, source = ?, active = 1, "
            "last_confirmed_at = COALESCE(?, last_confirmed_at), "
            "device_id = COALESCE(device_id, (SELECT id FROM devices WHERE mac_address = ?)) WHERE id = ?",
            (seen_at, source, confirmed_at, mac_address, existing["id"]),
        )
        return

    if device_id is None:
        device_id = _existing_device_id_for_mac(conn, mac_address)

    auto_created = False
    if device_id is None and not _mac_has_any_prior_binding(conn, mac_address):
        # Genuinely never seen before -- see this function's own
        # docstring for why this is the one case that auto-creates a
        # devices row, and why an already-known-but-unassociated MAC
        # (any prior binding at all, even inactive) deliberately does
        # NOT hit this path.
        device_id = create_pending_device(conn, mac_address, seen_at)
        auto_created = True

    conn.execute(
        "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, "
        "source, active, last_confirmed_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
        (device_id, mac_address, ipv4_address, seen_at, seen_at, source, confirmed_at),
    )
    if auto_created:
        _record_event(
            conn,
            "device_auto_created",
            device_id=device_id,
            mac_address=mac_address,
            ipv4_address=ipv4_address,
            source=source,
            observed_at=seen_at,
            payload=None,
        )
        # This auto-create is already recorded in network_events (see
        # above), but that table has no dashboard page of its own --
        # only this project's own DB-level tooling ever reads it. A
        # brand-new device appearing for the first time is exactly the
        # kind of rare, admin-relevant moment system_events.py's own
        # 'info' severity exists for (see its docstring) -- and
        # deliberately NOT tied to source == 'sweep' specifically: any
        # discovery path (passive rtnetlink, the periodic snapshot, or
        # the active sweep) finding a genuinely new device is equally
        # worth surfacing, so this fires the same way regardless of
        # which one actually triggered the kernel to notice it.
        system_events.log_event(
            conn, "device_discovery", "info",
            f"New device discovered: {mac_address} ({ipv4_address}), via {source}.",
        )
    elif device_id is None:
        _record_event(
            conn,
            "binding_pending_association",
            device_id=None,
            mac_address=mac_address,
            ipv4_address=ipv4_address,
            source=source,
            observed_at=seen_at,
            payload=None,
        )


def displace_holders(
    conn: sqlite3.Connection, mac_address: str, ipv4_address: str, source: str, seen_at: str
) -> None:
    """Ends every other MAC's binding to an address `mac_address` is using."""
    for holder in conn.execute(
        "SELECT id, mac_address, device_id FROM device_bindings "
        "WHERE ipv4_address = ? AND active = 1 AND mac_address != ?",
        (ipv4_address, mac_address),
    ).fetchall():
        conn.execute("UPDATE device_bindings SET active = 0 WHERE id = ?", (holder["id"],))
        _record_event(
            conn,
            "ip_reassigned",
            device_id=holder["device_id"],
            mac_address=holder["mac_address"],
            ipv4_address=ipv4_address,
            source=source,
            observed_at=seen_at,
            payload={"new_mac_address": mac_address},
        )


def is_unfiltered_device(conn: sqlite3.Connection, device_id: int | None) -> bool:
    """Whether a device is Ignore or Bypass-login, by its own flag or its group's."""
    row = conn.execute(
        "SELECT 1 FROM devices d LEFT JOIN groups g ON g.id = d.group_id "
        "WHERE d.id = ? AND (d.ignored = 1 OR d.bypass_login = 1 OR COALESCE(g.ignored, 0) = 1 "
        "OR COALESCE(g.bypass_login, 0) = 1)",
        (device_id,),
    ).fetchone()
    return row is not None


def _recheck_caught_device(conn: sqlite3.Connection, mac_address: str, ipv4_address: str, seen_at: str) -> None:
    """Asks controller/move_verifier.py again about a quarantined address its device still uses: DHCP may
    have given it that address since (internal #823). No event, because this repeats while both are in use. An
    Ignore/Bypass device's address waits for the admin (internal #39)."""
    current = conn.execute(
        "SELECT ipv4_address, device_id FROM device_bindings WHERE mac_address = ? AND active = 1", (mac_address,)
    ).fetchone()
    device_id = current["device_id"] if current is not None else _existing_device_id_for_mac(conn, mac_address)
    if is_unfiltered_device(conn, device_id):
        return

    # Without a binding of its own there is nothing to compare with: the check finds no
    # live old address and applies the move.
    conn.execute(
        "INSERT INTO binding_move_checks (mac_address, device_id, old_ipv4, new_ipv4, detected_at, nudged_at) "
        "VALUES (?, ?, ?, ?, ?, NULL) ON CONFLICT(mac_address) DO NOTHING",
        (mac_address, device_id, current["ipv4_address"] if current is not None else ipv4_address, ipv4_address,
         seen_at),
    )


def _hold_move(
    conn: sqlite3.Connection, mac_address: str, ipv4_address: str, source: str, seen_at: str, returning: bool
) -> bool:
    """Holds a move for controller/move_verifier.py when the device is
    Ignore/Bypass or is `returning` to an address it held before (see
    record_binding's docstring, internal #39). Returns True when the move was
    held, so the caller changes nothing."""
    current = conn.execute(
        "SELECT ipv4_address, device_id FROM device_bindings "
        "WHERE mac_address = ? AND active = 1 AND ipv4_address != ?",
        (mac_address, ipv4_address),
    ).fetchone()
    if current is None:
        return False
    if not returning and not is_unfiltered_device(conn, current["device_id"]):
        return False
    # A check already running finishes first: replacing it restarts its clock, so a device using two
    # borrowed addresses would never be judged (internal #823). Only a repeat check of a caught address gives way.
    held = conn.execute(
        "SELECT q.ipv4_address AS caught FROM binding_move_checks c LEFT JOIN spoof_quarantine q "
        "ON q.ipv4_address = c.new_ipv4 AND q.mac_address = c.mac_address WHERE c.mac_address = ?",
        (mac_address,),
    ).fetchone()
    if held is not None and held["caught"] is None:
        return True
    conn.execute(
        "INSERT INTO binding_move_checks (mac_address, device_id, old_ipv4, new_ipv4, detected_at, nudged_at) "
        "VALUES (?, ?, ?, ?, ?, NULL) ON CONFLICT(mac_address) DO UPDATE SET device_id = excluded.device_id, "
        "old_ipv4 = excluded.old_ipv4, new_ipv4 = excluded.new_ipv4, detected_at = excluded.detected_at, "
        "nudged_at = NULL",
        (mac_address, current["device_id"], current["ipv4_address"], ipv4_address, seen_at),
    )
    _record_event(
        conn,
        "move_held",
        device_id=current["device_id"],
        mac_address=mac_address,
        ipv4_address=current["ipv4_address"],
        source=source,
        observed_at=seen_at,
        payload={"new_ipv4_address": ipv4_address},
    )
    log.info("held move of %s from %s to %s pending a liveness check", mac_address, current["ipv4_address"],
             ipv4_address)
    return True


def _existing_device_id_for_mac(conn: sqlite3.Connection, mac_address: str) -> int | None:
    row = conn.execute("SELECT id FROM devices WHERE mac_address = ?", (mac_address,)).fetchone()
    return row["id"] if row is not None else None


def _mac_has_any_prior_binding(conn: sqlite3.Connection, mac_address: str) -> bool:
    """Whether ANY device_bindings row -- active or inactive -- has ever
    existed for this mac_address. Deliberately broader than the
    active=1 check record_binding() already does for its own conflict
    handling above: this is what makes the auto-create-a-devices-row
    behavior a one-time, first-observation-only thing rather than
    something that could fire again later (e.g. on a DHCP renewal) for
    a MAC that was already known before this feature shipped, per the
    explicit "new MACs only, no retroactive backfill" product decision.
    """
    return (
        conn.execute(
            "SELECT 1 FROM device_bindings WHERE mac_address = ? LIMIT 1", (mac_address,)
        ).fetchone()
        is not None
    )


def create_pending_device(conn: sqlite3.Connection, mac_address: str, seen_at: str) -> int:
    """Auto-creates a brand-new, unassociated `devices` row (PREAUTH:
    `is_authenticated = 0`, deliberately overriding the `devices`
    table's own schema default of `1`) for a MAC.

    Called both from record_binding() above (for a MAC genuinely never
    seen before, gated by `_mac_has_any_prior_binding()` -- see
    record_binding()'s own docstring for the "no retroactive backfill"
    reasoning, which does NOT apply to this function's second caller)
    and from `common/device_identity.py`'s `resolve_device()`, which
    calls this directly, deliberately bypassing that gate: deleting a
    device leaves its `device_bindings` row orphaned (`device_id` NULL
    via `ON DELETE SET NULL`) rather than deleted, and once that
    orphaned binding's still-active device is routed to the captive
    portal (PREAUTH, same as any unknown device), the portal's own
    admin-action and kid-login handlers need `resolve_device()` to
    actually produce a `devices` row rather than hard-failing "we
    couldn't identify this device" with no path to recover. Skipping
    the "no retroactive backfill" gate here is deliberate: a person is
    ACTIVELY, explicitly interacting with this exact device on the
    captive portal right now (signing in, or an admin taking a bypass/
    ignore/assign action) -- categorically different from
    record_binding()'s own passive, no-human-involved background
    binding refresh, which is what that gate exists to guard against.
    """
    cur = conn.execute(
        "INSERT INTO devices (mac_address, is_authenticated, ignored, created_at) "
        "VALUES (?, 0, 0, ?)",
        (mac_address, seen_at),
    )
    return cur.lastrowid


def touch_binding_by_ip(
    conn: sqlite3.Connection,
    ipv4_address: str,
    seen_at: str,
    source: str = "adguard",
) -> bool:
    """Refreshes last_seen_at for the currently-ACTIVE device_bindings
    row for this IP -- WITHOUT creating a new binding and WITHOUT
    touching its mac_address/device_id -- for sources that
    only ever observe an IP, never a MAC (DNS lookups, through
    dashboard/dns_report_sync.py's BindingRefresher: they carry no link-layer information), so
    they can never discover a brand-new binding on their own, only
    confirm an already-known one is still actively in use. Contrast
    with record_binding above, which always has a MAC and can create/
    reassign bindings.

    Only updates if `seen_at` is strictly newer than the binding's
    current last_seen_at -- a page of query-log history can include
    entries a previous poll already accounted for, and this must never
    regress last_seen_at backward. Callers must pass `seen_at` already
    normalized to this project's own db.now_iso() format (see
    dns_report_sync.DnsEvent's `ts`) -- comparing
    differently-shaped ISO8601 timestamps as plain strings is unsafe.

    Returns whether it actually updated anything (no active binding for
    this IP at all, or seen_at wasn't newer, both return False) -- purely
    informational for the caller's own logging/counting, not required
    for correctness.
    """
    row = conn.execute(
        "SELECT id, last_seen_at FROM device_bindings WHERE ipv4_address = ? AND active = 1",
        (ipv4_address,),
    ).fetchone()
    if row is None or seen_at <= row["last_seen_at"]:
        return False
    conn.execute(
        "UPDATE device_bindings SET last_seen_at = ?, source = ? WHERE id = ?",
        (seen_at, source, row["id"]),
    )
    return True


def record_network_event(
    conn: sqlite3.Connection,
    event_type: str,
    *,
    device_id: int | None = None,
    mac_address: str | None = None,
    ipv4_address: str | None = None,
    source: str = "unknown",
    observed_at: str | None = None,
    payload: dict | None = None,
) -> None:
    """Public entry point for callers (e.g. a future discovery daemon)
    to log a network/identity event directly, distinct from the
    conflict events record_binding() logs on its own."""
    _record_event(
        conn,
        event_type,
        device_id=device_id,
        mac_address=mac_address,
        ipv4_address=ipv4_address,
        source=source,
        observed_at=observed_at or db.now_iso(),
        payload=payload,
    )


def _record_event(
    conn: sqlite3.Connection,
    event_type: str,
    *,
    device_id: int | None,
    mac_address: str | None,
    ipv4_address: str | None,
    source: str,
    observed_at: str,
    payload: dict | None,
) -> None:
    conn.execute(
        "INSERT INTO network_events "
        "(event_type, device_id, mac_address, ipv4_address, source, observed_at, payload_json) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            event_type,
            device_id,
            mac_address,
            ipv4_address,
            source,
            observed_at,
            json.dumps(payload) if payload is not None else None,
        ),
    )

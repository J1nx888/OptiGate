#!/usr/bin/env python3
"""Builds the DesiredPolicy JSON blob that phase3/nftables-manager
reads directly from the shared SQLite database -- this project's
"one shared database, live reads, no separate sync" pattern, rather
than a controller<->nftables-manager IPC protocol.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

import db
from policy_class import PolicyClass, bump_eligible, classify_device, to_set_name
from schedule_eval import is_full_lockout_active

# The nftables-manager side's fifth, independent set (policy.SetBump) --
# not one of PolicyClass's four mutually-exclusive values, so it isn't
# in to_set_name()'s table. Kept here rather than in policy_class.py,
# since to_set_name()'s contract is specifically "PolicyClass -> set
# name" and bump isn't a PolicyClass.
_BUMP_SET_NAME = "bump"


def compute_desired_policy(
    conn: sqlite3.Connection, now: datetime | None = None, exclude_ips: frozenset[str] = frozenset()
) -> dict[str, list[str]]:
    """One entry per PolicyClass's nftables set name, each holding the
    IPv4 addresses of every device currently classified into it, PLUS
    an independent `"bump"` entry for devices with bump_eligible() true.
    An IP can legitimately appear in both `"authenticated"` and
    `"bump"` at once -- bump is a refinement layered on top of
    authenticated access, not a fifth exclusive class, so it is
    computed independently rather than via classify_device().

    A device with more than one simultaneously-active binding (see
    common/identity.py's own notes on how that can briefly happen)
    contributes each of its active IPs -- unlike
    controller/desired_state.py's ARP-poisoning target list, there's no
    reason to pick only the freshest one here: every IP currently
    routed through this device's identity should get that device's
    policy. Devices with no active binding contribute nothing -- there's
    no IP to add to any set.

    Deliberately a LEFT JOIN from `device_bindings`, not an INNER JOIN
    on `devices`: a binding orphaned by device deletion (`device_id`
    NULL via `ON DELETE SET NULL`) must still contribute to a set
    rather than vanishing from enforcement entirely. Every `d.*` column
    reads NULL for such a row, and classify_device()/bump_eligible()
    already treat each of those columns as falsy by default
    (`ignored`/`quarantined_at`/`is_authenticated`/`bypass_login`/
    `bump_enabled` all None), which resolves to exactly PREAUTH with no
    bump eligibility -- no special-casing needed beyond the JOIN
    direction itself.

    `now` (defaults to the current UTC instant; tests inject a fixed
    value) drives a second, independent overlay -- a device whose
    classify_device() result ISN'T already BYPASS gets reclassified to
    QUARANTINE if `schedule_eval.is_full_lockout_active()` says a
    `lockout_all` schedule currently targets it. This is a PURE
    computation, same as bump_eligible() above -- it never writes
    `devices.quarantined_at`, so a manual operator quarantine (that
    column) and a scheduled bedtime lockout (this overlay) stay on fully
    independent axes: a device an admin manually quarantined stays
    quarantined regardless of any schedule, and a device under an active
    bedtime schedule returns to its normal classification the moment the
    window ends, with nothing left over to clean up. An already-BYPASS
    (`ignored`) device is never overridden -- being outside the whole
    system includes being outside schedules too.
    """
    if now is None:
        now = datetime.now(timezone.utc)

    policy: dict[str, list[str]] = {to_set_name(pc): [] for pc in PolicyClass}
    policy[_BUMP_SET_NAME] = []

    rows = conn.execute(
        """
        SELECT d.id, d.user_id, d.group_id, d.ignored, d.quarantined_at, d.is_authenticated,
               d.bump_enabled, (d.bypass_login OR COALESCE(g.bypass_login, 0)) AS bypass_login, COALESCE(g.ignored, 0) AS group_ignored,
               u.paused_at AS user_paused_at, b.ipv4_address
        FROM device_bindings b
        LEFT JOIN devices d ON d.id = b.device_id
        LEFT JOIN groups g ON g.id = d.group_id
        LEFT JOIN users u ON u.id = d.user_id
        WHERE b.active = 1
        """
    ).fetchall()
    # A pause belongs to the person or the house, not only to the device
    # rows that existed when it was clicked: a paused kid's new device
    # (e.g. a fresh private MAC logged in at the portal) and any device
    # appearing during a whole-house pause are quarantined too (internal #42).
    whole_house_paused = db.household_paused(conn)
    # The admin's own device, exempted when the pause was clicked (internal #76).
    pause_exempt_id = db.get_setting(conn, db.HOUSEHOLD_PAUSE_EXEMPT_SETTING, "")

    for row in rows:
        if row["ipv4_address"] in exclude_ips:
            # The gateway: discovery records it like any neighbour, but it
            # is never a household device. In a set it would have its
            # forwarded packets (e.g. DHCP unicast replies) dropped by the
            # containment chain while unauthenticated (see main.py).
            continue
        group_ignored = bool(row["group_ignored"])
        policy_class = classify_device(row, group_ignored)
        if policy_class != PolicyClass.BYPASS and (
            (whole_house_paused and str(row["id"]) != pause_exempt_id)
            or row["user_paused_at"]
            or is_full_lockout_active(conn, row, now)
        ):
            policy_class = PolicyClass.QUARANTINE
        policy[to_set_name(policy_class)].append(row["ipv4_address"])
        # Gate on the post-overlay policy_class, not just bump_eligible()'s
        # own row-derived classify_device() call: bump_eligible() is blind
        # to the QUARANTINE overlay just applied above, so without this
        # check a bump-enabled device caught in an active lockout_all
        # schedule would land in both the quarantine set AND the bump set,
        # violating bump_eligible()'s documented invariant ("never true
        # ... for BYPASS, QUARANTINE, or PREAUTH"). In the normal
        # (no-overlay) case this is a no-op, since bump_eligible() already
        # requires classify_device(row) == AUTHENTICATED internally, which
        # is exactly what policy_class already equals whenever no overlay
        # fired.
        if policy_class == PolicyClass.AUTHENTICATED and bump_eligible(row, group_ignored):
            policy[_BUMP_SET_NAME].append(row["ipv4_address"])

    # An IP caught using a copy of an Ignore/Bypass device's MAC (internal #39,
    # controller/move_verifier.py): quarantined, and in no other set.
    spoofed = {
        r["ipv4_address"] for r in conn.execute("SELECT ipv4_address FROM spoof_quarantine")
    } - set(exclude_ips)
    if spoofed:
        for name, ips in policy.items():
            policy[name] = [ip for ip in ips if ip not in spoofed]
        policy[to_set_name(PolicyClass.QUARANTINE)].extend(spoofed)

    for ips in policy.values():
        ips.sort()

    return policy


def write_desired_policy(conn: sqlite3.Connection, policy: dict[str, list[str]]) -> None:
    """Persists the computed policy into interception_runtime's
    singleton row (upserting it into existence on first write --
    interception_runtime has no seed row in db.py's SCHEMA). The loop
    calls this every cycle; an unchanged policy is not written again
    (internal #166)."""
    payload = json.dumps(policy, sort_keys=True)
    stored = conn.execute("SELECT desired_policy_json FROM interception_runtime WHERE singleton_id = 1").fetchone()
    if stored is not None and stored["desired_policy_json"] == payload:
        return

    conn.execute(
        "INSERT INTO interception_runtime (singleton_id, desired_policy_json) VALUES (1, ?) "
        "ON CONFLICT(singleton_id) DO UPDATE SET desired_policy_json = excluded.desired_policy_json",
        (payload,),
    )
    conn.commit()

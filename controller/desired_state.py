#!/usr/bin/env python3
"""Builds a real DesiredState from the devices/device_bindings tables.
This module only reads the DB; recording observations is
common/identity.py's job.
"""
from __future__ import annotations

import sqlite3

import db
import interception_off
from ipc_client import Target
from reconcile import DesiredState
from tunnel import HomeNetwork
from unintercepted_phones import UninterceptedPhones

# A device whose address the kernel has not confirmed within this long is
# "absent": still intercepted when it comes back, but its address is not claimed
# to the gateway meanwhile. The network sweep re-confirms every answering device
# about once a minute, so five minutes tolerates a few missed rounds.
PRESENT_WITHIN_SECONDS = 300


def db_backed_desired_state(
    conn: sqlite3.Connection, gateway: Target, full_duplex: bool = False
) -> DesiredState:
    """Every non-ignored device with a currently-active IPv4 binding
    becomes a poisoning target.

    `devices.is_authenticated` deliberately plays no part here:
    interception scope and auth/policy scope are different axes -- an
    authenticated or not-yet-authenticated device is poisoned exactly
    the same way, only nftables set membership is meant to vary by that
    flag. `ignored` is the only exclusion here (the "never touch this
    device" case: the admin's own laptop, a guest's phone, the gateway
    itself). A device in a group whose OWN `ignored` flag is set is
    excluded the same way via the LEFT JOIN below -- group-level ignore
    is additive with the device's own bit, not a replacement for it.
    A managed phone at home reporting its tunnel locked on (internal #632), or
    an emergency bypass, is left out too
    (controller/unintercepted_phones.py): the first one's traffic reaches
    the box through the tunnel, the second one's isn't to be filtered.
    The worker's own ValidateTargets (phase3/arp-worker/internal/worker/
    safety.go) independently rejects the gateway/self/broadcast/
    multicast regardless of what's sent here, as defense in depth --
    this function does not duplicate that check.

    A target not confirmed on the network within PRESENT_WITHIN_SECONDS is
    marked `absent`: the worker keeps intercepting it but stops claiming its
    address to the gateway, which made the gateway's DHCP server skip the
    address and hand a returning device a different one every time (found
    2026-10-09; see worker.Target.Absent).

    A device with more than one simultaneously-active binding (see
    common/identity.py's conflict-handling notes for how that can
    briefly happen) contributes only its most-recently-seen one.

    Deliberately a LEFT JOIN from `device_bindings`, not an INNER JOIN:
    an orphaned binding (`device_bindings.device_id` gone to NULL via
    `ON DELETE SET NULL` when its device row is deleted, `d.id IS NULL`
    here) must still become a poisoning target rather than silently
    dropping out of scope entirely -- `COALESCE(d.ignored, 0) = 0` only
    excludes it if a REAL devices row says so, matching
    classify_device()'s own falsy-default treatment of a fully-NULL row
    in controller/policy_state.py.

    While interception is turned off from the dashboard (internal #142) there
    are no targets at all: the worker's corrective pass then sends every
    device it was intercepting back to the gateway. An off setting that
    can't be read raises, so the caller keeps what it last applied.
    """
    if interception_off.read(conn) is not None:
        return DesiredState(gateway=gateway, targets=(), full_duplex=full_duplex)

    rows = conn.execute(
        """
        SELECT d.id AS device_id, d.user_id, b.mac_address, b.ipv4_address, b.last_confirmed_at
        FROM device_bindings b
        LEFT JOIN devices d ON d.id = b.device_id
        LEFT JOIN groups g ON g.id = d.group_id
        WHERE b.active = 1 AND COALESCE(d.ignored, 0) = 0 AND COALESCE(g.ignored, 0) = 0
        ORDER BY b.last_seen_at DESC
        """
    ).fetchall()

    present_since = db.iso_secs_ago(PRESENT_WITHIN_SECONDS)
    phones = UninterceptedPhones(conn, HomeNetwork.load(conn))
    seen_macs: set[str] = set()
    targets: list[Target] = []
    for row in rows:
        if phones.covers(row["device_id"], row["user_id"], row["mac_address"], row["ipv4_address"]):
            continue
        # mac_address, not device_id -- an orphaned binding (deleted
        # device) has device_id NULL, and several DIFFERENT deleted
        # devices sharing that same NULL would otherwise collide in a
        # device_id-keyed set and wrongly drop all but the first one.
        if row["mac_address"] in seen_macs:
            continue  # already took this MAC's freshest active binding
        seen_macs.add(row["mac_address"])
        confirmed = row["last_confirmed_at"]
        targets.append(
            Target(ip=row["ipv4_address"], mac=row["mac_address"], absent=confirmed is None or confirmed < present_since)
        )

    # A quarantined MAC-spoofing IP (internal #39) has no active binding, but it
    # must be intercepted for its quarantine to drop anything.
    target_ips = {t.ip for t in targets}
    for row in conn.execute("SELECT ipv4_address, mac_address FROM spoof_quarantine ORDER BY ipv4_address"):
        if row["ipv4_address"] not in target_ips:
            targets.append(Target(ip=row["ipv4_address"], mac=row["mac_address"]))

    return DesiredState(gateway=gateway, targets=tuple(targets), full_duplex=full_duplex)

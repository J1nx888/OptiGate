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
import tunnel
from policy_class import PolicyClass, bump_eligible, classify_device, to_set_name
from schedule_eval import is_full_lockout_active

# The nftables-manager side's fifth, independent set (policy.SetBump) --
# not one of PolicyClass's four mutually-exclusive values, so it isn't
# in to_set_name()'s table. Kept here rather than in policy_class.py,
# since to_set_name()'s contract is specifically "PolicyClass -> set
# name" and bump isn't a PolicyClass.
_BUMP_SET_NAME = "bump"
# DNS-pinned connections' blocking (internal #134 phase 2), nftables-manager's
# policy.SetPinEnforce and policy.SetPinExpected: the authenticated devices
# that refuse connections to addresses DNS never gave them, and the
# household's allow-listed destinations (IPv4 networks).
PIN_ENFORCE_SET = "pin_enforce"
PIN_EXPECTED_SET = "pin_expected"
# nftables-manager's policy.SetTunnelPin (internal #214): the tunnel addresses of
# authenticated devices protected away from home, whose DNS answers and
# connections go through the same pinning check. Their enforcing ones are
# in PIN_ENFORCE_SET with the LAN addresses.
TUNNEL_PIN_SET = "tunnel_pin"

# The device columns DeviceClassifier reads, with the joins they need
# after a FROM that names the device `d`.
DEVICE_COLUMNS = """
    d.id, d.user_id, d.group_id, d.ignored, d.quarantined_at, d.is_authenticated,
    d.bump_enabled, (d.bypass_login OR COALESCE(g.bypass_login, 0)) AS bypass_login,
    COALESCE(g.ignored, 0) AS group_ignored, u.paused_at AS user_paused_at,
    (COALESCE(d.dns_pin_enforce, 0) OR COALESCE(u.dns_pin_enforce, 0)) AS dns_pin_enforce
"""
DEVICE_JOINS = """
    LEFT JOIN groups g ON g.id = d.group_id
    LEFT JOIN users u ON u.id = d.user_id
"""


class DeviceClassifier:
    """A device row's PolicyClass with the household's overlays on top,
    shared by the LAN sets and the tunnel's (internal #214). Rows carry
    DEVICE_COLUMNS.

    A pause belongs to the person or the house, not only to the device
    rows that existed when it was clicked: a paused kid's new device
    (e.g. a fresh private MAC logged in at the portal) and any device
    appearing during a whole-house pause are quarantined too (internal #42).
    The admin's own device, exempted when the pause was clicked, is not
    (internal #76). A lockout_all schedule quarantines the same way. An
    already-BYPASS (`ignored`) device is never overridden."""

    def __init__(self, conn: sqlite3.Connection, now: datetime) -> None:
        self._conn = conn
        self._now = now
        self._whole_house_paused = db.household_paused(conn)
        self._pause_exempt_id = db.get_setting(conn, db.HOUSEHOLD_PAUSE_EXEMPT_SETTING, "")

    def classify(self, row) -> PolicyClass:
        policy_class = classify_device(row, bool(row["group_ignored"]))
        if policy_class != PolicyClass.BYPASS and (
            (self._whole_house_paused and str(row["id"]) != self._pause_exempt_id)
            or row["user_paused_at"]
            or is_full_lockout_active(self._conn, row, self._now)
        ):
            return PolicyClass.QUARANTINE
        return policy_class

    def bumps(self, row, policy_class: PolicyClass) -> bool:
        """Gates on the post-overlay `policy_class`: bump_eligible() is
        blind to the overlays, so without it a bump-enabled device caught
        in a lockout would be both quarantined and bumped, against
        bump_eligible()'s invariant."""
        return policy_class == PolicyClass.AUTHENTICATED and bump_eligible(row, bool(row["group_ignored"]))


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
    policy[PIN_ENFORCE_SET] = []
    policy[PIN_EXPECTED_SET] = [r["cidr"] for r in conn.execute("SELECT cidr FROM dns_pin_expected")]

    rows = conn.execute(
        f"""
        SELECT {DEVICE_COLUMNS}, b.ipv4_address
        FROM device_bindings b
        LEFT JOIN devices d ON d.id = b.device_id
        {DEVICE_JOINS}
        WHERE b.active = 1
        """
    ).fetchall()
    classifier = DeviceClassifier(conn, now)

    for row in rows:
        if row["ipv4_address"] in exclude_ips:
            # The gateway: discovery records it like any neighbour, but it
            # is never a household device. In a set it would have its
            # forwarded packets (e.g. DHCP unicast replies) dropped by the
            # containment chain while unauthenticated (see main.py).
            continue
        policy_class = classifier.classify(row)
        policy[to_set_name(policy_class)].append(row["ipv4_address"])
        if classifier.bumps(row, policy_class):
            policy[_BUMP_SET_NAME].append(row["ipv4_address"])
        # A person's switch covers every device assigned to them, so a new
        # private MAC that signs in as them blocks too. Only an authenticated
        # device: the check sees no other device's traffic.
        if policy_class == PolicyClass.AUTHENTICATED and row["dns_pin_enforce"]:
            policy[PIN_ENFORCE_SET].append(row["ipv4_address"])

    policy[TUNNEL_PIN_SET] = []
    if tunnel.enabled(conn):
        for row in conn.execute(
            f"SELECT {DEVICE_COLUMNS}, p.address FROM tunnel_peers p JOIN devices d ON d.id = p.device_id {DEVICE_JOINS}"
        ):
            policy_class = classifier.classify(row)
            if policy_class == PolicyClass.AUTHENTICATED:
                policy[TUNNEL_PIN_SET].append(row["address"])
                if row["dns_pin_enforce"]:
                    policy[PIN_ENFORCE_SET].append(row["address"])
            elif policy_class == PolicyClass.QUARANTINE:
                # A pause or lockout holds the device away from home too:
                # the firewall's set and the DNS quarantine rule both read
                # this one (internal #463).
                policy[to_set_name(PolicyClass.QUARANTINE)].append(row["address"])

    # An IP caught using a copy of an Ignore/Bypass device's MAC (internal #39,
    # controller/move_verifier.py): quarantined, and in no other set.
    spoofed = {
        r["ipv4_address"] for r in conn.execute("SELECT ipv4_address FROM spoof_quarantine")
    } - set(exclude_ips)
    if spoofed:
        for name, ips in policy.items():
            if name == PIN_EXPECTED_SET:
                continue
            policy[name] = [ip for ip in ips if ip not in spoofed]
        policy[to_set_name(PolicyClass.QUARANTINE)].extend(spoofed)

    for ips in policy.values():
        ips.sort()

    return policy


def write_desired_policy(
    conn: sqlite3.Connection, policy: dict[str, list[str]], interception_off: bool = False
) -> None:
    """Persists the computed policy into interception_runtime's
    singleton row (upserting it into existence on first write --
    interception_runtime has no seed row in db.py's SCHEMA). The loop
    calls this every cycle; an unchanged policy is not written again
    (internal #166).

    `interception_off` adds `"interception_off": true` while interception
    is turned off from the dashboard (internal #142): nftables-manager then
    removes its table until the flag is gone. The sets are still written,
    so turning interception back on needs nothing recomputed."""
    payload = json.dumps({**policy, "interception_off": True} if interception_off else policy, sort_keys=True)
    stored = conn.execute("SELECT desired_policy_json FROM interception_runtime WHERE singleton_id = 1").fetchone()
    if stored is not None and stored["desired_policy_json"] == payload:
        return

    conn.execute(
        "INSERT INTO interception_runtime (singleton_id, desired_policy_json) VALUES (1, ?) "
        "ON CONFLICT(singleton_id) DO UPDATE SET desired_policy_json = excluded.desired_policy_json",
        (payload,),
    )
    conn.commit()

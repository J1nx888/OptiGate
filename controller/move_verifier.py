"""Decides held device moves: genuine DHCP change, MAC spoofing (internal #39),
an address borrowed from another device (internal #823), or an old address still
answering ARP.

common/identity.py holds a move in `binding_move_checks` instead of
applying it in two cases: an Ignore/Bypass device's MAC confirmed at a
new IP while it still holds another, since a copy of that MAC on a
second machine would otherwise inherit the device's unfiltered access;
and any device's MAC confirmed at an address it held before. This loop
resolves each held move:

1. Wait SETTLE_SECONDS from detection. The kernel keeps a neighbour
   REACHABLE for up to ~45 s after its last confirmation (1.5 x
   base_reachable_time), so the old address can look alive for a while
   after a genuine move.
2. Nudge both IPs (active_scan.nudge: a UDP datagram that makes the
   kernel ARP for them), then wait ANSWER_SECONDS. A nudge sends no ARP for
   an entry still REACHABLE, which can expire during the wait, so a live
   address would look silent. After step 1 such an entry proves the old
   address is in use, and is recorded as a sighting.
3. If the old address no longer answers, it was a real move and the
   binding moves as usual.
4. If both answer with the same MAC at once, an Ignore/Bypass device is
   being spoofed. The new IP goes into `spoof_quarantine` (intercepted,
   all traffic dropped, see policy_state/desired_state) and an error
   event is recorded.
5. For any other device, ICMP decides, because ARP can be answered for
   an address the device has left. The binding moves only if the new
   address answers an echo and the old one doesn't. Otherwise it stays,
   so a reply about an old address changes no policy.
6. If it stays and the new address is another device's, that device hasn't
   answered there since, and this MAC does, the address is borrowed: left
   alone it would keep the other device's policy, even while this one is
   paused. It is quarantined, and the other device's binding ends until
   that device is confirmed there again. No echo is asked for, because
   Windows doesn't answer one by default.

Accepted gap: a copy of the MAC used while the real device is offline
can't be told apart from the real device (docs/security/overview.md).
"""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Callable

import active_scan
from address_probe import AddressProbe
import identity
import system_events
from periodic import PeriodicTask

log = logging.getLogger("controller.move_verifier")

SETTLE_SECONDS = 60.0
ANSWER_SECONDS = 10.0


def _parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def check_once(
    conn: sqlite3.Connection,
    now: datetime | None = None,
    nudge: Callable[[str], None] = active_scan.nudge,
    probe: AddressProbe | None = None,
) -> int:
    """Advances every held move one step. Returns how many were resolved."""
    now = now or datetime.now(timezone.utc)
    probe = probe or AddressProbe()
    resolved = 0
    _confirm_returned_owners(conn, nudge)
    for check in conn.execute("SELECT * FROM binding_move_checks").fetchall():
        if check["nudged_at"] is None:
            if now - _parse(check["detected_at"]) >= timedelta(seconds=SETTLE_SECONDS):
                _record_old_address_if_confirmed(conn, check, now, probe)
                nudge(check["old_ipv4"])
                nudge(check["new_ipv4"])
                conn.execute(
                    "UPDATE binding_move_checks SET nudged_at = ? WHERE mac_address = ?",
                    (_iso(now), check["mac_address"]),
                )
            continue
        if now - _parse(check["nudged_at"]) < timedelta(seconds=ANSWER_SECONDS):
            continue

        still_live = _old_address_live(conn, check, probe)
        spoofed = still_live and identity.is_unfiltered_device(conn, check["device_id"])
        stays = still_live and not spoofed and not _new_address_is_the_real_one(conn, check, probe)
        borrowed = BorrowedAddress(conn, check, probe)
        caught = stays and borrowed.is_caught()
        # A hold for another address may have replaced this one during the echoes.
        conn.execute(
            "DELETE FROM binding_move_checks WHERE mac_address = ? AND new_ipv4 = ?",
            (check["mac_address"], check["new_ipv4"]),
        )

        if spoofed:
            _quarantine(conn, check, now, _spoofing_message(conn, check))
        elif caught:
            _quarantine(conn, check, now, borrowed.message())
            borrowed.end_holders_binding(_iso(now))
        elif stays:
            _keep_binding(conn, check, now)
        else:
            log.info("held move for %s confirmed genuine: %s -> %s",
                     check["mac_address"], check["old_ipv4"], check["new_ipv4"])
            identity.record_binding(
                conn, check["mac_address"], check["new_ipv4"], source="active_scan", allow_held_move=True
            )
        resolved += 1
    return resolved


def _confirm_returned_owners(conn: sqlite3.Connection, nudge: Callable[[str], None]) -> None:
    """A quarantined address goes back to its own device once that is confirmed there. While it is
    quarantined the box sends it nothing, so the kernel would never check a device it only heard from."""
    for row in conn.execute(
        "SELECT q.ipv4_address FROM spoof_quarantine q JOIN device_bindings b "
        "ON b.ipv4_address = q.ipv4_address AND b.active = 1 AND b.mac_address != q.mac_address"
    ).fetchall():
        nudge(row["ipv4_address"])


def _record_old_address_if_confirmed(
    conn: sqlite3.Connection, check: sqlite3.Row, now: datetime, probe: AddressProbe
) -> None:
    if probe.confirmed_now(check["old_ipv4"], check["mac_address"]):
        conn.execute(
            "UPDATE device_bindings SET last_confirmed_at = ? "
            "WHERE mac_address = ? AND ipv4_address = ? AND active = 1",
            (_iso(now), check["mac_address"], check["old_ipv4"]),
        )


def _old_address_live(conn: sqlite3.Connection, check: sqlite3.Row, probe: AddressProbe) -> bool:
    old = conn.execute(
        "SELECT active, last_confirmed_at FROM device_bindings WHERE mac_address = ? AND ipv4_address = ?",
        (check["mac_address"], check["old_ipv4"]),
    ).fetchone()
    if old is None or not old["active"]:
        return False

    confirmed_after_nudge = (
        old["last_confirmed_at"] is not None
        and _parse(old["last_confirmed_at"]) >= _parse(check["nudged_at"])
    )
    return confirmed_after_nudge or probe.confirmed_now(check["old_ipv4"], check["mac_address"])


def _new_address_is_the_real_one(conn: sqlite3.Connection, check: sqlite3.Row, probe: AddressProbe) -> bool:
    # An echo shows some host has the address. If another device is bound
    # there, that host is probably it, so the echo says nothing about this MAC.
    held_by_another = conn.execute(
        "SELECT 1 FROM device_bindings WHERE ipv4_address = ? AND active = 1 AND mac_address != ?",
        (check["new_ipv4"], check["mac_address"]),
    ).fetchone()
    if held_by_another is not None:
        return False

    return probe.answers_echo(check["new_ipv4"]) and not probe.answers_echo(check["old_ipv4"])


class BorrowedAddress:
    """A held move's new address, while its device still uses the old one: is it another device's?"""

    def __init__(self, conn: sqlite3.Connection, check: sqlite3.Row, probe: AddressProbe) -> None:
        self._conn = conn
        self._check = check
        self._probe = probe
        self._holder = conn.execute(
            "SELECT b.mac_address, b.last_confirmed_at, d.label FROM device_bindings b "
            "LEFT JOIN devices d ON d.id = b.device_id "
            "WHERE b.ipv4_address = ? AND b.active = 1 AND b.mac_address != ?",
            (check["new_ipv4"], check["mac_address"]),
        ).fetchone()

    def is_caught(self) -> bool:
        if self._already_quarantined():
            return True

        return (
            self._holder is not None
            and not self._holder_is_back()
            and self._probe.still_known(self._check["new_ipv4"], self._check["mac_address"])
        )

    def message(self) -> str:
        borrower = _device_name(self._conn, self._check)
        owner = self._holder["label"] or self._holder["mac_address"] if self._holder is not None else "another device"

        return (
            f"{borrower} is using {self._check['new_ipv4']} as well as its own address "
            f"{self._check['old_ipv4']}. {self._check['new_ipv4']} belongs to {owner}, which isn't answering. "
            f"It has no internet until {owner} is back or you clear it on the Devices page."
        )

    def end_holders_binding(self, seen_at: str) -> None:
        identity.displace_holders(
            self._conn, self._check["mac_address"], self._check["new_ipv4"], source="active_scan", seen_at=seen_at
        )

    def _already_quarantined(self) -> bool:
        return self._conn.execute(
            "SELECT 1 FROM spoof_quarantine WHERE ipv4_address = ? AND mac_address = ?",
            (self._check["new_ipv4"], self._check["mac_address"]),
        ).fetchone() is not None

    def _holder_is_back(self) -> bool:
        confirmed_at = self._holder["last_confirmed_at"]

        return confirmed_at is not None and _parse(confirmed_at) > _parse(self._check["detected_at"])


def _keep_binding(conn: sqlite3.Connection, check: sqlite3.Row, now: datetime) -> None:
    log.info("kept %s at %s: %s answered ARP but is not in use",
             check["mac_address"], check["old_ipv4"], check["new_ipv4"])
    identity.record_network_event(
        conn, "move_dismissed",
        device_id=check["device_id"],
        mac_address=check["mac_address"],
        ipv4_address=check["old_ipv4"],
        source="active_scan",
        observed_at=_iso(now),
        payload={"new_ipv4_address": check["new_ipv4"]},
    )


def _device_name(conn: sqlite3.Connection, check: sqlite3.Row) -> str:
    row = conn.execute("SELECT label FROM devices WHERE id = ?", (check["device_id"],)).fetchone()
    return row["label"] if row is not None and row["label"] else check["mac_address"]


def _quarantine(conn: sqlite3.Connection, check: sqlite3.Row, now: datetime, message: str) -> None:
    """Records the event only for an address not quarantined yet: an ordinary device's is checked again
    for as long as it is in use."""
    stamp = _iso(now)
    known = conn.execute("SELECT 1 FROM spoof_quarantine WHERE ipv4_address = ?", (check["new_ipv4"],)).fetchone()
    conn.execute(
        "INSERT INTO spoof_quarantine (ipv4_address, mac_address, device_id, detected_at, last_seen_at) "
        "VALUES (?, ?, ?, ?, ?) ON CONFLICT(ipv4_address) DO UPDATE SET "
        "mac_address = excluded.mac_address, device_id = excluded.device_id, last_seen_at = excluded.last_seen_at",
        (check["new_ipv4"], check["mac_address"], check["device_id"], stamp, stamp),
    )
    if known is not None:
        return

    log.warning("quarantined %s: %s is using it while live at %s", check["new_ipv4"], check["mac_address"],
                check["old_ipv4"])
    system_events.log_event(conn, "mac_spoof", "error", message)


def _spoofing_message(conn: sqlite3.Connection, check: sqlite3.Row) -> str:
    label_row = conn.execute("SELECT label FROM devices WHERE id = ?", (check["device_id"],)).fetchone()
    name = f'"{label_row["label"]}" ' if label_row is not None and label_row["label"] else ""

    return (
        f"Possible MAC spoofing: device {name}({check['mac_address']}) is still answering at "
        f"{check['old_ipv4']}, and another machine is using the same MAC at {check['new_ipv4']}. "
        f"{check['new_ipv4']} is quarantined until you clear it on the Devices page."
    )


def run_loop(interval: float, on_error=None, on_success=None) -> PeriodicTask:
    """Runs check_once() on its own thread with its own DB connection,
    same shape as active_scan.run_loop()."""
    return PeriodicTask.with_connection(
        interval, lambda conn: check_once(conn),
        thread_name="move-verifier", on_error=on_error, on_success=on_success,
    )

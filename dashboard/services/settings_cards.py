"""The smaller Settings cards: the category catalog, the network, the household and outdated devices."""
from __future__ import annotations

import ipaddress
import os
import re
import zoneinfo
from http import HTTPStatus

import category_catalog_sync
import category_fetch
import db
import optigate_rewrite
import tunnel
from services import devices as devices_service
from services import health
from services.dns_apply import apply_note
from services.result import Notice, ServiceError, chain
from services.timefmt import iso_utc

# Kept in step with controller/network_sweep.DEFAULT_INTERVAL_MINUTES by
# hand: the dashboard image doesn't contain controller/.
DEFAULT_NETWORK_SWEEP_INTERVAL_MINUTES = 60
MIN_SWEEP_INTERVAL_MINUTES = 1
MAX_SWEEP_INTERVAL_MINUTES = 30 * 24 * 60
MIN_STALE_DAYS = 1
MAX_STALE_DAYS = 10 * 365
IPV4 = 4


class CatalogCard:
    """The category catalog: a refresh on demand and whether region-specific categories show."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def view(self) -> dict:
        last_synced = self._conn.execute("SELECT MAX(updated_at) AS t FROM category_catalog").fetchone()["t"]
        return {
            "show_region_specific_categories": db.get_setting(
                self._conn, "show_region_specific_categories", "0") == "1",
            "last_synced_at": iso_utc(last_synced),
        }

    def refresh(self) -> Notice:
        """A failure leaves the existing catalog (bundled seed or last good sync) untouched."""
        try:
            count = category_catalog_sync.sync_category_catalog(self._conn)
        except category_fetch.CategoryFetchError as exc:
            raise ServiceError("settings.catalog.unreachable", f"Couldn't reach the category catalog source: {exc}",
                               params={"detail": str(exc)}, status=HTTPStatus.BAD_GATEWAY) from None
        return Notice("settings.catalog.refreshed", f"Checked now -- catalog has {count} categories.",
                      {"count": count})

    def set_region_specific(self, on: bool) -> Notice:
        db.set_setting(self._conn, "show_region_specific_categories", "1" if on else "0")
        self._conn.commit()
        return Notice("settings.catalog.saved", "Saved.")


class LocalNetwork:
    """Canonical, space-separated IPv4 CIDRs (commas or spaces accepted; a bare IP becomes /32, a dotted
    netmask a prefix length). One bad token used to make every address "off-LAN" (internal #65), and forms
    nftables-manager's parser didn't accept silently installed nothing (internal #89). A network inside
    another adds nothing and is left out: nftables refuses overlapping entries in one set (internal #463)."""

    def __init__(self, raw: str) -> None:
        networks = []
        for token in re.split(r"[\s,]+", (raw or "").strip()):
            if not token:
                continue
            network = self._network(token)
            if network not in networks:
                networks.append(network)

        kept = [
            network for network in networks
            if not any(network != wider and network.subnet_of(wider) for wider in networks)
        ]
        self.value = " ".join(str(network) for network in kept)

    @staticmethod
    def _network(token: str):
        try:
            network = ipaddress.ip_network(token, strict=False)
        except ValueError:
            raise ServiceError("settings.network.bad_network",
                               f"{token!r} isn't a network address like 192.168.1.0/24. Nothing was saved.",
                               params={"token": token}, field="local_network") from None
        if network.version != IPV4:
            raise ServiceError("settings.network.ipv6",
                               f"{token!r} is IPv6; only IPv4 networks are supported here. Nothing was saved.",
                               params={"token": token}, field="local_network")
        return network


class NetworkCard:
    """The LAN, the discovery sweep, the ARP stall detector and SNAT."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def view(self) -> dict:
        conn = self._conn
        last_run_at = db.get_setting(conn, "network_sweep_last_run_at", "")
        return {
            "local_network": db.get_setting(conn, "local_network", ""),
            "network_sweep_enabled": db.get_setting(conn, "network_sweep_enabled", "1") == "1",
            "network_sweep_interval_minutes": int(db.get_setting(
                conn, "network_sweep_interval_minutes", str(DEFAULT_NETWORK_SWEEP_INTERVAL_MINUTES)) or 0),
            "arp_stall_detector_enabled": db.get_setting(conn, "arp_stall_detector_enabled", "1") == "1",
            "snat_enabled": db.get_setting(conn, "snat_enabled", "0") == "1",
            "sweep_status": {
                "last_run_at": iso_utc(last_run_at) if last_run_at else None,
                "host_count": int(db.get_setting(conn, "network_sweep_last_host_count", "0") or 0),
            },
            "interception_controller_is_up": health.interception_controller_is_up(conn),
        }

    def update(self, *, local_network: str | None = None, sweep_enabled: bool | None = None, interval_minutes=None,
               arp_stall_detector: bool | None = None, snat: bool | None = None) -> Notice:
        """What isn't given stays as it is: each setting has its own form, whose copy of the others may be
        old. One atomic save: either everything given saves or nothing does. The controller re-reads the
        sweep settings every tick, so no restart."""
        changes = {}
        if local_network is not None:
            changes["local_network"] = self._home_addresses(local_network)
        if interval_minutes is not None:
            changes["network_sweep_interval_minutes"] = str(self._interval(interval_minutes))
        switches = {"network_sweep_enabled": sweep_enabled, "arp_stall_detector_enabled": arp_stall_detector,
                    "snat_enabled": snat}
        changes.update({name: "1" if on else "0" for name, on in switches.items() if on is not None})

        with db.transaction(self._conn):
            for name, value in changes.items():
                db.set_setting(self._conn, name, value)
        return self._saved(changes)

    def _home_addresses(self, raw: str) -> str:
        value = LocalNetwork(raw).value
        # The tunnel range must stay disjoint from the LAN (internal #214): the proxy
        # helpers trust a tunnel address as a phone's own.
        tunnel_range = tunnel.overlaps_range(self._conn, value)
        if tunnel_range:
            raise ServiceError("settings.network.overlaps_tunnel",
                               f"That overlaps the away-from-home tunnel range {tunnel_range}. Nothing was saved.",
                               params={"range": tunnel_range}, field="local_network")
        return value

    def _saved(self, changes: dict) -> Notice:
        """Says what the changed settings now do."""
        if changes.get("local_network") == "":
            return Notice("settings.network.saved_no_lan",
                          "Saved. LAN restriction disabled -- access is now controlled only by each device's own "
                          "rules.")
        if not changes.keys() & {"network_sweep_enabled", "network_sweep_interval_minutes"}:
            return Notice("settings.network.saved_only", "Saved.")

        now = self.view()
        if not now["network_sweep_enabled"]:
            return Notice("settings.network.saved_sweep_off", "Saved. Network discovery sweep is now off.")
        interval = now["network_sweep_interval_minutes"]
        return Notice("settings.network.saved", f"Saved. Sweeping every {interval} minute(s).", {"count": interval})

    def run_sweep(self) -> Notice:
        """Writes a timestamp controller/network_sweep.py's loop consumes within ~30 s (the dashboard can't
        call the controller directly). Queued either way; the message says plainly when nothing is running
        to act on it."""
        db.set_setting(self._conn, "network_sweep_run_now_requested_at", db.now_iso())
        self._conn.commit()
        if not health.interception_controller_is_up(self._conn):
            return Notice(
                "settings.sweep.queued_not_running",
                "Queued, but the interception profile isn't running right now, so nothing will act on it yet -- "
                "start it first (docker compose --profile interception up -d). This request will still run the "
                "moment it comes up.",
                level="warning",
            )
        return Notice("settings.sweep.requested", "Requested -- will run within about 30 seconds.")

    @staticmethod
    def _interval(raw) -> int:
        try:
            interval = int(str(raw).strip())
            if not MIN_SWEEP_INTERVAL_MINUTES <= interval <= MAX_SWEEP_INTERVAL_MINUTES:
                raise ValueError
        except (TypeError, ValueError):
            raise ServiceError("settings.network.bad_interval",
                               f"Interval must be a whole number of minutes, {MIN_SWEEP_INTERVAL_MINUTES} to "
                               f"{MAX_SWEEP_INTERVAL_MINUTES}.",
                               field="network_sweep_interval_minutes") from None
        return interval


class HouseholdCard:
    """The household time zone and the troubleshooting hostname."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def view(self) -> dict:
        zone_raw = db.get_setting(self._conn, "household_time_zone", "")
        return {
            "household_time_zone": zone_raw or "UTC",
            "household_time_zone_unset": not zone_raw,
            "optigate_hostname_prefix": db.get_setting(self._conn, "optigate_hostname_prefix",
                                                       db.DEFAULT_OPTIGATE_HOSTNAME_PREFIX),
        }

    def update(self, *, time_zone: str | None = None, prefix: str | None = None) -> Notice:
        """What isn't given stays as it is, an unset time zone too: storing the "UTC" shown for it would
        stop the browser's zone ever being offered (internal #463). The hostname reaches devices with the
        controller's next DNS policy, which needs DASHBOARD_URL for its address."""
        if time_zone is not None:
            time_zone = time_zone.strip()
        if time_zone is not None and time_zone not in zoneinfo.available_timezones():
            raise ServiceError("settings.household.bad_zone", "That doesn't look like a real time zone.",
                               field="household_time_zone")
        if prefix is not None:
            prefix = prefix.strip().lower() or db.DEFAULT_OPTIGATE_HOSTNAME_PREFIX
        if prefix is not None and not db.OPTIGATE_PREFIX_RE.fullmatch(prefix):
            raise ServiceError(
                "settings.household.bad_prefix",
                "Invalid address -- letters, numbers, and hyphens only (no dots; the .home suffix is fixed and "
                "can't be changed).",
                field="optigate_hostname_prefix",
            )

        old_host = db.optigate_hostname(self._conn)
        with db.transaction(self._conn):
            if time_zone is not None:
                db.set_setting(self._conn, "household_time_zone", time_zone)
            if prefix is not None:
                db.set_setting(self._conn, "optigate_hostname_prefix", prefix)
        if prefix is None:
            return chain(Notice("settings.household.saved_zone", "Saved."), [apply_note(self._conn)])

        host = f"{prefix}.home"
        if not optigate_rewrite.parse_block_page_ip(os.environ.get("DASHBOARD_URL")):
            problem = "DASHBOARD_URL isn't set to a plain IP address (see the hint below)"
            return Notice("settings.household.saved_pending",
                          f"Saved -- {host} will take effect once you fix this: {problem}.",
                          {"host": host, "problem": problem}, level="error")
        if host != old_host:
            # Squid reads the block page's address when the proxy starts
            # (proxy/entrypoint.sh, internal #209).
            saved = Notice("settings.household.saved_renamed",
                           f"Saved -- {host} follows with the next DNS policy. Restart the proxy container so its "
                           "block page uses the new address.", {"host": host})
        else:
            saved = Notice("settings.household.saved_live", f"Saved -- {host} follows with the next DNS policy.",
                           {"host": host})
        return chain(saved, [apply_note(self._conn)])


class StaleDevicesCard:
    """Devices not seen on the network for a chosen number of days, reviewed and then removed."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def view(self) -> dict:
        stale_days = self._days()
        stale = devices_service.stale_devices(self._conn, stale_days) if stale_days else []
        return {
            "device_stale_days": stale_days,
            "stale_devices": [
                {"id": d["id"], "mac_address": d["mac_address"], "label": d["label"],
                 "assignment": self._assignment(d), "network_last_seen": iso_utc(d["network_last_seen"])}
                for d in stale
            ],
        }

    def set_days(self, raw) -> Notice:
        value = "" if raw is None else str(raw).strip()
        if not value:
            db.set_setting(self._conn, "device_stale_days", "")
            self._conn.commit()
            return Notice("settings.stale.off", "Saved. Outdated-device cleanup is now off.")
        try:
            days = int(value)
            if not MIN_STALE_DAYS <= days <= MAX_STALE_DAYS:
                raise ValueError
        except ValueError:
            raise ServiceError("settings.stale.invalid",
                               f"Enter a whole number of days ({MIN_STALE_DAYS} to {MAX_STALE_DAYS}).",
                               field="device_stale_days") from None
        db.set_setting(self._conn, "device_stale_days", str(days))
        self._conn.commit()
        return Notice("settings.stale.saved", "Saved.")

    def cleanup(self) -> Notice:
        """Deletes exactly what the review table shows (same query)."""
        days = self._days()
        if not days:
            raise ServiceError("settings.stale.no_threshold", "Set a threshold first.")
        with db.transaction(self._conn):
            # Read inside the write, so a phone enrolled at the same moment isn't deleted.
            stale = devices_service.stale_devices(self._conn, days)
            if not stale:
                return Notice("settings.stale.nothing", "Nothing to clean up.")
            placeholders = ",".join("?" * len(stale))
            self._conn.execute(f"DELETE FROM devices WHERE id IN ({placeholders})", tuple(d["id"] for d in stale))
        n = len(stale)
        return Notice("settings.stale.cleaned", f"Removed {n} device{'s' if n != 1 else ''}.", {"count": n})

    def _days(self) -> int | None:
        """The saved number of days, None while off. An older version took any number."""
        saved = db.get_setting(self._conn, "device_stale_days", "")
        return min(int(saved), MAX_STALE_DAYS) if saved else None

    @staticmethod
    def _assignment(d) -> dict:
        if d["ignored"]:
            return {"kind": "ignored"}
        if d["display_name"]:
            return {"kind": "user", "id": d["user_id"], "label": d["display_name"]}
        if d["group_name"]:
            return {"kind": "group", "id": d["group_id"], "label": d["group_name"]}
        return {"kind": "none"}

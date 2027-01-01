"""Protection away from home (internal #214, the internal design notes): the
household setup, the parents' alerts, and each device's tunnel, shown on
Integrations > Away from home and on the device's page.

A device's configuration carries its private key. It is made here, shown
once as a QR code and never stored: only the public key is kept.
"""
from __future__ import annotations

import sqlite3

import db
import stored_secrets
import system_events
import tunnel
from ddns import TOKEN_SETTING as DDNS_TOKEN_SETTING, DdnsSettings, DdnsStatus
from home_address_status import HomeAddressStatus, address_of
from household_origins import HouseholdOrigins
from phone_protection import protection
from ntfy_sender import DEFAULT_SERVER, SERVER_SETTING, TOKEN_SETTING, TOPIC_SETTING, NtfyError, NtfySender
from services.app_approvals import AppApprovals
from services.managed_app import AppReleases
from services.screen_limits import ScreenLimits
from services.screen_time import ScreenTime
from services.managed_devices import ManagedDevices
from services.result import Notice, ServiceError
from services.tunnel_config import TunnelConfig, TunnelEndpoint
from tunnel_key import BoxKey, KeyPair

EVENT_SOURCE = "away-from-home"

TEST_MESSAGE = "OptiGate: this is a test alert."


def _refused(exc: tunnel.TunnelError, field: str | None = None) -> ServiceError:
    return ServiceError(f"away.{exc.code}", str(exc), field=field)


class AwaySetup:
    """The household switch, where phones reach the box, the tunnel range
    and the "not seen" time."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def view(self) -> dict:
        return {
            "enabled": tunnel.enabled(self._conn),
            "endpoint": tunnel.endpoint(self._conn) or "",
            "range": db.get_setting(self._conn, tunnel.RANGE_SETTING) or tunnel.DEFAULT_RANGE,
            "not_seen_minutes": tunnel.not_seen_minutes(self._conn),
            "asleep_minutes": tunnel.asleep_minutes(self._conn),
            "default_port": tunnel.DEFAULT_PORT,
            "key_unreadable": BoxKey(self._conn).unreadable(),
        }

    def new_key(self) -> Notice:
        """The way on when the box's key can't be opened and no backup has it. Every phone was set up with the
        old one, so a key that works is never replaced."""
        key = BoxKey(self._conn)
        with db.transaction(self._conn):
            if not key.unreadable():
                raise ServiceError("away.key_works", "The box's key works, so it stays.", status=409)
            key.store(KeyPair())
            system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                    "A parent made a new key for the box. Each phone protected away from home needs "
                                    "to be set up again.")

        return Notice("away.key_made", "The box has a new key. Set up each phone protected away from home again.")

    def update(self, *, enabled: bool, endpoint: str, tunnel_range: str, not_seen_minutes: int,
               asleep_minutes: int | None = None) -> Notice:
        """All or nothing. While any device has a tunnel or any admin phone
        exists, the range can't change and the endpoint can't be cleared:
        each phone's configuration holds its address and the endpoint
        (`tunnel-manager` leaves out a phone outside the range). A new
        endpoint is saved, with a notice of which phones need a new QR
        code. Checked inside the write, so a phone added at the same time
        can't slip in between."""
        try:
            endpoint_value = tunnel.parse_endpoint(endpoint) if endpoint.strip() else ""
        except tunnel.TunnelError as exc:
            raise _refused(exc, "endpoint") from None
        try:
            range_value = tunnel.parse_range(tunnel_range, db.get_setting(self._conn, "local_network") or "")
        except tunnel.TunnelError as exc:
            raise _refused(exc, "range") from None

        with db.transaction(self._conn):
            if not enabled and tunnel.enabled(self._conn) and ManagedDevices(self._conn).manages_any():
                raise ServiceError("away.phones_managed",
                                   "The OptiGate app manages phones, and with Away from home off they have no "
                                   "internet, at home too. Remove management on each phone's page first.", status=409)
            stored_endpoint = tunnel.endpoint(self._conn) or ""
            if endpoint_value != stored_endpoint:
                HomeAddressStatus.check_again(self._conn)
            if tunnel.has_phones(self._conn):
                stored_range = db.get_setting(self._conn, tunnel.RANGE_SETTING) or tunnel.DEFAULT_RANGE
                if range_value != stored_range:
                    raise ServiceError("away.range_in_use",
                                       "Turn off protection on every device and remove each of your own "
                                       "phones before changing the tunnel range.",
                                       field="range")
                if not endpoint_value:
                    raise ServiceError("away.endpoint_in_use",
                                       "Phones use this address. Turn off protection on every device and "
                                       "remove each of your own phones before clearing it.", field="endpoint")
                moved = endpoint_value != stored_endpoint
            else:
                moved = False
            db.set_setting(self._conn, tunnel.ENABLED_SETTING, "1" if enabled else "0")
            db.set_setting(self._conn, tunnel.ENDPOINT_SETTING, endpoint_value)
            db.set_setting(self._conn, tunnel.RANGE_SETTING, range_value)
            db.set_setting(self._conn, tunnel.NOT_SEEN_SETTING, str(not_seen_minutes))
            if asleep_minutes is not None:
                db.set_setting(self._conn, tunnel.ASLEEP_SETTING, str(asleep_minutes))

        if moved:
            return Notice("away.setup_saved_new_qr", "Saved. Phones with the OptiGate app pick up the new address "
                                                     "at their next check-in. Make a new QR code for each VPN-only "
                                                     "device on its device page, and for each of your own "
                                                     "phones under Integrations > Away from home.")
        return Notice("away.setup_saved", "Saved.")


class ParentAlerts:
    """Where the parents' push alerts go (common/ntfy_sender.py). The topic
    and token are never sent back: the page only learns whether each is set."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def view(self) -> dict:
        return {
            "server": db.get_setting(self._conn, SERVER_SETTING) or DEFAULT_SERVER,
            "topic_set": bool(stored_secrets.get_secret(self._conn, TOPIC_SETTING)),
            "token_set": bool(stored_secrets.get_secret(self._conn, TOKEN_SETTING)),
        }

    def update(self, *, server: str, topic: str | None, token: str | None) -> Notice:
        """`topic` and `token`: None keeps the stored value, "" clears it."""
        server = server.strip().rstrip("/") or DEFAULT_SERVER
        if not NtfySender.valid_server(server):
            raise ServiceError("away.bad_server", "The server must be an address like https://ntfy.sh.", field="server")
        if topic and not NtfySender.valid_topic(topic.strip()):
            raise ServiceError("away.bad_topic", "A topic is 1 to 64 letters, digits, - or _.", field="topic")

        with db.transaction(self._conn):
            db.set_setting(self._conn, SERVER_SETTING, server)
            if topic is not None:
                stored_secrets.set_secret(self._conn, TOPIC_SETTING, topic.strip())
            if token is not None:
                stored_secrets.set_secret(self._conn, TOKEN_SETTING, token.strip())

        return Notice("away.alerts_saved", "Saved.")

    def test(self) -> Notice:
        try:
            NtfySender.from_settings(self._conn).send(TEST_MESSAGE, HouseholdOrigins.for_household(self._conn).away_from_home)
        except NtfyError as exc:
            raise ServiceError("away.test_failed", f"The test alert wasn't delivered: {exc}.",
                               params={"reason": str(exc)}, status=502) from None

        return Notice("away.test_sent", "Test alert sent. Check the ntfy app on your phone.")


class DynamicDns:
    """The deSEC token that keeps the endpoint's name up to date
    (common/ddns.py), what the last check found, and whether the box keeps
    the endpoint right at all (`upkeep`). The token is never sent back."""

    KEPT = "kept"
    NOT_KEPT = "not_kept"
    WAITING = "waiting"
    FAILED = "failed"

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def view(self) -> dict:
        settings = DdnsSettings(self._conn)
        status = DdnsStatus.load(self._conn)
        name = settings.host_name() or ""
        if status.name != name:
            status = DdnsStatus()
        token_set = bool(settings.token())

        return {
            "token_set": token_set,
            "name": name,
            "address": status.address,
            "updated_at": status.updated_at,
            "checked_at": status.checked_at,
            "error": status.error,
            "upkeep": self._of_name(token_set, status) if name else self._of_address(),
        }

    def _of_name(self, token_set: bool, status: DdnsStatus) -> str:
        if not token_set or not tunnel.enabled(self._conn):
            return self.NOT_KEPT
        if status.error:
            return self.FAILED

        return self.KEPT if status.checked_at else self.WAITING

    def _of_address(self) -> str | None:
        """An address is followed once the box has seen it to be the
        home's own (controller/home_address.py). None without an endpoint."""
        address = address_of(tunnel.endpoint(self._conn))
        if address is None:
            return None
        if not tunnel.enabled(self._conn):
            return self.NOT_KEPT

        status = HomeAddressStatus.load(self._conn)
        if status.own == address:
            return self.KEPT

        return self.NOT_KEPT if status.checked_at else self.WAITING

    def update(self, *, token: str) -> Notice:
        """"" clears the token and stops the updates."""
        token = token.strip()
        if token and not DdnsSettings.valid_token(token):
            raise ServiceError("away.bad_ddns_token", "That doesn't look like a deSEC token.", field="token")

        with db.transaction(self._conn):
            stored_secrets.set_secret(self._conn, DDNS_TOKEN_SETTING, token)
            DdnsStatus.forget(self._conn)

        return Notice("away.ddns_saved", "Saved. The address is checked within a minute.")


class ProtectedDevices:
    """Each tunnel peer's status, for Integrations > Away from home and the device page."""

    _SELECT = (
        "SELECT p.device_id, p.address, p.status, p.status_changed_at, p.last_handshake_at, p.last_endpoint, "
        "p.alerted_at, p.acknowledged_at, d.label, d.mac_address, m.heartbeat "
        "FROM tunnel_peers p JOIN devices d ON d.id = p.device_id "
        "LEFT JOIN managed_devices m ON m.device_id = d.id "
    )

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def rows(self) -> list[dict]:
        rows = self._conn.execute(self._SELECT + "ORDER BY COALESCE(d.label, d.mac_address) COLLATE NOCASE")
        return [self._json(row) for row in rows]

    def for_device(self, device_id: int) -> dict:
        row = self._conn.execute(self._SELECT + "WHERE p.device_id = ?", (device_id,)).fetchone()
        return {
            "enabled": tunnel.enabled(self._conn),
            "peer": self._json(row) if row else None,
            "managed": self._managed(device_id),
            # The setup kit holds the app, so there is none to download until one is uploaded.
            "app_ready": AppReleases(self._conn).offer() is not None,
        }

    def _managed(self, device_id: int) -> dict | None:
        managed = ManagedDevices(self._conn).view(device_id)
        if managed is not None:
            managed["apps"] = AppApprovals(self._conn).view(device_id)
            managed["bedtime"] = ScreenTime(self._conn).bedtime_view(device_id)
            managed["limits"] = ScreenLimits(self._conn).view(device_id)

        return managed

    def _json(self, row) -> dict:
        return {
            "device_id": row["device_id"],
            "label": row["label"],
            "mac_address": row["mac_address"],
            "address": row["address"],
            "status": row["status"],
            "status_changed_at": row["status_changed_at"],
            "last_handshake_at": row["last_handshake_at"],
            "at_home": tunnel.at_home(self._conn, row["last_endpoint"]),
            "alerted_at": row["alerted_at"],
            # What its app last reported; None for one without the app.
            "protection": protection(row["heartbeat"]),
            "acknowledged_at": row["acknowledged_at"],
        }

    def acknowledge(self, device_id: int) -> Notice:
        if not tunnel.acknowledge(self._conn, device_id):
            raise ServiceError("away.not_not_seen", "Only a device that is Not seen can be acknowledged.",
                               status=409)
        return Notice("away.acknowledged", "Acknowledged. It shows in the banner again only after it "
                                           "connects and then goes missing again.")


_ENDPOINT = TunnelEndpoint(
    off_code="away.off", off_message="Turn on protection away from home under Integrations > Away from home first.",
    no_endpoint_code="away.no_endpoint",
    no_endpoint_message="Set the public address phones use under Integrations > Away from home first.",
)


class DeviceTunnel:
    """Turning protection on or off for one device, and replacing its key.
    The caller has checked the device exists."""

    def __init__(self, conn: sqlite3.Connection, device_id: int) -> None:
        self._conn = conn
        self._device_id = device_id

    def turn_on(self) -> dict:
        keys = KeyPair()
        endpoint = self._endpoint()
        try:
            address = tunnel.create_peer(self._conn, self._device_id, keys.public_key)
        except tunnel.TunnelError as exc:
            raise _refused(exc) from None
        return self._issue(keys, address, endpoint)

    def new_qr(self) -> dict:
        self._refuse_managed()
        keys = KeyPair()
        endpoint = self._endpoint()
        try:
            address = tunnel.replace_key(self._conn, self._device_id, keys.public_key)
        except tunnel.TunnelError as exc:
            raise _refused(exc) from None
        return self._issue(keys, address, endpoint)

    def turn_off(self) -> Notice:
        self._refuse_managed()
        if not tunnel.delete_peer(self._conn, self._device_id):
            raise ServiceError("away.no_peer", "This device isn't protected away from home.", status=404)
        return Notice("away.turned_off", "Protection away from home is off for this device. "
                                         "Remove the VPN from the phone, or it has no internet.")

    def _refuse_managed(self) -> None:
        """The OptiGate app holds a managed phone's tunnel key: a new key
        or no peer would leave it with no internet and no way to reach the
        box, so management is removed first."""
        if ManagedDevices(self._conn).manages(self._device_id):
            raise ServiceError("away.managed", "The OptiGate app manages this phone. Remove management first.",
                               status=409)

    def _endpoint(self) -> str:
        return _ENDPOINT.require(self._conn)

    def _issue(self, keys: KeyPair, address: str, endpoint: str) -> dict:
        # ::/0 sends IPv6 into the tunnel, where the box drops it.
        config = TunnelConfig.issue(
            self._conn, keys, address, endpoint, allowed_ips="0.0.0.0/0, ::/0",
            resolver=str(tunnel.box_address(tunnel.configured_range(self._conn))),
            keepalive_seconds=tunnel.PEER_KEEPALIVE_SECONDS,
        )
        return {"address": address, "config": config.text(), "qr": config.qr_data_uri()}

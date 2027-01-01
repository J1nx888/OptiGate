"""Admin phones (internal #247, the internal design notes): the card
on Integrations > Away from home that lets the admin's phone manage
OptiGate over the away-from-home tunnel, at home and away.

A phone's configuration carries its private key. It is made here, shown
once as a QR code and never stored: only the public key is kept. The
configuration sends only the dashboard's address into the tunnel, with
no DNS and no keepalive, so the rest of the phone's traffic never uses
it and the VPN can stay on.

That address is the box's home address (DASHBOARD_URL's host), the one
every device on the home network uses, so the admin has one address for
the dashboard on every device, at home and away (owner, 2026-11-08).
tunnel-manager accepts the dashboard's port there for admin phones only.
"""
from __future__ import annotations

import ipaddress
import os
import sqlite3

import db
import tunnel
from ntfy_sender import NtfySender
from optigate_rewrite import parse_block_page_ip
from services.remote_admin import ENABLED_SETTING
from services.result import Notice, ServiceError
from services.tunnel_config import TunnelConfig, TunnelEndpoint
from tunnel_key import KeyPair

# dashboard-tls listens here (docker-compose.yml). Loopback can't be
# reached from the tunnel; 0.0.0.0 or one LAN address can (tunnel-manager
# forwards the phone's connection to that address).
DASHBOARD_BIND_ENV = "DASHBOARD_BIND"
DASHBOARD_PORT = 8787


def dashboard_reachable(bind: str | None = None) -> bool:
    """Whether dashboard-tls listens somewhere the tunnel can reach."""
    raw = (os.environ.get(DASHBOARD_BIND_ENV, "127.0.0.1") if bind is None else bind).strip()
    if raw in ("", "localhost"):
        return False
    try:
        address = ipaddress.ip_address(raw)
    except ValueError:
        return False
    return address.version == 4 and not address.is_loopback


def dashboard_address(network: ipaddress.IPv4Network, dashboard_url: str | None = None) -> str:
    """Where admin phones open the dashboard: DASHBOARD_URL's IPv4 host,
    the box's home address, as tunnel-manager's blockPageAddress reads it;
    the box's tunnel address when DASHBOARD_URL has none (then the phone
    needs its own bookmark)."""
    url = os.environ.get("DASHBOARD_URL", "") if dashboard_url is None else dashboard_url
    home = parse_block_page_ip(url)
    if home and not ipaddress.IPv4Address(home).is_loopback:
        return home
    return str(tunnel.box_address(network))


_ENDPOINT = TunnelEndpoint(
    off_code="admin_phones.away_off", off_message="Turn on Away from home first.",
    no_endpoint_code="admin_phones.no_endpoint", no_endpoint_message="Set the public address phones use first.",
)


def _refused(exc: tunnel.TunnelError) -> ServiceError:
    status = 404 if exc.code == "no_admin_peer" else 400
    return ServiceError(f"admin_phones.{exc.code}", str(exc), status=status)


class AdminPhones:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    # ---- the card ----

    def view(self) -> dict:
        network = tunnel.configured_range(self._conn)
        home = tunnel.HomeNetwork.load(self._conn)
        rows = self._conn.execute(
            "SELECT id, name, address, created_at, last_handshake_at, last_endpoint, last_sign_in_at "
            "FROM admin_peers ORDER BY name COLLATE NOCASE, id"
        )
        return {
            "enabled": db.get_setting(self._conn, ENABLED_SETTING, "0") == "1",
            "ready": self._ready(),
            "address": f"https://{dashboard_address(network)}:{DASHBOARD_PORT}" if network else None,
            "phones": [{
                "id": row["id"],
                "name": row["name"],
                "address": row["address"],
                "created_at": row["created_at"],
                "last_handshake_at": row["last_handshake_at"],
                "at_home": home.contains(row["last_endpoint"]),
                "last_sign_in_at": row["last_sign_in_at"],
            } for row in rows],
        }

    def _ready(self) -> dict:
        return {
            "away_on": tunnel.enabled(self._conn),
            "endpoint_set": bool(tunnel.endpoint(self._conn)),
            "alerts_set": NtfySender.from_settings(self._conn).configured(),
            "dashboard_reachable": dashboard_reachable(),
        }

    # ---- the switch ----

    def turn_on(self) -> Notice:
        """At home only (webapi/remote_policy.py). Each check is one the
        design needs: no tunnel, no way in; no alerts, a sign-in from a
        stolen phone would go unnoticed."""
        ready = self._ready()
        if not ready["away_on"]:
            raise ServiceError("admin_phones.away_off", "Turn on Away from home first.")
        if not ready["endpoint_set"]:
            raise ServiceError("admin_phones.no_endpoint", "Set the public address phones use first.")
        if not ready["alerts_set"]:
            raise ServiceError("admin_phones.no_alerts",
                               "Set up alerts first, so you hear about every use from away from home.")
        if not ready["dashboard_reachable"]:
            raise ServiceError(
                "admin_phones.dashboard_unreachable",
                "The dashboard listens only on this box (DASHBOARD_BIND). Run setup.sh again and let the home "
                "network reach it, then try again.")
        db.set_setting(self._conn, ENABLED_SETTING, "1")
        return Notice("admin_phones.turned_on", "Your own phones can manage OptiGate from away from home.")

    def turn_off(self) -> Notice:
        """Works from away too: it is how a lost phone is cut off. Every
        phone's sessions end; the phones stay, ready for next time."""
        with db.transaction(self._conn):
            db.set_setting(self._conn, ENABLED_SETTING, "0")
            ended = self._conn.execute("DELETE FROM admin_sessions WHERE admin_peer_id IS NOT NULL").rowcount
        return Notice("admin_phones.turned_off", "Your own phones can't manage OptiGate from away from home any more. Each was signed out.", {"count": ended})

    # ---- phones ----

    def add(self, name: str) -> dict:
        name = _clean_name(name)
        endpoint = self._endpoint()
        keys = KeyPair()
        try:
            peer_id, address = tunnel.create_admin_peer(self._conn, name, keys.public_key)
        except tunnel.TunnelError as exc:
            raise _refused(exc) from None
        return {"id": peer_id, **self._issue(keys, address, endpoint)}

    def new_qr(self, peer_id: int) -> dict:
        self._get(peer_id)
        endpoint = self._endpoint()
        keys = KeyPair()
        try:
            address = tunnel.replace_admin_key(self._conn, peer_id, keys.public_key)
        except tunnel.TunnelError as exc:
            raise _refused(exc) from None
        return {"id": peer_id, **self._issue(keys, address, endpoint)}

    def remove(self, peer_id: int) -> Notice:
        name = self._get(peer_id)["name"]
        tunnel.delete_admin_peer(self._conn, peer_id)
        return Notice("admin_phones.removed", f"Removed {name}. It can't reach OptiGate any more.", {"name": name})

    def remove_all(self) -> Notice:
        n = tunnel.delete_all_admin_peers(self._conn)
        return Notice("admin_phones.removed_all", f"Removed {n} of your own phones.", {"count": n})

    def _get(self, peer_id: int):
        row = self._conn.execute("SELECT id, name FROM admin_peers WHERE id = ?", (peer_id,)).fetchone()
        if row is None:
            raise ServiceError("admin_phones.no_admin_peer", "That phone is no longer here.", status=404)
        return row

    def _endpoint(self) -> str:
        return _ENDPOINT.require(self._conn)

    def _issue(self, keys: KeyPair, address: str, endpoint: str) -> dict:
        dashboard = dashboard_address(tunnel.configured_range(self._conn))
        # Only the dashboard's address: nothing else of the phone's goes
        # into the tunnel, and the box accepts nothing else. No DNS and
        # no keepalive, so the VPN can stay on.
        config = TunnelConfig.issue(self._conn, keys, address, endpoint, allowed_ips=f"{dashboard}/32")
        return {
            "address": address,
            "dashboard": f"https://{dashboard}:{DASHBOARD_PORT}",
            "config": config.text(),
            "qr": config.qr_data_uri(),
        }


def _clean_name(raw: str) -> str:
    name = " ".join((raw or "").split())
    if not name:
        raise ServiceError("admin_phones.name_required", "Give the phone a name.", field="name")
    if len(name) > tunnel.ADMIN_NAME_MAX or not name.isprintable():
        raise ServiceError("admin_phones.bad_name",
                           f"Use up to {tunnel.ADMIN_NAME_MAX} ordinary characters.", field="name")
    return name


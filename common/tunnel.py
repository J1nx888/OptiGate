#!/usr/bin/env python3
"""Tunnel peers: protection away from home (internal #214,
the internal design notes).

A protected phone or tablet away from home reaches the box through a
VPN tunnel, with one fixed address inside the tunnel range per device.
Those addresses live in `tunnel_peers`, never in `device_bindings`: every
LAN reader (arp-worker, desired_state, the move verifier, discovery)
treats an active binding as a LAN device, and a tunnel peer has no MAC.

Only the readers that need a tunnel address ask here:
- device_identity.resolve_device(): an address inside the range resolves
  from `tunnel_peers` and nowhere else;
- matching.ip_in_configured_lan(..., tunnel=True): the proxy helpers
  accept the range;
- dns_rules.EligibleDevices: one row per peer;
- the dashboard's name checks (services/dns_explain.py), for a phone that
  holds no address at home.

The feature is off until the household setting `tunnel_enabled` is '1';
while it is off, nothing here changes any reader. Accepting the range is
safe only because the tunnel's own nft table drops any packet with a
tunnel source that didn't arrive on the tunnel interface, and the VPN
accepts from each peer only its own /32.

Stdlib only: it is copied into the proxy image, which has no pip.
"""
from __future__ import annotations

import base64
import binascii
import ipaddress
import json
import re
import sqlite3

import db
import plain_number
from policy_class import PolicyClass, classify_device

ENABLED_SETTING = "tunnel_enabled"
RANGE_SETTING = "tunnel_range"
DEFAULT_RANGE = "10.214.0.0/24"
# How long a peer goes without a handshake before it is Not seen and the
# parents are alerted; tuned during the soak.
NOT_SEEN_SETTING = "tunnel_not_seen_minutes"
DEFAULT_NOT_SEEN_MINUTES = 15
MIN_NOT_SEEN_MINUTES = 5
MAX_NOT_SEEN_MINUTES = 24 * 60
# How long a peer whose last check-in came from home may stay quiet before
# it is Not seen: a phone asleep at home goes quiet for longer than the
# "not seen" time, and the box filters it there anyway.
ASLEEP_SETTING = "tunnel_asleep_minutes"
DEFAULT_ASLEEP_MINUTES = 60
MIN_ASLEEP_MINUTES = 15
MAX_ASLEEP_MINUTES = 24 * 60
# Where phones reach the box: the home connection's public name and the
# router's forwarded UDP port, as host:port.
ENDPOINT_SETTING = "tunnel_endpoint"
# The controller's DDNS status (common/ddns.py, JSON with the name and the
# address it found). Defined here because ddns imports this module.
DDNS_STATUS_SETTING = "ddns_status"
DEFAULT_PORT = 51820
# What every phone's configuration sets: a packet size that fits inside a
# mobile network's, and a keepalive that holds a carrier's NAT open.
PEER_MTU = 1420
PEER_KEEPALIVE_SECONDS = 25
_MAX_PORT = 65535
_MAX_HOSTNAME = 253
_HOST_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")

# Docker's default address pool for bridge networks; compose declares no
# subnets of its own, so the stack's networks come from here.
_DOCKER_POOL = ipaddress.ip_network("172.16.0.0/12")
# Big enough for a household, small enough that a typo can't claim a
# whole private block.
_MIN_PREFIX = 16
_MAX_PREFIX = 29
# Go's netip.Addr.IsPrivate for IPv4 (RFC 1918). Python's is_private also
# takes ranges such as 198.18.0.0/15, which tunnel-manager refuses.
_PRIVATE_RANGES = tuple(ipaddress.IPv4Network(cidr) for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


class TunnelError(ValueError):
    """A tunnel setting or peer the box refuses. `code` names the reason
    for the dashboard's message."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def enabled(conn: sqlite3.Connection) -> bool:
    return db.get_setting(conn, ENABLED_SETTING, "0") == "1"


def configured_range(conn: sqlite3.Connection) -> ipaddress.IPv4Network | None:
    """The tunnel range while the feature is on, or None. A stored value
    tunnel-manager would refuse counts as off here too: nothing is
    accepted from it."""
    if not enabled(conn):
        return None
    try:
        return _range_network(db.get_setting(conn, RANGE_SETTING) or DEFAULT_RANGE)
    except TunnelError:
        return None


def in_range(conn: sqlite3.Connection, ip_str: str) -> bool:
    network = configured_range(conn)
    if network is None:
        return False
    try:
        return ipaddress.ip_address(ip_str) in network
    except ValueError:
        return False


def _minutes(conn: sqlite3.Connection, setting: str, default: int, minimum: int, maximum: int) -> int:
    """A minutes setting. A stored value that doesn't parse or is out of
    bounds reads as the default."""
    try:
        minutes = int(db.get_setting(conn, setting) or default)
    except ValueError:
        return default
    return minutes if minimum <= minutes <= maximum else default


def not_seen_minutes(conn: sqlite3.Connection) -> int:
    """The "not seen" time."""
    return _minutes(conn, NOT_SEEN_SETTING, DEFAULT_NOT_SEEN_MINUTES, MIN_NOT_SEEN_MINUTES, MAX_NOT_SEEN_MINUTES)


def asleep_minutes(conn: sqlite3.Connection) -> int:
    """How long a peer last seen at home may stay quiet without an alert."""
    return _minutes(conn, ASLEEP_SETTING, DEFAULT_ASLEEP_MINUTES, MIN_ASLEEP_MINUTES, MAX_ASLEEP_MINUTES)


def not_seen_devices(conn: sqlite3.Connection) -> list[dict]:
    """The devices whose peers are Not seen (controller/tunnel_status.py's
    NOT_SEEN) and not acknowledged, `{device_id, label}` by name, for the
    dashboard's banner: the parents' ntfy alert names none. Empty while the
    feature is off."""
    if not enabled(conn):
        return []
    rows = conn.execute(
        "SELECT p.device_id, COALESCE(d.label, d.mac_address) AS label FROM tunnel_peers p "
        "JOIN devices d ON d.id = p.device_id "
        "WHERE p.status = 'not_seen' AND p.acknowledged_at IS NULL ORDER BY label COLLATE NOCASE"
    )
    return [{"device_id": row["device_id"], "label": row["label"]} for row in rows]


def endpoint(conn: sqlite3.Connection) -> str | None:
    return db.get_setting(conn, ENDPOINT_SETTING) or None


def parse_endpoint(raw: str) -> str:
    """The canonical host:port, or TunnelError. The host is a public name
    or an IPv4 address; the port defaults to DEFAULT_PORT."""
    text = (raw or "").strip().lower()
    host, _, port_text = text.rpartition(":") if ":" in text else (text, "", str(DEFAULT_PORT))
    port = plain_number.parse(port_text)
    if port is None or not 1 <= port <= _MAX_PORT:
        raise TunnelError("bad_port", f"The port must be a number from 1 to {_MAX_PORT}.")
    if not _valid_host(host):
        raise TunnelError("bad_host", f"{host!r} isn't a host name like home.example.net.")
    return f"{host}:{port}"


def _valid_host(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).version == 4
    except ValueError:
        pass
    labels = host.split(".")
    if not 0 < len(host) <= _MAX_HOSTNAME or len(labels) < 2:
        return False
    return all(_HOST_LABEL.fullmatch(label) for label in labels)


def public_address(conn: sqlite3.Connection) -> str | None:
    """The home connection's public IPv4 address, as tunnel-manager's
    publicAddress reads it: the endpoint's host when it is an IPv4
    address, else the address in the DDNS status when that status is for
    the endpoint's name, else None."""
    raw = endpoint(conn) or ""
    host = raw.rpartition(":")[0] if ":" in raw else raw
    if not host:
        return None
    try:
        return str(ipaddress.IPv4Address(host))
    except ValueError:
        pass
    try:
        status = json.loads(db.get_setting(conn, DDNS_STATUS_SETTING) or "{}")
    except ValueError:
        return None
    if not isinstance(status, dict) or str(status.get("name") or "").lower() != host.lower():
        return None
    try:
        return str(ipaddress.IPv4Address(str(status.get("address") or "")))
    except ValueError:
        return None


class HomeNetwork:
    """Where a peer is at home: the household's `local_network` ranges,
    and the home connection's own public address, read once. A range that
    doesn't parse is skipped.

    The public address counts because a phone at home whose traffic
    doesn't go through the box (an ignored device, say) dials the public
    address, and the router turns the connection back to the box with
    that address as its source (internal #247). From outside the home it can't
    be a working source: replies to it go to the router."""

    def __init__(self, cidrs: str, public: str | None = None) -> None:
        self._networks = []
        for cidr in cidrs.split():
            try:
                self._networks.append(ipaddress.ip_network(cidr, strict=False))
            except ValueError:
                continue
        self._public = _parse_ip(public)

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> HomeNetwork:
        return cls(db.get_setting(conn, "local_network") or "", public_address(conn))

    def contains(self, endpoint_ip: str | None) -> bool:
        """Whether a peer connecting from `endpoint_ip` is at home: on the
        home network, or looped back by the router from the home's public
        address."""
        address = _parse_ip(endpoint_ip)
        if address is None:
            return False
        return address == self._public or any(address in network for network in self._networks)


def _parse_ip(raw: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not raw:
        return None
    try:
        return ipaddress.ip_address(raw)
    except ValueError:
        return None


def at_home(conn: sqlite3.Connection, endpoint_ip: str | None) -> bool:
    """HomeNetwork.contains() for one peer."""
    return HomeNetwork.load(conn).contains(endpoint_ip)


def box_address(network: ipaddress.IPv4Network) -> ipaddress.IPv4Address:
    """The box's own address inside the range: its first host."""
    return network.network_address + 1


def _range_network(raw: str) -> ipaddress.IPv4Network:
    """One private IPv4 network, /16 to /29, or TunnelError: the rules
    tunnel-manager's checkRange applies to the stored value."""
    try:
        network = ipaddress.ip_network((raw or "").strip(), strict=True)
    except ValueError:
        raise TunnelError("bad_range", f"{raw!r} isn't a network address like {DEFAULT_RANGE}.") from None
    if network.version != 4:
        raise TunnelError("ipv6", "The tunnel range must be an IPv4 network.")
    if not _MIN_PREFIX <= network.prefixlen <= _MAX_PREFIX:
        raise TunnelError("bad_size", f"The tunnel range must be between /{_MIN_PREFIX} and /{_MAX_PREFIX}.")
    if not any(network.subnet_of(private) for private in _PRIVATE_RANGES):
        raise TunnelError("not_private", "The tunnel range must be a private network.")
    return network


def parse_range(raw: str, local_network: str) -> str:
    """The canonical range, or TunnelError. Besides _range_network()'s
    rules it must overlap neither `local_network` (a LAN device could hold
    one of its addresses) nor Docker's bridge pool."""
    network = _range_network(raw)
    if network.overlaps(_DOCKER_POOL):
        raise TunnelError("overlaps_docker", f"The tunnel range can't overlap {_DOCKER_POOL}, which Docker uses.")
    for cidr in (local_network or "").split():
        try:
            lan = ipaddress.ip_network(cidr, strict=False)
        except ValueError:
            continue
        if network.overlaps(lan):
            raise TunnelError("overlaps_lan", f"The tunnel range overlaps the home network {lan}.")
    return str(network)


def overlaps_range(conn: sqlite3.Connection, local_network: str) -> str | None:
    """The tunnel range, if the feature is on and any CIDR in
    `local_network` overlaps it; else None. For the network settings' save."""
    network = configured_range(conn)
    if network is None:
        return None
    for cidr in (local_network or "").split():
        try:
            if network.overlaps(ipaddress.ip_network(cidr, strict=False)):
                return str(network)
        except ValueError:
            continue
    return None


def has_phones(conn: sqlite3.Connection) -> bool:
    """Whether any phone holds a configuration: a protected device or an
    admin phone. Each configuration carries its address in the range and
    the endpoint, so neither may change under it."""
    return conn.execute(
        "SELECT EXISTS (SELECT 1 FROM tunnel_peers) OR EXISTS (SELECT 1 FROM admin_peers)"
    ).fetchone()[0] == 1


def device_for_address(conn: sqlite3.Connection, ip_str: str) -> sqlite3.Row | None:
    """The `devices` row whose peer holds this tunnel address."""
    return conn.execute(
        "SELECT d.* FROM tunnel_peers p JOIN devices d ON d.id = p.device_id WHERE p.address = ?",
        (ip_str,),
    ).fetchone()


def address_for_device(conn: sqlite3.Connection, device_id: int) -> str | None:
    """The address `device_id`'s peer holds, or None without a peer or
    while the feature is off: no rules are compiled for it then."""
    if configured_range(conn) is None:
        return None
    peer = conn.execute("SELECT address FROM tunnel_peers WHERE device_id = ?", (device_id,)).fetchone()
    return peer["address"] if peer is not None else None


def _check_public_key(public_key: str) -> str:
    """A tunnel public key (Curve25519): 32 bytes, base64 with padding (44 chars)."""
    key = (public_key or "").strip()
    try:
        raw = base64.b64decode(key, validate=True)
    except (binascii.Error, ValueError):
        raw = b""
    if len(key) != 44 or len(raw) != 32:
        raise TunnelError("bad_key", "That isn't a valid tunnel public key.")
    return key


def _taken_addresses(conn: sqlite3.Connection, network: ipaddress.IPv4Network) -> set[str]:
    """Every address a new peer can't have: the box's, the devices' and
    the admin phones' (internal #247). The two tables never share an address
    or a key; tunnel-manager leaves out an admin phone that does."""
    taken = {row["address"] for row in conn.execute("SELECT address FROM tunnel_peers UNION SELECT address FROM admin_peers")}
    taken.add(str(box_address(network)))
    return taken


def _key_in_use(conn: sqlite3.Connection, key: str, *, peer_id: int | None = None,
                admin_peer_id: int | None = None) -> bool:
    """Whether a device or an admin phone other than the one named holds `key`."""
    return bool(
        conn.execute("SELECT 1 FROM tunnel_peers WHERE public_key = ? AND id IS NOT ?", (key, peer_id)).fetchone()
        or conn.execute("SELECT 1 FROM admin_peers WHERE public_key = ? AND id IS NOT ?", (key, admin_peer_id)).fetchone()
    )


def _next_free_address(conn: sqlite3.Connection, network: ipaddress.IPv4Network) -> str:
    """Devices take addresses from the bottom of the range up."""
    taken = _taken_addresses(conn, network)
    for host in network.hosts():
        if str(host) not in taken:
            return str(host)
    raise TunnelError("range_full", f"Every address in {network} is in use.")


def _next_free_admin_address(conn: sqlite3.Connection, network: ipaddress.IPv4Network) -> str:
    """Admin phones take addresses from the top of the range down, so the
    two kinds of peer are easy to tell apart."""
    taken = _taken_addresses(conn, network)
    host = network.broadcast_address - 1
    while host > network.network_address:
        if str(host) not in taken:
            return str(host)
        host -= 1
    raise TunnelError("range_full", f"Every address in {network} is in use.")


def create_peer(conn: sqlite3.Connection, device_id: int, public_key: str) -> str:
    """Gives `device_id` a tunnel peer with `public_key` and the next free
    address, and returns the address. Refused while the feature is off,
    for an Ignore/Bypass device (it is outside the whole system, so a
    tunnel would be unfiltered), and for a device that already has one."""
    with db.transaction(conn):
        return _insert_peer(conn, device_id, public_key)


def _insert_peer(conn: sqlite3.Connection, device_id: int, public_key: str) -> str:
    """create_peer() inside the caller's transaction."""
    key = _check_public_key(public_key)
    network = configured_range(conn)
    if network is None:
        raise TunnelError("off", "Protection away from home is off.")
    device = conn.execute(
        "SELECT d.*, COALESCE(g.ignored, 0) AS group_ignored FROM devices d "
        "LEFT JOIN groups g ON g.id = d.group_id WHERE d.id = ?",
        (device_id,),
    ).fetchone()
    if device is None:
        raise TunnelError("no_device", "That device doesn't exist.")
    if classify_device(device, bool(device["group_ignored"])) == PolicyClass.BYPASS:
        raise TunnelError("bypass", "A device that isn't filtered can't be protected away from home.")
    if _has_peer(conn, device_id):
        raise TunnelError("exists", "This device is already protected away from home.")
    if _key_in_use(conn, key):
        raise TunnelError("key_in_use", "That key belongs to another device.")
    address = _next_free_address(conn, network)
    conn.execute(
        "INSERT INTO tunnel_peers (device_id, address, public_key, created_at) VALUES (?, ?, ?, ?)",
        (device_id, address, key, db.now_iso()),
    )
    return address


def _has_peer(conn: sqlite3.Connection, device_id: int) -> bool:
    return conn.execute("SELECT 1 FROM tunnel_peers WHERE device_id = ?", (device_id,)).fetchone() is not None


def replace_key(conn: sqlite3.Connection, device_id: int, public_key: str) -> str:
    """Gives `device_id`'s peer a new public key, so the old configuration
    stops working at once, and returns its address. The heartbeat starts
    again: the peer is Pending until the phone connects with the new key.
    An open "not seen" alert stays open."""
    with db.transaction(conn):
        return _change_key(conn, device_id, public_key)


def _change_key(conn: sqlite3.Connection, device_id: int, public_key: str) -> str:
    """replace_key() inside the caller's transaction."""
    key = _check_public_key(public_key)
    peer = conn.execute("SELECT id, address FROM tunnel_peers WHERE device_id = ?", (device_id,)).fetchone()
    if peer is None:
        raise TunnelError("no_peer", "This device isn't protected away from home.")
    if _key_in_use(conn, key, peer_id=peer["id"]):
        raise TunnelError("key_in_use", "That key belongs to another device.")
    conn.execute(
        "UPDATE tunnel_peers SET public_key = ?, last_handshake_at = NULL, rx_bytes = 0, rx_changed_at = NULL, "
        "last_endpoint = NULL, status = 'pending', status_changed_at = ? WHERE id = ?",
        (key, db.now_iso(), peer["id"]),
    )
    return peer["address"]


def take_key(conn: sqlite3.Connection, device_id: int, public_key: str) -> str:
    """Gives `device_id`'s peer `public_key`, making the peer when it has none, inside the caller's
    transaction: enrolment (services/managed_devices.py) saves it with the rest or not at all (internal #817)."""
    change = _change_key if _has_peer(conn, device_id) else _insert_peer
    return change(conn, device_id, public_key)


def delete_peer(conn: sqlite3.Connection, device_id: int) -> bool:
    """Removes `device_id`'s peer; the phone loses its tunnel. False when
    it had none."""
    with db.transaction(conn):
        return conn.execute("DELETE FROM tunnel_peers WHERE device_id = ?", (device_id,)).rowcount > 0


def acknowledge(conn: sqlite3.Connection, device_id: int) -> bool:
    """Marks `device_id`'s peer as seen to be Not seen, until it is
    Connected again (controller/tunnel_status.py). False when it has no
    peer or is not Not seen."""
    with db.transaction(conn):
        return conn.execute(
            "UPDATE tunnel_peers SET acknowledged_at = COALESCE(acknowledged_at, ?) "
            "WHERE device_id = ? AND status = 'not_seen'",
            (db.now_iso(), device_id),
        ).rowcount > 0


# ---- admin phones (internal #247, the internal design notes) ----

ADMIN_NAME_MAX = 40


def create_admin_peer(conn: sqlite3.Connection, name: str, public_key: str) -> tuple[int, str]:
    """Adds an admin phone with `public_key` and the next free address
    from the top of the range; returns (its id, its address). Refused
    while away from home is off."""
    key = _check_public_key(public_key)
    with db.transaction(conn):
        network = configured_range(conn)
        if network is None:
            raise TunnelError("off", "Protection away from home is off.")
        if _key_in_use(conn, key):
            raise TunnelError("key_in_use", "That key belongs to another phone or device.")
        address = _next_free_admin_address(conn, network)
        peer_id = conn.execute(
            "INSERT INTO admin_peers (name, address, public_key, created_at) VALUES (?, ?, ?, ?)",
            (name, address, key, db.now_iso()),
        ).lastrowid
    return peer_id, address


def replace_admin_key(conn: sqlite3.Connection, peer_id: int, public_key: str) -> str:
    """Gives an admin phone a new key, so its old configuration stops
    working at once, and ends its dashboard sessions. Returns its address."""
    key = _check_public_key(public_key)
    with db.transaction(conn):
        peer = conn.execute("SELECT address FROM admin_peers WHERE id = ?", (peer_id,)).fetchone()
        if peer is None:
            raise TunnelError("no_admin_peer", "That phone is no longer here.")
        if _key_in_use(conn, key, admin_peer_id=peer_id):
            raise TunnelError("key_in_use", "That key belongs to another phone or device.")
        conn.execute(
            "UPDATE admin_peers SET public_key = ?, last_handshake_at = NULL, last_endpoint = NULL WHERE id = ?",
            (key, peer_id),
        )
        conn.execute("DELETE FROM admin_sessions WHERE admin_peer_id = ?", (peer_id,))
    return peer["address"]


def delete_admin_peer(conn: sqlite3.Connection, peer_id: int) -> bool:
    """Removes an admin phone; its sessions go with it (foreign key)."""
    with db.transaction(conn):
        return conn.execute("DELETE FROM admin_peers WHERE id = ?", (peer_id,)).rowcount > 0


def delete_all_admin_peers(conn: sqlite3.Connection) -> int:
    with db.transaction(conn):
        return conn.execute("DELETE FROM admin_peers").rowcount

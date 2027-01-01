"""A phone's tunnel configuration (internal #214, internal #247): made when a key is
issued, shown once as text and a QR code, never stored. Device phones
and admin phones differ only in what they send into the tunnel."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

import tunnel
from services.qr_code import QrCode
from services.result import ServiceError
from tunnel_key import BoxKey, BoxKeyUnreadable, KeyPair


def box_public_key(conn: sqlite3.Connection) -> str:
    """What a phone knows the box by, made on first use."""
    try:
        return KeyPair(BoxKey(conn).ensure()).public_key
    except BoxKeyUnreadable:
        raise ServiceError("away.key_unreadable",
                           "The box's own key can't be opened, so no phone can be set up. See Integrations > "
                           "Away from home.", status=503) from None


@dataclass(frozen=True)
class TunnelConfig:
    """What the phone imports. `resolver` and `keepalive_seconds` are left
    out of the text when None."""

    private_key: str
    address: str
    box_public_key: str
    endpoint: str
    allowed_ips: str
    resolver: str | None = None
    keepalive_seconds: int | None = None

    MTU = tunnel.PEER_MTU

    @classmethod
    def issue(cls, conn: sqlite3.Connection, keys: KeyPair, address: str, endpoint: str, *,
              allowed_ips: str, resolver: str | None = None,
              keepalive_seconds: int | None = None) -> TunnelConfig:
        """The configuration for `keys` at `address`, with the box's own
        public key (made on first use)."""
        return cls(
            private_key=keys.private_key,
            address=address,
            box_public_key=box_public_key(conn),
            endpoint=endpoint,
            allowed_ips=allowed_ips,
            resolver=resolver,
            keepalive_seconds=keepalive_seconds,
        )

    def text(self) -> str:
        interface = ["[Interface]", f"PrivateKey = {self.private_key}", f"Address = {self.address}/32"]
        if self.resolver is not None:
            interface.append(f"DNS = {self.resolver}")
        interface.append(f"MTU = {self.MTU}")

        peer = ["[Peer]", f"PublicKey = {self.box_public_key}", f"Endpoint = {self.endpoint}",
                f"AllowedIPs = {self.allowed_ips}"]
        if self.keepalive_seconds is not None:
            peer.append(f"PersistentKeepalive = {self.keepalive_seconds}")

        return "\n".join([*interface, "", *peer, ""])

    def qr_data_uri(self) -> str:
        return QrCode(self.text()).data_uri()


@dataclass(frozen=True)
class TunnelEndpoint:
    """The public address phones use, checked with the box's own key before
    a phone's key is stored, so a refusal changes nothing. The refusals of
    the address are the caller's own codes and words."""

    off_code: str
    off_message: str
    no_endpoint_code: str
    no_endpoint_message: str

    def require(self, conn: sqlite3.Connection) -> str:
        if not tunnel.enabled(conn):
            raise ServiceError(self.off_code, self.off_message)
        endpoint = tunnel.endpoint(conn)
        if not endpoint:
            raise ServiceError(self.no_endpoint_code, self.no_endpoint_message)
        box_public_key(conn)
        return endpoint

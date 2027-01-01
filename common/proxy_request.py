"""What both Squid helpers (proxy/sni_helper.py at the TLS layer,
proxy/authz_helper.py over HTTP) decide the same way, and the access_log
rows every proxy check writes (internal #463)."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, replace

import device_identity
import policy_snapshot
import tunnel
from access_log_writer import AccessLogEntry, Decision

# A domain with no `domains` row: allowed, as at the DNS tier.
UNCONFIGURED = "unconfigured_domain"
# A configured domain this device has no grant for.
NOT_ASSIGNED = "domain_not_assigned"
OUTSIDE_LAN = "outside_lan"


@dataclass(frozen=True)
class RequestLog:
    """One request's access_log rows: who made it and what it asked for
    are filled in once, and each row adds only its verdict. `path` is None
    at the TLS layer, where nothing is decrypted."""

    user_id: int | None
    username: str
    device_id: int | None
    domain: str
    path: str | None
    ip_address: str | None

    @classmethod
    def of(cls, device: sqlite3.Row | None, user: sqlite3.Row | None, domain: str, path: str | None,
           client_ip: str | None) -> RequestLog:
        user_id, username, device_id = device_identity.log_identity_fields(device, user)
        return cls(user_id, username, device_id, domain, path, client_ip)

    def at(self, path: str | None) -> RequestLog:
        """The same request logged under another path (a check's own
        reading of it)."""
        return replace(self, path=path)

    def entry(self, allowed: bool, reason: str, item_id: str | None = None, item_name: str | None = None, *,
              domain: str | None = None) -> AccessLogEntry:
        """One row; `item_id` and `item_name` are the show, video, channel,
        server or book (series_id, series_name), `domain` another name
        the request reached (YouTube's Restricted Mode address)."""
        return AccessLogEntry(
            user_id=self.user_id, username=self.username, domain=domain or self.domain, path=self.path,
            allowed=allowed, reason=reason, device_id=self.device_id, ip_address=self.ip_address,
            series_id=item_id, series_name=item_name,
        )

    def decision(self, allowed: bool, reason: str) -> Decision:
        """The verdict with its one row."""
        return Decision(allowed, (self.entry(allowed, reason),))


def on_home_network(conn: sqlite3.Connection, policy: policy_snapshot.PolicySnapshot, client_ip: str) -> bool:
    """The network-tier check, made before identity: a request whose
    source IP is not on the configured LAN is refused whether or not it
    maps to a known device. It can't depend on a resolved identity: since
    common/identity.record_binding() rejects off-LAN IPs at discovery
    time, an off-LAN client has no device_bindings row to resolve, but
    must still be denied and logged as `outside_lan`. A tunnel address
    (internal #214) is accepted while that feature is on; resolve_device() then
    finds it only in tunnel_peers."""
    return tunnel.in_range(conn, client_ip) or policy.in_local_network(client_ip)


def unconfigured(log: RequestLog) -> Decision:
    """A domain with no `domains` row is default-allow at the DNS tier
    (controller/dns_rules.py), so the proxy allows it too: decrypting a
    device must not switch all its traffic from "default-allow, blocked
    only by category" to "allow-list only". Squid stays a refinement
    layer for domains that need path or show rules, not a stricter gate
    than the DNS tier."""
    return Decision.allow(log.entry(True, UNCONFIGURED))


def splice_check(policy: policy_snapshot.PolicySnapshot, device: sqlite3.Row, domain: sqlite3.Row,
                 log: RequestLog) -> Decision:
    """A splice-mode domain: allowed when it is granted to everyone, the
    device's person, its group or the device, with no path or show check.
    The same at the TLS layer and over plain HTTP."""
    reason = policy.domain_reason(device, domain)
    return log.decision(reason is not None, reason or NOT_ASSIGNED)

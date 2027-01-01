#!/usr/bin/env python3
"""Squid `external_acl_type` helper for ssl_bump step2 decisions.

Invoked four different ways from squid.conf (same script, different mode
argument), each backing one ssl_bump rule, evaluated in this order:

    sni_helper.py trusted     -> OK if mode='trusted' (always spliced, unchecked)
    sni_helper.py bump        -> OK if mode='bump' (fully decrypted) -- except
                                  an integration's own site (registry `Site`),
                                  decrypted only for a device whose person
                                  that integration is switched on for
    sni_helper.py splice      -> OK if mode='splice' AND this user may access
                                  it, for a domain with no row at all
                                  (unconfigured: default-allow, as at the
                                  DNS tier), or for an integration's own
                                  site that isn't decrypted for this device
                                  (passed untouched, as unconfigured)
    sni_helper.py block_page  -> what splice refused: a splice-mode domain
                                  this user can't access, or a device
                                  OptiGate doesn't know. OK if the admin's
                                  block_page_mode setting is 'redirect' --
                                  this deliberately bumps (decrypts) just
                                  this one connection so a real HTTP deny
                                  page can be served (via authz_helper.py's
                                  existing deny path) instead of a bare
                                  connection failure. If the setting is
                                  'terminate', always ERR here, so the
                                  connection falls through to squid.conf's
                                  final `ssl_bump splice step2 all` and is
                                  never decrypted at all -- the tradeoff is
                                  a broken-looking connection instead of an
                                  explanation.

Protocol (external_acl_type, format `%>a %ssl::>sni %DATA`): one line per
request, three percent-encoded fields, respond "OK" or "ERR". The trailing
%DATA field is always "-" and otherwise unused -- it must still be declared
and consumed, because Squid always appends %DATA to an external_acl_type
FORMAT that doesn't already include it (see squid.conf.template's comment).

Identity is resolved from `%>a` (the client's source IP) via
common/device_identity.py's device_bindings-based lookup -- the same
identity data the DNS tier relies on. There is no per-request login at
this layer (an intercepted connection has no CONNECT handshake to
challenge).

'splice' mode logs every decision at this stage, refusals included --
spliced connections are never decrypted, so this is the only point that
traffic is ever observed at all. 'bump' mode logs at the HTTP layer
instead (authz_helper.py, once decrypted), as does a connection
'block_page' bumps to show the page. 'block_page' itself logs nothing:
splice already logged the refusal it answers. 'trusted' mode is never
logged.

Each handler returns a Decision (common/access_log_writer.py): the verdict
plus the rows to log. Squid is answered first; the rows are written
afterwards, off this path (internal #166). Policy is read from the process's
PolicySnapshot (common/policy_snapshot.py), rebuilt only after an edit
(internal #184); identity is still read per request.
"""
from __future__ import annotations

import sqlite3
import sys

sys.path.insert(0, "/opt/optigate")

import device_identity
import integration_registry
import policy_snapshot
import proxy_request
import squid_helper
from access_log_writer import Decision
from proxy_request import RequestLog
from site_grants import SiteGrants


def _site_owner(domain: sqlite3.Row | None) -> integration_registry.Integration | None:
    """The integration that uses this domain row for its own site (registry
    `Site`, internal #140), or None. A parent's own rule for that site is not
    one (internal #823). A player's row is not one: it is decrypted
    for every intercepted device, as before."""
    owner = SiteGrants.integration(domain) if domain is not None else None
    return owner if owner is not None and owner.site is not None else None


def _managed_here(conn, client_ip: str, owner: integration_registry.Integration) -> bool:
    """Whether the device at `client_ip` belongs to a person `owner` is
    switched on for. An unknown device, or one with no person, is not."""
    device = device_identity.resolve_device(conn, client_ip)
    if device is None:
        return False
    user = device_identity.resolve_user_for_device(conn, device)
    return integration_registry.enabled_for_user(conn, owner.key, user["id"] if user is not None else None)


def handle_bump(conn, client_ip: str, sni: str, _data: str = "-") -> Decision:
    policy = policy_snapshot.SHARED.get(conn)
    domain = policy.find_domain(sni)
    if domain is None or domain["mode"] != "bump":
        return Decision(False)
    owner = _site_owner(domain)
    if owner is not None:
        # An integration's own site is decrypted only for the people it is
        # switched on for (internal #140, design Q1). Everyone else's connection
        # falls through to handle_splice(), which passes it untouched, so
        # their apps for that service keep working -- unless the parent's
        # own rule for the site has page rules to check (internal #823).
        own = policy.own_rule(domain)
        return Decision((own is not None and own.mode == "bump") or _managed_here(conn, client_ip, owner))
    return Decision(True)


def handle_trusted(conn, client_ip: str, sni: str, _data: str = "-") -> Decision:
    domain = policy_snapshot.SHARED.get(conn).find_domain(sni)
    return Decision(domain is not None and domain["mode"] == "trusted")


def handle_splice(conn, client_ip: str, sni: str, _data: str = "-") -> Decision:
    policy = policy_snapshot.SHARED.get(conn)
    domain = policy.find_domain(sni)
    site_owner = _site_owner(domain)
    if domain is not None and domain["mode"] != "splice" and site_owner is None:
        # Reached only if a race changed this domain's mode between two
        # ssl_bump ACL evaluations for the same connection -- sni_bump
        # already claims every genuine mode='bump' domain earlier in
        # squid.conf's rule order ("first match wins"), so this branch
        # is defensive, not something normal operation reaches.
        return Decision.deny()

    # Domain only, no path: nothing is decrypted at this layer.
    if not proxy_request.on_home_network(conn, policy, client_ip):
        return RequestLog.of(None, None, sni, None, client_ip).decision(False, proxy_request.OUTSIDE_LAN)

    # Resolve the DEVICE first -- see authz_helper.decide()'s own comment
    # on why (a group/device-only assignment has no `users` row at all,
    # but is still a real, enforceable identity).
    device = device_identity.resolve_device(conn, client_ip)
    if device is None:
        return RequestLog.of(None, None, sni, None, client_ip).decision(False, "not_authenticated")
    user = device_identity.resolve_user_for_device(conn, device)
    log = RequestLog.of(device, user, sni, None, client_ip)

    if site_owner is not None:
        # An integration's own site that handle_bump() didn't decrypt for
        # this device: its person isn't switched on, so the site is none
        # of this integration's business here: the parent's own rule for it
        # decides (internal #823), and with none it passes untouched, as an
        # unconfigured domain would (internal #140, design Q1). If the person
        # was switched on between the two checks, refuse rather than let
        # a managed device through undecrypted.
        if _managed_here(conn, client_ip, site_owner):
            return log.decision(False, proxy_request.NOT_ASSIGNED)
        rules = SiteGrants(conn, policy)
        if rules.own_rule(device, domain) is None:
            return proxy_request.unconfigured(log)
        reason = rules.reason(device, domain)
        return log.decision(reason is not None, reason or proxy_request.NOT_ASSIGNED)

    if domain is None:
        return proxy_request.unconfigured(log)

    return proxy_request.splice_check(policy, device, domain, log)


def handle_block_page(conn, client_ip: str, sni: str, _data: str = "-") -> Decision:
    # Reached only for connections none of the other three rules matched:
    # a domain that DOES have a `domains` row (mode='splice') but this
    # device/user isn't authorized for it -- already logged by
    # handle_splice() before this rule is ever reached. The only
    # question left is whether we bump it to explain that via a real
    # page, or terminate outright. (No identity/LAN check needed here:
    # authz_helper.py will independently deny this once decrypted
    # regardless.)
    mode = policy_snapshot.SHARED.get(conn).setting("block_page_mode", "terminate")
    return Decision(mode == "redirect")


HANDLERS = {
    "bump": handle_bump,
    "trusted": handle_trusted,
    "splice": handle_splice,
    "block_page": handle_block_page,
}


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in HANDLERS:
        print("usage: sni_helper.py {bump|trusted|splice|block_page}", file=sys.stderr)
        return 2
    mode = sys.argv[1]
    return squid_helper.run(f"sni_helper[{mode}]", 3, HANDLERS[mode])


if __name__ == "__main__":
    raise SystemExit(main())

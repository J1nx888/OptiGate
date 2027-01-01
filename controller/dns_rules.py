#!/usr/bin/env python3
"""OptiGate's DNS rules as structured values (docs/features/dns-filtering.md, "The policy file").

Each rule source reads the household from the database and returns PolicyRule values: the answer for
quarantined devices, the bump and splice domain denies, every embedded-player integration's names,
every site integration's site on the devices the proxy can't decrypt, and the player hosts its unticked large categories leave open, the anti-DoH baseline, the HTTPS-record strip for every name on the devices behind the proxy, Global Always Allow, and the exact hosts freed from
the household's own lists under an idle category. controller/dns_policy.py writes them into policy.json for the OptiGate DNS App.
Category denies are not rules: policy.json carries them under `categories` (CategoryRules), with
their plain entries in hashed set files (controller/dns_sets.py).
"""
from __future__ import annotations

import functools
import ipaddress
import json
import logging
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Iterable, Iterator, Protocol

import dns_layout
import integration_registry
import hashed_set
import matching
import policy_snapshot
import schedule_eval
import service_catalog
import tunnel
from integration_categories import CategoryScope
from policy_class import PolicyClass, bump_eligible, classify_device, to_set_name
from policy_snapshot import PolicySnapshot
from service_catalog import ServiceCatalogStore
from site_policy import SitePolicy
from site_grants import SiteGrants

log = logging.getLogger("controller.dns_rules")

ACTIONS = ("deny", "nxdomain", "strip_https", "bypass")
QTYPES = ("A", "AAAA", "HTTPS")

# The access_log reason a deny of a managed bump or splice domain becomes on the Report.
HARD_DENY_REASON = "dns_hard_deny"

# Browsers' one-click DNS-over-HTTPS would route around every DNS rule here; see AntiDohRules and
# docs/security/overview.md section 10. Not household settings: they close a hole in the mechanism.
DOH_CANARY_DOMAINS = (
    # Firefox asks for this name before turning DoH on by itself; NXDOMAIN is Mozilla's documented
    # "this network doesn't want DoH" answer
    # (https://support.mozilla.org/kb/canary-domain-use-application-dns-net).
    "use-application-dns.net",
)
DOH_PROVIDER_DOMAINS = (
    "cloudflare-dns.com",
    "mozilla.cloudflare-dns.com",
    "dns.google",
    "dns.quad9.net",
    "doh.opendns.com",
    "dns.nextdns.io",
    "doh.cleanbrowsing.org",
)

# Every name, for HeldDeviceRules and EchStripRules.
EVERY_NAME_MATCH_BODY = dns_layout.EVERY_NAME_MATCH_BODY
QUARANTINE_MATCH_BODY = dns_layout.QUARANTINE_MATCH_BODY

# What every name answers with before a device signs in: an address kept for documentation (RFC 5737), so
# nobody's. The firewall sends its web traffic to the sign-in page whatever the address. The box's own
# would not do: some Android phones take a private address for "no internet" and never offer to sign in.
SIGN_IN_ADDRESS = "192.0.2.1"

# How far back NativeFreeRules looks for hosts the household's lists blocked, and how many it reads.
NATIVE_BLOCK_LOOKBACK_DAYS = 30
NATIVE_BLOCK_HOST_LIMIT = 2000

# Never freed by NativeFreeRules: a bypass skips SafeSearch for the host, and a DoH endpoint must
# stay closed (internal #38).
_NEVER_AUTO_ALLOW = re.compile(
    r"(?:^|\.)(?:google\.[a-z.]+|youtube\.com|youtube-nocookie\.com|youtubei?\.googleapis\.com"
    r"|bing\.com|duckduckgo\.com|yandex\.[a-z.]+|pixabay\.com|ecosia\.org)$"
)

# A name policy.json may carry in a suffix or exact match: lower case, no trailing dot.
_NAME = re.compile(r"[a-z0-9_-]+(?:\.[a-z0-9_-]+)*")
# A CategoryCoverage key that needs no regex: it covers exactly itself and its subdomains.
_PLAIN_KEY = re.compile(r"[a-z0-9.-]+")

# What "(?i)" plus matching.domain_suffix_regex_body() wraps around a stored pattern. The plugin
# removes it again to find a regex entry's key (dns-plugin CategoryRule).
_ENTRY_PREFIX = r"(?i)(?:^|\.)(?:"
_ENTRY_SUFFIX = ")$"

# Spellings per category_domains query: well under SQLite's host-parameter limit everywhere.
_SQL_BATCH = 500

# Addresses remembered as valid: far more than a household's devices.
_VALID_ADDRESSES_REMEMBERED = 4096


@functools.lru_cache(maxsize=_VALID_ADDRESSES_REMEMBERED)
def _require_ipv4(client: str) -> None:
    """ValueError for anything but an IPv4 address. A rule's clients repeat on every rule of every
    cycle, so a valid one is parsed once; a refusal is never remembered."""
    ipaddress.IPv4Address(client)


def _is_ipv4(value: object) -> bool:
    try:
        ipaddress.IPv4Address(value)
    except (ValueError, TypeError):
        return False
    return True


def _in_network(value: object, network: ipaddress.IPv4Network) -> bool:
    try:
        return ipaddress.IPv4Address(value) in network
    except (ValueError, TypeError):
        return False


@dataclass(frozen=True)
class Match:
    """What a rule matches: `suffix` (one name and every subdomain), `exact` (whole names, kept in the
    order given) or `regex` (one body carrying `(?i)`). `source` is the stored pattern a suffix or
    regex came from, for messages and tests; equality ignores it."""

    kind: str
    values: tuple[str, ...]
    source: str | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        if self.kind not in ("suffix", "exact", "regex"):
            raise ValueError(f"unknown match kind: {self.kind!r}")
        if not self.values:
            raise ValueError(f"a {self.kind} match needs a value")
        if self.kind != "exact" and len(self.values) != 1:
            raise ValueError(f"a {self.kind} match has exactly one value: {self.values!r}")

        if self.kind == "regex":
            if not self.values[0].startswith("(?i)"):
                raise ValueError(f"a regex match must carry (?i): {self.values[0]!r}")
            return

        for name in self.values:
            if not _NAME.fullmatch(name):
                raise ValueError(f"not a lower-case name without a trailing dot: {name!r}")

    @staticmethod
    def literal_name(pattern: str) -> str | None:
        """The lower-case name a plain-domain pattern stands for; None for any other pattern."""
        if not matching.is_literal_pattern(pattern):
            return None
        return pattern.replace("\\.", ".").replace("\\-", "-").lower()

    @staticmethod
    def set_name(pattern: str) -> str | None:
        """The name a category entry is stored under in a hashed set: literal_name() for a plain domain
        stored in lower case, None otherwise. A plain domain stored with capitals (raw-regex input keeps
        case) stays a regex entry with its own key, a rule of its own: sharing the
        set entry of the same domain in lower case would let either row's exception spare both."""
        return Match.literal_name(pattern) if pattern == pattern.lower() else None

    @classmethod
    def for_pattern(cls, pattern: str) -> Match:
        """A stored domain pattern: a plain domain becomes a suffix, anything else stays its anchored
        regex (matching.domain_suffix_regex_body()), so both mean exactly what the stored pattern means."""
        name = cls.literal_name(pattern)
        if name is not None:
            return cls("suffix", (name,), pattern)
        return cls("regex", (f"(?i){matching.domain_suffix_regex_body(pattern)}",), pattern)

    @classmethod
    def for_hosts(cls, hosts: Iterable[str]) -> Match:
        return cls("exact", tuple(hosts))

    def to_json(self) -> dict:
        if self.kind == "exact":
            return {"exact": sorted(set(self.values))}
        return {self.kind: self.values[0]}


@dataclass(frozen=True)
class PolicyRule:
    """One rule of policy.json (docs/features/dns-filtering.md, "The policy file"). `clients` keeps
    the builder's device order; the JSON sorts it. `block_page` and
    `report` belong to deny rules only, `address` (answered in place of the box's own) to those with a
    block page, `qtypes` to bypass rules only."""

    action: str
    match: Match
    clients: tuple[str, ...] | None
    block_page: bool = False
    report: str | None = None
    qtypes: tuple[str, ...] | None = None
    address: str | None = None

    def __post_init__(self) -> None:
        if self.action not in ACTIONS:
            raise ValueError(f"unknown action: {self.action!r}")
        if not isinstance(self.match, Match):
            raise ValueError(f"not a Match: {self.match!r}")

        if self.clients is not None:
            if not self.clients:
                raise ValueError("a scoped rule needs at least one client")
            for client in self.clients:
                _require_ipv4(client)

        if self.action != "deny" and (self.block_page or self.report is not None):
            raise ValueError(f"only a deny carries block_page and report, not {self.action}")
        if self.address is not None:
            if not self.block_page:
                raise ValueError("an address needs the block page")
            _require_ipv4(self.address)
        if self.qtypes is not None:
            if self.action != "bypass" or not self.qtypes or not set(self.qtypes) <= set(QTYPES):
                raise ValueError(f"qtypes {self.qtypes!r} don't fit a {self.action} rule")

    def to_json(self) -> dict:
        rule = {
            "action": self.action,
            "match": self.match.to_json(),
            "clients": None if self.clients is None else sorted(set(self.clients)),
        }
        if self.action == "deny":
            rule["block_page"] = self.block_page
            rule["report"] = self.report
        if self.address is not None:
            rule["address"] = self.address
        if self.action == "bypass":
            rule["qtypes"] = None if self.qtypes is None else list(self.qtypes)
        return rule


class EligibleDevices:
    """Who DNS filtering applies to right now: the device behind every active binding, unless it is
    BYPASS (classify_device(), group ignore included), ordered by IP. The rule sources take this list
    from their caller instead of each re-querying it.

    The query starts from device_bindings with LEFT JOINs, not from devices: an orphaned binding (its
    device deleted, `device_id` set NULL) must stay in. Dropping it would leave that address
    unfiltered, which looks exactly like a deliberate bypass. Its all-NULL row classifies PREAUTH, and
    matching's grant checks null-guard `user_id` and `group_id`, so only rules for everyone reach it.
    A binding without a usable IPv4 address can't be a rule's client, so load() leaves it out (and
    logs it) rather than stopping every rule source.

    While protection away from home is on (internal #214, common/tunnel.py), each tunnel peer adds a row
    for its device at its tunnel address, by the same rules, so Technitium applies the device's rules
    there too. An active binding inside the tunnel range is left out: that address is the peer's."""

    _SQL = """
        SELECT DISTINCT d.id, d.user_id, d.group_id, d.ignored, d.quarantined_at,
               d.is_authenticated, d.bump_enabled, (d.bypass_login OR COALESCE(g.bypass_login, 0)) AS bypass_login,
               COALESCE(g.ignored, 0) AS group_ignored, b.ipv4_address
        FROM device_bindings b
        LEFT JOIN devices d ON d.id = b.device_id
        LEFT JOIN groups g ON g.id = d.group_id
        WHERE b.active = 1
        ORDER BY b.ipv4_address
        """
    _TUNNEL_SQL = """
        SELECT d.id, d.user_id, d.group_id, d.ignored, d.quarantined_at,
               d.is_authenticated, d.bump_enabled, (d.bypass_login OR COALESCE(g.bypass_login, 0)) AS bypass_login,
               COALESCE(g.ignored, 0) AS group_ignored, p.address AS ipv4_address
        FROM tunnel_peers p
        JOIN devices d ON d.id = p.device_id
        LEFT JOIN groups g ON g.id = d.group_id
        """

    def __init__(self, rows: Iterable[sqlite3.Row]) -> None:
        self._rows = tuple(rows)
        if any(not row["ipv4_address"] for row in self._rows):
            raise ValueError("every eligible device needs an address")

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> EligibleDevices:
        tunnel_range = tunnel.configured_range(conn)
        rows = conn.execute(cls._SQL).fetchall()
        if tunnel_range is not None:
            rows = [row for row in rows if not _in_network(row["ipv4_address"], tunnel_range)]
            rows += conn.execute(cls._TUNNEL_SQL).fetchall()
        usable = []
        for row in rows:
            if not _is_ipv4(row["ipv4_address"]):
                log.warning("active binding without a usable IPv4 address left out of DNS rules: %r", row["ipv4_address"])
                continue
            if classify_device(row, bool(row["group_ignored"])) != PolicyClass.BYPASS:
                usable.append(row)
        # The same text order as _SQL's ORDER BY, with the peers merged in.
        return cls(sorted(usable, key=lambda row: row["ipv4_address"]))

    @property
    def rows(self) -> tuple[sqlite3.Row, ...]:
        return self._rows

    def __iter__(self) -> Iterator[sqlite3.Row]:
        return iter(self._rows)

    def __len__(self) -> int:
        return len(self._rows)

    def ips(self) -> list[str]:
        """Every row's address in row order; an address two bindings share appears twice."""
        return [row["ipv4_address"] for row in self._rows]

    def addresses(self) -> list[str]:
        """policy.json's `devices`: each address once, sorted."""
        return sorted(set(self.ips()))


class HeldDeviceRules:
    """Devices the firewall lets no further than this box get every name answered by the box: those in
    quarantine (a pause, a lockout schedule, a caught MAC copy, internal #174) with its own address, and those
    not signed in yet (internal #823) with SIGN_IN_ADDRESS. This keeps the DNS server, which they do reach,
    from being a way out: no lookup goes upstream, so none can carry data outside. A plain-http visit to
    any site lands on the box's Troubleshooting Page, or on the sign-in page.

    The clients are the stored desired policy's sets, the lists nftables-manager fills `quarantine_v4`
    and `unauthenticated_v4` from, so the two never disagree. With no box address the firewall opens
    nothing to quarantined devices and they have no rule. Each is a deny of every name with the block
    page and no Report reason, placed first, so it wins over every other rule."""

    def __init__(self, conn: sqlite3.Connection, block_page_ip: str | None) -> None:
        self._conn = conn
        self._block_page_ip = block_page_ip

    def rules(self) -> list[PolicyRule]:
        row = self._conn.execute(
            "SELECT desired_policy_json FROM interception_runtime WHERE singleton_id = 1"
        ).fetchone()

        if row is None or not row["desired_policy_json"]:
            return []

        policy = json.loads(row["desired_policy_json"])
        rules = []

        if self._block_page_ip:
            rules += self._every_name(policy, PolicyClass.QUARANTINE)

        return rules + self._every_name(policy, PolicyClass.PREAUTH, SIGN_IN_ADDRESS)

    @staticmethod
    def _every_name(policy: dict, held: PolicyClass, address: str | None = None) -> list[PolicyRule]:
        # An entry that isn't IPv4 can't be in nftables' sets either; leaving it out keeps
        # one bad value from stopping the whole policy.
        clients = sorted({client for client in policy.get(to_set_name(held), []) if _is_ipv4(client)})

        if not clients:
            return []

        everything = Match("regex", (QUARANTINE_MATCH_BODY,))

        return [PolicyRule("deny", everything, tuple(clients), block_page=True, address=address)]


class DomainDenyRules:
    """Hard denies for `bump` or `splice` domains: every eligible device a domain's own grants don't
    authorize (matching.device_domain_reason()), and for a bump domain every device that isn't
    bump-eligible too, since only Squid applies its page and show rules (internal #41). Always Allow never
    lifts these (internal #45). An integration's decrypted host -- its embedded player's (YouTube's is
    EmbeddedPlayerRules' to decide) or its site's -- is denied only by a rule the parent had for it,
    and only to people the integration isn't switched on for (SiteGrants): denying it to every device
    that isn't bump-eligible would reach them all."""

    _MODES = ("bump", "splice")

    def __init__(
        self, conn: sqlite3.Connection, devices: EligibleDevices, mode: str, policy: PolicySnapshot | None = None,
    ) -> None:
        if mode not in self._MODES:
            raise ValueError(f"unknown domain mode: {mode!r}")
        self._devices = devices
        self._mode = mode
        self._policy = policy or policy_snapshot.SHARED.get(conn)
        self._site_grants = SiteGrants(conn, self._policy)

    def rules(self) -> list[PolicyRule]:
        rules = []
        for domain in self._policy.domains(self._mode):
            denied = [device["ipv4_address"] for device in self._devices if not self._authorized(device, domain)]
            if denied:
                rules.append(PolicyRule(
                    "deny", Match.for_pattern(domain["pattern"]), tuple(denied),
                    block_page=True, report=HARD_DENY_REASON,
                ))
        return rules

    def _authorized(self, device: sqlite3.Row, domain: sqlite3.Row) -> bool:
        own = self._site_grants.own_rule(device, domain)
        if own is None and self._mode == "bump" and self._site_grants.integration(domain) is not None:
            return True

        mode = self._mode if own is None else own.mode
        if mode == "bump" and not bump_eligible(device):
            return False
        return self._site_grants.reason(device, domain) is not None


class EchStripRules:
    """Withholds every name's HTTPS/SVCB record from the devices whose HTTPS goes through sni-router
    (bump-eligible), so Encrypted Client Hello can't hide the name it routes and Squid decides on. Not
    only for bump domains: an ECH connection to any site reaches Squid under the placeholder name
    `cloudflare-ech.com`, and Squid's forgery check refuses it. One rule: the devices that are not
    bump-eligible never send their HTTPS there, so ECH costs them nothing."""

    def __init__(self, devices: EligibleDevices) -> None:
        self._devices = devices

    def rules(self) -> list[PolicyRule]:
        clients = [device["ipv4_address"] for device in self._devices if bump_eligible(device)]
        if not clients:
            return []

        return [PolicyRule("strip_https", Match("regex", (EVERY_NAME_MATCH_BODY,)), tuple(clients))]


class EmbeddedPlayerRules:
    """The names of every integration watched through an embedded player (integration_registry.embedded(),
    in registry order; YouTube: the internal design notes). For each one switched on for the
    household: one exact-name deny per distinct Embed.dns_deny_hosts() list among its switched-on
    people's devices (the service's sites, and the player's host where the proxy can't check it or the
    service is blocked right now: SitePolicy.first_block() over Embed.blocking_hosts, with the
    integration's unticked categories), and, when Embed.safe_search_exempt, the player host's address
    lookups on the bypass path for the devices the Watch page may play on, so SafeSearch's Restricted
    Mode doesn't refuse approved videos. Nothing for anyone the integration isn't switched on for;
    never a YouTube Kids name. `entries` narrows it to some integrations (a test, or YouTube's part)."""

    def __init__(
        self, conn: sqlite3.Connection, devices: EligibleDevices, now: datetime,
        entries: Iterable[integration_registry.Integration] | None = None, policy: PolicySnapshot | None = None,
    ) -> None:
        self._conn = conn
        self._devices = devices
        self._now = now
        self._entries = tuple(integration_registry.embedded() if entries is None else entries)
        self._policy = policy or policy_snapshot.SHARED.get(conn)

    def rules(self) -> list[PolicyRule]:
        return [rule for entry in self._entries for rule in self._player_rules(entry)]

    def _player_rules(self, entry: integration_registry.Integration) -> list[PolicyRule]:
        if not integration_registry.enabled(self._conn, entry.key):
            return []
        embed = entry.embed
        people = set(integration_registry.people_switched_on(self._conn, entry.key))
        policy = SitePolicy(self._conn, self._policy)
        scope = CategoryScope(self._conn, entry)

        groups: dict[tuple[str, ...], list[str]] = {}
        player_ips: list[str] = []
        for device in self._devices:
            if device["user_id"] is None or device["user_id"] not in people:
                continue
            blocked = policy.first_block(device, embed.blocking_hosts, self._now, scope) is not None
            hosts = embed.dns_deny_hosts(bump_eligible(device), blocked)
            if hosts:
                groups.setdefault(hosts, []).append(device["ipv4_address"])
            if embed.host not in hosts:
                player_ips.append(device["ipv4_address"])

        rules = [
            PolicyRule("deny", Match.for_hosts(hosts), tuple(ips), block_page=True)
            for hosts, ips in sorted(groups.items())
        ]
        if player_ips and embed.safe_search_exempt:
            rules.append(PolicyRule(
                "bypass", Match.for_hosts((embed.host,)), tuple(player_ips), qtypes=("A", "AAAA"),
            ))
        return rules


class SiteRules:
    """The site of every integration used on the service's own website (integration_registry.with_site();
    internal #140, Q11): a deny of the site's row pattern (the host and its subdomains) for the devices of
    the people it is switched on for that the proxy can't decrypt, since only the integration's check
    in the proxy can decide requests there. A device the proxy decrypts reaches the site through it.
    Every device of those people is denied Site.denied_hosts by exact name, decrypted or not. Nothing
    for anyone the integration isn't switched on for, or while it is off for the household. `entries` narrows it to some integrations (a test)."""

    def __init__(
        self, conn: sqlite3.Connection, devices: EligibleDevices,
        entries: Iterable[integration_registry.Integration] | None = None,
    ) -> None:
        self._conn = conn
        self._devices = devices
        self._entries = tuple(integration_registry.with_site() if entries is None else entries)

    def rules(self) -> list[PolicyRule]:
        return [rule for entry in self._entries for rule in self._site_grants(entry)]

    def _site_grants(self, entry: integration_registry.Integration) -> list[PolicyRule]:
        if not integration_registry.enabled(self._conn, entry.key):
            return []
        people = set(integration_registry.people_switched_on(self._conn, entry.key))
        devices = [
            device for device in self._devices
            if device["user_id"] is not None and device["user_id"] in people
        ]
        unchecked = tuple(device["ipv4_address"] for device in devices if not bump_eligible(device))

        rules = []
        if unchecked:
            rules.append(PolicyRule("deny", Match.for_pattern(entry.site.domain_pattern), unchecked, block_page=True))
        if devices and entry.site.denied_hosts:
            everyone = tuple(device["ipv4_address"] for device in devices)
            rules.append(PolicyRule("deny", Match.for_hosts(entry.site.denied_hosts), everyone, block_page=True))
        return rules


class CategoryScopeBypassRules:
    """The other half of an unticked category (common/integration_categories.py) for a category over
    matching.MAX_SCOPED_CATEGORY_DOMAINS: the OptiGate DNS App's category yields to a bypass instead of
    taking exceptions (CategoryRules), so a lifted device it applies to now (CategoryApplicability, the
    devices CategoryRules blocks it for) gets the player's hosts (Embed.playback_hosts, never the
    service's sites) on the bypass path, address lookups only, so the HTTPS-record strip stays. A bypass
    is proven against the big list, not against this project's own denies, so a device gets it only
    when none of those blocks the hosts for it either: SitePolicy over the same hosts, with the
    integration's scope, finds nothing."""

    def __init__(
        self, conn: sqlite3.Connection, devices: EligibleDevices, now: datetime,
        max_domains: int | None = None, sizes: dict[int, int] | None = None,
        applicability: CategoryApplicability | None = None, policy: PolicySnapshot | None = None,
    ) -> None:
        """`max_domains` defaults to matching.MAX_SCOPED_CATEGORY_DOMAINS, read when the rules are built."""
        self._conn = conn
        self._devices = devices
        self._now = now
        self._max_domains = max_domains
        self._sizes = sizes
        self._policy = policy or policy_snapshot.SHARED.get(conn)
        self._applicability = applicability or CategoryApplicability(conn, devices, now, self._policy)

    def rules(self) -> list[PolicyRule]:
        scopes = [scope for scope in CategoryScope.for_embedded(self._conn) if scope.skipped()]
        if not scopes:
            return []
        policy = SitePolicy(self._conn, self._policy)
        limit = matching.MAX_SCOPED_CATEGORY_DOMAINS if self._max_domains is None else self._max_domains
        sizes = self._sizes if self._sizes is not None else CategorySizes().load(self._conn)
        rules = []
        for scope in scopes:
            # set_skipped() keeps only categories that carry the service's entries, so the ids need
            # no rescan of every category's entries (CategoryScope.categories(), for the admin page).
            skipped = sorted(scope.skipped())
            unticked = self._conn.execute(
                f"SELECT * FROM categories WHERE id IN ({','.join('?' * len(skipped))})", skipped,
            ).fetchall()
            blocked = {ip for c in unticked if sizes.get(c["id"], 0) > limit for ip in self._applicability.ips(c)}
            if not blocked:
                continue
            hosts = scope.entry.embed.playback_hosts
            ips = tuple(
                d["ipv4_address"] for d in self._devices
                if d["ipv4_address"] in blocked and scope.lifted(d)
                and policy.first_block(d, hosts, self._now, scope) is None
            )
            if ips:
                rules.extend(
                    PolicyRule("bypass", Match.for_pattern(re.escape(host)), ips, qtypes=("A", "AAAA"))
                    for host in hosts
                )
        return rules


class AntiDohRules:
    """The fixed anti-DoH baseline for every client: the canary answered NXDOMAIN, each provider denied
    with its subdomains. A plain block, never on the Report.

    Firefox and Chrome ship a one-click "Secure DNS" toggle. Only port 53 is redirected for a normal
    (non-bump) device, so without this a DoH lookup goes straight out over 443 and the browser uses
    whatever address it gets, around every DNS rule here. A bump device's 443 still reaches Squid;
    a non-bump device configured with an unlisted provider by hand remains the accepted gap
    (docs/security/overview.md, section 10). Not household settings: they close a hole in the
    mechanism, and the same list applies everywhere."""

    def rules(self) -> list[PolicyRule]:
        canary = PolicyRule("nxdomain", Match.for_hosts(DOH_CANARY_DOMAINS), None)
        providers = [PolicyRule("deny", Match("suffix", (domain,)), None) for domain in DOH_PROVIDER_DOMAINS]
        return [canary, *providers]


class AlwaysAllowRules:
    """One bypass rule per Global Always Allow entry, for the eligible devices it applies to
    (matching.device_allowlist_reason()), or for every client when that is all of them. An entry for a
    site with its own Domains-page row gets none: that row's grants decide on both tiers (internal #45)."""

    def __init__(
        self, conn: sqlite3.Connection, devices: EligibleDevices, policy: PolicySnapshot | None = None,
    ) -> None:
        self._devices = devices
        self._policy = policy or policy_snapshot.SHARED.get(conn)

    def rules(self) -> list[PolicyRule]:
        curated = {matching.normalize_domain_pattern(row["pattern"]) for row in self._policy.domains()}

        rules = []
        for entry in self._policy.allowlist():
            if matching.normalize_domain_pattern(entry["pattern"]) in curated:
                continue
            applicable = [
                device["ipv4_address"] for device in self._devices
                if self._policy.allowlist_reason(device, entry) is not None
            ]
            if not applicable:
                continue
            clients = None if len(applicable) == len(self._devices) else tuple(applicable)
            rules.append(PolicyRule("bypass", Match.for_pattern(entry["pattern"]), clients))
        return rules


class CategoryApplicability:
    """Which eligible devices a category applies to right now: assigned to them
    (matching.category_applies_to_device()), or through a non-lockout schedule that is active for them
    (schedule_eval.schedule_is_active_for_device(), so an override suppresses it). Each category, and
    each schedule's state for a device, is worked out once: one instance belongs to one moment."""

    def __init__(
        self, conn: sqlite3.Connection, devices: EligibleDevices, now: datetime, policy: PolicySnapshot | None = None,
    ) -> None:
        self._conn = conn
        self._devices = devices
        self._now = now
        self._policy = policy or policy_snapshot.SHARED.get(conn)
        self._ips: dict[int, list[str]] = {}
        self._active: dict[tuple, bool] = {}

    def ips(self, category: sqlite3.Row) -> list[str]:
        if category["id"] not in self._ips:
            self._ips[category["id"]] = self._applicable_ips(category)

        return self._ips[category["id"]]

    def _applicable_ips(self, category: sqlite3.Row) -> list[str]:
        schedules = self._policy.category_schedules(category["id"])
        return [device["ipv4_address"] for device in self._devices if self._applies(device, category, schedules)]

    def _applies(self, device: sqlite3.Row, category: sqlite3.Row, schedules: Iterable[sqlite3.Row]) -> bool:
        if self._policy.category_applies(device, category):
            return True
        return any(
            self._policy.schedule_applies(device, schedule) and self._is_active(schedule, device)
            for schedule in schedules
        )

    def _is_active(self, schedule: sqlite3.Row, device: sqlite3.Row) -> bool:
        key = (schedule["id"], device["id"], device["user_id"], device["group_id"])
        if key not in self._active:
            self._active[key] = schedule_eval.schedule_is_active_for_device(self._conn, schedule, device, self._now)
        return self._active[key]


class CategorySizes:
    """How many category_domains rows each category has, counted again only when the category's
    domains_version changes. Every writer of a category's entries renews that version (see
    db.bump_category_domains_version()), so an unchanged category costs nothing here however big its
    list grows. A list sync written in chunks keeps its old version, and so its old count, until its
    last chunk is in: the same moment the DNS plugin's copy of the list changes. One instance lives
    as long as its loop; a fresh one counts every category once."""

    def __init__(self) -> None:
        self._known: dict[int, tuple[int, int]] = {}

    def load(self, conn: sqlite3.Connection) -> dict[int, int]:
        sizes: dict[int, int] = {}
        for category in conn.execute("SELECT id, domains_version FROM categories").fetchall():
            known = self._known.get(category["id"])
            if known is None or known[0] != category["domains_version"]:
                count = conn.execute(
                    "SELECT COUNT(*) AS c FROM category_domains WHERE category_id = ?", (category["id"],)
                ).fetchone()["c"]
                known = self._known[category["id"]] = (category["domains_version"], count)
            sizes[category["id"]] = known[1]

        for gone in set(self._known) - set(sizes):
            del self._known[gone]
        return sizes


class CategoryCoverage:
    """Which eligible devices each small category's patterns deny right now: every category with 1 to
    `max_domains` entries, keyed by the pattern without backslashes (two spellings of one domain are one
    key, internal #99), with the most-escaped stored spelling kept for the regex. A category a parent unticked
    for an embedded-player integration doesn't deny that service's own entries to the integration's
    lifted devices (common/integration_categories.py): they are left out, never given a bypass that
    would have to outrank the deny."""

    def __init__(self, denied: dict[str, set[str]], spelling: dict[str, str], assigned: set[str]) -> None:
        if set(denied) != set(spelling) or not set(assigned) <= set(denied):
            raise ValueError("category coverage keys disagree")
        self._denied = {key: frozenset(ips) for key, ips in denied.items()}
        self._spelling = dict(spelling)
        self._assigned = frozenset(assigned)
        self._plain_keys = frozenset(key for key in denied if _PLAIN_KEY.fullmatch(key))
        self._regex_keys = tuple(key for key in denied if key not in self._plain_keys)

    @classmethod
    def load(
        cls, conn: sqlite3.Connection, devices: EligibleDevices, now: datetime,
        max_domains: int = matching.MAX_SCOPED_CATEGORY_DOMAINS, sizes: dict[int, int] | None = None,
        applicability: CategoryApplicability | None = None,
    ) -> CategoryCoverage:
        """`sizes` is CategorySizes.load()'s result when the caller has it; otherwise each category is counted."""
        applicability = applicability or CategoryApplicability(conn, devices, now)
        denied: dict[str, set[str]] = {}
        spelling: dict[str, str] = {}
        assigned: set[str] = set()

        if sizes is None:
            sizes = CategorySizes().load(conn)
        lifts = [
            (scope, {d["ipv4_address"] for d in devices if scope.lifted(d)})
            for scope in CategoryScope.for_embedded(conn) if scope.skipped()
        ]

        for category in conn.execute("SELECT * FROM categories").fetchall():
            count = sizes.get(category["id"], 0)
            if count == 0 or count > max_domains:
                continue
            patterns = cls._patterns(conn, category["id"])
            if not patterns:
                continue
            if cls._is_assigned(conn, category):
                assigned.update(matching.normalize_domain_pattern(p) for p in patterns)

            applicable = applicability.ips(category)
            for pattern in patterns:
                key = matching.normalize_domain_pattern(pattern)
                current = spelling.get(key)
                if current is None or (pattern.count("\\"), pattern) > (current.count("\\"), current):
                    spelling[key] = pattern
                lifted = {
                    ip for scope, ips in lifts
                    if category["id"] in scope.skipped() and scope.owns(pattern) for ip in ips
                }
                denied.setdefault(key, set()).update(ip for ip in applicable if ip not in lifted)

        return cls(denied, spelling, assigned)

    def keys(self) -> list[str]:
        """Every key, in the order categories and their entries were read."""
        return list(self._denied)

    def spelling(self, key: str) -> str:
        return self._spelling[key]

    def denied_ips(self, key: str) -> frozenset[str]:
        return self._denied[key]

    def assigned_keys(self) -> frozenset[str]:
        """Keys of categories assigned to anyone, now or on a schedule (internal #38)."""
        return self._assigned

    def covering_keys(self, host: str) -> list[str]:
        """Every key covering `host`. Plain keys are found through the host's own suffixes, because both
        DNS loops ask this for up to NATIVE_BLOCK_HOST_LIMIT hosts against thousands of keys every cycle."""
        labels = host.split(".")
        suffixes = (".".join(labels[start:]) for start in range(len(labels)))
        plain = [suffix for suffix in suffixes if suffix in self._plain_keys]
        return plain + [key for key in self._regex_keys if self._regex_covers(key, host)]

    def _regex_covers(self, key: str, host: str) -> bool:
        rx = matching._domain_regex(self._spelling[key])
        return rx is not None and matching._search_with_timeout(rx, host)

    @staticmethod
    def _patterns(conn: sqlite3.Connection, category_id: int) -> list[str]:
        """The category's entries minus its category_overrides rows, compared without backslashes."""
        overrides = {
            matching.normalize_domain_pattern(row["pattern"])
            for row in conn.execute("SELECT pattern FROM category_overrides WHERE category_id = ?", (category_id,))
        }
        return [
            row["pattern"]
            for row in conn.execute("SELECT pattern FROM category_domains WHERE category_id = ?", (category_id,))
            if matching.normalize_domain_pattern(row["pattern"]) not in overrides
        ]

    @staticmethod
    def _is_assigned(conn: sqlite3.Connection, category: sqlite3.Row) -> bool:
        if category["is_global"]:
            return True
        for table in ("category_users", "category_groups", "category_devices", "schedule_categories"):
            if conn.execute(f"SELECT 1 FROM {table} WHERE category_id = ? LIMIT 1", (category["id"],)).fetchone():
                return True
        return False


class NativeFreeRules:
    """Frees what the household's own lists block under a category that isn't gating a device right
    now, the Free Time case (internal #38): exact hosts the Report logged as `dns_native_filter_deny` in the
    last NATIVE_BLOCK_LOOKBACK_DAYS, under a pattern of an assigned category with no Domains-page row,
    for the devices no category covering the host denies. Never a search, YouTube or DoH host."""

    def __init__(
        self, conn: sqlite3.Connection, devices: EligibleDevices, coverage: CategoryCoverage, now: datetime,
    ) -> None:
        self._conn = conn
        self._devices = devices
        self._coverage = coverage
        self._now = now

    def rules(self) -> list[PolicyRule]:
        curated = {
            matching.normalize_domain_pattern(row["pattern"])
            for row in self._conn.execute("SELECT pattern FROM domains")
        }
        free_keys = self._coverage.assigned_keys() - curated
        ordered_ips = self._devices.ips()
        if not free_keys or not ordered_ips:
            return []

        rules = []
        for host in self._blocked_hosts():
            covering = self._coverage.covering_keys(host)
            if not any(key in free_keys for key in covering):
                continue
            denied = set().union(*(self._coverage.denied_ips(key) for key in covering))
            allowed = [ip for ip in ordered_ips if ip not in denied]
            if allowed:
                clients = None if len(allowed) == len(ordered_ips) else tuple(allowed)
                rules.append(PolicyRule("bypass", Match.for_hosts((host,)), clients))
        return rules

    def _blocked_hosts(self) -> list[str]:
        since = (self._now - timedelta(days=NATIVE_BLOCK_LOOKBACK_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows = self._conn.execute(
            "SELECT DISTINCT lower(domain) FROM access_log WHERE reason = 'dns_native_filter_deny' AND ts >= ? "
            "ORDER BY 1 LIMIT ?",
            (since, NATIVE_BLOCK_HOST_LIMIT),
        )
        hosts = [row[0].rstrip(".") for row in rows if row[0]]

        # A Report row that isn't a plain name can't be a policy name, and no real lookup matched it.
        return [host for host in hosts if _NAME.fullmatch(host) and not self._never_freed(host)]

    @staticmethod
    def _never_freed(host: str) -> bool:
        if _NEVER_AUTO_ALLOW.search(host):
            return True
        return any(host == domain or host.endswith("." + domain) for domain in DOH_PROVIDER_DOMAINS)


class CategoryList(Protocol):
    """A category's list as policy.json names it: the version in its set file's header and the
    entries that aren't plain domains (controller/dns_sets.py's CategoryExport and CategoryEntries)."""

    @property
    def version(self) -> int: ...

    @property
    def regex(self) -> tuple[str, ...]: ...


class CategoryExceptions:
    """Which devices a category entry spares, by the entry's key (its pattern without backslashes,
    so two spellings of one domain agree, internal #99): a key with its own Domains-page row spares the
    devices that row's grants authorize (internal #45), and an integration's row spares nobody but the people
    its player needs the site for (SiteGrants.spares(), internal #823); any other key spares the devices an Always Allow
    entry with the same key applies to. An excepted device is simply left out of the deny, so no
    second rule competes with it. Used by policy.json's categories (CategoryRules)."""

    def __init__(
        self, conn: sqlite3.Connection, devices: EligibleDevices,
        curated: dict[str, sqlite3.Row], allowlist: dict[str, sqlite3.Row], policy: PolicySnapshot | None = None,
    ) -> None:
        self._policy = policy or policy_snapshot.SHARED.get(conn)
        self._site_grants = SiteGrants(conn, self._policy)
        self._devices = devices
        self._curated = dict(curated)
        self._allowlist = dict(allowlist)
        self._spared: dict[str, frozenset[str]] = {}

    @classmethod
    def load(
        cls, conn: sqlite3.Connection, devices: EligibleDevices, allowlist: dict[str, sqlite3.Row] | None = None,
    ) -> CategoryExceptions:
        # ORDER BY id DESC: when two Domains rows share a key, the oldest one decides.
        curated = {
            matching.normalize_domain_pattern(row["pattern"]): row
            for row in conn.execute("SELECT * FROM domains ORDER BY id DESC")
        }
        if allowlist is None:
            allowlist = cls.allowlist_by_key(conn)
        return cls(conn, devices, curated, allowlist)

    @staticmethod
    def allowlist_by_key(conn: sqlite3.Connection) -> dict[str, sqlite3.Row]:
        """One Always Allow row per key, read once per cycle and shared by every category."""
        return {
            matching.normalize_domain_pattern(row["pattern"]): row
            for row in conn.execute("SELECT * FROM adguard_allowlist")
        }

    def keys(self) -> frozenset[str]:
        return frozenset(self._curated) | frozenset(self._allowlist)

    def spellings(self) -> list[str]:
        """Every way this project's writers store an excepted key: as typed (patterns from before
        wildcard input), re.escape()'d (subscriptions, bulk add, the AI seed) and dots-only (the add
        forms)."""
        return sorted({
            spelling
            for key in self.keys()
            for spelling in (key, re.escape(key), key.replace(".", "\\."))
        })

    def ips(self, key: str) -> frozenset[str]:
        if key not in self._spared:
            self._spared[key] = frozenset(self._authorized(key))
        return self._spared[key]

    def _authorized(self, key: str) -> list[str]:
        curated = self._curated.get(key)
        entry = self._allowlist.get(key)
        if curated is not None and self._site_grants.is_the_parents(curated):
            entry = None

        return [
            device["ipv4_address"] for device in self._devices
            if (curated is not None and self._site_grants.spares(device, curated))
            or (entry is not None and self._policy.allowlist_reason(device, entry) is not None)
        ]


@dataclass(frozen=True)
class CategoryException:
    """The clients one category entry spares, under the key the plugin gives the entry: the
    lower-case name of a plain domain, otherwise the stored pattern without backslashes."""

    key: str
    clients: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.key or "\\" in self.key:
            raise ValueError(f"not a category entry key: {self.key!r}")
        if not self.clients:
            raise ValueError("an exception spares at least one client")
        for client in self.clients:
            _require_ipv4(client)

    @staticmethod
    def key_of(pattern: str) -> str:
        return Match.set_name(pattern) or matching.normalize_domain_pattern(pattern)

    def to_json(self) -> dict:
        return {"key": self.key, "clients": sorted(set(self.clients))}


@dataclass(frozen=True)
class CategoryRule:
    """One entry of policy.json's `categories` (docs/features/dns-filtering.md, "The policy file").
    The plain entries are in sets/category-<id>.hset, whose header carries `version`; `regex` holds
    the other entries; `clients` is None for every client but the box. `answer` is how a hit is answered
    (service_catalog.CATEGORY_ANSWERS): the block, or the NXDOMAIN or empty answer a blocked service's entries
    all ask for, which replaces the block and so never shows the block page."""

    category_id: int
    name: str
    version: int
    regex: tuple[str, ...]
    clients: tuple[str, ...] | None
    block_page: bool
    yields_to_bypass: bool
    exceptions: tuple[CategoryException, ...] = ()
    answer: str = service_catalog.BLOCK

    def __post_init__(self) -> None:
        if self.category_id <= 0 or not self.name:
            raise ValueError(f"a category needs a positive id and a name: {self.category_id!r}, {self.name!r}")
        if not 0 <= self.version <= hashed_set.MAX_VERSION:
            raise ValueError(f"a category version must be 0 to 2**63 - 1: {self.version!r}")

        for body in self.regex:
            wrapped = body.startswith(_ENTRY_PREFIX) and body.endswith(_ENTRY_SUFFIX)
            if not wrapped or len(body) <= len(_ENTRY_PREFIX) + len(_ENTRY_SUFFIX):
                raise ValueError(f"not a category regex entry: {body!r}")

        if self.clients is not None:
            if not self.clients:
                raise ValueError("a scoped category needs at least one client")
            for client in self.clients:
                _require_ipv4(client)

        if self.block_page and self.yields_to_bypass:
            raise ValueError("a category that yields to a bypass never shows the block page")
        if self.answer not in service_catalog.CATEGORY_ANSWERS:
            raise ValueError(f"not a category answer: {self.answer!r}")
        if self.block_page and self.answer != service_catalog.BLOCK:
            raise ValueError("a category answered with a refusal never shows the block page")

        keys = [exception.key for exception in self.exceptions]
        if len(keys) != len(set(keys)):
            raise ValueError(f"an entry key appears twice: {keys!r}")

    def to_json(self) -> dict:
        return {
            "id": self.category_id,
            "name": self.name,
            "version": self.version,
            "regex": list(self.regex),
            "clients": None if self.clients is None else sorted(set(self.clients)),
            "block_page": self.block_page,
            "yields_to_bypass": self.yields_to_bypass,
            "except": [exception.to_json() for exception in sorted(self.exceptions, key=lambda e: e.key)],
            "answer": self.answer,
        }


class CategoryRules:
    """policy.json's `categories`, in id order: every category with entries that applies to an
    eligible device now (CategoryApplicability), its exceptions limited to those devices. A category
    with more than matching.MAX_SCOPED_CATEGORY_DOMAINS entries yields to any matching bypass, as an
    AdGuard-style @@ exception lifts a list's block, and never shows the block page. `lists` gives a
    category's list version and regex entries (controller/dns_sets.py), or None once it is gone.
    `sizes` is CategorySizes.load()'s result when the caller has it; otherwise each category is counted.
    A category at or under the threshold that a parent unticked for an embedded-player integration
    spares that service's own entries for the integration's lifted devices, as CategoryCoverage leaves
    them out of the category's deny; a bigger one yields to CategoryScopeBypassRules instead. A blocked
    service's category takes its answer from the stored catalog (CatalogService.answer(), read at each
    compile for the services that have a category); every other category blocks."""

    # A blank name (possible from a restore) still blocks, under this label (internal #463).
    UNNAMED = "Category {id}"

    def __init__(
        self, conn: sqlite3.Connection, devices: EligibleDevices, now: datetime,
        lists: Callable[[int], CategoryList | None], sizes: dict[int, int] | None = None,
        applicability: CategoryApplicability | None = None,
    ) -> None:
        self._conn = conn
        self._devices = devices
        self._now = now
        self._lists = lists
        self._sizes = sizes
        self._applicability = applicability or CategoryApplicability(conn, devices, now)

    def rules(self) -> list[CategoryRule]:
        exceptions = CategoryExceptions.load(self._conn, self._devices)
        spellings = exceptions.spellings()
        sizes = self._sizes if self._sizes is not None else CategorySizes().load(self._conn)
        lifts = [
            (scope, frozenset(d["ipv4_address"] for d in self._devices if scope.lifted(d)))
            for scope in CategoryScope.for_embedded(self._conn) if scope.skipped()
        ]

        categories = self._conn.execute("SELECT * FROM categories ORDER BY id").fetchall()
        answers = self._service_answers(c["service_id"] for c in categories if c["service_id"] is not None)
        rules = []
        for category in categories:
            count = sizes.get(category["id"], 0)
            applicable = self._applicability.ips(category) if count else []
            if not applicable:
                continue

            listed = self._lists(category["id"])
            if listed is None:
                continue

            big = count > matching.MAX_SCOPED_CATEGORY_DOMAINS
            answer = answers.get(category["service_id"], service_catalog.BLOCK)
            name = category["name"] or self.UNNAMED.format(id=category["id"])
            rules.append(CategoryRule(
                category["id"], name, listed.version, listed.regex,
                None if len(applicable) == len(self._devices) else tuple(applicable),
                block_page=not big and answer == service_catalog.BLOCK,
                yields_to_bypass=big,
                exceptions=self._exceptions(
                    category["id"], frozenset(applicable), exceptions, spellings, [] if big else lifts,
                ),
                answer=answer,
            ))
        return rules

    def _service_answers(self, service_ids: Iterable[str]) -> dict[str, str]:
        """Each listed service category's answer. Only those services are read: mapping the whole list's
        rules at every compile (every 10 s) would cost tens of milliseconds for nothing."""
        store = ServiceCatalogStore(self._conn)
        services = (store.service(service_id) for service_id in service_ids)
        return {service.id: service.answer() for service in services if service is not None}

    def _exceptions(
        self, category_id: int, applicable: frozenset[str], exceptions: CategoryExceptions, spellings: list[str],
        lifts: list[tuple[CategoryScope, frozenset[str]]],
    ) -> tuple[CategoryException, ...]:
        """This category's entries stored in one of `spellings`, each with the applicable devices it
        spares; an indexed lookup, so a 950,000-entry list costs no scan. Two stored spellings with one
        plugin key spare a device only when both do, as two separate rules would. (Since Match.set_name(),
        rows sharing a key are lower-case spellings of one domain with the same exceptions, so this is a
        guard: it keeps the rule true if a writer ever stores another spelling.)"""
        spared: dict[str, frozenset[str]] = {}
        for start in range(0, len(spellings), _SQL_BATCH):
            batch = spellings[start:start + _SQL_BATCH]
            rows = self._conn.execute(
                f"SELECT pattern FROM category_domains WHERE category_id = ? AND pattern IN ({','.join('?' * len(batch))})",
                (category_id, *batch),
            )
            for row in rows:
                clients = exceptions.ips(matching.normalize_domain_pattern(row["pattern"])) & applicable
                key = CategoryException.key_of(row["pattern"])
                spared[key] = spared[key] & clients if key in spared else clients

        for scope, lifted_ips in lifts:
            lifted = lifted_ips & applicable
            if category_id not in scope.skipped() or not lifted:
                continue
            for row in self._conn.execute("SELECT pattern FROM category_domains WHERE category_id = ?", (category_id,)):
                if scope.owns(row["pattern"]):
                    key = CategoryException.key_of(row["pattern"])
                    spared[key] = spared.get(key, frozenset()) | lifted

        return tuple(
            CategoryException(key, tuple(sorted(clients)))
            for key, clients in sorted(spared.items())
            if clients
        )

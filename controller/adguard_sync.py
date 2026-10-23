#!/usr/bin/env python3
"""Pushes DNS-tier enforcement rules to AdGuard Home via its per-client
custom filtering rules (see common/adguard_client.py's docstring for
how that's verified to work). Several independent rule sources feed
one shared managed block:

1. `build_rules()` -- a domain marked `domains.mode = 'bump'` must
   never be reachable via plain, unrefined DNS-tier access unless the
   requesting device is both currently `bump_eligible()`
   (`common/policy_class.py`) AND that specific domain is actually
   assigned to it (`is_global`, or a user/group/device grant) --
   refined through Squid, or denied outright, never a silent DNS-tier
   fallback.
2. `build_splice_deny_rules()` -- enforces the same per-user/group/
   device/everyone domain assignment the dashboard's Domains page
   manages, for `mode = 'splice'` domains -- the tier most devices
   actually use, since bump is a deliberately small curated set.

Both share one engine, `_build_domain_deny_rules()`, which also
excludes any device classified `BYPASS` (`ignored=1`) from every rule
it builds, on either mode. See that function's own docstring for the
full algorithm.

nftables has no domain visibility to enforce either of these itself
(it can only redirect by IP+port, see knftables_adapter.go's own
comment on this exact point), so both happen here, at the DNS tier,
before a connection to that domain is even attempted.

Same idempotent-full-reconcile shape as everywhere else in this
codebase (phase3/nftables-manager's flush-before-re-add,
controller/policy_state.py's full DesiredPolicy recompute every cycle):
every sync reads the DB and AdGuard's current rules fresh, computes the
complete desired managed-rules block (all rule sets combined), and
replaces it whole -- no incremental add/remove, no assumption about
what a previous cycle left behind.

Before that block is pushed, `_merge_duplicate_domain_rules()` collapses
any rules that share an identical regex body and action (e.g. a domain
that's both a `mode='bump'` row AND in a subscribed category's domain
list, which used to get one rule from each of the two sources above) --
confirmed live against a real AdGuard Home instance that leaving two
such rules in place causes it to enforce NEITHER, for any client. See
that function's own docstring.

Content-category blocking (`build_category_deny_rules()`) adds a THIRD
rule source to the same managed block, for categories at or under
`matching.MAX_SCOPED_CATEGORY_DOMAINS` domains. Real category
blocklists range from tens of domains to ~953K -- scoping a list that
size to a subset of clients via `$client=` is exactly what AdGuard's
own team calls "unworkable" for per-client blocklist assignment
(AdguardTeam/AdGuardHome#8103: "requires maintaining thousands of rules
for each client profile"). A category over that threshold is therefore
`is_global`-only (enforced by the dashboard, not re-checked here) and
handled by an entirely separate mechanism, `sync_category_subscriptions()`
-- pushing the category's own `subscription_url` into AdGuard as one of
ITS OWN native managed filter lists instead of expanding it into custom
rules, letting AdGuard's engine (built for exactly this) match it. See
each function's own docstring.

**`build_category_deny_rules()` also emits `@@` allow rules, not just
denies (added 2026-09-19)**: for every device a category is NOT
currently applying to, it emits an allow rule from that same category's
own domain pattern -- reusing the identical suffix-anchored regex the
deny rule uses, so freeing `roblox.com` the moment Free Time starts also
frees every subdomain under it (`ecsv2.roblox.com`, `lms.roblox.com`,
anything Roblox adds later) against AdGuard's OWN independent built-in
filter, without this project ever needing to know that filter's actual
contents. See that function's own docstring for the full reasoning and
the per-device scoping guarantee (a sibling device's own schedule state
can never leak into another device's rule).

`sync_optigate_rewrite()` manages an AdGuard DNS-rewrite entry (a
completely different AdGuard feature from the custom filtering rules
the other sources feed, see common/adguard_client.py's own docstring),
not a block/allow decision at all. It now lives in
common/optigate_rewrite.py so the memorable-URL feature also works when
the `interception` profile (this module's own process) isn't running;
`sync_once()` below still calls it every cycle as a second,
now-redundant path for when that profile is running, but the
dashboard's own direct call is what makes it work by default.

`build_ech_strip_rules()` adds a FOURTH rule source to the same managed
block, for `mode='bump'` domains specifically. Not a block/allow
decision either -- it withholds just the HTTPS/SVCB-type DNS record
(via AdGuard's `$dnstype=HTTPS` modifier) for exactly the devices
actually authorized to reach that domain through Squid, so a
Cloudflare-fronted domain's Encrypted Client Hello (which lives ONLY in
that record) can't hide the real SNI from Squid's own bump/splice
decision. See that function's own docstring for the mechanism.

`build_adguard_allow_rules()` adds a FIFTH rule source: one `@@`
(allowlist) rule per admin-approved `adguard_allowlist` entry. Unlike
every rule source above (all denies, or the ECH-strip withholding),
these are the one case where this project generates an AdGuard
allowlist rule -- evaluated with priority over any blocklist match
regardless of which list produced it, which is what lets a
dashboard-approved exception hold even against AdGuard's own built-in
default filter or the uBlockOrigin extras, not just this project's own
rules. See that function's own docstring, and `adguard_allowlist`'s
schema comment (common/db.py) for why it's a separate table from
`domains`.

**`adguard_allowlist` closes TWO different kinds of block, two different
ways (2026-09-18):** for AdGuard's OWN native lists (over-threshold
category subscriptions, its built-in default filter, the uBlockOrigin
extras) -- lists this project never generates a rule for at all -- the
`@@` rule above is the only lever available, and it's confirmed to work
there (a plain block vs. a plain allow is a well-established AdGuard
precedence case). But a real production incident showed a plain `@@`
rule does NOT reliably outrank THIS project's OWN `$client=`-scoped
`$dnsrewrite` deny rules for the same client (`app-measurement.com`
re-blocked hours after its `@@` exception was confirmed live). So for
this project's own three deny-rule sources above
(`_build_domain_deny_rules()`, `build_category_deny_rules()`), an
`adguard_allowlist` entry is instead consulted directly at rule-BUILD
time, via `_excepted_ips_for_pattern()`/`_load_allowlist_by_pattern()`
below, and an excepted device's IP is simply never added to the denied
list in the first place -- no competing rule, no precedence question to
get wrong. `build_adguard_allow_rules()`'s `@@` rules stay in force only
for the native-list case they're actually needed for and proven to work
against.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
from datetime import datetime, timedelta, timezone

import adguard_client
import db
import integration_registry
import matching
import schedule_eval
import yt_block
import yt_policy
from matching import MAX_SCOPED_CATEGORY_DOMAINS
from optigate_rewrite import sync_optigate_rewrite
from periodic import PeriodicTask
from policy_class import PolicyClass, bump_eligible, classify_device, to_set_name

log = logging.getLogger("controller.adguard_sync")

# Bracket this process's own rules within AdGuard's shared custom-rules
# list so a sync can find and replace exactly its own block, leaving
# anything an admin added by hand (directly in AdGuard's own UI)
# completely untouched -- the same "dedicated space, never touch
# anything else on the box" discipline
# phase3/nftables-manager/internal/nft/knftables_adapter.go applies to
# its own nftables table, applied here to AdGuard's rules list instead.
_MARKER_BEGIN = "! === optigate managed rules -- do not edit below this line, see docs/security/overview.md ==="
_MARKER_END = "! === end optigate managed rules ==="


# common/matching.py's normalize_domain_pattern() -- shared with
# dashboard.py's own duplicate-detection on add (confirmed live
# 2026-09-18: app-measurement\.com and app\-measurement\.com were both
# added as separate rows, since the UNIQUE constraint only catches an
# EXACT string match) so both sides of any "is this the same domain"
# comparison in this project agree, instead of two independently written
# normalizers silently drifting apart. See that function's own docstring.
_normalize_pattern = matching.normalize_domain_pattern


def _load_allowlist_by_pattern(conn: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    """One `adguard_allowlist` row per normalized pattern, fetched once per
    sync cycle and shared across every rule builder below (same
    "fetch once, share" convention as `_fetch_eligible_devices()`) --
    looked up by `_excepted_ips_for_pattern()` so a single dashboard
    approval is honored by every domain/category rule that happens to
    share its pattern, not just the one it was originally approved
    against. See `adguard_allowlist`'s own schema comment (common/db.py)
    for why this table exists separately from `domains`."""
    return {
        _normalize_pattern(row["pattern"]): row
        for row in conn.execute("SELECT * FROM adguard_allowlist")
    }


def _excepted_ips_for_pattern(
    conn: sqlite3.Connection,
    pattern: str,
    eligible_devices: list[sqlite3.Row],
    allowlist_by_pattern: dict[str, sqlite3.Row],
) -> set[str]:
    """Which currently-bound eligible devices' IPs are excepted from a
    deny rule for `pattern`, per a matching `adguard_allowlist` entry --
    empty if no entry matches this exact pattern, or if one does but
    applies to none of `eligible_devices` right now (`matching.
    device_allowlist_reason()`, the same per-user/group/device precedence
    `build_adguard_allow_rules()` already uses for its own `@@` rules).

    This is the mechanism that makes a dashboard approval bulletproof
    against this project's OWN deny rules (`_build_domain_deny_rules()`,
    `build_category_deny_rules()`): the excepted device's IP is simply
    never added to the denied list in the first place, so there's no
    second AdGuard rule for the engine to rank against the deny rule --
    unlike `build_adguard_allow_rules()`'s `@@` rules (needed for AdGuard's
    OWN native lists, which this project can't edit directly), there's no
    precedence question here at all. See this module's own docstring for
    why a plain `@@` rule was found NOT to reliably outrank this project's
    own `$client=`-scoped `$dnsrewrite` deny rules for the same client."""
    entry = allowlist_by_pattern.get(_normalize_pattern(pattern))
    if entry is None:
        return set()
    return {
        device["ipv4_address"]
        for device in eligible_devices
        if matching.device_allowlist_reason(conn, device, entry) is not None
    }


def _domain_rule(pattern: str, client_ips: list[str], block_page_ip: str | None = None) -> str:
    """One AdGuard regex rule, scoped to client_ips via the `$client`
    modifier. The regex body is `common/matching.py`'s own shared
    `domain_suffix_regex_body()` -- the SAME anchoring
    `_domain_regex()` compiles for Squid's own bump/splice decision, so
    a domain is hard-denied here under precisely the same suffix-match
    rules -- translated to AdGuard's regex rule syntax (Go's RE2 engine
    via the `/regex/` rule form) by prefixing `(?i)`, RE2's inline
    case-insensitivity flag, replacing Python's separate
    `re.IGNORECASE` argument.

    If block_page_ip is given, the rule ALSO carries a `$dnsrewrite`
    modifier pointing the DNS answer at that IP instead of the plain
    default deny. That IP is expected to be running dashboard/block_page_server.py,
    which only ever answers on port 80 -- deliberately no HTTPS
    equivalent, see that module's own docstring for why showing a page
    over HTTPS to a device that was never asked to trust this project's
    CA would be worse than today's plain failure, not better.
    """
    body = f"(?i){matching.domain_suffix_regex_body(pattern)}"
    rule = f"/{body}/$client={'|'.join(client_ips)}"
    if block_page_ip:
        rule += f",dnsrewrite=NOERROR;A;{block_page_ip}"
    return rule


def _domain_rule_unscoped(pattern: str, block_page_ip: str | None = None) -> str:
    """Same regex body as `_domain_rule()` above, with NO `$client=`
    scope -- for `build_category_deny_rules()`'s case where a category
    currently applies to literally every non-BYPASS device: one plain
    rule per domain instead of one `$client=`-scoped rule per domain
    listing every device's IP is both cheaper and simpler, and is the
    common case for a category an admin marks "Block for Everyone"."""
    body = f"(?i){matching.domain_suffix_regex_body(pattern)}"
    rule = f"/{body}/"
    if block_page_ip:
        rule += f"$dnsrewrite=NOERROR;A;{block_page_ip}"
    return rule


def _domain_allow_rule(pattern: str, client_ips: list[str] | None = None) -> str:
    """One AdGuard allowlist (`@@`) rule -- same regex-body construction as
    `_domain_rule()`, `@@`-prefixed instead of carrying a deny/`$dnsrewrite`
    action. AdGuard evaluates an allowlist rule with priority over any
    blocklist match regardless of which list produced the block --
    this project's own hard-deny rules, an over-threshold category's
    native AdGuard filter subscription, AdGuard's own built-in default
    filter, or the curated uBlockOrigin extras alike -- which is what lets
    `build_adguard_allow_rules()` guarantee a dashboard-approved exception
    actually holds no matter which AdGuard mechanism would otherwise
    block it.

    `client_ips=None` (the default) means unscoped -- applies to every
    eligible device, same "cheap unscoped when it's literally everyone"
    convention `_domain_rule_unscoped()` uses; otherwise `$client=`-scoped
    to just the listed IPs.
    """
    body = f"(?i){matching.domain_suffix_regex_body(pattern)}"
    if client_ips is None:
        return f"@@/{body}/"
    return f"@@/{body}/$client={'|'.join(client_ips)}"


def _split_rule(rule: str) -> tuple[bool, str, tuple[str, ...] | None, str]:
    """Decomposes a `_domain_rule()`/`_domain_rule_unscoped()`/
    `_ech_strip_rule()`/`_domain_allow_rule()` rule string into
    `(is_allow, body, client_ips, suffix)`: whether it's an AdGuard
    allowlist rule (`@@`-prefixed), the regex body between the two `/`s,
    the `$client=` IP list (`None` if the rule is unscoped), and whatever
    modifier text follows the client list (e.g. `dnsrewrite=NOERROR;A;x.x.x.x`
    or `dnstype=HTTPS`, `''` if there is none). The body is assumed to
    contain no literal `/` -- true for every pattern this module ever
    builds a rule from, since domain patterns are dots/word characters/
    backslash-escapes only.

    `_merge_duplicate_domain_rules()` is the only caller; kept separate
    so that function's own logic reads as "group by (is_allow, body,
    suffix), union the client lists" without the string-splitting mixed
    in."""
    is_allow = rule.startswith("@@")
    if is_allow:
        rule = rule[2:]
    _, body, modifiers = rule.split("/", 2)
    if not modifiers:
        return is_allow, body, None, ""
    modifiers = modifiers[1:]  # drop the leading "$"
    if not modifiers.startswith("client="):
        return is_allow, body, None, modifiers
    rest = modifiers[len("client=") :]
    client_part, _, suffix = rest.partition(",")
    return is_allow, body, tuple(client_part.split("|")), suffix


def _rebuild_rule(is_allow: bool, body: str, client_ips: tuple[str, ...] | None, suffix: str) -> str:
    """Inverse of `_split_rule()`."""
    prefix = "@@" if is_allow else ""
    if client_ips is None:
        return f"{prefix}/{body}/${suffix}" if suffix else f"{prefix}/{body}/"
    modifiers = f"client={'|'.join(client_ips)}"
    if suffix:
        modifiers += f",{suffix}"
    return f"{prefix}/{body}/${modifiers}"


def _merge_duplicate_domain_rules(rules: list[str]) -> list[str]:
    """Collapses rules that share the identical regex body AND the
    identical trailing action (same `dnsrewrite=...`/`dnstype=...`/no
    modifier at all, AND the same allow-vs-deny polarity) into one,
    unioning their `$client=` scopes -- confirmed live against a real
    AdGuard Home instance that it applies NEITHER of two custom rules
    sharing one regex body, even when a client is correctly listed in
    both (see the internal development log's dated entry, "AdGuard drops both rules when
    two custom rules share one regex body"). This project's own rule
    sources can legitimately produce more than one rule for the same
    domain -- a `mode='bump'` domain that's ALSO present in a subscribed
    category's domain list (e.g. Crunchyroll also being in a v2fly
    Entertainment-category list) gets one rule from `build_rules()` and
    another from `build_category_deny_rules()`, with different `$client=`
    lists but the identical body and the identical `dnsrewrite=...`
    target -- so without this, AdGuard silently enforces NEITHER, for ANY
    client, which is exactly the live household bug this was written to
    close.

    Grouped by `(is_allow, body, suffix)`, not by body alone: a deny rule
    (`dnsrewrite=...`) and an ECH-strip rule (`dnstype=HTTPS`) for the
    SAME domain are a deliberate, different-purpose pair
    (`build_ech_strip_rules()`'s own docstring) and must never be merged
    into each other -- and, since `build_adguard_allow_rules()` started
    generating `@@`-prefixed allow rules, an allow rule must never merge
    with a deny rule for the same body either, or the merge would erase
    the very exception it exists to guarantee. Within a group, an
    unscoped rule (`client_ips is None`) already covers every client and
    wins outright over any scoped duplicate for the same key; otherwise
    every group member's client list is unioned, in first-seen order,
    into one rule. Non-domain-rule-shaped entries (should never occur
    here, but this stays defensive) round-trip through
    `_split_rule()`/`_rebuild_rule()` unchanged since a rule that doesn't
    collide with anything is simply a group of one.
    """
    order: list[tuple[bool, str, str]] = []
    by_key: dict[tuple[bool, str, str], list[tuple[str, ...] | None]] = {}
    for rule in rules:
        is_allow, body, client_ips, suffix = _split_rule(rule)
        key = (is_allow, body, suffix)
        if key not in by_key:
            by_key[key] = []
            order.append(key)
        by_key[key].append(client_ips)

    merged = []
    for key in order:
        is_allow, body, suffix = key
        client_lists = by_key[key]
        if any(ips is None for ips in client_lists):
            merged.append(_rebuild_rule(is_allow, body, None, suffix))
            continue
        union: list[str] = []
        seen: set[str] = set()
        for ips in client_lists:
            for ip in ips:
                if ip not in seen:
                    seen.add(ip)
                    union.append(ip)
        merged.append(_rebuild_rule(is_allow, body, tuple(union), suffix))
    return merged


# Domains a browser's own built-in "Secure DNS"/DNS-over-HTTPS toggle
# would otherwise use to silently route around every bit of DNS-tier
# enforcement in this project -- see `build_anti_doh_rules()`'s own
# docstring below for why this needed closing, and
# docs/security/overview.md section 10 for the full writeup. Not
# admin-configurable and not stored in `domains`/`categories` on
# purpose: this isn't a household content decision, it's closing a
# hole in the mechanism those tables depend on to mean anything.
_DOH_CANARY_DOMAINS = (
    # Firefox (and some Chromium-based browsers) query this exact
    # domain before auto-enabling DNS-over-HTTPS; a resolver that
    # returns NXDOMAIN for it is Mozilla's own documented signal that
    # the network doesn't want DoH auto-enabled, and they leave the
    # system resolver in place instead -- not a guess, see
    # https://support.mozilla.org/kb/canary-domain-use-application-dns-net.
    "use-application-dns.net",
)

# The handful of public DoH resolvers real browsers/OSes ship as their
# default or one-click "Secure DNS" options. Blocking these specific
# hostnames makes the easy, one-toggle bypass (Settings > Secure DNS,
# no dev tools or technical skill needed) fail closed instead of
# silently working. Not an attempt at an exhaustive list of every DoH
# provider that has ever existed -- Chrome specifically probes its own
# small hardcoded provider list and falls back to the system resolver
# if the probe fails, so blocking Chrome's own candidates is enough to
# make its automatic upgrade fail closed the same way the canary domain
# does for Firefox; a household member deliberately configuring an
# obscure, unlisted DoH provider by hand is a meaningfully different
# (and smaller) threat than "flip the setting Chrome/Firefox already
# show by default."
_DOH_PROVIDER_DOMAINS = (
    "cloudflare-dns.com",
    "mozilla.cloudflare-dns.com",
    "dns.google",
    "dns.quad9.net",
    "doh.opendns.com",
    "dns.nextdns.io",
    "doh.cleanbrowsing.org",
)


def build_anti_doh_rules() -> list[str]:
    """Unconditional, network-wide deny rules for the DoH canary/provider
    domains above. Firefox and Chrome both ship a one-click "Secure
    DNS"/DNS-over-HTTPS toggle in their own visible Settings UI; neither
    AdGuard nor `phase3/nftables-manager`'s baseline rules intercept
    plain port-443 traffic for a normal (`authenticated_v4`, non-bump)
    device -- only port 53 is redirected for that class (see
    `knftables_adapter.go`'s `baselineRules`) -- so without this, a DoH
    query sails through unfiltered and the browser uses whatever real
    IP it gets back, also over port 443, also untouched. This function
    does not fully close that class of gap (a bump-eligible device's
    port 443 traffic already gets redirected to Squid regardless of
    what IP a DoH query returns, and terminates there against an
    unconfigured domain; a NON-bump device still has no equivalent
    SNI-layer backstop) -- see docs/security/overview.md section 10 for
    the accepted residual gap.

    No `conn` parameter needed -- unlike every other rule builder in
    this module, this one reads no per-household state at all; it is
    the same fixed list for every deployment, every cycle, forever
    (until the lists above are edited by hand)."""
    return [_domain_rule_unscoped(d) for d in _DOH_CANARY_DOMAINS + _DOH_PROVIDER_DOMAINS]


def _fetch_eligible_devices(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Every currently-bound, non-BYPASS device -- the shared "who does
    AdGuard-side enforcement apply to right now" query. `sync_once()`
    calls this exactly once per cycle and threads the result into all
    device-aware builders via their own `eligible_devices` parameter,
    instead of each independently re-querying and re-classifying the
    full device list.

    LEFT JOIN from device_bindings (not INNER JOIN on devices), with
    `d.*` NULL-safe: an orphaned binding (`device_id` NULL via
    `ON DELETE SET NULL` after a device delete -- see db.py's schema
    comment) must still get a deny rule rather than silently falling
    out of the eligible-device list entirely (unrestricted DNS
    resolution would be indistinguishable from a deliberate bypass).
    `classify_device()` on an all-NULL row resolves to PREAUTH (never
    BYPASS, so it stays eligible here), and
    `matching.device_domain_reason()`/`category_applies_to_device()`
    both null-guard `device["user_id"]`/`["group_id"]` before querying,
    so an orphaned device correctly falls through to only
    globally-applied domains/categories -- the same safe default a
    genuinely-unknown device gets.

    `user_youtube_stage`: read by `build_youtube_stage_rules()`."""
    devices = conn.execute(
        """
        SELECT DISTINCT d.id, d.user_id, d.group_id, d.ignored, d.quarantined_at,
               d.is_authenticated, d.bump_enabled, (d.bypass_login OR COALESCE(g.bypass_login, 0)) AS bypass_login,
               COALESCE(g.ignored, 0) AS group_ignored, b.ipv4_address,
               u.youtube_stage AS user_youtube_stage
        FROM device_bindings b
        LEFT JOIN devices d ON d.id = b.device_id
        LEFT JOIN groups g ON g.id = d.group_id
        LEFT JOIN users u ON u.id = d.user_id
        WHERE b.active = 1
        ORDER BY b.ipv4_address
        """
    ).fetchall()
    return [row for row in devices if classify_device(row, bool(row["group_ignored"])) != PolicyClass.BYPASS]


def _build_domain_deny_rules(
    conn: sqlite3.Connection,
    mode: str,
    *,
    require_bump_eligible: bool,
    block_page_ip: str | None = None,
    eligible_devices: list[sqlite3.Row] | None = None,
    allowlist_by_pattern: dict[str, sqlite3.Row] | None = None,
) -> list[str]:
    """Shared engine behind `build_rules()` (`mode='bump'`) and
    `build_splice_deny_rules()` (`mode='splice'`) -- see each's own
    docstring for the specific invariant it enforces. For every `domains`
    row of the given `mode`, computes which currently-bound devices are
    NOT authorized for it and emits one `$client=`-scoped deny rule per
    domain (skipped entirely if nobody needs denying for it).

    A device is authorized for a domain when
    `matching.device_domain_reason()` (common/matching.py) returns
    non-None -- `is_global`, or an explicit user/group/device grant --
    AND, when `require_bump_eligible` is set, `policy_class.bump_eligible()`
    is ALSO true. `is_global` on a bump-mode domain only ever means
    "assigned to everyone", never "skip the bump-eligibility gate too"
    -- a non-bump-eligible device is still denied a global bump domain.

    A device classified `BYPASS` (`ignored=1`,
    `policy_class.classify_device()`) is excluded entirely -- never
    added to any deny rule, on any domain, regardless of mode.
    (`bypass_login` is deliberately NOT the same thing here -- see
    `classify_device()`'s own docstring; a `bypass_login` device still
    belongs to whatever user/group it's assigned to and is filtered
    normally. An admin can un-ignore a `bypass_login` device while
    leaving `bypass_login` on.) An ignored device's packets never
    actually reach AdGuard's redirected port in the first place under
    normal ARP-spoofed interception (nftables' `bypass_v4` `return` --
    see `knftables_adapter.go`), so this exclusion is defense-in-depth
    for anything that ever points a device's DNS at this box directly
    (e.g. a manually-configured upstream), not a behavior change for the
    interception path itself.

    Deliberately still not filtered by `quarantined_at` on its own: a
    quarantined device's packets are dropped outright at the network
    layer (`quarantine_v4 counter drop`) regardless of what AdGuard says,
    so it's moot either way -- left to fall through the normal
    `device_domain_reason()` check rather than special-cased.

    Scope for `mode='splice'`: only domains that HAVE a `domains` row. A
    domain with no row at all is unchanged -- deliberately still
    default-allow at the DNS tier in this pass; default-deny-for-
    unconfigured is a separate future decision.

    A device with no currently-active `device_bindings` row contributes
    no IP -- there's nothing to add a rule for yet; the same
    DHCP-staleness bound as `controller/discovery.py`'s snapshot loop
    applies here (a device's new IP is only picked up once discovery
    records it, and only enforced once the next adguard_sync cycle runs
    after that).

    Returns an empty list when there are no domains of this mode
    configured at all, or no non-BYPASS device currently has a known IP
    -- both legitimate "nothing to deny yet" states, not errors.

    `eligible_devices`: pass the result of a single
    `_fetch_eligible_devices(conn)` call to reuse it across multiple
    builders in one `sync_once()` cycle instead of each re-querying and
    re-classifying the full device list. Defaults to `None`, which
    fetches it fresh (unchanged behavior for any direct caller, e.g.
    existing tests, that doesn't pass one in).

    `allowlist_by_pattern`: same shared-fetch convention as
    `eligible_devices`, from `_load_allowlist_by_pattern()`. A device
    otherwise denied here is still excepted if it has a matching
    `adguard_allowlist` entry for this exact domain pattern (see
    `_excepted_ips_for_pattern()`'s own docstring for why this is the
    bulletproof-by-construction alternative to relying on an AdGuard `@@`
    rule to outrank this deny rule). Defaults to `None`, which fetches it
    fresh.
    """
    domains = conn.execute(
        "SELECT pattern, id, is_global FROM domains WHERE mode = ? ORDER BY id", (mode,)
    ).fetchall()
    if mode == "bump":
        # YouTube's embed host is a bump domain only so the Curated stage
        # can check each embed on a bump device. Everyone else must keep
        # resolving it -- embeds on ordinary websites -- so its DNS is
        # decided per YouTube stage by build_youtube_stage_rules() instead
        # (the internal planning notes, plan decision P2).
        domains = [d for d in domains if d["pattern"] != yt_policy.EMBED_DOMAIN_PATTERN]
    if not domains:
        return []

    if eligible_devices is None:
        eligible_devices = _fetch_eligible_devices(conn)
    if not eligible_devices:
        return []

    if allowlist_by_pattern is None:
        allowlist_by_pattern = _load_allowlist_by_pattern(conn)

    rules = []
    for domain in domains:
        denied_ips = []
        for device in eligible_devices:
            if require_bump_eligible and not bump_eligible(device):
                # A bump domain is only safe to resolve on a device whose
                # tcp/443 goes through Squid, where show/path rules apply
                # (internal #41).
                denied_ips.append(device["ipv4_address"])
                continue
            # Only the domain's own grants decide, the same check Squid's
            # helpers make, so the two tiers can't disagree. An Always
            # Allow entry no longer excepts a device here (internal #45); the
            # dashboard's Approve writes a domain grant for these instead.
            authorized = matching.device_domain_reason(conn, device, domain) is not None
            if not authorized:
                denied_ips.append(device["ipv4_address"])
        if denied_ips:
            rules.append(_domain_rule(domain["pattern"], denied_ips, block_page_ip))
    return rules


def build_rules(
    conn: sqlite3.Connection,
    block_page_ip: str | None = None,
    eligible_devices: list[sqlite3.Row] | None = None,
    allowlist_by_pattern: dict[str, sqlite3.Row] | None = None,
) -> list[str]:
    """The complete list of managed hard-deny rules for right now: one
    rule per `mode = 'bump'` domain, denying every device that isn't BOTH
    currently `bump_eligible()` (`common/policy_class.py`) AND actually
    authorized for that specific domain (`is_global`, or an explicit
    user/group/device grant -- see `_build_domain_deny_rules()`'s own
    docstring for the full algorithm).

    Selects using the actual derived `bump_eligible()` state, not the
    raw `d.bump_enabled` column -- a device can have `bump_enabled = 1`
    set without yet being `AUTHENTICATED` (e.g. a still-PREAUTH device,
    or one pre-configured for bump ahead of its first login), and such
    a device is also not yet a member of nftables' `bump_v4` set. Using
    the raw column here would resolve the real IP for a `mode='bump'`
    domain with no nftables-side redirect to Squid either -- a full,
    unfiltered bypass. Same selection approach as
    `controller/policy_state.py`: fetch the columns `bump_eligible()`
    needs and exclude only devices it actually returns True for.

    Returns an empty list when there are no bump-mode domains configured
    at all, or no device needs denying -- both legitimate "nothing to
    deny yet" states, not errors.
    """
    return _build_domain_deny_rules(
        conn, "bump", require_bump_eligible=True, block_page_ip=block_page_ip,
        eligible_devices=eligible_devices, allowlist_by_pattern=allowlist_by_pattern,
    )


def _ech_strip_rule(pattern: str, client_ips: list[str]) -> str:
    """One AdGuard rule withholding the HTTPS/SVCB-type DNS record for
    `pattern`, scoped to `client_ips` via `$client=` -- same regex-anchor
    convention as `_domain_rule()` above (matches Squid's own suffix-match
    rules exactly), but `$dnstype=HTTPS` instead of a block/dnsrewrite
    action. A/AAAA (and every other record type) for the same domain are
    completely untouched -- only the ONE record type that carries `ech=`
    and the HTTP/3 `alpn=` hint is withheld, so the client has nothing to
    build an Encrypted Client Hello or a cold QUIC attempt with, and
    falls back to a normal, visible-SNI TLS 1.3 handshake. See
    `build_ech_strip_rules()`'s own docstring for why this is needed."""
    body = f"(?i){matching.domain_suffix_regex_body(pattern)}"
    return f"/{body}/$client={'|'.join(client_ips)},dnstype=HTTPS"


def build_ech_strip_rules(
    conn: sqlite3.Connection,
    eligible_devices: list[sqlite3.Row] | None = None,
) -> list[str]:
    """Cloudflare-fronted `mode='bump'` domains (Crunchyroll, Asurascans)
    publish Encrypted Client Hello (ECH) in their DNS HTTPS/SVCB record
    -- the browser then sends a TLS ClientHello whose visible SNI is a
    generic, shared placeholder (`cloudflare-ech.com`, used by thousands
    of unrelated sites), with the real hostname encrypted inside where
    Squid cannot read it. Squid's built-in anti-spoofing check then
    validates that the visible SNI's hostname actually resolves to the
    connection's real destination IP -- which it never can for a shared
    ECH placeholder -- and kills the connection with `SECURITY ALERT:
    Host header forgery detected`, entirely inside Squid's own core
    TLS-bump machinery, before `proxy/sni_helper.py`'s own allow/deny
    logic ever runs. No Squid config directive relaxes this check; no
    ECH-aware ACL exists at any Squid version -- this is an
    acknowledged, unresolved upstream limitation, not fixable on the
    Squid side at all.

    **The fix, entirely at the DNS tier**: AdGuard's `$dnstype=HTTPS`
    modifier withholds just the HTTPS-type record for a domain, for
    exactly the devices this needs to apply to -- the client then has no
    `ech=`/`alpn=` hint to build an ECH ClientHello or attempt cold
    QUIC with at all, and falls back to a normal, visible-SNI TLS 1.3
    handshake Squid's own `sni_helper.py` can correctly bump or splice.
    A/AAAA answers, and every other domain, are completely untouched.

    AdGuard needs a brief moment to recompile its rule engine after
    `/control/filtering/set_rules` before `$dnstype=HTTPS` takes effect
    -- querying immediately after a rules change can appear to show
    nothing blocked even though the rule is correct.

    Deliberately mirrors `_build_domain_deny_rules()`'s own
    authorization check (`matching.device_domain_reason()` non-None AND
    `bump_eligible()`) but collects the ALLOWED set instead of the
    denied one: an unauthorized device already gets no resolution at all
    for a bump-mode domain (`build_rules()`'s own hard deny, evaluated
    first in the same managed block), so there's nothing to strip for
    it. A non-bump-eligible device querying the SAME domain is
    untouched -- its traffic never reaches Squid either way, so
    withholding its ECH/HTTP-3 hint would be pure downside (worse
    performance, zero benefit) for a device this was never meant to
    apply to.

    Returns an empty list when there are no bump-mode domains configured
    at all, or no eligible device is actually authorized for any of
    them -- both legitimate "nothing to strip yet" states, not errors.
    """
    domains = conn.execute("SELECT pattern, id, is_global FROM domains WHERE mode = 'bump' ORDER BY id").fetchall()
    if not domains:
        return []

    if eligible_devices is None:
        eligible_devices = _fetch_eligible_devices(conn)
    if not eligible_devices:
        return []

    rules = []
    for domain in domains:
        allowed_ips = []
        for device in eligible_devices:
            if not bump_eligible(device):
                continue
            if matching.device_domain_reason(conn, device, domain) is not None:
                allowed_ips.append(device["ipv4_address"])
        if allowed_ips:
            rules.append(_ech_strip_rule(domain["pattern"], allowed_ips))
    return rules


def build_splice_deny_rules(
    conn: sqlite3.Connection,
    block_page_ip: str | None = None,
    eligible_devices: list[sqlite3.Row] | None = None,
    allowlist_by_pattern: dict[str, sqlite3.Row] | None = None,
) -> list[str]:
    """One hard-deny rule per `mode = 'splice'` domain, scoped to every
    currently-bound device NOT authorized for it per
    `matching.device_domain_reason()` (common/matching.py) -- the DNS-tier
    enforcement of the same per-user/group/device/everyone domain
    assignment system the dashboard's Domains page already manages. No
    `bump_eligible()` gate here (unlike `build_rules()` above) -- splice
    mode is exactly the tier a non-bump device uses, and a bump-eligible
    device can browse a splice-mode domain too, so eligibility is purely
    about domain assignment, not bump status.

    Without this, the per-user/group/device/everyone content allowlist
    built on the Domains page would be enforced only for bump-mode
    domains -- a domain assigned to one kid would be reachable by every
    device on the LAN as long as it went through AdGuard instead of
    Squid, since splice is the tier most devices actually use.

    See `_build_domain_deny_rules()`'s own docstring for the full
    algorithm, the `is_global`/unconfigured-domain scope, and the
    `ignored`/BYPASS exclusion.

    Composes with `build_rules()`'s bump-mode hard-deny rules in the same
    managed block (`sync_once()` concatenates both lists) -- same
    `_domain_rule()` call, same `$client=`-scoping, same optional
    `$dnsrewrite` block-page redirect.
    """
    return _build_domain_deny_rules(
        conn, "splice", require_bump_eligible=False, block_page_ip=block_page_ip,
        eligible_devices=eligible_devices, allowlist_by_pattern=allowlist_by_pattern,
    )


def _category_domain_patterns(conn: sqlite3.Connection, category_id: int) -> list[str]:
    """A category's blocked-domain patterns minus anything matching a
    `category_overrides` row -- allow-exceptions the admin added for a
    domain the category's own list/manual additions would otherwise
    catch. Matched by pattern equality modulo backslash-escaping (not
    suffix/regex overlap) -- an MVP-scope limitation: an override still
    has to name the same domain that's actually stored in
    `category_domains`, not a broader or narrower one that happens to
    overlap it, but does NOT need to match its exact escaping.

    Confirmed live 2026-09-15: a subscription-sourced `category_domains`
    row stores its pattern pre-escaped (`youtubekids\\.com`, the raw
    upstream list's own convention), while `add_category_override()`
    stores whatever an admin actually typed in the form -- naturally the
    plain domain (`youtubekids.com`), with no expectation they'd
    hand-escape it. Comparing those two strings directly never matches,
    so an override for a subscription-sourced domain silently never
    applied at all. `_normalize()` strips every backslash before
    comparing (only ever used as a comparison key, never returned in the
    rule list itself) -- domain patterns only ever contain one
    meaningfully-escaped character (`.`), so this is a safe, general fix
    for escaped-vs-unescaped mismatches regardless of which of this
    project's several category_domains-writing paths (subscription
    sync, manual single add, bulk add) produced either side.

    `category_overrides` itself is retired as an admin-facing mechanism as
    of 2026-09-18 (see common/db.py's `_migrate()` -- existing rows were
    ported into `adguard_allowlist`, which `build_category_deny_rules()`
    now also consults directly, per-pattern, via
    `_excepted_ips_for_pattern()`); this table is normally empty going
    forward. Left in place, not removed, in case a row is ever added
    out-of-band directly against the database. Uses the module-level
    `_normalize_pattern()` -- the identical comparison key
    `_excepted_ips_for_pattern()` uses for its own `adguard_allowlist`
    lookup, so both exclusion paths agree on what counts as "the same
    domain" for the same reason."""
    overrides = {
        _normalize_pattern(row["pattern"]) for row in conn.execute(
            "SELECT pattern FROM category_overrides WHERE category_id = ?", (category_id,)
        )
    }
    return [
        row["pattern"] for row in conn.execute(
            "SELECT pattern FROM category_domains WHERE category_id = ?", (category_id,)
        )
        if _normalize_pattern(row["pattern"]) not in overrides
    ]


def build_category_deny_rules(
    conn: sqlite3.Connection,
    now: datetime | None = None,
    block_page_ip: str | None = None,
    eligible_devices: list[sqlite3.Row] | None = None,
    allowlist_by_pattern: dict[str, sqlite3.Row] | None = None,
) -> list[str]:
    """DNS-tier enforcement for every category AT OR UNDER
    `matching.MAX_SCOPED_CATEGORY_DOMAINS` -- a category over that many
    domains is handled entirely by `sync_category_subscriptions()`
    instead (see this module's docstring's Phase 8 addendum for why a
    huge list can't go through `$client=`-scoped custom rules the way
    domain-level rules do).

    For each in-scope category, resolves which currently-bound, non-BYPASS
    devices it applies to RIGHT NOW -- either unconditionally
    (`matching.category_applies_to_device()`) or via any currently-active,
    non-lockout schedule that references it
    (`schedule_eval.schedule_is_active()` +
    `matching.schedule_applies_to_device()`).

    **Current allow side (internal #38, 2026-09-27):** no suffix-wide `@@` per
    pattern any more. A category that isn't gating a device frees only the
    exact hosts AdGuard's OWN lists were recently seen blocking under its
    patterns, never SafeSearch/DoH hosts, and nothing for a category
    assigned to no one -- see `_native_block_allow_rules()`. The history
    below explains why an allow side exists at all.

    **Two rules per pattern, not one (added 2026-09-19, replaced by the
    above):** every domain
    pattern owned by an in-scope category gets a DENY rule for whoever it
    currently applies to, exactly as before, AND an ALLOW (`@@`) rule for
    every OTHER currently-bound device -- the ones the category does
    NOT currently apply to. The reasoning (from a live conversation about
    why disabling Games/Entertainment for Free Time didn't stop
    `ecsv2.roblox.com`/`lms.roblox.com` from getting blocked): this
    project's own category rule only ever concerns itself with devices it
    currently wants to DENY; when a category isn't gating a device,
    nothing is emitted for that device at all, which correctly means
    "not denied by us" but says nothing about AdGuard's OWN independent
    built-in filter, which has no concept of this household's categories
    or schedules and can (and does) separately block a domain like
    `ecsv2.roblox.com` for reasons that have nothing to do with Games or
    Entertainment. Since that domain was never actually a member of
    either category to begin with (only the parent `roblox.com` is
    stored), there was no lever at all to free it once Free Time started
    -- reactive per-subdomain `adguard_allowlist` entries were the only
    option, forever chasing whatever subdomain Roblox added next. The fix
    reuses the exact same suffix-anchored regex the deny rule already
    relies on: an `@@` rule built from the category's own `roblox.com`
    pattern matches every subdomain under it too, so freeing the PARENT
    domain the moment the category stops gating it automatically frees
    every subdomain, discovered or not, without needing to know AdGuard's
    own filter contents in advance.

    A pattern can be owned by more than one category (`roblox.com` is in
    both Games and Entertainment) -- the DENY set for a pattern is the
    UNION of every in-scope category that currently applies to a device
    and carries that pattern, computed BEFORE emitting any rule, so a
    device denied by even one currently-active category is never also
    handed an ALLOW rule for the same pattern. This also guarantees the
    per-device/user/group scoping is exact, not approximate: the ALLOW
    set for a pattern is `eligible_devices` minus that same union, so a
    device is only ever in one of the two lists, never both, and a
    sibling device's OWN independent schedule state (e.g. Alex being
    in Free Time while Sam is in School) has zero effect on Sam's
    own deny rule -- each device's membership is decided entirely by its
    own `category_applies_to_device()`/`schedule_is_active_for_device()`
    result, exactly as it already was for the deny-only version of this
    function.

    If either resulting set is literally every eligible device, emits one
    cheap unscoped rule (`_domain_rule_unscoped()`/`_domain_allow_rule()`
    with no `client_ips`) instead of a `$client=`-scoped one -- see those
    helpers' own docstrings. A category with zero currently-applicable
    devices, or zero domains once `category_overrides` are subtracted,
    contributes nothing to the deny side (but its patterns can still
    appear on the allow side via another category that shares them, or
    simply because nothing currently applies to anyone for that pattern).

    **The allow side is skipped entirely for a pattern that also has its
    own `domains` table row** (a domain that's simultaneously curated
    content -- `mode='bump'`/`'splice'` -- AND swept into a category's
    subscription list, e.g. `crunchyroll.com`). Confirmed by a real test
    failure while building this: `_build_domain_deny_rules()` denies such
    a domain for its own, unrelated reason (bump-eligibility, a
    per-user/group/device content grant) that has nothing to do with
    whether THIS category currently applies -- generating a blanket
    category-driven `@@` rule for it would fight that other, more
    specific mechanism and reopen the exact "two rules compete for one
    pattern" class of bug this project already fixed once (see
    `_merge_duplicate_domain_rules()`'s own docstring). A domain with its
    own `domains` row already has a dedicated, more specific
    authorization path, so this category-level shortcut has nothing safe
    to add for it -- the deny side is unaffected by this exclusion.

    `now` defaults to the current UTC instant; tests inject a fixed
    value, same convention as `controller/policy_state.py`'s
    `compute_desired_policy()`.

    `eligible_devices` (added 2026-09-02): same shared-fetch parameter
    as `_build_domain_deny_rules()`'s own -- see `_fetch_eligible_devices()`'s
    docstring for why this exists. Defaults to `None`, which fetches it
    fresh (unchanged behavior for any direct caller that doesn't pass
    one in).

    `allowlist_by_pattern` (added 2026-09-18): same shared-fetch
    convention, from `_load_allowlist_by_pattern()`. Applied only to the
    DENY side, PER PATTERN, not per category -- a single `adguard_allowlist`
    entry for a domain is honored by every category that happens to carry
    that same domain pattern (Adult, TikTok, Social Media, ...), which is
    exactly what makes one dashboard approval effective everywhere instead
    of needing a separate exception added to each category individually.
    See `_excepted_ips_for_pattern()`'s own docstring for the mechanism.
    Deliberately NOT subtracted from the ALLOW side's device set: a device
    excepted out of an ACTIVE category deny via a personal
    `adguard_allowlist` grant already gets its own unconditional `@@` rule
    from `build_adguard_allow_rules()` -- this function's own allow rule
    is about devices the category isn't currently restricting at all, a
    different, unrelated set. `_merge_duplicate_domain_rules()` unions any
    overlap between the two harmlessly. Defaults to `None`, which fetches
    it fresh.
    """
    if now is None:
        now = datetime.now(timezone.utc)

    categories = conn.execute("SELECT * FROM categories").fetchall()
    if not categories:
        return []

    if eligible_devices is None:
        eligible_devices = _fetch_eligible_devices(conn)
    if not eligible_devices:
        return []

    if allowlist_by_pattern is None:
        allowlist_by_pattern = _load_allowlist_by_pattern(conn)

    # Preserves _fetch_eligible_devices()'s own `ORDER BY ipv4_address`
    # ordering when a set gets turned back into a rule's IP list below --
    # matters for deterministic rule strings (tests, and a stable diff
    # against AdGuard's previous config), not for correctness itself.
    ordered_ips = [device["ipv4_address"] for device in eligible_devices]
    all_ips = set(ordered_ips)

    # Phase 1: which eligible devices does each in-scope category
    # currently apply to, and which patterns does it own. No rule is
    # emitted from inside this loop -- a pattern can be owned by more
    # than one category (roblox.com: Games AND Entertainment), so the
    # full DENY set for a pattern has to be unioned across every category
    # that carries it before Phase 2 can correctly decide who's denied
    # versus who's free.
    #
    # Keyed by the normalized pattern, not the stored spelling: the same
    # domain is stored as `app\-measurement\.com` by subscription sync and
    # `app-measurement\.com` by the single-add form, and two keys for one
    # domain produced a deny and an unscoped @@ that fought each other
    # (internal #99). `spelling_by_key` picks one stored spelling per key, the
    # most-escaped one, so the rule body is deterministic.
    denied_ips_by_pattern: dict[str, set[str]] = {}
    spelling_by_key: dict[str, str] = {}
    assigned_keys: set[str] = set()  # patterns of categories assigned to anyone (internal #38)
    for category in categories:
        domain_count = conn.execute(
            "SELECT COUNT(*) AS c FROM category_domains WHERE category_id = ?", (category["id"],)
        ).fetchone()["c"]
        if domain_count == 0 or domain_count > MAX_SCOPED_CATEGORY_DOMAINS:
            continue

        patterns = _category_domain_patterns(conn, category["id"])
        if not patterns:
            continue
        if _category_is_assigned(conn, category):
            assigned_keys.update(_normalize_pattern(p) for p in patterns)

        gating_schedules = conn.execute(
            "SELECT s.* FROM schedule_categories sc JOIN schedules s ON s.id = sc.schedule_id "
            "WHERE sc.category_id = ? AND s.lockout_all = 0",
            (category["id"],),
        ).fetchall()

        applicable_ips = []
        for device in eligible_devices:
            applies = matching.category_applies_to_device(conn, device, category)
            if not applies:
                for schedule in gating_schedules:
                    # schedule_is_active_for_device() (not the bare
                    # schedule_is_active()) so a Phase 12 schedule_overrides
                    # row -- e.g. a kid manually shifted into Free Time --
                    # can suppress a gating schedule here exactly like it
                    # suppresses one in policy_state.py's nftables lockout
                    # overlay.
                    if schedule_eval.schedule_is_active_for_device(
                        conn, schedule, device, now
                    ) and matching.schedule_applies_to_device(conn, device, schedule):
                        applies = True
                        break
            if applies:
                applicable_ips.append(device["ipv4_address"])

        # Deliberately NOT skipped when applicable_ips is empty (e.g.
        # everyone is currently in Free Time at once): Phase 2 needs
        # every in-scope category's patterns registered regardless, or a
        # category that currently applies to nobody would never get its
        # ALLOW rule emitted either -- exactly the case (nobody currently
        # restricted) where actively freeing it against AdGuard's own
        # native filter matters most. `.update(applicable_ips)` is a
        # harmless no-op on an empty list; `setdefault()` alone still
        # registers the pattern's key.
        for pattern in patterns:
            key = _normalize_pattern(pattern)
            current = spelling_by_key.get(key)
            if current is None or (pattern.count("\\"), pattern) > (current.count("\\"), current):
                spelling_by_key[key] = pattern
            denied_ips_by_pattern.setdefault(key, set()).update(applicable_ips)

    # A pattern that ALSO has its own `domains` table row (a domain that's
    # simultaneously curated content -- mode='bump'/'splice' -- AND swept
    # into a category's subscription list, e.g. crunchyroll.com) must
    # never get an auto-generated ALLOW rule from this function: that
    # would fight `_build_domain_deny_rules()`'s own, unrelated
    # authorization axis (bump-eligibility, per-user/group/device content
    # grants) with a blanket "this category doesn't currently apply"
    # rule that has nothing to do with WHY the domains-table deny exists.
    # Confirmed by a real test failure: crunchyroll.com denied by
    # build_rules() for a non-bump-eligible device coexisted with an
    # unscoped @@ rule from this function (Entertainment applying to
    # nobody), reopening exactly the "two competing rules for one
    # pattern" class of bug this project already fixed once. Simplest
    # correct fix: skip the allow side entirely for a pattern that has
    # its own `domains` row at all -- that domain already has a
    # dedicated, more specific authorization mechanism, so this
    # category-level shortcut has nothing useful to add for it anyway.
    domains_by_pattern = {
        _normalize_pattern(row["pattern"]): row for row in conn.execute("SELECT * FROM domains ORDER BY id DESC")
    }
    domains_patterns = set(domains_by_pattern)

    # Phase 2: one DENY rule and one ALLOW rule per pattern that any
    # in-scope category currently owns (whether or not that category
    # itself currently applies to anyone -- an owned-but-inactive
    # pattern still needs its ALLOW rule so devices nobody is currently
    # restricting stay actively freed against AdGuard's own native lists,
    # not merely un-denied).
    rules = []
    for key, denied_ips in denied_ips_by_pattern.items():
        pattern = spelling_by_key[key]
        curated = domains_by_pattern.get(key)
        if curated is not None:
            # A site with its own Domains-page row: its grants, not Always
            # Allow, decide who is excepted, the same check Squid makes
            # (internal #45).
            excepted_ips = {
                d["ipv4_address"] for d in eligible_devices
                if matching.device_domain_reason(conn, d, curated) is not None
            }
        else:
            excepted_ips = _excepted_ips_for_pattern(conn, pattern, eligible_devices, allowlist_by_pattern)
        final_denied_ips = denied_ips - excepted_ips if excepted_ips else denied_ips
        if final_denied_ips:
            ordered_denied = [ip for ip in ordered_ips if ip in final_denied_ips]
            if len(ordered_denied) == len(eligible_devices):
                rules.append(_domain_rule_unscoped(pattern, block_page_ip))
            else:
                rules.append(_domain_rule(pattern, ordered_denied, block_page_ip))

    rules.extend(
        _native_block_allow_rules(
            conn, denied_ips_by_pattern, spelling_by_key, assigned_keys - domains_patterns,
            ordered_ips, now,
        )
    )
    return rules


def _exact_hosts_rule(hosts: tuple[str, ...], client_ips: list[str], block_page_ip: str | None = None) -> str:
    """One `$client=`-scoped rule denying exactly these host names (no
    subdomains). Same rule shape as `_domain_rule()`, so
    `_merge_duplicate_domain_rules()` can parse and merge it."""
    body = "(?i)^(?:" + "|".join(re.escape(host) for host in hosts) + ")$"
    rule = f"/{body}/$client={'|'.join(client_ips)}"
    if block_page_ip:
        rule += f",dnsrewrite=NOERROR;A;{block_page_ip}"
    return rule


def _embed_safesearch_exempt_rule(client_ips: list[str]) -> str:
    """An allow rule for the embedded player's host, address lookups only,
    scoped to `client_ips`. AdGuard's safe search answers that host with
    YouTube's Restricted Mode address, and Restricted Mode refuses many
    videos a parent approved ("This video is restricted"); a matching `@@`
    rule makes AdGuard skip safe search for the name. `dnstype=A|AAAA`
    leaves the HTTPS-record strip (`build_ech_strip_rules()`) in force,
    which an untyped allow rule would cancel. Confirmed on a live AdGuard
    with safe search on. Nothing is opened that the proxy doesn't check:
    these devices are bump-eligible, so every embed request is still
    matched against the approved list."""
    body = f"(?i)^{re.escape(yt_policy.EMBED_HOST)}$"
    return f"@@/{body}/$client={'|'.join(client_ips)},dnstype=A|AAAA"


def build_youtube_stage_rules(
    conn: sqlite3.Connection,
    block_page_ip: str | None = None,
    eligible_devices: list[sqlite3.Row] | None = None,
    now: datetime | None = None,
) -> list[str]:
    """The YouTube integration's DNS side (the internal design notes):
    each device of a person the integration is switched on for gets the
    exact host names `yt_policy.dns_deny_hosts()` lists -- YouTube's
    sites, plus the embedded player's host when the device isn't
    bump-eligible (no proxy check is possible) or when YouTube is blocked
    for it right now by a category, schedule or domain rule
    (`yt_block.youtube_blocked_now()`: "no YouTube during School" stops
    the Watch page too). Devices needing the same hosts share one rule --
    one rule per distinct host list, never two rules with the same body
    (AdGuard enforces neither of two rules sharing a body; see
    `_merge_duplicate_domain_rules()`).

    A device the Watch page may play on (switched on, bump-eligible, not
    blocked right now) also gets `_embed_safesearch_exempt_rule()`: what a
    parent approved plays even with AdGuard's safe search on (owner
    decision 2026-10-03, found in the production test).

    Nothing at all while the household switch is off, and nothing for a
    device whose person isn't switched on: the integration is optional and
    must change nothing for anyone who doesn't use it. No YouTube Kids
    host is ever named. BYPASS devices are already excluded from
    `eligible_devices`."""
    if not integration_registry.enabled(conn, integration_registry.YOUTUBE):
        return []
    if eligible_devices is None:
        eligible_devices = _fetch_eligible_devices(conn)
    if now is None:
        now = datetime.now(timezone.utc)
    groups: dict[tuple[str, ...], list[str]] = {}
    player_ips: list[str] = []   # devices the Watch page may play on
    for device in eligible_devices:
        stage = yt_policy.normalize_stage(device["user_youtube_stage"])
        if stage is None:
            continue
        hosts = yt_policy.dns_deny_hosts(
            stage, bump_eligible(device), yt_block.youtube_blocked_now(conn, device, now)
        )
        if hosts:
            groups.setdefault(hosts, []).append(device["ipv4_address"])
        if yt_policy.EMBED_HOST not in hosts:
            player_ips.append(device["ipv4_address"])
    rules = [_exact_hosts_rule(hosts, ips, block_page_ip) for hosts, ips in sorted(groups.items())]
    if player_ips:
        rules.append(_embed_safesearch_exempt_rule(player_ips))
    return rules


# How far back _native_block_allow_rules() looks for hosts AdGuard's own
# lists blocked, and how many distinct hosts it considers.
NATIVE_BLOCK_LOOKBACK_DAYS = 30
NATIVE_BLOCK_HOST_LIMIT = 2000

# Hosts never given an allow rule by _native_block_allow_rules(): an @@
# match makes AdGuard skip its SafeSearch/Restricted Mode rewrite and Safe
# Browsing for that host, and must never reopen a DoH endpoint the
# anti-DoH baseline blocks (internal #38).
_NEVER_AUTO_ALLOW = re.compile(
    r"(?:^|\.)(?:google\.[a-z.]+|youtube\.com|youtube-nocookie\.com|youtubei?\.googleapis\.com"
    r"|bing\.com|duckduckgo\.com|yandex\.[a-z.]+|pixabay\.com|ecosia\.org)$"
)


def _category_is_assigned(conn: sqlite3.Connection, category: sqlite3.Row) -> bool:
    """Whether a category applies to anyone at all, now or on a schedule.
    One that doesn't must not free anything (internal #38)."""
    if category["is_global"]:
        return True
    for table in ("category_users", "category_groups", "category_devices", "schedule_categories"):
        if conn.execute(f"SELECT 1 FROM {table} WHERE category_id = ? LIMIT 1", (category["id"],)).fetchone():
            return True
    return False


def _host_allow_rule(host: str, client_ips: list[str] | None = None) -> str:
    """An @@ rule for exactly `host`, not its subdomains."""
    body = f"(?i)^{re.escape(host)}$"
    if client_ips is None:
        return f"@@/{body}/"
    return f"@@/{body}/$client={'|'.join(client_ips)}"


def _pattern_covers(key: str, spelling: str, host: str) -> bool:
    if re.fullmatch(r"[a-z0-9.-]+", key):  # a literal domain: no regex needed
        return host == key or host.endswith("." + key)
    rx = matching._domain_regex(spelling)
    return rx is not None and matching._search_with_timeout(rx, host)


def _native_block_allow_rules(
    conn: sqlite3.Connection,
    denied_ips_by_pattern: dict[str, set[str]],
    spelling_by_key: dict[str, str],
    free_keys: set[str],
    ordered_ips: list[str],
    now: datetime,
) -> list[str]:
    """Frees what AdGuard's OWN lists block under a category that isn't
    currently gating a device -- the Free Time case: Games off, yet
    `ecsv2.roblox.com` still blocked by AdGuard's built-in tracker filter.

    Used to be one suffix-wide @@ per category pattern for every device
    the category wasn't gating (2026-09-19). An allowlist rule beats
    every non-$important block from any list, so that also cancelled
    large (native-subscription) categories, the anti-DoH baseline and
    SafeSearch/Restricted Mode for whole domain trees, even for a
    category assigned to no one (internal #38). Now it allows only exact hosts
    the Report back-fill recorded as blocked by AdGuard's own lists
    (`dns_native_filter_deny`, dashboard/adguard_report_sync.py) in the
    last NATIVE_BLOCK_LOOKBACK_DAYS, under a pattern of an assigned
    category (`free_keys`), and only for devices that no active category
    rule covering that host denies. A newly blocked subdomain is blocked
    until the back-fill logs it, then freed on the next sync.
    """
    if not free_keys or not ordered_ips:
        return []
    since = (now - timedelta(days=NATIVE_BLOCK_LOOKBACK_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    hosts = [
        r[0] for r in conn.execute(
            "SELECT DISTINCT lower(domain) FROM access_log WHERE reason = 'dns_native_filter_deny' AND ts >= ? "
            "ORDER BY 1 LIMIT ?",
            (since, NATIVE_BLOCK_HOST_LIMIT),
        )
        if r[0]
    ]
    doh = tuple(_DOH_PROVIDER_DOMAINS)
    all_ips = set(ordered_ips)
    rules = []
    for host in hosts:
        host = host.rstrip(".")
        if _NEVER_AUTO_ALLOW.search(host) or any(host == d or host.endswith("." + d) for d in doh):
            continue
        covering = [k for k in denied_ips_by_pattern if _pattern_covers(k, spelling_by_key[k], host)]
        if not any(k in free_keys for k in covering):
            continue
        denied: set[str] = set().union(*(denied_ips_by_pattern[k] for k in covering))
        allowed = [ip for ip in ordered_ips if ip in all_ips - denied]
        if allowed:
            rules.append(_host_allow_rule(host, None if len(allowed) == len(ordered_ips) else allowed))
    return rules


def build_adguard_allow_rules(
    conn: sqlite3.Connection, eligible_devices: list[sqlite3.Row] | None = None
) -> list[str]:
    """One `@@` (allowlist) rule per `adguard_allowlist` row, scoped to
    whichever currently-bound eligible devices `matching.device_allowlist_reason()`
    authorizes for it -- the dashboard-driven guarantee that an
    admin-approved exception holds regardless of which AdGuard mechanism
    would otherwise have blocked it (this project's own hard-deny rules,
    an over-threshold category's native filter subscription, AdGuard's
    own built-in default filter, or the uBlockOrigin extras). See
    `adguard_allowlist`'s own schema comment (common/db.py) for why this
    is a separate table from `domains` rather than folded into it.

    Same "cheap unscoped rule when it's literally everyone eligible"
    convention as `build_category_deny_rules()` above. Returns an empty
    list when there are no allowlist entries at all, or no eligible
    device currently qualifies for any of them -- both legitimate
    "nothing to allow yet" states, not errors.
    """
    entries = conn.execute("SELECT * FROM adguard_allowlist ORDER BY id").fetchall()
    # An entry for a site with its own Domains-page row gets no @@ rule:
    # that row's grants decide access on both tiers (internal #45). With no
    # block-page IP the deny is a plain block, which @@ would override,
    # letting DNS allow what Squid still refuses.
    curated = {_normalize_pattern(r["pattern"]) for r in conn.execute("SELECT pattern FROM domains")}
    entries = [e for e in entries if _normalize_pattern(e["pattern"]) not in curated]
    if not entries:
        return []

    if eligible_devices is None:
        eligible_devices = _fetch_eligible_devices(conn)
    if not eligible_devices:
        return []

    rules = []
    for entry in entries:
        applicable_ips = [
            device["ipv4_address"]
            for device in eligible_devices
            if matching.device_allowlist_reason(conn, device, entry) is not None
        ]
        if not applicable_ips:
            continue
        if len(applicable_ips) == len(eligible_devices):
            rules.append(_domain_allow_rule(entry["pattern"]))
        else:
            rules.append(_domain_allow_rule(entry["pattern"], applicable_ips))
    return rules


def sync_category_subscriptions(
    conn: sqlite3.Connection, base_url: str, username: str, password: str,
    now: datetime | None = None, timeout: float = adguard_client.DEFAULT_TIMEOUT,
) -> None:
    """Keeps AdGuard Home's own native filter subscriptions in sync for
    every category OVER `matching.MAX_SCOPED_CATEGORY_DOMAINS` (a category
    at or under it is handled by `build_category_deny_rules()` instead,
    and skipped here) -- see this module's docstring's Phase 8 addendum
    for why a huge list needs AdGuard's own filtering engine rather than
    this project's `$client=`-scoped custom rules.

    Only two things can make an over-threshold category's subscription
    ENABLED: `categories.is_global` set directly (always enabled), or an
    `is_global`, non-`lockout_all` schedule referencing it via
    `schedule_categories` whose window is currently active
    (`schedule_eval.schedule_is_active()`) -- enabled only while that
    window is open. **This function does not, and cannot, enforce a
    per-user/device/group scoping for an over-threshold category** -- the
    dashboard's category routes (`dashboard/dashboard.py`) are
    responsible for never letting one be configured that way in the first
    place; a category assigned any other way would be silently
    under-enforced by the two-driver check above, so that configuration
    must never reach this function.

    Adds a subscription that doesn't exist in AdGuard yet
    (`adguard_client.add_filter_url()`), or flips `enabled` on one that
    already exists and disagrees with the computed state
    (`adguard_client.set_filter_url_enabled()`) -- never removes a
    subscription once added (disabling is sufficient, and removing would
    lose AdGuard's own last-fetched/rule-count state for no benefit).

    **NOT yet verified live** -- see `common/adguard_client.py`'s own note
    on the three functions this calls.
    """
    if now is None:
        now = datetime.now(timezone.utc)

    categories = conn.execute(
        "SELECT * FROM categories WHERE subscription_url IS NOT NULL AND subscription_url != ''"
    ).fetchall()
    over_threshold = []
    for category in categories:
        domain_count = conn.execute(
            "SELECT COUNT(*) AS c FROM category_domains WHERE category_id = ?", (category["id"],)
        ).fetchone()["c"]
        if domain_count > MAX_SCOPED_CATEGORY_DOMAINS:
            over_threshold.append(category)
    if not over_threshold:
        return

    current_filters = {
        f["url"]: f for f in adguard_client.get_filters_status(base_url, username, password, timeout=timeout)
    }

    for category in over_threshold:
        should_enable = bool(category["is_global"])
        if not should_enable:
            # Deliberately still the bare schedule_is_active() clock check,
            # not schedule_is_active_for_device() -- a Phase 12 override
            # targets one specific user/group/device, but this function
            # can only ever enable/disable an AdGuard native filter
            # household-wide (see this function's own docstring on why an
            # over-threshold category can't be per-client scoped at all).
            # There's no single device to evaluate an override against
            # here, so a per-target override structurally cannot apply to
            # this path -- a schedule that's also is_global with an
            # over-threshold category is expected to stay clock-driven.
            gating_schedules = conn.execute(
                "SELECT s.* FROM schedule_categories sc JOIN schedules s ON s.id = sc.schedule_id "
                "WHERE sc.category_id = ? AND s.lockout_all = 0 AND s.is_global = 1",
                (category["id"],),
            ).fetchall()
            should_enable = any(schedule_eval.schedule_is_active(conn, s, now) for s in gating_schedules)

        url = category["subscription_url"]
        existing = current_filters.get(url)
        if existing is None:
            adguard_client.add_filter_url(base_url, username, password, category["name"], url, timeout=timeout)
            if not should_enable:
                adguard_client.set_filter_url_enabled(
                    base_url, username, password, url, category["name"], False, timeout=timeout
                )
        elif bool(existing.get("enabled")) != should_enable:
            adguard_client.set_filter_url_enabled(
                base_url, username, password, url, category["name"], should_enable, timeout=timeout
            )


def _strip_managed_block(rules: list[str]) -> list[str]:
    """Remove a previously-synced managed block from AdGuard's rules
    list, keeping everything else (an admin's own manually-added rules,
    in whatever order they were in) exactly as-is."""
    if _MARKER_BEGIN not in rules:
        return list(rules)
    start = rules.index(_MARKER_BEGIN)
    try:
        end = rules.index(_MARKER_END, start)
        return rules[:start] + rules[end + 1 :]
    except ValueError:
        # A begin marker with no matching end (hand-edited AdGuard
        # rules, or an interrupted previous sync) -- drop from the
        # begin marker to the end of the list rather than leave a
        # dangling, unterminated block sitting there forever.
        return rules[:start]


def sync_safesearch(
    conn: sqlite3.Connection, base_url: str, username: str, password: str, timeout: float = adguard_client.DEFAULT_TIMEOUT
) -> None:
    """Reconciles AdGuard Home's own native SafeSearch/Restricted-Mode
    master toggle against this project's `settings.safesearch_enabled`
    key (dashboard's Settings page), same "recompute and reconcile
    every cycle" discipline as everything else in this module.

    Network-wide only, matching Bark Home's own behavior exactly --
    there is no per-user/group/device equivalent here, unlike
    categories/schedules elsewhere in this module.

    Deliberately touches ONLY the `enabled` field, never the per-service
    booleans (`google`/`youtube`/`bing`/etc.) -- those are left exactly
    as AdGuard's own status reports them, so an admin who has gone into
    AdGuard's own UI and turned off, say, `pixabay` specifically keeps
    that choice untouched by this project's own reconciliation. This
    project only ever offers the one master on/off from its own
    Settings page.
    """
    desired = db.get_setting(conn, "safesearch_enabled", "0") == "1"
    current = adguard_client.get_safesearch_status(base_url, username, password, timeout=timeout)
    if bool(current.get("enabled")) == desired:
        return
    payload = dict(current)
    payload["enabled"] = desired
    adguard_client.set_safesearch_settings(base_url, username, password, payload, timeout=timeout)


class QuarantineAnswers:
    """The one rule for devices the firewall holds in quarantine (a pause,
    a lockout schedule, a caught MAC copy): every name they ask for is
    answered with this box's own address.

    The firewall lets a quarantined device reach two things: the box's
    ports 80 and 443, for the Troubleshooting Page and the Kids Dashboard,
    and AdGuard, so `optigate.home` resolves (nftables-manager's
    quarantineRules, internal #174). This rule is what keeps that DNS door from
    being a way out: AdGuard answers from the rule and looks nothing up
    upstream for these clients, so a lookup cannot carry data to a server
    outside. It also sends a plain-http visit to any site to this box,
    which answers with the Troubleshooting Page.

    The clients are read from the stored desired policy, the same list
    nftables-manager fills `quarantine_v4` from, so the two never
    disagree about who is quarantined. With no known address for the box
    the firewall opens nothing, and there is no rule."""

    EVERY_NAME = ".*"

    def __init__(self, conn: sqlite3.Connection, block_page_ip: str | None) -> None:
        self._conn = conn
        self._block_page_ip = block_page_ip

    def clients(self) -> list[str]:
        row = self._conn.execute(
            "SELECT desired_policy_json FROM interception_runtime WHERE singleton_id = 1"
        ).fetchone()

        if row is None or not row["desired_policy_json"]:
            return []

        return sorted(set(json.loads(row["desired_policy_json"]).get(to_set_name(PolicyClass.QUARANTINE), [])))

    def rules(self) -> list[str]:
        clients = self.clients()

        if not clients or not self._block_page_ip:
            return []

        return [f"/{self.EVERY_NAME}/$client={'|'.join(clients)},dnsrewrite=NOERROR;A;{self._block_page_ip}"]


def sync_once(
    conn: sqlite3.Connection, base_url: str, username: str, password: str, block_page_ip: str | None = None
) -> int:
    """One full sync cycle. Returns the number of managed CUSTOM rules
    currently in force -- does not count native filter-subscription
    toggles from `sync_category_subscriptions()` or the SafeSearch
    master toggle from `sync_safesearch()`, separate mechanisms each
    with their own success/failure shape. Never 0:
    `build_anti_doh_rules()`'s fixed baseline is always included, so
    the minimum healthy count is `len(build_anti_doh_rules())`, not 0
    -- see that function's own docstring before assuming an empty
    managed block still means "nothing to deny."

    Fetches the eligible-device list, and the adguard_allowlist-by-pattern
    map, ONCE each and shares them across all device-aware builders below,
    instead of each independently re-querying -- see
    `_fetch_eligible_devices()`'s and `_load_allowlist_by_pattern()`'s own
    docstrings.

    Skips the write to AdGuard entirely when `new_rules == current`.
    `set_custom_rules()` has no incremental update API (see its own
    docstring) -- every call is a full tear-down-and-rebuild of
    AdGuard's entire custom-rules engine, and AdGuard needs a brief
    moment to recompile after that. A query landing inside that
    recompile window can resolve the real IP for a domain that should
    be denied, and the client's own DNS cache then serves that answer
    for its own TTL, long after the (never-actually-changed) rule is
    back in force -- so writing only when something actually changed
    matters for correctness, not just efficiency. The self-correcting
    property (an admin's own AdGuard-side edit outside this project, or
    any external drift, gets caught and overwritten) is unchanged,
    since `current` is still read fresh every cycle either way; only
    the WRITE is now conditional.
    """
    # Four independent AdGuard settings, each with its own failure. One
    # failing used to stop the rest: a rejected filter-list URL left
    # SafeSearch and the optigate.home rewrite unsynced, and a bad schedule
    # row stopped all four (internal #51). Every step now runs; the first error
    # is re-raised afterwards so run_loop still reports the cycle as failed.
    errors: list[Exception] = []
    managed_count = 0
    try:
        managed_count = _sync_custom_rules(conn, base_url, username, password, block_page_ip)
    except Exception as exc:  # re-raised below, after the other steps have run
        log.warning("adguard_sync: custom rules not synced: %s", exc)
        errors.append(exc)
    for step in (
        lambda: sync_category_subscriptions(conn, base_url, username, password),
        lambda: sync_safesearch(conn, base_url, username, password),
        lambda: sync_optigate_rewrite(conn, base_url, username, password, block_page_ip),
    ):
        try:
            step()
        except Exception as exc:  # re-raised below
            log.warning("adguard_sync: step failed: %s", exc)
            errors.append(exc)
    if errors:
        raise errors[0]
    return managed_count


def _sync_custom_rules(
    conn: sqlite3.Connection, base_url: str, username: str, password: str, block_page_ip: str | None
) -> int:
    """Builds this project's managed custom-rule block and writes it to
    AdGuard if it changed. Returns the number of managed rules."""
    eligible_devices = _fetch_eligible_devices(conn)
    allowlist_by_pattern = _load_allowlist_by_pattern(conn)
    managed = _merge_duplicate_domain_rules(
        build_rules(conn, block_page_ip, eligible_devices=eligible_devices, allowlist_by_pattern=allowlist_by_pattern)
        + build_splice_deny_rules(
            conn, block_page_ip, eligible_devices=eligible_devices, allowlist_by_pattern=allowlist_by_pattern
        )
        + build_category_deny_rules(
            conn, block_page_ip=block_page_ip, eligible_devices=eligible_devices,
            allowlist_by_pattern=allowlist_by_pattern,
        )
        + build_youtube_stage_rules(conn, block_page_ip, eligible_devices=eligible_devices)
        + build_anti_doh_rules()
        + build_ech_strip_rules(conn, eligible_devices=eligible_devices)
        + build_adguard_allow_rules(conn, eligible_devices=eligible_devices)
        + QuarantineAnswers(conn, block_page_ip).rules()
    )
    current = adguard_client.get_custom_rules(base_url, username, password)
    preserved = _strip_managed_block(current)

    new_rules = preserved if not managed else preserved + [_MARKER_BEGIN, *managed, _MARKER_END]
    if new_rules != current:
        adguard_client.set_custom_rules(base_url, username, password, new_rules)
    return len(managed)


def run_loop(
    interval: float,
    base_url: str,
    username: str,
    password: str,
    block_page_ip: str | None = None,
    on_error=None,
    on_success=None,
) -> PeriodicTask:
    """Starts `sync_once()` running on a fixed interval, on its own
    background thread, until the returned `PeriodicTask.stop()` is
    called -- same shape as `controller/discovery.py`'s `run_loop()`,
    including the same reason for opening its own DB connection lazily
    on the background thread rather than accepting one from the caller
    (see that module's docstring: `sqlite3.Connection` objects are only
    usable from the thread that created them).

    A failed sync (AdGuard unreachable, a transient HTTP error) is
    reported via `on_error` rather than killing the loop, same as every
    other periodic task in this codebase -- a temporarily-unreachable
    AdGuard means the PREVIOUSLY-pushed rules stay in effect, not a
    reason to stop trying. That is NOT fully fail-closed (internal #51): the
    managed rules name devices by IP (`$client=<IP>`), so a device that
    gets a new IP, or newly authenticates, while syncs keep failing is
    covered by no rule until one succeeds. The failures are visible as
    `adguard_sync` rows on the Events page.
    """
    state: dict[str, sqlite3.Connection] = {}

    def task() -> None:
        conn = state.get("conn")
        if conn is None:
            import db  # local import: mirrors discovery.run_loop's own lazy `import db`

            conn = db.get_conn()
            db.init_db_once(conn)
            state["conn"] = conn
        sync_once(conn, base_url, username, password, block_page_ip)

    pt = PeriodicTask(interval, task, on_error=on_error, on_success=on_success, thread_name="adguard-sync")
    pt.start()
    return pt

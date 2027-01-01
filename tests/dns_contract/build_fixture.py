#!/usr/bin/env python3
"""The DNS contract fixture (docs/testing/overview.md, "The DNS contract fixture"): one household,
the policy.json the controller compiles for it, and the decision for each of CASES from
reference_decide(), the decision order in plain Python. The OptiGate DNS App's engine must reach the
same decisions from the same files.

Categories are pinned at fixed domains_version values: a change to a category's entries in
create_household() needs a new pinned version too, or the exporter keeps the old set file (the
drift test then fails).

The household's filter lists are pinned the same way (FILTER_LISTS, each with its version): main()
compiles each list's rules into sets/filterlist-<id>.hset and .rules with the controller's own compiler
and the household's own $client names (write_filter_list_files()), so a change to the rules needs a new
pinned version too. List 1 is the household's own (no address); list 2 is fetched, so its custom answers
apply only when the policy's rewrite_scope is "all".

Regenerate after an intended change to the compiler or the household, then commit the result:
    python tests/dns_contract/build_fixture.py --write
"""
from __future__ import annotations

import ipaddress
import json
import re
import contextlib
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
for _folder in ("common", "controller", "tests"):
    if str(REPO / _folder) not in sys.path:
        sys.path.insert(0, str(REPO / _folder))

import db  # noqa: E402
import dns_layout  # noqa: E402
import dns_policy  # noqa: E402
import dns_sets  # noqa: E402
import filter_lists_sync  # noqa: E402
import hashed_set  # noqa: E402
from hashed_set_reader import HashedSetReader  # noqa: E402
import policy_state  # noqa: E402
import yt_policy  # noqa: E402
from client_refs import ClientDirectory  # noqa: E402
from filter_lists import FilterListFiles  # noqa: E402
from filterlist_parser import RECORD_TYPES  # noqa: E402
from service_catalog import CatalogService, ServiceCatalog, ServiceCatalogStore  # noqa: E402
from service_categories import ServiceCategories  # noqa: E402

NOW = datetime(2026, 10, 7, 12, 0, tzinfo=timezone.utc)
BLOCK_PAGE_IP = "192.168.1.200"
GENERATED_AT = "2026-10-07T12:00:00Z"
POLICY_PATH = HERE / "policy.json"
DECISIONS_PATH = HERE / "decisions.json"
SETS_PATH = HERE / dns_layout.SETS_DIR
CATEGORY_REASON = "dns_category_deny"
FILTER_LIST_REASON = "dns_native_filter_deny"
REWRITE_REASON = "dns_filter_rewrite"

# The household's local filter list, pinned at a fixed version like the categories (above 2**32 too).
FILTER_LIST_ID = 1
FILTER_LIST_VERSION = 6000000002
FILTER_LIST_RULES = "\n".join([
    "! Household ads: a local list, compiled like a fetched one",
    "||ads.example^",
    "@@||ok.ads.example^",
    "||tracker.example^$important",
    "@@||tracker.example^",
    r"/^promo[0-9]+\.example$/",
    "0.0.0.0 exact.example",
    "||203.0.113.7^",
    "||homework.example^$client=person:Alex",
    "||video.example^$client=~TV",
    "||chat.example^$client=192.168.1.30",
    "||v6only.example^$dnstype=AAAA",
    "||lockdown.example^$denyallow=open.lockdown.example",
    "||nas.example^$dnsrewrite=192.168.1.60",
    "192.168.1.61 media.example",
    "||photos.example^$dnsrewrite=192.168.1.62",
    "||gone.example^$dnsrewrite=NXDOMAIN",
    "||mail.example^$dnsrewrite=NOERROR;MX;10 mx.mail.example",
    "||mistake.example^",
])

# A list fetched from an address, so not the household's own, pinned the same way: a $badfilter for list
# 1's ||mistake.example^, custom answers (one out of scope, two block-like), an exception for list 1's answer,
# a group's rule, and two rules on answers.
SHARED_LIST_ID = 2
SHARED_LIST_VERSION = 6000000003
SHARED_LIST_URL = "https://lists.example/shared.txt"
SHARED_LIST_RULES = "\n".join([
    "! Shared list: fetched, so its own custom answers wait for the scope",
    "||mistake.example^$badfilter",
    "||redirect.example^$dnsrewrite=203.0.113.50",
    "||refuse.example^$dnsrewrite=REFUSED",
    "||sinkhole.example^$dnsrewrite=0.0.0.0",
    "@@||photos.example^$dnsrewrite",
    "||tvguide.example^$client=group:TVs",
    "||2001:db8::7^",
    "||sbs.example^$ipaddress=203.0.113.9",
])

# Each list: (id, rules, pinned version).
# A blocked service (id 3, "Relay", everyone's) whose rules all ask for NXDOMAIN, as Apple asks of a network that
# blocks iCloud Private Relay: its category answers NXDOMAIN instead of blocking.
RELAY_SERVICE = CatalogService("relay", "Relay", "privacy", (
    "||mask.relay.example^$dnsrewrite=NXDOMAIN",
    "||relay.tiktok.com^$dnsrewrite=NXDOMAIN",
    "||relay.bigsite.example^$dnsrewrite=NXDOMAIN",
))

FILTER_LISTS = ((FILTER_LIST_ID, FILTER_LIST_RULES, FILTER_LIST_VERSION),
                (SHARED_LIST_ID, SHARED_LIST_RULES, SHARED_LIST_VERSION))

# .10 Alex's tablet (no SSL-Bump), .20 Alex's laptop (bump-eligible), .30 Sam's phone,
# .40 a TV in group TVs, .50 Kim's tablet (Kim is paused, so the firewall quarantines it),
# .99 a device OptiGate doesn't know. Alex is switched on for YouTube.
CASES = [
    ("192.168.1.10", "crunchyroll.com", "A"),             # bump domain, not bump-eligible: block page
    ("192.168.1.20", "crunchyroll.com", "A"),             # bump-eligible and granted: allow
    ("192.168.1.20", "www.crunchyroll.com", "HTTPS"),     # HTTPS record withheld from the bump device: nodata
    ("192.168.1.20", "www.unlisted.example", "HTTPS"),    # every name's HTTPS record, not only a bump domain's: nodata
    ("192.168.1.20", "www.unlisted.example", "A"),        # its address lookups go through: allow
    ("192.168.1.10", "www.unlisted.example", "HTTPS"),    # not bump-eligible: its HTTPS record stays: allow
    ("192.168.1.10", "evilcrunchyroll.com", "A"),         # lookalike name: allow
    ("192.168.1.10", "WWW.CrunchyRoll.com.", "A"),        # upper case and a trailing dot: normalized, block
    ("::ffff:192.168.1.10", "crunchyroll.com", "A"),      # IPv4-mapped client: same as .10
    ("192.168.1.30", "example.com", "A"),                 # splice domain granted to Alex only: block page
    ("192.168.1.10", "sub.example.com", "A"),             # granted to Alex: allow
    ("192.168.1.40", "example.com", "A"),                 # group TVs isn't granted: block page
    ("192.168.1.30", "ads.example.net", "A"),             # Always Allow for everyone: bypass
    ("192.168.1.30", "img.cdn.example.org", "A"),         # Sam's wildcard Always Allow (a regex): bypass
    ("192.168.1.10", "img.cdn.example.org", "A"),         # not Alex's: allow
    ("192.168.1.30", "cdn.example.org", "A"),             # the wildcard needs a label in front: allow
    ("192.168.1.30", "dns.google", "A"),                  # DoH provider: block, no page, not on the Report
    ("192.168.1.30", "mozilla.cloudflare-dns.com", "HTTPS"),  # a provider's subdomain, any type: block
    ("192.168.1.30", "use-application-dns.net", "A"),     # Firefox's canary: nxdomain
    ("192.168.1.20", "www.youtube.com", "A"),             # YouTube's site names for a switched-on person: block page
    ("192.168.1.20", "www.youtube-nocookie.com", "A"),    # the Watch page plays: bypass, before SafeSearch too
    ("192.168.1.20", "www.youtube-nocookie.com", "AAAA"), # same for AAAA
    ("192.168.1.20", "www.youtube-nocookie.com", "HTTPS"),  # but the HTTPS record is still withheld: nodata
    ("192.168.1.10", "www.youtube-nocookie.com", "A"),    # no proxy check on the tablet: block page
    ("192.168.1.40", "www.youtube.com", "A"),             # no person switched on: allow
    ("192.168.1.50", "example.org", "A"),                 # quarantined: every name answers the box, nothing upstream
    ("192.168.1.50", "ads.example.net", "A"),             # quarantined: Always Allow doesn't open a way out
    ("192.168.1.50", "optigate.home", "A"),               # quarantined: OptiGate's own name answers the box too
    ("192.168.1.50", ".", "NS"),                          # quarantined: even the root name answers the box
    ("192.168.1.50", "use-application-dns.net", "A"),     # quarantined: Firefox's canary still gets nxdomain (step 4)
    ("192.168.1.99", "crunchyroll.com", "A"),             # unknown client: scoped rules don't apply
    ("192.168.1.99", "dns.google", "A"),                  # unknown client: rules for everyone do
    ("192.168.1.99", "ads.example.net", "A"),             # unknown client: Always Allow for everyone
    ("127.0.0.1", "dns.google", "A"),                     # the box itself: never filtered
    ("::1", "crunchyroll.com", "A"),                      # the box over IPv6 loopback
    ("0.0.0.0", "use-application-dns.net", "A"),          # Technitium's own lookups: before the canary
    # Social (id 1) is Alex's: three plain entries (tiktok.com, app-measurement.com, example.net) and
    # one regex; Alex's Always Allow for app-measurement.com excepts it. Big (id 2) is everyone's, 5,002 entries.
    ("192.168.1.10", "tiktok.com", "A"),                  # Alex's category: block page, category 1
    ("192.168.1.20", "www.tiktok.com", "A"),              # a subdomain, on Alex's other device: block
    ("192.168.1.30", "tiktok.com", "A"),                  # not Sam's category: allow
    ("192.168.1.10", "edge-mqtt.facebook.com", "A"),      # the regex entry: block
    ("192.168.1.10", "www.facebook.com", "A"),            # the regex needs "mqtt" in a label: allow
    ("192.168.1.10", "app-measurement.com", "A"),         # excepted for Alex, and Alex's Always Allow: bypass
    ("192.168.1.30", "app-measurement.com", "A"),         # Sam has neither: allow
    ("192.168.1.10", "ads.example.net", "A"),             # Social lists example.net; Always Allow for another pattern doesn't lift a small category: block
    ("192.168.1.30", "www.bigsite.example", "A"),         # a big category: block without the page, category 2
    ("192.168.1.30", "ok.bigsite.example", "A"),          # Sam has no bypass for it: block
    ("192.168.1.10", "ok.bigsite.example", "A"),          # Alex's Always Allow lifts a category that yields: bypass
    ("192.168.1.40", "bulk05000.test", "A"),              # the last bulk entry: block
    ("192.168.1.99", "bulk00000.test", "A"),              # a category for everyone reaches unknown clients: block
    ("192.168.1.10", "bulk5000.test", "A"),               # a lookalike, not an entry: allow
    # Relay (id 3) is a blocked service for everyone whose entries all answer NXDOMAIN.
    ("192.168.1.30", "mask.relay.example", "A"),          # the category's answer: nxdomain, category 3, no page
    ("192.168.1.30", "www.mask.relay.example", "HTTPS"),  # a subdomain, any type: nxdomain
    ("192.168.1.99", "mask.relay.example", "A"),          # everyone's, so unknown clients too: nxdomain
    ("192.168.1.10", "relay.tiktok.com", "A"),            # also in Alex's Social, which blocks: the block and its page win
    ("192.168.1.30", "relay.tiktok.com", "A"),            # Sam has only Relay: nxdomain
    ("192.168.1.30", "relay.bigsite.example", "A"),       # also in Big, which yields: the hard match's answer, nxdomain
    # "Household ads" (list 1, local): ||ads.example^, @@||ok.ads.example^, ||tracker.example^$important
    # with @@||tracker.example^, /^promo[0-9]+\.example$/, 0.0.0.0 exact.example and ||203.0.113.7^ (an
    # answer address, never a name). Alex's Always Allow covers cdn.ads.example.
    ("192.168.1.30", "ads.example", "A"),                 # a listed name: block, no page, list 1
    ("192.168.1.30", "www.ads.example", "AAAA"),          # its subdomain, any type: block
    ("192.168.1.30", "ok.ads.example", "A"),              # an exception beats a block: allow
    ("192.168.1.30", "tracker.example", "A"),             # $important beats the exception: block
    ("192.168.1.30", "promo7.example", "A"),              # the regex rule: block
    ("192.168.1.30", "promo.example", "A"),               # the regex needs a digit: allow
    ("192.168.1.30", "exact.example", "A"),               # a hosts line blocks the name itself: block
    ("192.168.1.30", "www.exact.example", "A"),           # but not its subdomains: allow
    ("192.168.1.10", "cdn.ads.example", "A"),             # Alex's Always Allow comes first (step 10): bypass
    ("192.168.1.30", "cdn.ads.example", "A"),             # Sam has none: block
    ("192.168.1.99", "ads.example", "A"),                 # the lists apply to unknown clients too: block
    ("192.168.1.10", "www.google.com", "A"),              # Alex is Always on: SafeSearch CNAME
    ("192.168.1.10", "www.google.com", "HTTPS"),          # every type is SafeSearch; the plugin answers it empty
    ("192.168.1.20", "www.bing.com", "AAAA"),             # Alex's other device, another engine
    ("192.168.1.30", "www.google.com", "A"),              # Sam inherits the household's off: allow
    ("192.168.1.10", "images.google.com", "A"),           # exact hosts only: allow
    ("192.168.1.30", "printer.home", "A"),                # a local name: its address
    ("192.168.1.30", "printer.home", "AAAA"),             # still local; the plugin answers AAAA with no records
    ("192.168.1.30", "x.lab.home", "A"),                  # below *.lab.home: the alias, nas.home
    ("192.168.1.30", "a.b.lab.home", "A"),                # any depth below it
    ("192.168.1.30", "lab.home", "A"),                    # not the wildcard's own name: allow
    ("192.168.1.30", "nas.home", "A"),                    # the alias target is an exact entry
    ("192.168.1.10", "optigate.home", "A"),               # OptiGate's own name: the block-page address
    ("192.168.1.10", "files.example.com", "A"),           # Alex is granted example.com: the local name answers
    ("192.168.1.30", "files.example.com", "A"),           # Sam isn't: the deny wins over the local name
    ("192.168.1.99", "printer.home", "A"),                # an unknown client gets local names too
    ("127.0.0.1", "printer.home", "A"),                   # the box is never filtered, never answered locally
    # Filter-list options (step 11).
    ("192.168.1.10", "homework.example", "A"),            # $client=person:Alex: block
    ("192.168.1.30", "homework.example", "A"),            # not Alex: allow
    ("192.168.1.30", "video.example", "A"),               # $client=~TV: everyone but the TV: block
    ("192.168.1.40", "video.example", "A"),               # the TV: allow
    ("192.168.1.30", "chat.example", "A"),                # $client=<address>: block
    ("192.168.1.99", "chat.example", "A"),                # another client: allow
    ("192.168.1.30", "v6only.example", "AAAA"),           # $dnstype=AAAA: block
    ("192.168.1.30", "v6only.example", "A"),              # another type: allow
    ("192.168.1.30", "www.lockdown.example", "A"),        # $denyallow: the rest of the name blocks
    ("192.168.1.30", "open.lockdown.example", "A"),       # the spared name: allow
    ("192.168.1.30", "nas.example", "A"),                 # the household's own custom answer
    ("192.168.1.30", "nas.example", "AAAA"),              # no record of that type: an empty answer
    ("192.168.1.30", "media.example", "A"),               # a hosts line with a real address
    ("192.168.1.30", "gone.example", "A"),                # a response code: NXDOMAIN, a list block
    ("192.168.1.30", "mail.example", "MX"),               # a record of another type
    ("192.168.1.30", "photos.example", "A"),              # list 2's exception turns list 1's answer off: allow
    ("192.168.1.30", "mistake.example", "A"),             # list 2's $badfilter cancels list 1's rule: allow
    ("192.168.1.30", "redirect.example", "A"),            # a fetched list's answer, out of scope: allow
    ("192.168.1.30", "refuse.example", "A"),              # block-like answers apply from every list: refused
    ("192.168.1.30", "sinkhole.example", "A"),            # 0.0.0.0 is a block
    ("192.168.1.40", "tvguide.example", "A"),             # $client=group:TVs: block
    ("192.168.1.10", "tvguide.example", "A"),             # not in the group: allow
]


def create_household(conn: sqlite3.Connection) -> None:
    """Inserts the contract household into an empty database."""
    created = "2026-10-01T00:00:00Z"

    def insert(sql: str, params: tuple = ()) -> int:
        return conn.execute(sql, params).lastrowid

    alex = insert(
        "INSERT INTO users (username, display_name, password_hash, youtube_stage, created_at) "
        "VALUES ('alex', 'Alex', 'x', 'curated', ?)", (created,))
    sam = insert(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES ('sam', 'Sam', 'x', ?)",
        (created,))
    kim = insert(
        "INSERT INTO users (username, display_name, password_hash, paused_at, created_at) "
        "VALUES ('kim', 'Kim', 'x', ?, ?)", (created, created))
    tvs = insert("INSERT INTO groups (name, created_at) VALUES ('TVs', ?)", (created,))

    devices = ((10, alex, None, 0, None), (20, alex, None, 1, None), (30, sam, None, 0, None),
               (40, None, tvs, 0, "TV"), (50, kim, None, 0, None))
    for last, user_id, group_id, bump, label in devices:
        mac = f"aa:bb:cc:dd:ee:{last:02x}"
        device = insert(
            "INSERT INTO devices (mac_address, label, user_id, group_id, bump_enabled, is_authenticated, created_at) "
            "VALUES (?, ?, ?, ?, ?, 1, ?)", (mac, label, user_id, group_id, bump, created))
        insert(
            "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, active) "
            "VALUES (?, ?, ?, ?, ?, 'active_scan', 1)", (device, mac, f"192.168.1.{last}", created, created))

    insert("INSERT INTO domains (pattern, mode, kind, is_global, created_at) VALUES (?, 'bump', 'generic', 1, ?)",
           (r"crunchyroll\.com", created))
    example = insert(
        "INSERT INTO domains (pattern, mode, kind, is_global, created_at) VALUES (?, 'splice', 'generic', 0, ?)",
        (r"example\.com", created))
    insert("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (alex, example))

    insert("INSERT INTO adguard_allowlist (pattern, is_global, created_at) VALUES (?, 1, ?)",
           (r"ads\.example\.net", created))
    cdn = insert("INSERT INTO adguard_allowlist (pattern, is_global, created_at) VALUES (?, 0, ?)",
                 (r"[a-z0-9_-]*\.cdn\.example\.org", created))
    insert("INSERT INTO user_adguard_allowlist (user_id, allowlist_id) VALUES (?, ?)", (sam, cdn))

    db.set_setting(conn, yt_policy.ENABLED_SETTING, "1")
    yt_policy.sync_embed_domain(conn)

    # The firewall's quarantine set, as the controller stores it every cycle (Kim's pause puts .50
    # there; nftables-manager reads the same row). Written out rather than computed, so the DNS
    # contract doesn't move with policy_state's classification or the wall clock.
    policy_state.write_desired_policy(conn, {"quarantine": ["192.168.1.50"]})

    social = insert("INSERT INTO categories (name, is_global, created_at) VALUES ('Social', 0, ?)", (created,))
    for pattern in (r"tiktok\.com", r"[a-z0-9_-]*mqtt[a-z0-9_-]*\.facebook\.com", r"app\-measurement\.com", r"example\.net"):
        insert("INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
               (social, pattern, created))
    insert("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (social, alex))
    measurement = insert("INSERT INTO adguard_allowlist (pattern, is_global, created_at) VALUES (?, 0, ?)",
                         (r"app\-measurement\.com", created))
    insert("INSERT INTO user_adguard_allowlist (user_id, allowlist_id) VALUES (?, ?)", (alex, measurement))

    big = insert(
        "INSERT INTO categories (name, subscription_url, is_global, created_at) "
        "VALUES ('Big', 'https://lists.example/big.txt', 1, ?)", (created,))
    conn.executemany(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'subscription', ?)",
        [(big, rf"bulk{number:05d}\.test", created) for number in range(5001)] + [(big, r"bigsite\.example", created)],
    )
    ok_bigsite = insert("INSERT INTO adguard_allowlist (pattern, is_global, created_at) VALUES (?, 0, ?)",
                        (r"ok\.bigsite\.example", created))
    insert("INSERT INTO user_adguard_allowlist (user_id, allowlist_id) VALUES (?, ?)", (alex, ok_bigsite))

    store = ServiceCatalogStore(conn)
    store.replace(ServiceCatalog([RELAY_SERVICE]), created)
    with db.transaction(conn):
        relay, _ = ServiceCategories(conn, store).turn_on(RELAY_SERVICE, created)
        conn.execute("UPDATE categories SET is_global = 1 WHERE id = ?", (relay,))

    # Pinned list versions: writers would stamp random ones (see the module docstring). Above 2**32,
    # so a reader that truncates to 32 bits fails the contract.
    conn.execute("UPDATE categories SET domains_version = 5000000001 WHERE id = ?", (social,))
    conn.execute("UPDATE categories SET domains_version = 5000000002 WHERE id = ?", (big,))
    conn.execute("UPDATE categories SET domains_version = 5000000003 WHERE id = ?", (relay,))

    # The filter list (local: url NULL) at its pinned version, and Alex's Always Allow for a name it blocks.
    insert(
        "INSERT INTO filter_lists (id, name, rules_text, rules_version, created_at) VALUES (?, 'Household ads', ?, ?, ?)",
        (FILTER_LIST_ID, FILTER_LIST_RULES, FILTER_LIST_VERSION, created))
    insert(
        "INSERT INTO filter_lists (id, name, url, rules_version, created_at) VALUES (?, 'Shared list', ?, ?, ?)",
        (SHARED_LIST_ID, SHARED_LIST_URL, SHARED_LIST_VERSION, created))
    cdn_ads = insert("INSERT INTO adguard_allowlist (pattern, is_global, created_at) VALUES (?, 0, ?)",
                     (r"cdn\.ads\.example", created))
    insert("INSERT INTO user_adguard_allowlist (user_id, allowlist_id) VALUES (?, ?)", (alex, cdn_ads))

    # SafeSearch: Alex has it Always on (.10, .20); Sam (.30) inherits the household's off; the TV
    # (.40) has no person and follows the household.
    conn.execute("UPDATE users SET safesearch = 'on' WHERE id = ?", (alex,))

    # Local names: two addresses, a wildcard alias to one of them, and a name under example.com, which the
    # splice deny blocks for Sam and the TVs. OptiGate's own name comes from BLOCK_PAGE_IP.
    for name, answer in (("printer.home", "192.168.1.50"), ("*.lab.home", "nas.home"),
                         ("nas.home", "192.168.1.60"), ("files.example.com", "192.168.1.70")):
        insert("INSERT INTO dns_local_names (name, answer, created_at) VALUES (?, ?, ?)", (name, answer, created))


@contextlib.contextmanager
def household_database():
    """The household in a database that exists only in memory (db.DB_PATH untouched)."""
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        db.init_db(conn)
        create_household(conn)
        yield conn
    finally:
        conn.close()


def build_policy(sets: dns_sets.CategorySetExporter | None = None) -> dict:
    """The policy the controller compiles for the household. With `sets`, the category set files are
    exported too."""
    with household_database() as conn:
        return dns_policy.PolicyCompiler(conn, BLOCK_PAGE_IP, sets=sets).compile(NOW, generated_at=GENERATED_AT)


def write_filter_list_files(directory: str) -> None:
    """Each list's two files under `directory`/sets, compiled the way the controller compiles a list, with the
    household's $client names, at the pinned version the policy names."""
    with household_database() as conn:
        clients = ClientDirectory.load(conn)
    files = FilterListFiles(directory)
    for list_id, rules, version in FILTER_LISTS:
        fetched = list_id == SHARED_LIST_ID
        compiled = filter_lists_sync.CompiledList.of(rules, allowlist=False, clients=clients, fetched=fetched)
        files.write(list_id, version, compiled.entries, compiled.rules)


def reference_decide(policy: dict | None, client: str, name: str, qtype: str, directory: Path = HERE) -> dict:
    """The decision order (docs/features/dns-filtering.md, "The policy file") for one query. The category
    and filter-list files are read from `directory`, the checked-in ones by default (another household's
    test passes the directory its compile exported them to)."""
    client = _unmapped(client)
    name = name.lower().removesuffix(".")

    if _is_box(client):
        return {"kind": "bypass"}
    if policy is None:
        return {"kind": "servfail"}

    hits = [rule for rule in policy["rules"] if _applies(rule, client) and _matches(rule["match"], name)]
    if any(rule["action"] == "nxdomain" for rule in hits):
        return {"kind": "nxdomain"}

    hard = [rule for rule in hits if rule["action"] == "deny"]
    hard_categories, soft_categories = [], []
    for category in policy["categories"]:
        if _applies(category, client) and _category_hits(category, client, name, directory):
            (soft_categories if category["yields_to_bypass"] else hard_categories).append(category)
    strip = qtype == "HTTPS" and any(rule["action"] == "strip_https" for rule in hits)
    bypass = any(rule["action"] == "bypass" and (rule["qtypes"] is None or qtype in rule["qtypes"]) for rule in hits)

    # Rules come before categories, so a matching deny rule names the reason and no category is named. A category's
    # answer replaces the block when every hard match is a category with that same answer; a mix blocks.
    answers = {category["answer"] for category in hard_categories}
    if not hard and len(answers) == 1 and answers != {"block"}:
        return _category_answer(hard_categories[0])
    if hard or hard_categories:
        decision = {
            "kind": "block",
            "block_page": policy["block_page_ip"] is not None and any(e["block_page"] for e in hard + hard_categories),
            "reason": hard[0]["report"] if hard else CATEGORY_REASON,
        }
        if not hard:
            decision["category"] = hard_categories[0]["id"]
        return decision
    if soft_categories and not bypass:
        if soft_categories[0]["answer"] != "block":
            return _category_answer(soft_categories[0])
        return {"kind": "block", "block_page": False, "reason": CATEGORY_REASON, "category": soft_categories[0]["id"]}
    if strip:
        return {"kind": "nodata"}
    local = _local_name(policy["local_names"], name)
    if local is not None:
        return {"kind": "local", **local}
    if bypass:
        return {"kind": "bypass"}
    # 11. Filter lists, on the normal path only.
    listed = ListStep(policy, directory).decide(client, name, qtype)
    if listed is not None:
        return listed
    # 12. SafeSearch, on the normal path only.
    safesearch = policy["safesearch"]
    if client in safesearch["on"] or (client not in safesearch["off"] and safesearch["default"]):
        for rewrite in safesearch["rewrites"]:
            if name in rewrite["hosts"]:
                return {"kind": "safesearch", "cname": rewrite["cname"]}
    return {"kind": "allow"}


def _category_answer(category: dict) -> dict:
    """Steps 6 and 7 for a category whose answer isn't the block: NXDOMAIN or an empty answer, never the page."""
    return {"kind": category["answer"], "reason": CATEGORY_REASON, "category": category["id"]}


def build_decisions(policy: dict) -> list[dict]:
    return [{"client": c, "name": n, "qtype": q, **reference_decide(policy, c, n, q)} for c, n, q in CASES]


def _unmapped(client: str) -> str:
    address = ipaddress.ip_address(client)
    if address.version == 6 and address.ipv4_mapped is not None:
        return str(address.ipv4_mapped)
    return str(address)


def _is_box(client: str) -> bool:
    address = ipaddress.ip_address(client)
    return address.is_loopback or address.is_unspecified


def _applies(rule: dict, client: str) -> bool:
    return rule["clients"] is None or client in rule["clients"]


def _matches(match: dict, name: str) -> bool:
    if "suffix" in match:
        return name == match["suffix"] or name.endswith("." + match["suffix"])
    if "exact" in match:
        return name in match["exact"]
    return re.search(match["regex"], name) is not None


def _local_name(entries: list[dict], name: str) -> dict | None:
    """Step 9: the exact entry for `name`, else the nearest "*.suffix" entry above it; the first entry for a
    repeated name wins. Returns {"a": ...} or {"cname": ...}."""
    exact: dict[str, dict] = {}
    below: dict[str, dict] = {}
    for entry in entries:
        answer = {key: entry[key] for key in ("a", "cname") if key in entry}
        if entry["name"].startswith("*."):
            below.setdefault(entry["name"][2:], answer)
        else:
            exact.setdefault(entry["name"], answer)

    if name in exact:
        return exact[name]
    labels = name.split(".")
    for start in range(1, len(labels)):
        suffix = ".".join(labels[start:])
        if suffix in below:
            return below[suffix]
    return None


def _category_hits(category: dict, client: str, name: str, directory: Path) -> bool:
    """Step 5 for one category: an entry covers the name and doesn't spare the client. Plain entries
    come from the set file in `directory`, read as the plugin reads it, so the decisions describe the
    files the C# test loads; the hash itself is pinned separately (tests/test_hashed_set.py)."""
    reader = HashedSetReader(str(directory / dns_layout.SETS_DIR / f"category-{category['id']}.hset"))
    if reader.version != category["version"]:
        raise ValueError(f"category {category['id']}: set version {reader.version}, policy {category['version']}")
    spared = {entry["key"] for entry in category["except"] if client in entry["clients"]}

    labels = name.split(".") if name else []  # the root name (".") is in no set
    for suffix in (".".join(labels[index:]) for index in range(len(labels))):
        if reader.flags_for(suffix) and suffix not in spared:
            return True
    return any(re.search(body, name) and _entry_key(body) not in spared for body in category["regex"])


def _entry_key(body: str) -> str:
    """A regex entry's key: the stored pattern inside its (?i)(?:^|\\.)(?:<pattern>)$ wrapper, without backslashes."""
    return body.removeprefix(r"(?i)(?:^|\.)(?:").removesuffix(")$").replace("\\", "")


class ListStep:
    """Step 11 over the checked-in files, read as the plugin reads them, in the order it documents
    (docs/features/filter-lists.md, "Precedence" and "Custom answers"). Each list's set entries for the name
    and each parent (an exact entry only for the name), less those a badfilter entry in any list cancels, then
    its .rules lines whose pattern covers the name and whose options fit the client and the query type; lines
    on answers wait for an answer, which the fixture doesn't model. Custom answers decide first, then the block
    precedence: an important exception, an important block, an exception, a block, named after the first list
    in policy order holding the winner."""

    _NULL_ADDRESSES = ("0.0.0.0", "::")

    def __init__(self, policy: dict, directory: Path) -> None:
        self._policy = policy
        self._files = FilterListFiles(str(directory))
        self._readers: dict[int, HashedSetReader] = {}
        self._rules: dict[int, list] = {}
        for entry in policy["filter_lists"]:
            if self._files.version(entry["id"]) != entry["version"]:
                raise ValueError(f"filter list {entry['id']}: its files don't carry version {entry['version']}")
            self._readers[entry["id"]] = HashedSetReader(self._files.set_path(entry["id"]))
            self._rules[entry["id"]] = self._files.rules(entry["id"])
        self._cancelled_lines = {
            self._identity(rule) for rules in self._rules.values() for rule in rules if self._is_badfilter(rule)
        }

    def decide(self, client: str, name: str, qtype: str) -> dict | None:
        labels = name.split(".")
        suffixes = [".".join(labels[index:]) for index in range(len(labels))]
        found = {list_id: self._entries(reader, suffixes) for list_id, reader in self._readers.items()}
        cancelled = {(suffix, flags & ~hashed_set.FLAG_BADFILTER)
                     for entries in found.values() for suffix, flags in entries if flags & hashed_set.FLAG_BADFILTER}

        offers, turned_off, all_off = [], set(), False
        hits: list[tuple[bool, bool, int]] = []
        for entry in self._policy["filter_lists"]:
            list_id = entry["id"]
            for suffix, flags in found[list_id]:
                if flags & hashed_set.FLAG_BADFILTER or (suffix, flags) in cancelled:
                    continue
                hits.append((bool(flags & hashed_set.FLAG_ALLOW), bool(flags & hashed_set.FLAG_IMPORTANT), list_id))
            for rule in self._rules[list_id]:
                if not self._applies(rule, client, name, qtype, suffixes):
                    continue
                rewrite = dict(rule.keys).get("rewrite")
                if rewrite is None:
                    hits.append((rule.allow, rule.important, list_id))
                elif rule.allow:
                    all_off = all_off or rewrite == ""
                    turned_off.add(rewrite)
                else:
                    offers.append((entry, rewrite))

        live = [(entry, rewrite) for entry, rewrite in offers if not all_off and rewrite not in turned_off]
        answered = self._answer(live, qtype)
        return answered if answered is not None else self._block(hits)

    def _entries(self, reader: HashedSetReader, suffixes: list[str]) -> list[tuple[str, int]]:
        return [(suffix, flags) for index, suffix in enumerate(suffixes) for flags in reader.flags_for(suffix)
                if index == 0 or not flags & hashed_set.FLAG_EXACT]

    def _applies(self, rule, client: str, name: str, qtype: str, suffixes: list[str]) -> bool:
        keys = dict(rule.keys)
        if self._is_badfilter(rule) or self._identity(rule) in self._cancelled_lines:
            return False
        if rule.kind == "I" or "ipaddress" in keys:
            return False
        if rule.kind == "S" and rule.value not in suffixes:
            return False
        if rule.kind == "E" and rule.value != name:
            return False
        if rule.kind == "R" and not re.search(rule.value, name):
            return False
        return self._fits(keys, client, name, qtype)

    def _fits(self, keys: dict[str, str], client: str, name: str, qtype: str) -> bool:
        if "dnstype" in keys:
            numbers = keys["dnstype"].split("|")
            number = str(RECORD_TYPES[qtype])
            excluding = numbers[0].startswith("~")
            if (excluding and f"~{number}" in numbers) or (not excluding and number not in numbers):
                return False
        if "denyallow" in keys and any(self._under(name, spared) for spared in keys["denyallow"].split("|")):
            return False
        if "to" in keys and not any(self._under(name, target) for target in keys["to"].split("|")):
            return False
        return "client" not in keys or self._client_fits(keys["client"], client)

    def _client_fits(self, value: str, client: str) -> bool:
        items = value.split("|")
        included = [item for item in items if not item.startswith("~")]
        excluded = [item[1:] for item in items if item.startswith("~")]
        if any(self._holds(item, client) for item in excluded):
            return False
        return not included or any(self._holds(item, client) for item in included)

    def _holds(self, item: str, client: str) -> bool:
        if item in self._policy["client_refs"]:
            return client in self._policy["client_refs"][item]
        if "/" in item:
            return ipaddress.ip_address(client) in ipaddress.ip_network(item)
        return item == client

    def _answer(self, offers: list[tuple[dict, str]], qtype: str) -> dict | None:
        """A response code first, then an alias, then the records of the query's type, then a block-like answer.
        A fetched list's answers count only in the scope "all", unless they are block-like."""
        in_scope = [(entry, rewrite) for entry, rewrite in offers
                    if entry["own"] or self._policy["rewrite_scope"] == "all" or self._block_like(rewrite)]
        parsed = [(entry, *rewrite.split(";", 2)) for entry, rewrite in in_scope]

        for entry, code, _, _ in parsed:
            if code != "NOERROR":
                return {"kind": code.lower(), "reason": FILTER_LIST_REASON, "list": entry["id"]}
        for entry, _, record_type, value in parsed:
            if record_type == "CNAME":
                return {"kind": "rewrite", "reason": REWRITE_REASON, "list": entry["id"], "cname": value}

        answers = [(entry, record_type, value) for entry, _, record_type, value in parsed
                   if record_type and value not in self._NULL_ADDRESSES]
        if answers:
            records = list(dict.fromkeys(f"{record_type} {value}" for _, record_type, value in answers if record_type == qtype))
            return {"kind": "rewrite", "reason": REWRITE_REASON, "list": answers[0][0]["id"], "records": records}

        for entry, _, record_type, _ in parsed:
            kind = "block" if record_type else "nodata"
            decision = {"kind": kind, "reason": FILTER_LIST_REASON, "list": entry["id"]}
            return {**decision, "block_page": False} if kind == "block" else decision
        return None

    def _block_like(self, rewrite: str) -> bool:
        code, record_type, value = rewrite.split(";", 2)
        return code != "NOERROR" or not record_type or value in self._NULL_ADDRESSES

    @staticmethod
    def _block(hits: list[tuple[bool, bool, int]]) -> dict | None:
        for allows, important in ((True, True), (False, True), (True, False), (False, False)):
            winner = next((list_id for a, i, list_id in hits if a == allows and i == important), None)
            if winner is not None:
                if allows:
                    return None
                return {"kind": "block", "block_page": False, "reason": FILTER_LIST_REASON, "list": winner}
        return None

    @staticmethod
    def _under(name: str, parent: str) -> bool:
        return name == parent or name.endswith("." + parent)

    @staticmethod
    def _is_badfilter(rule) -> bool:
        return any(key == "badfilter" for key, _ in rule.keys)

    @staticmethod
    def _identity(rule) -> str:
        """A line's text without its badfilter key: what a $badfilter line in any list cancels."""
        return "\t".join(field for field in rule.text.split("\t") if field != "badfilter")


def _write(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def main(argv: list[str]) -> int:
    if argv != ["--write"]:
        print(__doc__)
        return 2
    sets = dns_sets.CategorySetExporter(str(HERE))
    policy = build_policy(sets)
    _write(POLICY_PATH, policy)
    sets.remove_unreferenced({category["id"] for category in policy["categories"]})
    write_filter_list_files(str(HERE))
    _write(DECISIONS_PATH, build_decisions(policy))
    print(
        f"wrote {POLICY_PATH.name} ({len(policy['rules'])} rules, {len(policy['categories'])} category sets, "
        f"{len(policy['filter_lists'])} filter lists) and {DECISIONS_PATH.name} ({len(CASES)} decisions)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

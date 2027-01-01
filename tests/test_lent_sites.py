"""A site the parent has a rule for, while an integration uses it (internal #823):
common/site_row.py, common/site_grants.py and everything that asks them."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

import authz_helper
import backup
import cr_api
import crunchyroll_defaults
import db
import dns_rules
import integration_registry as registry
import integration_switch as switch
import sni_helper
from helper_decisions import decided, decided_as_squid_asks
from own_rule import OwnRule
from policy_snapshot import PolicySnapshot
from site_policy import SitePolicy
from site_row import SiteRow

NOW = datetime(2026, 12, 25, 17, 0, tzinfo=timezone.utc)
CR = registry.CRUNCHYROLL
CR_PATTERN = crunchyroll_defaults.DOMAIN_PATTERN
CHAT = "discord"
CHAT_PATTERN = r"discord\.com"
AVA, BEN, ZOE = "192.168.1.201", "192.168.1.202", "192.168.1.203"


@pytest.fixture
def home(conn):
    """Ava, Ben and Zoe, each with one device the proxy decrypts for."""
    db.set_setting(conn, "local_network", "192.168.1.0/24")
    return Home(conn)


class Home:
    def __init__(self, conn):
        self.conn = conn
        self.people = {ip: self._person(name, ip) for name, ip in (("ava", AVA), ("ben", BEN), ("zoe", ZOE))}

    def _person(self, name, ip):
        user = self.conn.execute(
            "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
            (name, name.title(), db.now_iso())).lastrowid
        device = self.conn.execute(
            "INSERT INTO devices (mac_address, label, user_id, is_authenticated, bump_enabled, created_at) "
            "VALUES (?, ?, ?, 1, 1, ?)", (f"02:00:00:00:00:{ip[-2:]}", f"{name}-pc", user, db.now_iso())).lastrowid
        self.conn.execute(
            "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, source, first_seen_at, last_seen_at) "
            "VALUES (?, ?, ?, 'snapshot', ?, ?)",
            (device, f"02:00:00:00:00:{ip[-2:]}", ip, db.now_iso(), db.now_iso()))
        return user

    def rule(self, pattern, mode="splice", *, everyone=False, people=(), paths=()):
        domain = self.conn.execute(
            "INSERT INTO domains (pattern, mode, is_global, note, created_at) VALUES (?, ?, ?, 'mine', ?)",
            (pattern, mode, int(everyone), db.now_iso())).lastrowid
        for ip in people:
            self.conn.execute("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (self.people[ip], domain))
        for path in paths:
            self.conn.execute("INSERT INTO domain_paths (domain_id, pattern) VALUES (?, ?)", (domain, path))
        return domain

    def turn(self, key, on, *people):
        with db.transaction(self.conn):
            for ip in people:
                switch.set_person(self.conn, key, self.people[ip], on)
            switch.set_enabled(self.conn, key, on)

    def category(self, pattern, *, blocks=(), allowed=()):
        category = self.conn.execute(
            "INSERT INTO categories (name, created_at) VALUES ('Chat and video', ?)", (db.now_iso(),)).lastrowid
        self.conn.execute(
            "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
            (category, pattern, db.now_iso()))
        for ip in blocks:
            self.conn.execute("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)",
                              (category, self.people[ip]))

    def everything(self):
        return [
            [tuple(row) for row in self.conn.execute(sql)] for sql in (
                "SELECT * FROM domains ORDER BY id",
                "SELECT domain_id, pattern FROM domain_paths ORDER BY domain_id, pattern",
                "SELECT user_id, domain_id FROM user_domains ORDER BY 1, 2",
            )
        ]

    def denied_in_dns(self, host):
        devices = dns_rules.EligibleDevices.load(self.conn)
        rules = [r for mode in ("bump", "splice") for r in dns_rules.DomainDenyRules(self.conn, devices, mode).rules()]
        wanted = dns_rules.Match.for_pattern(host.replace(".", r"\."))
        return sorted(ip for rule in rules if rule.match == wanted for ip in rule.clients)

    def spared(self, host):
        devices = dns_rules.EligibleDevices.load(self.conn)
        return sorted(dns_rules.CategoryExceptions.load(self.conn, devices).ips(host))

    def blocked(self, ip, host):
        device = self.conn.execute(
            "SELECT d.* FROM devices d WHERE d.user_id = ?", (self.people[ip],)).fetchone()
        return SitePolicy(self.conn).block(device, host, NOW) is not None

    def opens_at_tls(self, ip, host):
        """What Squid does with the connection: decrypt it, or pass it, or refuse."""
        if decided(sni_helper.handle_bump, self.conn, ip, host):
            return "decrypted"
        return "passed" if decided(sni_helper.handle_splice, self.conn, ip, host) else "refused"

    def page(self, ip, host, path):
        return decided_as_squid_asks(authz_helper.decide, self.conn, ip, host, path)


# ---- the parent's rule survives (item 14) ----

@pytest.mark.parametrize("key, pattern", [(CHAT, CHAT_PATTERN), (CR, CR_PATTERN)])
@pytest.mark.parametrize("mode, everyone, paths", [
    ("splice", False, ()), ("splice", True, ()), ("trusted", False, ()), ("bump", False, ("^/news", "^/help")),
])
def test_on_and_off_leaves_the_parents_rule_exactly_as_it_was(home, key, pattern, mode, everyone, paths):
    home.rule(pattern, mode, everyone=everyone, people=(AVA,), paths=paths)
    before = home.everything()

    for _ in range(2):
        home.turn(key, True, BEN)
        assert home.everything() != before
        home.turn(key, False)

    assert home.everything() == before


def test_turning_it_off_when_it_never_was_on_keeps_the_parents_rule(home):
    home.rule(CHAT_PATTERN, people=(AVA,))
    before = home.everything()

    home.turn(CHAT, False, BEN)

    assert home.everything() == before


def test_a_rule_for_one_child_still_keeps_the_others_out_while_the_integration_is_on(home):
    """`discord.com` for Ava only, then Discord on for Ben: it used to open for Zoe too."""
    home.rule(CHAT_PATTERN, people=(AVA,))
    home.turn(CHAT, True, BEN)

    assert home.denied_in_dns("discord.com") == [ZOE]
    assert [home.opens_at_tls(ip, "discord.com") for ip in (AVA, BEN, ZOE)] == ["passed", "decrypted", "refused"]
    assert [home.blocked(ip, "discord.com") for ip in (AVA, BEN, ZOE)] == [False, False, True]


def test_with_no_rule_of_the_parents_the_others_are_left_alone(home):
    home.turn(CHAT, True, BEN)

    assert home.denied_in_dns("discord.com") == []
    assert [home.opens_at_tls(ip, "discord.com") for ip in (AVA, BEN)] == ["passed", "decrypted"]


def test_the_parents_page_rules_are_still_checked_for_the_others(home):
    home.rule(CHAT_PATTERN, "bump", people=(AVA,), paths=("^/safety",))
    home.turn(CHAT, True, BEN)

    assert home.opens_at_tls(AVA, "discord.com") == "decrypted"
    assert home.page(AVA, "discord.com", "/safety") and not home.page(AVA, "discord.com", "/channels")
    assert not home.page(ZOE, "discord.com", "/safety")


def test_a_site_the_player_needs_stays_the_parents(home):
    home.rule(r"vimeo\.com", people=(AVA,))
    before = home.everything()[0][0]

    home.turn(CR, True, BEN)

    assert home.everything()[0][0] == before
    assert home.denied_in_dns("vimeo.com") == [BEN, ZOE]


# ---- Crunchyroll checks shows whatever was there (item 15) ----

@pytest.mark.parametrize("protected", [0, 1])  # 1: taken by an earlier release, which kept its kind
def test_crunchyroll_as_an_ordinary_site_becomes_the_one_that_checks_shows(home, monkeypatch, protected):
    monkeypatch.setattr(cr_api.SeriesResolver, "_get_json", lambda *args, **kwargs: {})
    home.conn.execute("UPDATE domains SET protected = ? WHERE id = ?", (protected, home.rule(CR_PATTERN, people=(AVA,))))

    home.turn(CR, True, BEN)

    row = home.conn.execute("SELECT * FROM domains WHERE pattern = ?", (CR_PATTERN,)).fetchone()
    paths = [r["pattern"] for r in home.conn.execute("SELECT pattern FROM domain_paths WHERE domain_id = ?", (row["id"],))]
    assert (row["mode"], row["kind"], row["is_global"], row["protected"]) == ("bump", "crunchyroll", 1, 1)
    assert sorted(paths) == sorted(crunchyroll_defaults.CRUNCHYROLL_PATHS)
    assert not home.page(BEN, "www.crunchyroll.com", "/watch/GABC12345/a-show"), "no show is approved"
    assert home.page(AVA, "www.crunchyroll.com", "/watch/GABC12345/a-show"), "the parent's own rule"
    assert home.denied_in_dns("crunchyroll.com") == [ZOE]


def test_what_was_edited_on_crunchyrolls_row_comes_back_over_a_new_rule_of_the_parents(home):
    home.turn(CR, True, BEN)
    row = home.conn.execute("SELECT id FROM domains WHERE pattern = ?", (CR_PATTERN,)).fetchone()["id"]
    home.conn.execute("INSERT INTO domain_paths (domain_id, pattern) VALUES (?, '^/added')", (row,))
    home.turn(CR, False)
    home.rule(CR_PATTERN, people=(AVA,))
    before = home.everything()

    home.turn(CR, True)
    assert "^/added" in [r["pattern"] for r in home.conn.execute("SELECT pattern FROM domain_paths")]
    home.turn(CR, False)

    assert home.everything() == before


# ---- a category or schedule that lists the site (items 14 and 34) ----

@pytest.mark.parametrize("key, host", [(CHAT, "discord.com"), (CR, "crunchyroll.com"), (CR, "vimeo.com")])
def test_an_integration_never_lifts_a_block_of_the_site(home, key, host):
    home.category(host.replace(".", r"\."), blocks=(AVA, BEN))
    home.turn(key, True, BEN)

    assert home.spared(host) == []
    assert [home.blocked(ip, host) for ip in (AVA, BEN, ZOE)] == [True, True, False]


def test_what_crunchyrolls_player_needs_opens_only_for_the_people_it_is_on_for(home):
    home.category(r"litix\.io", blocks=(AVA, BEN))
    home.turn(CR, True, BEN)

    assert home.spared("litix.io") == [BEN]
    assert [home.blocked(ip, "litix.io") for ip in (AVA, BEN)] == [True, False]


def test_the_people_the_parents_own_rule_names_are_still_spared(home):
    home.rule(CHAT_PATTERN, people=(AVA,))
    home.category(CHAT_PATTERN, blocks=(AVA, BEN))
    home.turn(CHAT, True, BEN)

    assert home.spared("discord.com") == [AVA]
    assert [home.blocked(ip, "discord.com") for ip in (AVA, BEN)] == [False, True]


def test_always_allow_still_lifts_a_block_of_a_site_an_integration_uses(home):
    home.category(CHAT_PATTERN, blocks=(AVA, BEN))
    entry = home.conn.execute(
        "INSERT INTO adguard_allowlist (pattern, is_global, created_at) VALUES (?, 0, ?)",
        (CHAT_PATTERN, db.now_iso())).lastrowid
    home.conn.execute("INSERT INTO user_adguard_allowlist (user_id, allowlist_id) VALUES (?, ?)",
                      (home.people[BEN], entry))
    home.turn(CHAT, True, BEN)

    assert home.spared("discord.com") == [BEN]
    assert [home.blocked(ip, "discord.com") for ip in (AVA, BEN)] == [True, False]


# ---- the rule set aside ----

@pytest.mark.parametrize("text", [
    "[]", "{}", "not json", '{"mode": "open", "is_global": true, "note": null, "paths": []}',
    '{"mode": "bump", "is_global": 1, "note": null, "paths": []}',
    '{"mode": "bump", "is_global": true, "note": null, "paths": [1]}',
    '{"mode": "bump", "is_global": true, "note": null, "paths": [], "more": 1}',
])
def test_a_rule_that_cant_be_read_is_an_error(text):
    with pytest.raises(ValueError):
        OwnRule.from_json(text)


def test_a_rule_reads_back_as_it_was_written():
    rule = OwnRule("bump", False, "mine", ("^/a", "^/b"))

    assert OwnRule.from_json(rule.to_json()) == rule and json.loads(rule.to_json())["paths"] == ["^/a", "^/b"]


def test_the_policy_snapshot_carries_it(home):
    domain = home.rule(CHAT_PATTERN, people=(AVA,))
    home.turn(CHAT, True, BEN)

    policy = PolicySnapshot.load(home.conn)
    row = policy.find_domain("discord.com")

    assert row["id"] == domain and policy.own_rule(row) == OwnRule("splice", False, "mine")


def test_the_database_upgrade_adds_the_column_once(conn):
    conn.execute("ALTER TABLE domains DROP COLUMN own_rule")
    conn.execute("PRAGMA user_version = 13")
    conn.commit()

    for _ in range(2):
        db.init_db(conn)

    assert "own_rule" in {row["name"] for row in conn.execute("PRAGMA table_info(domains)")}
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)


@pytest.mark.parametrize("before", [False, True], ids=["never on", "on and off again"])
@pytest.mark.parametrize("mode, opens", [("splice", "passed"), ("bump", "decrypted")])
def test_a_parents_rule_for_an_integrations_site_works_while_the_integration_is_off(home, before, mode, opens):
    home.rule(CHAT_PATTERN, mode, people=(AVA,), paths=("^/safety",) if mode == "bump" else ())
    if before:
        home.turn(CHAT, True, BEN)
        home.turn(CHAT, False)

    assert home.opens_at_tls(AVA, "discord.com") == opens
    assert home.page(AVA, "discord.com", "/safety")
    assert home.page(AVA, "discord.com", "/other") == (mode == "splice")
    assert not home.page(ZOE, "discord.com", "/safety")
    assert home.denied_in_dns("discord.com") == [BEN, ZOE]
    if mode == "splice":
        assert home.opens_at_tls(ZOE, "discord.com") == "refused"


def test_a_parents_page_rules_for_a_players_host_work_while_the_integration_is_off(home):
    home.rule(r"www\.youtube-nocookie\.com", "bump", people=(AVA,), paths=("^/allowed",))

    assert home.page(AVA, "www.youtube-nocookie.com", "/allowed")
    assert not home.page(AVA, "www.youtube-nocookie.com", "/embed/abc")


# ---- the dashboard and backups ----

@pytest.fixture
def lent(home):
    """The id of Ava's own rule for a site Ben's integration uses."""
    domain = home.rule(CHAT_PATTERN, people=(AVA,))
    home.turn(CHAT, True, BEN)
    home.conn.commit()
    return domain


@pytest.fixture
def dashboard(signed_in):
    """The same household in the database the signed-in dashboard uses."""
    conn = db.get_conn()
    db.set_setting(conn, "local_network", "192.168.1.0/24")
    yield Home(conn)
    conn.close()


def _own_rule(conn, domain):
    return conn.execute("SELECT own_rule FROM domains WHERE id = ?", (domain,)).fetchone()["own_rule"]


@pytest.mark.parametrize("method, path, body", [
    ("patch", "", {"mode": "bump", "note": ""}),
    ("put", "/access", {"access": {"is_global": True, "user_ids": [], "group_ids": [], "device_ids": []}}),
], ids=["mode", "access"])
def test_the_page_of_a_lent_site_refuses_a_change(signed_in, dashboard, method, path, body):
    lent = dashboard.rule(CHAT_PATTERN, people=(AVA,))
    dashboard.turn(CHAT, True, BEN)
    dashboard.conn.commit()
    before = dashboard.everything()

    response = getattr(signed_in, method)(f"/api/v1/domains/{lent}{path}", json=body)

    assert (response.status_code, response.get_json()["error"]["code"]) == (409, "domains.lent")
    assert dashboard.everything() == before


@pytest.mark.parametrize("mode", ["splice", "bump"])
def test_a_page_of_a_lent_site_isnt_approved(signed_in, dashboard, mode):
    """The page went to the integration's row, while the parent's rule decides
    for Zoe: a splice one opened the whole site for her."""
    lent = dashboard.rule(CHAT_PATTERN, mode, people=(AVA,), paths=("^/safe",))
    dashboard.turn(CHAT, True, BEN)
    dashboard.conn.commit()
    before = dashboard.everything()

    approved = signed_in.post("/api/v1/domains/approve-page",
                              json={"user_id": dashboard.people[ZOE], "url": "https://discord.com/news"})
    added = signed_in.post(f"/api/v1/domains/{lent}/paths", json={"path": "/news"})

    assert [(r.status_code, r.get_json()["error"]["code"]) for r in (approved, added)] == [(409, "domains.lent")] * 2
    assert dashboard.everything() == before
    assert not dashboard.page(ZOE, "discord.com", "/")


def test_crunchyrolls_own_page_rules_stay_editable_on_a_lent_site(signed_in, dashboard):
    lent = dashboard.rule(CR_PATTERN, people=(AVA,))
    dashboard.turn(CR, True, BEN)
    dashboard.conn.commit()

    added = signed_in.post(f"/api/v1/domains/{lent}/paths", json={"path": "/news"})
    approved = signed_in.post("/api/v1/domains/approve-page",
                              json={"user_id": dashboard.people[ZOE], "url": "https://www.crunchyroll.com/news"})

    assert added.status_code == 201
    assert (approved.status_code, approved.get_json()["error"]["code"]) == (409, "domains.lent")


def test_opening_a_lent_site_for_everyone_opens_the_parents_rule(home, lent):
    assert not home.page(ZOE, "discord.com", "/")

    SiteRow(home.conn, CHAT_PATTERN).open_for_everyone()

    assert home.page(ZOE, "discord.com", "/")
    home.turn(CHAT, False)
    row = home.conn.execute("SELECT is_global, own_rule FROM domains WHERE id = ?", (lent,)).fetchone()
    assert tuple(row) == (1, None)


def test_a_backup_keeps_the_parents_rule_of_a_lent_site(home, lent):
    before = _own_rule(home.conn, lent)
    data = backup.export_config(home.conn)
    home.conn.execute("UPDATE domains SET own_rule = NULL")
    home.conn.commit()

    backup.restore_config(home.conn, data)

    assert before is not None
    assert [r["own_rule"] for r in home.conn.execute(
        "SELECT own_rule FROM domains WHERE pattern = ?", (CHAT_PATTERN,))] == [before]


def test_a_backup_with_an_unreadable_rule_is_refused(home, lent):
    data = backup.export_config(home.conn)
    next(d for d in data["domains"] if d["pattern"] == CHAT_PATTERN)["own_rule"] = "{"

    with pytest.raises(backup.RestoreError, match="can't be read"):
        backup.restore_config(home.conn, data)


def test_the_crunchyroll_page_names_a_rule_that_is_used_instead_of_the_show_check(signed_in, dashboard):
    own = dashboard.rule(r"www\.crunchyroll\.com", everyone=True)
    dashboard.turn(CR, True, BEN)
    dashboard.conn.commit()

    rule = signed_in.get("/api/v1/integrations/crunchyroll").get_json()["rule_in_the_way"]
    assert (rule["id"], rule["pattern_display"]) == (own, "www.crunchyroll.com")

    dashboard.conn.execute("DELETE FROM domains WHERE id = ?", (own,))
    dashboard.conn.commit()
    assert signed_in.get("/api/v1/integrations/crunchyroll").get_json()["rule_in_the_way"] is None

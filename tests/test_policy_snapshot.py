"""common/policy_snapshot.py (internal #184): the snapshot answers exactly what
common/matching.py's per-row queries answer, an edit applies on the very
next decision, and nothing is rebuilt while nothing was edited."""
from __future__ import annotations

import random
import sqlite3

import pytest

import db
import identity
import matching
import policy_snapshot
import sni_helper
from policy_snapshot import PolicyCache, PolicySnapshot

DOMAIN_PATTERNS = (
    r"example\.com", r"sub\.example\.com", r"Example\.COM\.au", r"my\-site\.com", r"under_score\.org",
    r"[a-z0-9_-]*cdn\.example\.org", r"[a-z0-9_-]*a[a-z0-9_-]*\.example\.net", r"(foo|bar)\.test",
    r"exa.ple\.io", r"(", r"video\.example\.com", r"[a-z0-9-]*\.fbcdn\.net",
)
HOSTS = (
    "example.com", "www.example.com", "xexample.com", "sub.example.com", "a.sub.example.com",
    "cdn.example.org", "mycdn.example.org", "x.cdn.example.org", "ba.example.net", "a.b.example.net",
    "foo.test", "bar.test", "baz.test", "EXAMPLE.com.", "my-site.com", "under_score.org", "exaxple.io",
    "example.com.au", "video.example.com", "static.fbcdn.net", "", "unrelated.org",
)
PATHS = ("/", "/watch", "/watch/123", "/api/v1", "/static/app.js")
PATH_PATTERNS = (r"^/watch", r"^/api/", r"\.js$", r"^/$")
NETWORKS = ("", "192.168.1.0/24", "10.0.0.0/8 192.168.1.0/24", "not-a-network")
IPS = ("192.168.1.20", "10.1.2.3", "172.16.0.1", "garbage")
SEEDS = range(20)


def _insert(conn, sql, values=()):
    return conn.execute(sql, values).lastrowid


def _random_household(conn, rng: random.Random) -> None:
    now = db.now_iso()
    users = [
        _insert(conn, "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?,?,?,?)",
                (f"kid{i}", f"Kid {i}", "x", now))
        for i in range(3)
    ]
    groups = [_insert(conn, "INSERT INTO groups (name, created_at) VALUES (?,?)", (f"g{i}", now)) for i in range(2)]
    for i in range(6):
        owner = rng.choice([(user, None) for user in users] + [(None, group) for group in groups] + [(None, None)])
        _insert(conn, "INSERT INTO devices (mac_address, user_id, group_id, created_at) VALUES (?,?,?,?)",
                (f"02:00:00:00:00:{i:02d}", *owner, now))
    devices = [row["id"] for row in conn.execute("SELECT id FROM devices")]

    domains = [
        _insert(conn, "INSERT INTO domains (pattern, mode, is_global, created_at) VALUES (?,?,?,?)",
                (pattern, rng.choice(("splice", "bump", "trusted")), int(rng.random() < 0.2), now))
        for pattern in rng.sample(DOMAIN_PATTERNS, rng.randint(3, len(DOMAIN_PATTERNS)))
    ]
    for domain in domains:
        for pattern in rng.sample(PATH_PATTERNS, rng.randint(0, 2)):
            _insert(conn, "INSERT INTO domain_paths (domain_id, pattern) VALUES (?,?)", (domain, pattern))

    allowlist = [
        _insert(conn, "INSERT INTO adguard_allowlist (pattern, is_global, created_at) VALUES (?,?,?)",
                (pattern, int(rng.random() < 0.2), now))
        for pattern in rng.sample(DOMAIN_PATTERNS, 4)
    ]
    categories = [
        _insert(conn, "INSERT INTO categories (name, is_global, created_at) VALUES (?,?,?)",
                (f"cat{i}", int(rng.random() < 0.2), now))
        for i in range(4)
    ]
    schedules = [
        _insert(conn, "INSERT INTO schedules (name, time_zone, lockout_all, is_global, created_at) VALUES (?,?,?,?,?)",
                (f"s{i}", "UTC", int(rng.random() < 0.3), int(rng.random() < 0.2), now))
        for i in range(3)
    ]

    def grant(table, object_column, object_ids, subject_column, subject_ids):
        for object_id in object_ids:
            for subject_id in subject_ids:
                if rng.random() < 0.3:
                    _insert(conn, f"INSERT INTO {table} ({object_column}, {subject_column}) VALUES (?,?)",
                            (object_id, subject_id))

    for prefix, object_column, objects in (
        ("{}_domains", "domain_id", domains), ("{}_adguard_allowlist", "allowlist_id", allowlist),
    ):
        grant(prefix.format("user"), object_column, objects, "user_id", users)
        grant(prefix.format("group"), object_column, objects, "group_id", groups)
        grant(prefix.format("device"), object_column, objects, "device_id", devices)

    for kind, object_column, objects in (("category", "category_id", categories), ("schedule", "schedule_id", schedules)):
        grant(f"{kind}_users", object_column, objects, "user_id", users)
        grant(f"{kind}_groups", object_column, objects, "group_id", groups)
        grant(f"{kind}_devices", object_column, objects, "device_id", devices)
    grant("schedule_categories", "category_id", categories, "schedule_id", schedules)

    db.set_setting(conn, "local_network", rng.choice(NETWORKS))


def _row_id(row):
    return None if row is None else row["id"]


@pytest.mark.parametrize("seed", SEEDS, ids=[f"seed-{seed}" for seed in SEEDS])
def test_the_snapshot_answers_exactly_what_the_per_row_queries_answer_for_a_random_household(conn, seed):
    _random_household(conn, random.Random(seed))
    snapshot = PolicySnapshot.load(conn)
    devices = conn.execute("SELECT * FROM devices").fetchall() + [{"id": None, "user_id": None, "group_id": None}]

    for host in HOSTS:
        assert _row_id(snapshot.find_domain(host)) == _row_id(matching.find_domain(conn, host)), host

    for domain in conn.execute("SELECT * FROM domains"):
        assert snapshot.has_path_rules(domain["id"]) == (
            conn.execute("SELECT 1 FROM domain_paths WHERE domain_id = ?", (domain["id"],)).fetchone() is not None
        )
        for path in PATHS:
            assert snapshot.path_allowed(domain["id"], path) == matching.path_allowed(conn, domain["id"], path)
        for device in devices:
            assert snapshot.domain_reason(device, domain) == matching.device_domain_reason(conn, device, domain)

    for entry in conn.execute("SELECT * FROM adguard_allowlist"):
        for device in devices:
            assert snapshot.allowlist_reason(device, entry) == matching.device_allowlist_reason(conn, device, entry)

    for category in conn.execute("SELECT * FROM categories"):
        expected = [row["id"] for row in conn.execute(
            "SELECT s.id FROM schedule_categories sc JOIN schedules s ON s.id = sc.schedule_id "
            "WHERE sc.category_id = ? AND s.lockout_all = 0 ORDER BY s.id", (category["id"],))]
        assert [row["id"] for row in snapshot.category_schedules(category["id"])] == expected
        for device in devices[:-1]:
            assert snapshot.category_applies(device, category) == matching.category_applies_to_device(conn, device, category)

    for schedule in conn.execute("SELECT * FROM schedules"):
        for device in devices[:-1]:
            assert snapshot.schedule_applies(device, schedule) == matching.schedule_applies_to_device(conn, device, schedule)

    for ip in IPS:
        assert snapshot.in_local_network(ip) == matching.ip_in_configured_lan(conn, ip)


def test_a_pattern_with_two_label_wildcards_is_matched_under_the_regex_guard(conn, monkeypatch):
    guarded = []
    real = matching._search_with_timeout
    monkeypatch.setattr(matching, "_search_with_timeout", lambda rx, text, **kw: guarded.append(rx.pattern) or real(rx, text, **kw))
    conn.execute("INSERT INTO domains (pattern, mode, created_at) VALUES (?, 'splice', ?)",
                 (r"[a-z0-9_-]*cdn\.example\.org", db.now_iso()))
    conn.execute("INSERT INTO domains (pattern, mode, created_at) VALUES (?, 'splice', ?)",
                 (r"[a-z0-9_-]*a[a-z0-9_-]*\.example\.net", db.now_iso()))

    snapshot = PolicySnapshot.load(conn)

    assert snapshot.find_domain("mycdn.example.org") is not None
    assert guarded == []
    assert snapshot.find_domain("ba.example.net") is not None
    assert len(guarded) == 1


def _device_on(conn, ip: str) -> int:
    now = db.now_iso()
    user_id = _insert(conn, "INSERT INTO users (username, display_name, password_hash, created_at) VALUES ('kid','Kid','x',?)",
                      (now,))
    _insert(conn, "INSERT INTO devices (mac_address, user_id, created_at) VALUES ('02:00:00:00:00:01', ?, ?)", (user_id, now))
    identity.record_binding(conn, "02:00:00:00:00:01", ip, source="rtnetlink")
    return user_id


def test_an_edit_from_another_connection_applies_to_the_very_next_decision(conn):
    user_id = _device_on(conn, "192.168.1.20")
    domain_id = _insert(conn, "INSERT INTO domains (pattern, mode, created_at) VALUES (?, 'splice', ?)",
                        (r"example\.com", db.now_iso()))

    assert sni_helper.handle_splice(conn, "192.168.1.20", "example.com").allowed is False

    admin = db.get_conn(durable=True)
    try:
        admin.execute("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (user_id, domain_id))
    finally:
        admin.close()

    assert sni_helper.handle_splice(conn, "192.168.1.20", "example.com").allowed is True


def test_nothing_is_rebuilt_while_nothing_the_snapshot_reads_is_edited(conn, monkeypatch):
    loads = []
    real_load = PolicySnapshot.load
    monkeypatch.setattr(PolicySnapshot, "load", classmethod(lambda cls, c: loads.append(1) or real_load(c)))
    cache = PolicyCache()

    for _ in range(5):
        cache.get(conn)
    db.set_setting(conn, "some_other_setting", "1")
    identity.record_binding(conn, "02:00:00:00:00:09", "192.168.1.30", source="rtnetlink")
    cache.get(conn)

    assert len(loads) == 1

    db.set_setting(conn, "block_page_mode", "redirect")
    assert cache.get(conn).setting("block_page_mode") == "redirect"
    assert len(loads) == 2


def test_an_uncommitted_edit_is_never_handed_to_another_connection(conn):
    cache = PolicyCache()
    other = db.get_conn()
    try:
        conn.execute("BEGIN")
        conn.execute("INSERT INTO domains (pattern, mode, created_at) VALUES (?, 'splice', ?)",
                     (r"example\.com", db.now_iso()))
        assert cache.get(conn).find_domain("example.com") is not None
        conn.execute("ROLLBACK")

        assert cache.get(other).find_domain("example.com") is None
    finally:
        other.close()


def test_every_table_the_snapshot_reads_bumps_the_generation_on_every_kind_of_write(conn):
    names = {row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}

    for table in db.GENERATION_TABLES + ("settings",):
        for event in ("insert", "update", "delete"):
            assert f"{table}_generation_{event}" in names


def test_a_trigger_whose_text_changed_is_replaced_on_the_next_start(conn):
    conn.execute("DROP TRIGGER domains_generation_insert")
    conn.execute("CREATE TRIGGER domains_generation_insert AFTER INSERT ON domains BEGIN SELECT 1; END")

    db.init_db(conn)
    before = conn.execute("SELECT generation FROM config_generation").fetchone()[0]
    conn.execute("INSERT INTO domains (pattern, mode, created_at) VALUES (?, 'splice', ?)", (r"example\.com", db.now_iso()))

    assert conn.execute("SELECT generation FROM config_generation").fetchone()[0] == before + 1


def test_two_databases_never_share_a_cached_snapshot(conn, tmp_path, monkeypatch):
    cache = PolicyCache()
    conn.execute("INSERT INTO domains (pattern, mode, created_at) VALUES (?, 'splice', ?)", (r"example\.com", db.now_iso()))
    assert cache.get(conn).find_domain("example.com") is not None

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "second.db")
    second = db.get_conn()
    try:
        db.init_db(second)
        assert cache.get(second).find_domain("example.com") is None
    finally:
        second.close()


def test_a_database_without_the_counter_is_read_afresh_every_time(tmp_path):
    bare = sqlite3.connect(tmp_path / "bare.db", isolation_level=None)
    bare.row_factory = sqlite3.Row
    bare.executescript(db.SCHEMA.replace("CREATE TABLE IF NOT EXISTS config_generation", "CREATE TABLE IF NOT EXISTS unused_gen"))
    cache = PolicyCache()

    assert cache.get(bare).find_domain("example.com") is None
    bare.execute("INSERT INTO domains (pattern, mode, created_at) VALUES (?, 'splice', 'now')", (r"example\.com",))
    assert cache.get(bare).find_domain("example.com") is not None
    bare.close()


def test_a_setting_outside_the_snapshot_is_refused_rather_than_read_stale(conn):
    with pytest.raises(KeyError):
        policy_snapshot.SHARED.get(conn).setting("yt_api_key")


@pytest.mark.parametrize("mode, found", [("splice", True), ("trusted", False)], ids=["splice", "trusted"])
def test_a_pattern_that_times_out_counts_only_when_it_restricts(conn, monkeypatch, mode, found):
    """A slow pattern must not leave the host on the unconfigured default-allow
    when its row would restrict it, nor trust it when it wouldn't (internal #463)."""
    monkeypatch.setattr(matching, "_search_with_timeout", lambda rx, text, *, when_slow=False: when_slow)
    conn.execute("INSERT INTO domains (pattern, mode, created_at) VALUES (?, ?, ?)",
                 (r"(a+)+\.example\.org", mode, db.now_iso()))

    assert (PolicySnapshot.load(conn).find_domain("aaaa.example.org") is not None) is found

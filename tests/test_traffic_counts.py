"""DNS lookups counted per hour, device and kind (internal #145):
dashboard/traffic_counts.py, and adguard_report_sync.py counting every
query log entry as it reads it."""
from __future__ import annotations

import adguard_report_sync
import db
import identity
import traffic_counts
from traffic_counts import ALLOWED, OWN_RULE, SYSTEM, UNWANTED

MAC_A = "aa:bb:cc:dd:ee:01"
IP_KNOWN = "192.168.1.10"
IP_UNKNOWN = "192.168.1.77"
BLOCK_PAGE_IP = "192.168.1.200"
HOUR = "2026-10-10T14"
TIME = f"{HOUR}:05:00.123456789Z"


def _counts(conn) -> dict:
    return {
        (r["hour"], r["device_id"], r["kind"], r["name"]): r["count"]
        for r in conn.execute("SELECT * FROM traffic_counts")
    }


def _device_id(conn) -> int:
    return conn.execute("SELECT id FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()["id"]


def _lookup(host, client=IP_KNOWN, *, answer="93.184.216.34", time_str=TIME):
    return {
        "question": {"class": "IN", "name": host, "type": "A"}, "client": client,
        "answer": [{"type": "A", "value": answer, "ttl": 10}] if answer else [],
        "reason": "NotFilteredNotFound", "time": time_str,
    }


def _list_block(host, client=IP_KNOWN, *, filter_id=1, time_str=TIME):
    return {**_lookup(host, client, answer="0.0.0.0", time_str=time_str),
            "reason": "FilteredBlackList", "filterId": filter_id, "rule": f"||{host}^"}


def _block_page(host, client=IP_KNOWN, *, time_str=TIME):
    return {**_lookup(host, client, answer=BLOCK_PAGE_IP, time_str=time_str), "reason": "RewriteRule"}


def _poll(conn, monkeypatch, entries, filters=()):
    monkeypatch.setattr(adguard_report_sync.adguard_client, "get_query_log", lambda *a, **k: list(entries))
    monkeypatch.setattr(adguard_report_sync.adguard_client, "get_filters_status", lambda *a, **k: list(filters))
    return adguard_report_sync.correlate_once(conn, "http://x", "a", "b", BLOCK_PAGE_IP)


def _category(conn, name, pattern, subscription_url=None):
    category_id = conn.execute(
        "INSERT INTO categories (name, subscription_url, is_global, created_at) VALUES (?, ?, 1, ?)",
        (name, subscription_url, db.now_iso()),
    ).lastrowid
    conn.execute(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
        (category_id, pattern, db.now_iso()),
    )
    conn.commit()


# ---- the tally ----

def test_a_tally_adds_to_what_is_already_stored(conn):
    for _ in range(2):
        tally = traffic_counts.Tally()
        tally.add("2026-10-10T14:05:00Z", 7, ALLOWED)
        tally.add("2026-10-10T14:59:59Z", 7, ALLOWED)
        tally.add("2026-10-10T15:00:00Z", None, UNWANTED, "AdGuard DNS filter")
        tally.save(conn)

    assert _counts(conn) == {
        ("2026-10-10T14", 7, ALLOWED, ""): 4,
        ("2026-10-10T15", 0, UNWANTED, "AdGuard DNS filter"): 2,
    }


def test_an_empty_tally_saves_nothing(conn):
    traffic_counts.Tally().save(conn)
    assert _counts(conn) == {}


def test_prune_drops_counts_older_than_a_year(conn):
    tally = traffic_counts.Tally()
    tally.add(db.iso_secs_ago(366 * 86400), 7, ALLOWED)
    tally.add(db.iso_secs_ago(364 * 86400), 7, ALLOWED)
    tally.save(conn)

    assert traffic_counts.prune(conn) == 1
    assert list(_counts(conn).values()) == [1]


# ---- counting the query log ----

def test_every_lookup_is_counted_whether_or_not_it_becomes_a_report_row(conn, monkeypatch):
    identity.record_binding(conn, MAC_A, IP_KNOWN, source="rtnetlink")

    _poll(conn, monkeypatch, [
        _lookup("news.example"),
        _lookup("news.example"),
        _lookup("gone.example", answer=None),
        _lookup("other.example", IP_UNKNOWN),
    ])

    assert _counts(conn) == {
        (HOUR, _device_id(conn), ALLOWED, ""): 3,
        (HOUR, 0, ALLOWED, ""): 1,
    }
    # The Report keeps one row for the repeat; the count keeps both.
    assert conn.execute("SELECT COUNT(*) FROM access_log").fetchone()[0] == 1


def test_a_block_by_adguards_own_list_is_unwanted(conn, monkeypatch):
    _poll(conn, monkeypatch, [_list_block("ads.example"), _list_block("ads.example")],
          filters=[{"id": 1, "name": "AdGuard DNS filter", "url": "https://adguardteam.github.io/x.txt"}])

    assert _counts(conn) == {(HOUR, 0, UNWANTED, "AdGuard DNS filter"): 2}


def test_a_block_by_a_subscribed_category_is_the_households_own_rule(conn, monkeypatch):
    _category(conn, "Games", r"games\.example", "https://example.invalid/games.txt")

    _poll(conn, monkeypatch, [_list_block("play.games.example", filter_id=42)],
          filters=[{"id": 42, "name": "Games", "url": "https://example.invalid/games.txt"}])

    assert _counts(conn) == {(HOUR, 0, OWN_RULE, "Games"): 1}


def test_a_block_page_answer_names_the_category_that_lists_the_site(conn, monkeypatch):
    _category(conn, "Social Media", r"tiktok\.com")

    _poll(conn, monkeypatch, [_block_page("www.tiktok.com")])

    assert _counts(conn) == {(HOUR, 0, OWN_RULE, "Social Media"): 1}


def test_a_block_page_answer_for_a_site_on_the_domains_page_names_no_category(conn, monkeypatch):
    conn.execute(
        "INSERT INTO domains (pattern, mode, kind, is_global, created_at) VALUES (?, 'bump', 'generic', 1, ?)",
        (r"shows\.example", db.now_iso()),
    )
    conn.commit()

    _poll(conn, monkeypatch, [_block_page("shows.example")])

    assert _counts(conn) == {(HOUR, 0, OWN_RULE, ""): 1}


def test_a_rewrite_to_this_box_that_is_not_optigates_counts_as_ordinary_traffic(conn, monkeypatch):
    _poll(conn, monkeypatch, [_block_page("nas.example")])

    assert _counts(conn) == {(HOUR, 0, ALLOWED, ""): 1}


def test_a_hit_on_the_custom_rules_list_is_in_neither_figure(conn, monkeypatch):
    _poll(conn, monkeypatch, [_list_block("dns.google", filter_id=0)])

    assert _counts(conn) == {(HOUR, 0, SYSTEM, ""): 1}


def test_an_entry_already_read_is_not_counted_again(conn, monkeypatch):
    first = _lookup("news.example")
    later = _lookup("news.example", time_str=f"{HOUR}:06:00.5Z")

    _poll(conn, monkeypatch, [first])
    _poll(conn, monkeypatch, [later, first])

    assert _counts(conn) == {(HOUR, 0, ALLOWED, ""): 2}


def test_a_database_from_before_the_counts_gains_the_table(conn):
    conn.execute("DROP TABLE traffic_counts")
    db.init_db(conn)

    assert _counts(conn) == {}

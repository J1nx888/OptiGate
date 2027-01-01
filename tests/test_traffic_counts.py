"""DNS lookups counted per hour, device and kind (internal #145):
dashboard/traffic_counts.py. dns_report_sync.py's TrafficCounter, which
fills it from the DNS App's count files, is tested in
tests/test_dns_report_sync.py."""
from __future__ import annotations

import db
import traffic_counts
from traffic_counts import ALLOWED, UNWANTED


def _counts(conn) -> dict:
    return {
        (r["hour"], r["device_id"], r["kind"], r["name"]): r["count"]
        for r in conn.execute("SELECT * FROM traffic_counts")
    }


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


def test_a_database_from_before_the_counts_gains_the_table(conn):
    conn.execute("DROP TABLE traffic_counts")
    db.init_db(conn)

    assert _counts(conn) == {}

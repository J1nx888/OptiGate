"""The Report's check for a category blocking a parent of the requested
site (internal #44), by the pattern index in every stored spelling (internal #463)."""
from __future__ import annotations

import pytest

import db
import matching
from services.report import covering_category_parents


def _category(conn, name, *patterns):
    category = conn.execute(
        "INSERT INTO categories (name, is_global, created_at) VALUES (?, 0, ?)", (name, db.now_iso()),
    ).lastrowid
    conn.executemany(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
        [(category, pattern, db.now_iso()) for pattern in patterns],
    )


@pytest.mark.parametrize("stored", [r"my\-site\.example", r"my-site\.example", "my-site.example"],
                         ids=["re-escape", "hyphen-plain", "unescaped"])
def test_a_parent_is_found_however_it_was_stored(conn, stored):
    _category(conn, "Games", stored)

    assert covering_category_parents(conn, "play.my-site.example") == [("my-site.example", ["Games"])]


def test_the_site_itself_and_other_sites_are_not_parents(conn):
    _category(conn, "Games", r"play\.my-site\.example", r"other\.example")

    assert covering_category_parents(conn, "play.my-site.example") == []


def test_every_spelling_gives_the_name_back():
    spellings = matching.literal_spellings("my-site.example")

    assert len(spellings) == 4
    assert {matching.normalize_domain_pattern(s) for s in spellings} == {"my-site.example"}


def test_the_lookup_reads_the_pattern_index(conn):
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    covering_category_parents(conn, "play.my-site.example")
    conn.set_trace_callback(None)

    for statement in statements:
        plan = " | ".join(r["detail"] for r in conn.execute("EXPLAIN QUERY PLAN " + statement))
        assert "SCAN cd" not in plan, plan

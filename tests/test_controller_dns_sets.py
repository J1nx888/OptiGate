"""controller/dns_sets.py: category lists exported as hashed set files for the OptiGate DNS App."""
from __future__ import annotations

import os

import pytest

import db
import dns_sets
import hashed_set
from hashed_set_reader import HashedSetReader

MQTT = r"[a-z0-9_-]*mqtt[a-z0-9_-]*\.facebook\.com"
MQTT_BODY = r"(?i)(?:^|\.)(?:[a-z0-9_-]*mqtt[a-z0-9_-]*\.facebook\.com)$"


def _category(conn, patterns, name="Social"):
    category_id = conn.execute("INSERT INTO categories (name, created_at) VALUES (?, ?)", (name, db.now_iso())).lastrowid
    for pattern in patterns:
        conn.execute(
            "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
            (category_id, pattern, db.now_iso()),
        )
    db.bump_category_domains_version(conn, category_id)
    return category_id


def _set_path(tmp_path, category_id):
    return tmp_path / "sets" / f"category-{category_id}.hset"


def test_plain_domains_go_into_the_set_file_and_the_other_entries_come_back_as_regex(conn, tmp_path):
    social = _category(conn, [r"tiktok\.com", r"TikTok\.COM", r"app-measurement\.com", MQTT])
    version = conn.execute("SELECT domains_version FROM categories WHERE id = ?", (social,)).fetchone()[0]

    export = dns_sets.CategorySetExporter(str(tmp_path)).export(conn, social)

    # A plain domain stored with capitals stays a regex entry of its own (dns_rules.Match.set_name()).
    assert export == dns_sets.CategoryExport(social, version, (r"(?i)(?:^|\.)(?:TikTok\.COM)$", MQTT_BODY))
    reader = HashedSetReader(str(_set_path(tmp_path, social)))
    assert (reader.version, len(reader)) == (version, 2)
    assert reader.flags_for("tiktok.com") == [0]
    assert reader.flags_for("app-measurement.com") == [0]


def test_an_unchanged_category_reads_no_rows_and_leaves_its_file_alone(conn, tmp_path):
    social = _category(conn, [r"tiktok\.com", MQTT])
    exporter = dns_sets.CategorySetExporter(str(tmp_path))
    first = exporter.export(conn, social)
    path = _set_path(tmp_path, social)
    before = (path.read_bytes(), os.stat(path).st_mtime_ns)
    statements = []
    conn.set_trace_callback(statements.append)

    second = exporter.export(conn, social)

    conn.set_trace_callback(None)
    assert second == first
    assert (path.read_bytes(), os.stat(path).st_mtime_ns) == before
    assert [sql for sql in statements if "category_domains" in sql] == []


def test_a_new_version_rewrites_the_file_with_the_new_entries(conn, tmp_path):
    social = _category(conn, [r"tiktok\.com"])
    exporter = dns_sets.CategorySetExporter(str(tmp_path))
    first = exporter.export(conn, social)
    conn.execute(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
        (social, r"snapchat\.com", db.now_iso()),
    )
    db.bump_category_domains_version(conn, social)

    second = exporter.export(conn, social)

    reader = HashedSetReader(str(_set_path(tmp_path, social)))
    assert second.version != first.version
    assert (reader.version, len(reader), reader.flags_for("snapchat.com")) == (second.version, 2, [0])


def test_a_set_file_damaged_or_removed_behind_the_exporters_back_is_written_again(conn, tmp_path):
    social = _category(conn, [r"tiktok\.com"])
    exporter = dns_sets.CategorySetExporter(str(tmp_path))
    version = exporter.export(conn, social).version
    path = _set_path(tmp_path, social)

    path.write_bytes(path.read_bytes()[:-1])
    exporter.export(conn, social)
    assert hashed_set.SetFileHeader(str(path)).version() == version

    path.unlink()
    exporter.export(conn, social)
    assert hashed_set.SetFileHeader(str(path)).version() == version


def test_an_entry_a_category_override_names_is_left_out(conn, tmp_path):
    social = _category(conn, [r"tiktok\.com", r"app-measurement\.com"])
    conn.execute(
        "INSERT INTO category_overrides (category_id, pattern, created_at) VALUES (?, 'tiktok.com', ?)",
        (social, db.now_iso()),
    )

    dns_sets.CategorySetExporter(str(tmp_path)).export(conn, social)

    reader = HashedSetReader(str(_set_path(tmp_path, social)))
    assert (len(reader), reader.flags_for("tiktok.com")) == (1, [])


def test_a_deleted_category_exports_nothing(conn, tmp_path):
    exporter = dns_sets.CategorySetExporter(str(tmp_path))
    social = _category(conn, [r"tiktok\.com"])
    exporter.export(conn, social)
    conn.execute("DELETE FROM categories WHERE id = ?", (social,))

    assert exporter.export(conn, social) is None
    assert dns_sets.CategoryEntries.read(conn, social) is None


def test_removing_unreferenced_sets_keeps_the_named_categories_and_every_other_file(tmp_path):
    sets = tmp_path / "sets"
    sets.mkdir()
    for name in ("category-1.hset", "category-2.hset", "category-2.hset.tmp", "category-12.hset",
                 "filterlist-2.hset", "notes.txt"):
        (sets / name).write_bytes(b"x")

    dns_sets.CategorySetExporter(str(tmp_path)).remove_unreferenced({1, 12})

    assert sorted(os.listdir(sets)) == ["category-1.hset", "category-12.hset", "filterlist-2.hset", "notes.txt"]


def test_a_sets_folder_replaced_by_a_link_is_neither_written_nor_emptied(conn, tmp_path):
    if not hasattr(os, "symlink") or os.name != "posix":
        pytest.skip("symbolic links (the production folder is on Linux)")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "category-9.hset").write_bytes(b"not ours")
    dns_dir = tmp_path / "dns"
    dns_dir.mkdir()
    os.symlink(elsewhere, dns_dir / "sets")
    social = _category(conn, [r"tiktok\.com"])
    exporter = dns_sets.CategorySetExporter(str(dns_dir))

    with pytest.raises(RuntimeError, match="is a link"):
        exporter.export(conn, social)
    with pytest.raises(RuntimeError, match="is a link"):
        exporter.remove_unreferenced(set())

    assert sorted(path.name for path in elsewhere.iterdir()) == ["category-9.hset"]


def test_reading_entries_inside_the_callers_transaction_uses_it_and_leaves_it_open(conn):
    social = _category(conn, [r"tiktok\.com", MQTT])

    with db.transaction(conn):
        entries = dns_sets.CategoryEntries.read(conn, social)
        assert conn.in_transaction

    assert (len(entries.set_entries), entries.regex) == (1, (MQTT_BODY,))

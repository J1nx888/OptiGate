"""dashboard/dns_report_sync.py: the DNS App's event files become Report
rows and binding refreshes, its count files add to the Report's traffic
figures (internal #145), each file is deleted once read, and the Report's
retention runs on its own schedule (internal #104)."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import threading

import pytest

import db
import dns_report_sync
import identity

MAC_A = "aa:bb:cc:dd:ee:01"
IP_1 = "192.168.1.10"
FIRST = "1000000000000000001.jsonl"
SECOND = "1000000000000000002.jsonl"


def _ts(seconds_ago: float = 0) -> str:
    return db.iso_secs_ago(seconds_ago)


def _event(name="www.crunchyroll.com", *, client=IP_1, kind="block", reason="dns_hard_deny", ts=None, **extra):
    fields = {"ts": ts or _ts(), "client": client, "name": name, "qtype": "A", "kind": kind}
    if kind != "resolved":
        fields["reason"] = reason
    fields.update(extra)
    return json.dumps(fields)


def _write(tmp_path, file_name, *lines):
    folder = tmp_path / "events"
    folder.mkdir(exist_ok=True)
    path = folder / file_name
    path.write_bytes(b"".join((line if isinstance(line, bytes) else line.encode("utf-8")) + b"\n" for line in lines))
    return path


def _sync(conn, tmp_path):
    return dns_report_sync.DnsReportSync.for_directory(conn, str(tmp_path))


def _rows(conn):
    return conn.execute(
        "SELECT domain, username, allowed, reason, device_id, ip_address, ts, block_source "
        "FROM access_log ORDER BY id"
    ).fetchall()


def _device(conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    return conn.execute("SELECT id FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()["id"]


def _insert_domain(conn, pattern, mode):
    conn.execute(
        "INSERT INTO domains (pattern, mode, kind, is_global, created_at) "
        "VALUES (?, ?, 'generic', 1, datetime('now'))",
        (pattern, mode),
    )
    conn.commit()


def _insert_category(conn, name, pattern=None):
    category_id = conn.execute(
        "INSERT INTO categories (name, is_global, created_at) VALUES (?, 1, datetime('now'))", (name,)
    ).lastrowid
    if pattern is not None:
        conn.execute(
            "INSERT INTO category_domains (category_id, pattern, source, created_at) "
            "VALUES (?, ?, 'manual', datetime('now'))",
            (category_id, pattern),
        )
    conn.commit()
    return category_id


# ============================================================
# Rows
# ============================================================

def test_a_hard_deny_event_becomes_a_blocked_row_for_the_device_without_any_block_page_ip(conn, tmp_path, monkeypatch):
    """The plugin says what it blocked, so DASHBOARD_URL isn't needed."""
    monkeypatch.delenv("DASHBOARD_URL", raising=False)
    device_id = _device(conn)
    ts = _ts(5)
    _write(tmp_path, FIRST, _event("www.crunchyroll.com", ts=ts))

    assert _sync(conn, tmp_path).run_once() == 1

    row = _rows(conn)[0]
    assert (row["domain"], row["allowed"], row["reason"]) == ("www.crunchyroll.com", 0, "dns_hard_deny")
    assert (row["device_id"], row["ip_address"], row["ts"], row["block_source"]) == (device_id, IP_1, ts, None)


def test_a_hard_deny_from_an_address_with_no_device_is_logged_against_the_raw_ip(conn, tmp_path):
    _write(tmp_path, FIRST, _event(client="192.168.1.77"))

    _sync(conn, tmp_path).run_once()

    row = _rows(conn)[0]
    assert (row["username"], row["device_id"], row["ip_address"]) == ("(unauthenticated)", None, "192.168.1.77")


def test_a_category_deny_is_named_after_its_category(conn, tmp_path):
    category_id = _insert_category(conn, "Games")
    _write(tmp_path, FIRST, _event("badgames.com", reason="dns_category_deny", category=category_id))

    _sync(conn, tmp_path).run_once()

    row = _rows(conn)[0]
    assert (row["domain"], row["allowed"], row["reason"], row["block_source"]) == (
        "badgames.com", 0, "dns_category_deny", "Games",
    )


def test_a_category_deny_for_a_deleted_or_missing_category_writes_nothing(conn, tmp_path):
    _write(
        tmp_path, FIRST,
        _event("a.example", reason="dns_category_deny", category=999),
        _event("b.example", reason="dns_category_deny"),
    )

    assert _sync(conn, tmp_path).run_once() == 0
    assert _rows(conn) == []


def test_a_filter_list_block_is_named_after_its_list(conn, tmp_path):
    list_id = conn.execute(
        "INSERT INTO filter_lists (name, url, created_at) VALUES ('AdGuard DNS filter', 'https://lists.example/a.txt', datetime('now'))"
    ).lastrowid
    _write(tmp_path, FIRST, _event("ads.example", reason="dns_native_filter_deny", list=list_id))

    _sync(conn, tmp_path).run_once()

    row = _rows(conn)[0]
    assert (row["domain"], row["allowed"], row["reason"], row["block_source"]) == (
        "ads.example", 0, "dns_native_filter_deny", "AdGuard DNS filter",
    )


def test_a_filter_list_block_without_a_list_or_for_a_deleted_one_is_still_a_row(conn, tmp_path):
    """NativeFreeRules (internal #38) reads these rows, so they are never dropped."""
    _write(
        tmp_path, FIRST,
        _event("a.example", reason="dns_native_filter_deny", list=999),
        _event("b.example", reason="dns_native_filter_deny"),
    )

    assert _sync(conn, tmp_path).run_once() == 2
    assert [(row["domain"], row["block_source"]) for row in _rows(conn)] == [
        ("a.example", "Filter list"), ("b.example", "Filter list"),
    ]


def test_a_custom_answer_is_an_allowed_row_for_a_tracked_device_named_after_its_list(conn, tmp_path):
    device_id = _device(conn)
    list_id = conn.execute(
        "INSERT INTO filter_lists (name, rules_text, created_at) VALUES ('Mine', '', datetime('now'))").lastrowid
    _write(
        tmp_path, FIRST,
        _event("nas.example", kind="rewrite", reason="dns_filter_rewrite", list=list_id),
        _event("nas.example", client="192.168.1.77", kind="rewrite", reason="dns_filter_rewrite", list=list_id),
        _event("odd.example", kind="rewrite", reason="dns_hard_deny", list=list_id),
    )

    assert _sync(conn, tmp_path).run_once() == 1
    row = _rows(conn)[0]
    assert (row["domain"], row["allowed"], row["reason"], row["block_source"], row["device_id"]) == (
        "nas.example", 1, "dns_filter_rewrite", "Mine", device_id,
    )


def test_a_rebinding_block_becomes_a_report_row_for_its_name(conn):
    event = dns_report_sync.DnsEvent.parse(
        b'{"ts":"2026-10-07T12:00:03Z","client":"192.168.1.30","name":"evil.example","qtype":"A",'
        b'"kind":"block","reason":"dns_rebinding_deny"}'
    )

    assert dns_report_sync.ReportRowWriter(conn).write(event) is True
    row = conn.execute("SELECT domain, allowed, reason, path, block_source, ip_address FROM access_log").fetchone()
    assert tuple(row) == ("evil.example", 0, "dns_rebinding_deny", None, None, "192.168.1.30")


def test_a_resolved_lookup_from_a_tracked_device_is_a_sampled_allowed_row_keyed_on_the_site(conn, tmp_path):
    device_id = _device(conn)
    _write(
        tmp_path, FIRST,
        _event("static.cdn.example.org", kind="resolved"),
        _event("www.example.org", kind="resolved"),
    )

    _sync(conn, tmp_path).run_once()

    rows = _rows(conn)
    assert len(rows) == 1  # one site: write_access() folds the second lookup into the first row
    assert (rows[0]["domain"], rows[0]["allowed"], rows[0]["reason"], rows[0]["device_id"]) == (
        "example.org", 1, "dns_tier_allowed", device_id,
    )


def test_a_resolved_lookup_from_an_unknown_address_writes_nothing(conn, tmp_path):
    _write(tmp_path, FIRST, _event("www.example.org", client="192.168.1.77", kind="resolved"))

    assert _sync(conn, tmp_path).run_once() == 0
    assert _rows(conn) == []


def test_unknown_kinds_and_reasons_without_a_report_rule_write_nothing(conn, tmp_path):
    _device(conn)
    _write(
        tmp_path, FIRST,
        _event("a.example", kind="nodata"),
        _event("b.example", reason="dns_tier_denied"),
        _event("c.example", reason="made_up"),
        _event("d.example", reason=None),
    )

    assert _sync(conn, tmp_path).run_once() == 0
    assert _rows(conn) == []


def test_any_record_type_name_is_accepted(conn, tmp_path):
    """qtype is Technitium's record-type name (MX, SRV, ...) and no row needs it."""
    missing = json.loads(_event("api.crunchyroll.com"))
    del missing["qtype"]
    _write(tmp_path, FIRST, _event("mail.crunchyroll.com", qtype="MX"), json.dumps(missing))

    assert _sync(conn, tmp_path).run_once() == 2
    assert [row["domain"] for row in _rows(conn)] == ["mail.crunchyroll.com", "api.crunchyroll.com"]


def test_an_ipv4_mapped_client_is_logged_under_its_ipv4_address(conn, tmp_path):
    device_id = _device(conn)
    _write(tmp_path, FIRST, _event(client="::ffff:192.168.1.10"))

    _sync(conn, tmp_path).run_once()

    row = _rows(conn)[0]
    assert (row["ip_address"], row["device_id"]) == (IP_1, device_id)


# ============================================================
# Files
# ============================================================

def test_processed_files_are_deleted_oldest_first_and_the_pending_file_is_left_alone(conn, tmp_path):
    _write(tmp_path, SECOND, _event("second.crunchyroll.com"))
    _write(tmp_path, FIRST, _event("first.crunchyroll.com"))
    pending = _write(tmp_path, "pending.jsonl", _event("pending.crunchyroll.com"))

    _sync(conn, tmp_path).run_once()

    assert [row["domain"] for row in _rows(conn)] == ["first.crunchyroll.com", "second.crunchyroll.com"]
    assert sorted(os.listdir(tmp_path / "events")) == ["pending.jsonl"]
    assert pending.read_bytes()  # the plugin is still writing it


def test_a_malformed_line_is_skipped_and_the_rest_of_the_file_is_read(conn, tmp_path):
    good = json.loads(_event("good.crunchyroll.com"))
    malformed = [
        b"not json",
        b"[]",
        b'{"name": "\xc3\x28"}',
        json.dumps({**good, "client": None}),
        json.dumps({**good, "client": "not-an-address"}),
        json.dumps({**good, "name": ""}),
        json.dumps({**good, "name": 5}),
        json.dumps({**good, "name": "two words.example"}),
        json.dumps({**good, "name": "*.example"}),
        json.dumps({**good, "name": "café.example"}),
        json.dumps({**good, "ts": "2026-10-07 12:00:01"}),
        json.dumps({**good, "ts": "2026-1-7T1:2:3Z"}),
        json.dumps({**good, "ts": "2026-13-07T12:00:01Z"}),
        json.dumps({**good, "kind": ["block"]}),
        "[" * 100_000,
    ]
    path = _write(tmp_path, FIRST, *malformed, json.dumps(good))

    assert _sync(conn, tmp_path).run_once() == 1
    assert [row["domain"] for row in _rows(conn)] == ["good.crunchyroll.com"]
    assert not path.exists()


def test_an_unreadable_file_is_left_in_place_and_warned_about_once(conn, tmp_path, monkeypatch, caplog):
    stuck = _write(tmp_path, FIRST, _event("stuck.crunchyroll.com"))
    _write(tmp_path, SECOND, _event("next.crunchyroll.com"))
    read_bytes = dns_report_sync.EventFiles._read_bytes

    def _denied(self, path):
        if path.endswith(FIRST):
            raise PermissionError("denied")
        return read_bytes(self, path)

    monkeypatch.setattr(dns_report_sync.EventFiles, "_read_bytes", _denied)
    sync = _sync(conn, tmp_path)

    sync.run_once()
    sync.run_once()

    assert stuck.exists()
    assert [row["domain"] for row in _rows(conn)] == ["next.crunchyroll.com"]
    assert len([r for r in caplog.records if "can't read DNS events file" in r.getMessage()]) == 1


@pytest.mark.parametrize("name_of", ["category", "list"])
def test_an_id_too_large_for_the_database_costs_only_its_own_row(conn, tmp_path, name_of):
    reason = {"category": "dns_category_deny", "list": "dns_native_filter_deny"}[name_of]
    path = _write(tmp_path, FIRST, _event("odd.example", reason=reason, **{name_of: 2**63}),
                  _event("good.crunchyroll.com"))

    _sync(conn, tmp_path).run_once()

    assert "good.crunchyroll.com" in [row["domain"] for row in _rows(conn)]
    assert not path.exists()


def test_a_file_that_cannot_be_processed_waits_before_it_is_tried_again(conn, tmp_path, monkeypatch, caplog):
    stuck = _write(tmp_path, FIRST, _event("stuck.crunchyroll.com"))
    _write(tmp_path, SECOND, _event("next.crunchyroll.com"))
    write_entries = dns_report_sync.ReportRowWriter.write_entries
    broken = [True]

    def _broken(self, entries):
        if broken[0] and entries[0].domain == "stuck.crunchyroll.com":
            raise ValueError("no such row")
        write_entries(self, entries)

    monkeypatch.setattr(dns_report_sync.ReportRowWriter, "write_entries", _broken)
    clock = [1000.0]
    sync = dns_report_sync.DnsReportSync.for_directory(conn, str(tmp_path), clock=lambda: clock[0])

    sync.run_once()
    clock[0] += 5
    sync.run_once()

    assert stuck.exists()
    assert [row["domain"] for row in _rows(conn)] == ["next.crunchyroll.com"]
    assert len([r for r in caplog.records if FIRST in r.getMessage()]) == 1

    broken[0] = False
    clock[0] += dns_report_sync.FAILED_FILE_RETRY_SECONDS
    sync.run_once()

    assert not stuck.exists()
    assert "stuck.crunchyroll.com" in [row["domain"] for row in _rows(conn)]


@pytest.mark.skipif(sys.platform == "win32", reason="creating symlinks needs extra rights on Windows")
def test_links_in_the_events_folder_are_never_followed(conn, tmp_path):
    """The plugin parses LAN traffic as root: a link it leaves in events/ must
    not make the dashboard read or delete a file of the link's choosing."""
    outside = tmp_path / "outside.jsonl"
    outside.write_text(_event("linked.crunchyroll.com") + "\n", encoding="utf-8")
    (tmp_path / "events").mkdir()
    link = tmp_path / "events" / FIRST
    os.symlink(outside, link)

    assert _sync(conn, tmp_path).run_once() == 0
    assert _rows(conn) == []
    assert link.is_symlink() and outside.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="creating symlinks needs extra rights on Windows")
def test_a_link_in_place_of_the_events_folder_is_never_followed(conn, tmp_path, caplog):
    """The folder too, not only the files in it: a link put where events/
    belongs must not point the dashboard at another folder to read and empty."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    victim = elsewhere / FIRST
    victim.write_text(_event("linked.crunchyroll.com") + "\n", encoding="utf-8")
    os.symlink(elsewhere, tmp_path / "events", target_is_directory=True)

    assert _sync(conn, tmp_path).run_once() == 0
    assert _rows(conn) == []
    assert victim.exists()
    assert any("isn't a plain folder" in r.getMessage() for r in caplog.records)


def test_a_file_that_cant_be_deleted_is_written_once_and_warned_about_once(conn, tmp_path, monkeypatch, caplog):
    path = _write(tmp_path, FIRST, _event("stuck.crunchyroll.com"))
    real_remove, real_unlink = os.remove, os.unlink
    blocked = [True]

    def _remove(target, *args, **kwargs):
        if blocked[0] and str(target).endswith(FIRST):
            raise PermissionError("events/ isn't writable")
        return (real_unlink if kwargs.get("dir_fd") is not None else real_remove)(target, *args, **kwargs)

    monkeypatch.setattr(os, "remove", _remove)
    monkeypatch.setattr(os, "unlink", _remove)
    read_bytes = dns_report_sync.EventFiles._read_bytes
    reads: list[str] = []

    def _counting(self, target):
        reads.append(os.path.basename(target))
        return read_bytes(self, target)

    monkeypatch.setattr(dns_report_sync.EventFiles, "_read_bytes", _counting)
    sync = _sync(conn, tmp_path)

    sync.run_once()
    sync.run_once()

    assert path.exists()
    assert len(_rows(conn)) == 1
    assert reads == [FIRST]  # its rows are written: only the delete is tried again
    assert len([r for r in caplog.records if "can't be deleted" in r.getMessage()]) == 1

    blocked[0] = False
    sync.run_once()
    assert not path.exists() and len(_rows(conn)) == 1


def test_a_backlog_drains_a_bounded_number_of_files_per_cycle(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(dns_report_sync, "MAX_FILES_PER_CYCLE", 1)
    first = _write(tmp_path, FIRST, _event("first.crunchyroll.com"))
    second = _write(tmp_path, SECOND, _event("second.crunchyroll.com"))
    sync = _sync(conn, tmp_path)

    sync.run_once()
    assert not first.exists() and second.exists()
    sync.run_once()
    assert not second.exists()


def test_each_clients_identity_is_looked_up_once_per_file(conn, tmp_path, monkeypatch):
    _device(conn)
    calls: list[str] = []
    resolve = dns_report_sync.device_identity.resolve_device

    def _counting(c, client):
        calls.append(client)
        return resolve(c, client)

    monkeypatch.setattr(dns_report_sync.device_identity, "resolve_device", _counting)
    _write(tmp_path, FIRST, *(_event(f"n{i}.crunchyroll.com") for i in range(5)), _event(client="192.168.1.77"))

    assert _sync(conn, tmp_path).run_once() == 6
    assert sorted(calls) == ["192.168.1.10", "192.168.1.77"]


def test_each_filter_lists_name_is_looked_up_once_per_file(conn, tmp_path):
    list_id = conn.execute(
        "INSERT INTO filter_lists (name, url, created_at) VALUES ('AdGuard DNS filter', 'https://lists.example/a.txt', datetime('now'))"
    ).lastrowid
    _write(tmp_path, FIRST, *(_event(f"n{i}.ads.example", reason="dns_native_filter_deny", list=list_id) for i in range(5)))
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    try:
        assert _sync(conn, tmp_path).run_once() == 5
    finally:
        conn.set_trace_callback(None)

    assert sum("FROM filter_lists" in statement for statement in statements) == 1
    assert {row["block_source"] for row in _rows(conn)} == {"AdGuard DNS filter"}


def test_an_oversized_file_is_deleted_unread(conn, tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(dns_report_sync, "MAX_FILE_BYTES", 100)
    path = _write(tmp_path, FIRST, _event("big.crunchyroll.com"), _event("bigger.crunchyroll.com"))
    assert path.stat().st_size > 100

    assert _sync(conn, tmp_path).run_once() == 0
    assert _rows(conn) == []
    assert not path.exists()
    assert any("is over 100 bytes" in r.getMessage() for r in caplog.records)


def test_a_file_that_fails_is_retried_and_the_files_after_it_still_go_through(conn, tmp_path, monkeypatch):
    first = _write(tmp_path, FIRST, _event("boom.crunchyroll.com"))
    _write(tmp_path, SECOND, _event("fine.crunchyroll.com"))
    entry = dns_report_sync.ReportRowWriter.entry

    def _fails_on_boom(self, event):
        if event.name == "boom.crunchyroll.com":
            raise ValueError("a bug, not a lock")
        return entry(self, event)

    monkeypatch.setattr(dns_report_sync.ReportRowWriter, "entry", _fails_on_boom)

    _sync(conn, tmp_path).run_once()

    assert first.exists()
    assert [row["domain"] for row in _rows(conn)] == ["fine.crunchyroll.com"]


def test_a_files_rows_and_binding_refreshes_are_one_transaction(conn, tmp_path):
    """internal #166: one commit per file, not one per row."""
    _device(conn)
    conn.execute("UPDATE device_bindings SET last_seen_at = ? WHERE ipv4_address = ?", (_ts(3600), IP_1))
    _write(tmp_path, FIRST, _event("a.crunchyroll.com"), _event("b.crunchyroll.com"))
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    written = _sync(conn, tmp_path).run_once()
    conn.set_trace_callback(None)

    begins = [i for i, s in enumerate(statements) if s.startswith("BEGIN")]
    writes = [i for i, s in enumerate(statements) if s.startswith(("INSERT INTO access_log", "UPDATE device_bindings"))]
    assert written == 2 and len(begins) == 1 and len(writes) == 3
    assert begins[0] < min(writes) and max(writes) < statements.index("COMMIT")


def test_a_locked_database_puts_the_files_off_to_the_next_cycle_with_nothing_half_written(conn, tmp_path, monkeypatch):
    first = _write(tmp_path, FIRST, _event("a.crunchyroll.com"), _event("b.crunchyroll.com"))
    second = _write(tmp_path, SECOND, _event("c.crunchyroll.com"))
    sync = _sync(conn, tmp_path)
    read = dns_report_sync.EventFiles.read
    opened: list[str] = []

    def _counting(self, path):
        opened.append(os.path.basename(path))
        return read(self, path)

    monkeypatch.setattr(dns_report_sync.EventFiles, "read", _counting)
    conn.execute("PRAGMA busy_timeout=50")
    other = db.get_conn()
    other.execute("BEGIN IMMEDIATE")  # another process is mid-write
    try:
        with pytest.raises(sqlite3.OperationalError):
            sync.run_once()
    finally:
        other.execute("ROLLBACK")
        other.close()

    assert _rows(conn) == [] and not conn.in_transaction
    assert first.exists() and second.exists()
    assert opened == [FIRST]  # the files after the locked one waited instead of each waiting out busy_timeout
    assert sync.run_once() == 3
    assert not first.exists() and not second.exists()


def test_events_refresh_the_device_bindings_last_seen_at(conn, tmp_path):
    _device(conn)
    conn.execute("UPDATE device_bindings SET last_seen_at = ? WHERE ipv4_address = ?", (_ts(3600), IP_1))
    newest = _ts(10)
    _write(
        tmp_path, FIRST,
        _event("www.crunchyroll.com", ts=_ts(30)),
        _event("www.example.org", kind="resolved", ts=newest),
        _event("www.example.org", client="192.168.1.77", kind="resolved", ts=_ts(5)),
    )

    _sync(conn, tmp_path).run_once()

    binding = conn.execute(
        "SELECT last_seen_at, source FROM device_bindings WHERE ipv4_address = ?", (IP_1,)
    ).fetchone()
    assert (binding["last_seen_at"], binding["source"]) == (newest, "adguard")
    assert conn.execute(
        "SELECT COUNT(*) FROM device_bindings WHERE ipv4_address = '192.168.1.77'"
    ).fetchone()[0] == 0


def test_a_missing_events_directory_is_not_an_error(conn, tmp_path):
    assert _sync(conn, tmp_path).run_once() == 0


# ============================================================
# Shared helpers
# ============================================================

def test_managed_hard_deny_claims_bump_splice_and_category_hosts_only(conn):
    _insert_domain(conn, r"crunchyroll\.com", "bump")
    _insert_domain(conn, r"tracker\.example", "splice")
    _insert_domain(conn, r"cdn\.example", "trusted")
    _insert_category(conn, "Games", re.escape("badgames.com"))
    hosts = ("www.crunchyroll.com", "ads.tracker.example", "badgames.com", "img.cdn.example", "unknown.example")

    managed = {host: dns_report_sync.ManagedHardDeny(conn).covers(host) for host in hosts}

    assert managed == {
        "www.crunchyroll.com": True, "ads.tracker.example": True, "badgames.com": True,
        "img.cdn.example": False, "unknown.example": False,
    }


def test_site_key_keeps_the_last_two_labels():
    hosts = ("www.crunchyroll.com", "static.cdn.example.org", "localhost")
    assert [dns_report_sync.SiteKey(h).value for h in hosts] == ["crunchyroll.com", "example.org", "localhost"]


# ============================================================
# Retention (internal #104)
# ============================================================

def _insert_access_log_row(conn, *, reason, ts, allowed=1, domain="example.com"):
    conn.execute(
        "INSERT INTO access_log (ts, user_id, username, domain, path, allowed, reason) "
        "VALUES (?, NULL, '(unauthenticated)', ?, NULL, ?, ?)",
        (ts, domain, int(allowed), reason),
    )
    conn.commit()

def test_prune_allowed_deletes_only_old_dns_tier_allowed_rows(conn):
    old_iso = db.iso_secs_ago(31 * 86400)
    recent_iso = db.iso_secs_ago(1 * 86400)
    _insert_access_log_row(conn, reason="dns_tier_allowed", ts=old_iso)
    _insert_access_log_row(conn, reason="dns_tier_allowed", ts=recent_iso)
    # An old row of a DIFFERENT reason (a real block) must survive --
    # this function only ever touches its own reason code.
    _insert_access_log_row(conn, reason="dns_hard_deny", ts=old_iso, allowed=0)

    deleted = dns_report_sync.RetentionPruner(conn).prune_allowed()

    assert deleted == 1
    remaining = {(r["reason"], r["ts"]) for r in _rows(conn)}
    assert ("dns_tier_allowed", recent_iso) in remaining
    assert ("dns_hard_deny", old_iso) in remaining
    assert ("dns_tier_allowed", old_iso) not in remaining

def test_custom_answer_rows_age_out_with_the_allowed_rows(conn):
    old_iso = db.iso_secs_ago(31 * 86400)
    recent_iso = db.iso_secs_ago(86400)
    _insert_access_log_row(conn, reason="dns_filter_rewrite", ts=old_iso)
    _insert_access_log_row(conn, reason="dns_filter_rewrite", ts=recent_iso)

    assert dns_report_sync.RetentionPruner(conn).prune_allowed() == 1
    assert [row["ts"] for row in _rows(conn)] == [recent_iso]


def test_prune_allowed_respects_a_custom_retention_window(conn):
    ts = db.iso_secs_ago(8 * 86400)
    _insert_access_log_row(conn, reason="dns_tier_allowed", ts=ts)

    assert dns_report_sync.RetentionPruner(conn).prune_allowed(retention_days=30) == 0
    assert dns_report_sync.RetentionPruner(conn).prune_allowed(retention_days=7) == 1

def test_prune_old_ages_out_blocks_and_network_events_but_keeps_pending_requests(conn):
    """internal #104: block rows and network_events were never pruned."""
    old = db.iso_secs_ago(400 * 86400)
    rows = [
        ("tracker.example", "dns_native_filter_deny", db.iso_secs_ago(40 * 86400), None),
        ("site.example", "dns_hard_deny", old, None),
        ("pending.example", "dns_hard_deny", old, old),
        ("recent.example", "dns_hard_deny", db.now_iso(), None),
    ]
    for domain, reason, ts, requested in rows:
        conn.execute(
            "INSERT INTO access_log (ts, username, domain, allowed, reason, approval_requested_at) "
            "VALUES (?, 'kid', ?, 0, ?, ?)",
            (ts, domain, reason, requested),
        )
    conn.execute(
        "INSERT INTO network_events (event_type, mac_address, ipv4_address, source, observed_at) "
        "VALUES ('ip_changed', 'aa:bb:cc:00:00:01', '192.168.1.5', 'rtnetlink', ?)",
        (old,),
    )
    conn.commit()

    dns_report_sync.RetentionPruner(conn).prune_old()

    left = {r[0] for r in conn.execute("SELECT domain FROM access_log")}
    assert left == {"pending.example", "recent.example"}
    assert conn.execute("SELECT COUNT(*) FROM network_events").fetchone()[0] == 0


def test_prune_old_ages_out_time_requests_and_extra_time_from_long_past_days(conn):
    """internal #463: neither table was ever pruned."""
    from datetime import date, timedelta

    device_id = _device(conn)
    user_id = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES ('kid', 'Kid', 'x', ?)",
        (db.now_iso(),),
    ).lastrowid
    for day in (date.today() - timedelta(days=91), date.today()):
        request_id = conn.execute(
            "INSERT INTO time_requests (user_id, device_id, day, created_at) VALUES (?, ?, ?, ?)",
            (user_id, device_id, day.isoformat(), db.now_iso()),
        ).lastrowid
        conn.execute(
            "INSERT INTO extra_time (user_id, day, minutes, request_id, created_at) VALUES (?, ?, 15, ?, ?)",
            (user_id, day.isoformat(), request_id, db.now_iso()),
        )

    dns_report_sync.RetentionPruner(conn).prune_old()

    today = date.today().isoformat()
    assert [r[0] for r in conn.execute("SELECT day FROM time_requests")] == [today]
    assert [r[0] for r in conn.execute("SELECT day FROM extra_time")] == [today]


def test_the_pruner_runs_at_most_once_per_interval(conn):
    clock = [1000.0]
    pruner = dns_report_sync.RetentionPruner(conn, interval=3600, clock=lambda: clock[0])
    _insert_access_log_row(conn, reason="dns_tier_allowed", ts=db.iso_secs_ago(31 * 86400), domain="a.example")

    assert pruner.run_if_due() == 1

    _insert_access_log_row(conn, reason="dns_tier_allowed", ts=db.iso_secs_ago(31 * 86400), domain="b.example")
    clock[0] += 3599
    assert pruner.run_if_due() == 0
    clock[0] += 1
    assert pruner.run_if_due() == 1


def test_the_pruner_also_ages_out_the_hourly_lookup_counts(conn):
    """internal #145's traffic_counts are pruned on the same pass."""
    import traffic_counts

    tally = traffic_counts.Tally()
    tally.add(db.iso_secs_ago(366 * 86400), 7, traffic_counts.ALLOWED)
    tally.add(db.iso_secs_ago(60), 7, traffic_counts.ALLOWED)
    tally.save(conn)

    dns_report_sync.RetentionPruner(conn).run_if_due()

    assert conn.execute("SELECT COUNT(*) FROM traffic_counts").fetchone()[0] == 1


def test_pruning_runs_even_when_listing_the_events_fails(conn, tmp_path, monkeypatch):
    _insert_access_log_row(conn, reason="dns_tier_allowed", ts=db.iso_secs_ago(31 * 86400))

    def _unlistable(self):
        raise PermissionError("events/ can't be listed")

    monkeypatch.setattr(dns_report_sync.EventFiles, "finished", _unlistable)

    with pytest.raises(PermissionError):
        _sync(conn, tmp_path).run_once()
    assert conn.execute("SELECT COUNT(*) FROM access_log").fetchone()[0] == 0


def test_a_failing_retention_pass_does_not_hide_the_cycles_own_error(conn, tmp_path, monkeypatch, caplog):
    def _unlistable(self):
        raise PermissionError("events/ can't be listed")

    def _locked(self):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(dns_report_sync.EventFiles, "finished", _unlistable)
    monkeypatch.setattr(dns_report_sync.RetentionPruner, "run_if_due", _locked)

    with pytest.raises(PermissionError):
        _sync(conn, tmp_path).run_once()
    assert any("retention pass failed as well" in r.getMessage() for r in caplog.records)


def test_pruning_runs_on_its_own(conn, tmp_path, wait_until):
    """internal #104: retention once ran only after a successful query-log poll, so an unreachable DNS server stopped it."""
    _insert_access_log_row(conn, reason="dns_tier_allowed", ts=db.iso_secs_ago(31 * 86400))
    _insert_access_log_row(conn, reason="dns_native_filter_deny", ts=db.iso_secs_ago(31 * 86400), allowed=0)
    stop = threading.Event()

    thread = dns_report_sync.DnsReportLoop(interval=0.02, stop_event=stop, directory=str(tmp_path)).start()
    try:
        assert wait_until(lambda: conn.execute("SELECT COUNT(*) FROM access_log").fetchone()[0] == 0)
    finally:
        stop.set()
        thread.join(timeout=1)


# ============================================================
# DnsReportLoop
# ============================================================

def test_start_turns_event_files_into_rows_on_its_own_daemon_thread(conn, tmp_path, wait_until):
    path = _write(tmp_path, FIRST, _event("www.crunchyroll.com"))
    stop = threading.Event()

    thread = dns_report_sync.DnsReportLoop(interval=0.02, stop_event=stop, directory=str(tmp_path)).start()
    try:
        assert wait_until(lambda: not path.exists())
    finally:
        stop.set()
        thread.join(timeout=1)

    assert (thread.name, thread.daemon) == ("dns-report-sync", True)
    assert [row["domain"] for row in _rows(conn)] == ["www.crunchyroll.com"]


@pytest.mark.parametrize("arguments", [{"interval": 0}, {"interval": -1}, {"directory": ""}])
def test_the_loop_needs_a_positive_interval_and_a_directory(arguments):
    with pytest.raises(ValueError):
        dns_report_sync.DnsReportLoop(**arguments)


def test_the_loop_starts_once(tmp_path):
    stop = threading.Event()
    loop = dns_report_sync.DnsReportLoop(interval=60, stop_event=stop, directory=str(tmp_path))
    thread = loop.start()
    try:
        with pytest.raises(RuntimeError):
            loop.start()
    finally:
        stop.set()
        thread.join(timeout=1)


# ============================================================
# Lookup counts (internal #145)
# ============================================================

HOUR = "2026-10-29T18"


def _count(kind="allowed", count=1, *, client=IP_1, hour=HOUR, **extra):
    return json.dumps({"kind": kind, "hour": hour, "client": client, **extra, "count": count})


def _write_counts(tmp_path, file_name, *lines):
    folder = tmp_path / "counts"
    folder.mkdir(exist_ok=True)
    path = folder / file_name
    path.write_bytes(b"".join((line if isinstance(line, bytes) else line.encode("utf-8")) + b"\n" for line in lines))
    return path


def _counts(conn):
    return sorted(
        (row["hour"], row["device_id"], row["kind"], row["name"], row["count"])
        for row in conn.execute("SELECT hour, device_id, kind, name, count FROM traffic_counts")
    )


def test_count_lines_add_to_the_traffic_counts_with_their_kinds_and_names(conn, tmp_path):
    device_id = _device(conn)
    category_id = _insert_category(conn, "Video")
    list_id = conn.execute(
        "INSERT INTO filter_lists (name, url, created_at) VALUES ('AdGuard DNS filter', 'https://lists.example/a.txt', datetime('now'))"
    ).lastrowid
    conn.commit()
    path = _write_counts(
        tmp_path, FIRST,
        _count("allowed", 5),
        _count("blocked", 2, reason="dns_category_deny", category=category_id),
        _count("blocked", 1, reason="dns_category_deny", category=category_id + 99),
        _count("blocked", 1, reason="dns_hard_deny"),
        _count("blocked", 3, reason="dns_native_filter_deny", list=list_id),
        _count("blocked", 1, reason="dns_native_filter_deny"),
        _count("blocked", 1, reason="dns_rebinding_deny"),
        _count("blocked", 2),
        _count("allowed", 4, client="192.168.1.77"),
    )

    assert _sync(conn, tmp_path).run_once() == 0  # counts are not Report rows

    assert _counts(conn) == sorted([
        (HOUR, device_id, "allowed", "", 5),
        (HOUR, device_id, "own_rule", "Video", 2),
        (HOUR, device_id, "own_rule", "", 2),  # the deleted category and the hard deny
        (HOUR, device_id, "unwanted", "AdGuard DNS filter", 3),
        (HOUR, device_id, "unwanted", dns_report_sync.UNNAMED_FILTER_LIST, 1),
        (HOUR, device_id, "system", "", 3),  # rebinding, and the blocks without a Report reason
        (HOUR, 0, "allowed", "", 4),  # an address no device holds
    ])
    assert _rows(conn) == [] and not path.exists()


def test_a_counts_file_adds_to_what_is_already_counted(conn, tmp_path):
    _write_counts(tmp_path, FIRST, _count("allowed", 2, client="192.168.1.77"))
    _write_counts(tmp_path, SECOND, _count("allowed", 3, client="192.168.1.77"))

    _sync(conn, tmp_path).run_once()

    assert _counts(conn) == [(HOUR, 0, "allowed", "", 5)]


def test_malformed_count_lines_are_skipped_and_the_rest_of_the_file_counted(conn, tmp_path):
    _write_counts(
        tmp_path, FIRST,
        b"not json",
        b"[1, 2]",
        _count("allowed", 0),
        _count("allowed", -3),
        _count("allowed", True),
        _count("allowed", 1.5),
        _count("allowed", dns_report_sync.MAX_COUNT + 1),
        _count("allowed", 1, hour="2026-13-29T18"),
        _count("allowed", 1, hour="2026-10-29T18:00"),
        _count("allowed", 1, client="not-an-address"),
        _count("allowed", 1, client=None),
        _count("blocked", 1, reason="DNS_HARD_DENY"),
        _count("resolved", 1),
        _count("allowed", 7, client="::ffff:192.168.1.77"),
    )

    _sync(conn, tmp_path).run_once()

    assert _counts(conn) == [(HOUR, 0, "allowed", "", 7)]


def test_a_dropped_count_is_warned_about_and_counts_nothing(conn, tmp_path, caplog):
    _write_counts(tmp_path, FIRST, json.dumps({"kind": "dropped", "count": 12}))

    _sync(conn, tmp_path).run_once()

    assert _counts(conn) == []
    assert any("dropped 12 lookup count(s)" in r.getMessage() for r in caplog.records)


def test_the_plugins_temporary_counts_file_is_left_alone(conn, tmp_path):
    temporary = _write_counts(tmp_path, "pending-0123abcd.tmp", _count("allowed", 9))

    _sync(conn, tmp_path).run_once()

    assert _counts(conn) == [] and temporary.exists()


def test_a_locked_database_counts_a_file_once_on_the_next_cycle(conn, tmp_path):
    path = _write_counts(tmp_path, FIRST, _count("allowed", 4, client="192.168.1.77"))
    sync = _sync(conn, tmp_path)
    conn.execute("PRAGMA busy_timeout=50")
    other = db.get_conn()
    other.execute("BEGIN IMMEDIATE")  # another process is mid-write
    try:
        with pytest.raises(sqlite3.OperationalError):
            sync.run_once()
    finally:
        other.execute("ROLLBACK")
        other.close()

    assert _counts(conn) == [] and path.exists() and not conn.in_transaction
    sync.run_once()
    assert _counts(conn) == [(HOUR, 0, "allowed", "", 4)] and not path.exists()


def test_each_device_and_name_is_looked_up_once_per_counts_file(conn, tmp_path, monkeypatch):
    _device(conn)
    category_id = _insert_category(conn, "Video")
    resolved: list[str] = []
    resolve = dns_report_sync.device_identity.resolve_device

    def _recording(conn_, ip):
        resolved.append(ip)
        return resolve(conn_, ip)

    monkeypatch.setattr(dns_report_sync.device_identity, "resolve_device", _recording)
    _write_counts(
        tmp_path, FIRST,
        _count("allowed", 1),
        _count("blocked", 1, reason="dns_category_deny", category=category_id),
        _count("blocked", 1, reason="dns_category_deny", category=category_id, hour="2026-10-29T19"),
    )
    statements: list[str] = []
    conn.set_trace_callback(statements.append)
    _sync(conn, tmp_path).run_once()
    conn.set_trace_callback(None)

    assert resolved == [IP_1]
    assert sum("FROM categories" in statement for statement in statements) == 1


def test_an_oversized_counts_file_is_deleted_unread(conn, tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(dns_report_sync, "MAX_FILE_BYTES", 100)
    path = _write_counts(tmp_path, FIRST, _count("allowed", 1), _count("allowed", 2, client="192.168.1.77"))
    assert path.stat().st_size > 100

    _sync(conn, tmp_path).run_once()

    assert _counts(conn) == [] and not path.exists()
    assert any("DNS counts file" in r.getMessage() and "is over 100 bytes" in r.getMessage() for r in caplog.records)


@pytest.mark.skipif(sys.platform == "win32", reason="creating symlinks needs extra rights on Windows")
def test_links_in_the_counts_folder_are_never_followed(conn, tmp_path):
    outside = tmp_path / "outside.jsonl"
    outside.write_text(_count("allowed", 5) + "\n", encoding="utf-8")
    (tmp_path / "counts").mkdir()
    link = tmp_path / "counts" / FIRST
    os.symlink(outside, link)

    _sync(conn, tmp_path).run_once()

    assert _counts(conn) == []
    assert link.is_symlink() and outside.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="creating symlinks needs extra rights on Windows")
def test_a_link_in_place_of_the_counts_folder_is_never_followed(conn, tmp_path, caplog):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    victim = elsewhere / FIRST
    victim.write_text(_count("allowed", 5) + "\n", encoding="utf-8")
    os.symlink(elsewhere, tmp_path / "counts", target_is_directory=True)

    _sync(conn, tmp_path).run_once()

    assert _counts(conn) == [] and victim.exists()
    assert any("DNS counts folder" in r.getMessage() for r in caplog.records)

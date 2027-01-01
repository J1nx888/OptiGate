"""controller/dns_policy.py: compiling, writing and recording policy.json for the OptiGate DNS
App."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import threading

import pytest

import db
import dns_layout
import dns_policy
import dns_protections
import dns_resolver
import dns_sets
import hashed_set
import safesearch_table
from filter_lists import REWRITE_SCOPE_SETTING, FilterListFiles
from dns_contract import build_fixture as contract

SCHEMA_KEYS = {
    "schema", "version", "generated_at", "block_page_ip", "devices", "rules",
    "categories", "filter_lists", "rewrite_scope", "client_refs", "safesearch", "local_names", "protections",
    "backup_resolver",
}


def _compile(conn, generated_at="2026-10-07T12:00:00Z", block_page_ip=contract.BLOCK_PAGE_IP):
    return dns_policy.PolicyCompiler(conn, block_page_ip).compile(contract.NOW, generated_at=generated_at)


def _sync(conn, directory, block_page_ip):
    """A sync that writes only policy.json: no set or filter list files."""
    compiler = dns_policy.PolicyCompiler(conn, block_page_ip)
    return dns_policy.DnsPolicySync(conn, dns_policy.PolicyFileWriter(str(directory)), compiler)


def _policy_file(directory):
    return json.loads((directory / dns_layout.POLICY_FILE).read_text(encoding="utf-8"))


def test_a_compiled_policy_has_every_schema_1_key_with_the_empty_values_later_sections_fill(conn):
    contract.create_household(conn)
    policy = _compile(conn)

    assert set(policy) == SCHEMA_KEYS
    assert (policy["schema"], policy["block_page_ip"], policy["generated_at"]) == (1, "192.168.1.200", "2026-10-07T12:00:00Z")
    assert policy["devices"] == ["192.168.1.10", "192.168.1.20", "192.168.1.30", "192.168.1.40", "192.168.1.50"]
    assert [category["name"] for category in policy["categories"]] == ["Social", "Big", "Relay"]
    assert policy["filter_lists"] == [
        {"id": 1, "name": "Household ads", "version": 6000000002, "own": True},
        {"id": 2, "name": "Shared list", "version": 6000000003, "own": False},
    ]
    assert policy["rewrite_scope"] == "own"
    assert policy["protections"] == {"aaaa_filter": True, "rebinding": True, "rebinding_allowed": []}
    assert policy["backup_resolver"] == [
        "https://cloudflare-dns.com/dns-query (1.1.1.1)", "https://cloudflare-dns.com/dns-query (1.0.0.1)",
        "https://dns.google/dns-query (8.8.8.8)", "https://dns.google/dns-query (8.8.4.4)",
    ]


def test_the_backup_resolvers_follow_the_setting_and_none_compiles_to_no_servers(conn):
    contract.create_household(conn)
    dns_resolver.BackupResolver(["cloudflare"]).save(conn)
    assert _compile(conn)["backup_resolver"] == [
        "https://cloudflare-dns.com/dns-query (1.1.1.1)", "https://cloudflare-dns.com/dns-query (1.0.0.1)",
    ]

    dns_resolver.BackupResolver([]).save(conn)
    assert _compile(conn)["backup_resolver"] == []


def test_the_version_changes_with_the_backup_resolver(conn):
    contract.create_household(conn)
    before = _compile(conn)["version"]

    dns_resolver.BackupResolver(["google"]).save(conn)

    assert _compile(conn)["version"] != before


def test_protections_follow_the_settings_with_the_exceptions_sorted(conn):
    contract.create_household(conn)
    dns_protections.ProtectionSettings(False, True, ["plex.direct", "home.arpa"]).save(conn)

    assert _compile(conn)["protections"] == {
        "aaaa_filter": False, "rebinding": True, "rebinding_allowed": ["home.arpa", "plex.direct"],
    }


def test_damaged_protection_settings_compile_to_protection_on_without_exceptions(conn):
    contract.create_household(conn)
    db.set_setting(conn, "dns_aaaa_filter", "maybe")
    db.set_setting(conn, "dns_rebinding_allowed", "not json")

    assert _compile(conn)["protections"] == {"aaaa_filter": True, "rebinding": True, "rebinding_allowed": []}


def test_the_version_changes_with_the_protections(conn):
    contract.create_household(conn)
    before = _compile(conn)["version"]
    dns_protections.ProtectionSettings(True, True, ["plex.direct"]).save(conn)

    assert _compile(conn)["version"] != before


def test_rules_put_quarantine_first_then_keep_their_source_order(conn):
    contract.create_household(conn)
    rules = _compile(conn)["rules"]

    shapes = [(rule["action"], next(iter(rule["match"]))) for rule in rules]
    assert shapes == [
        ("deny", "regex"),                                            # quarantine
        ("deny", "suffix"), ("deny", "suffix"),                       # bump, splice
        ("deny", "exact"), ("deny", "exact"), ("bypass", "exact"),    # YouTube
        ("nxdomain", "exact"), *[("deny", "suffix")] * 7,             # anti-DoH
        ("strip_https", "regex"),                                     # ECH strip
        ("bypass", "suffix"), ("bypass", "regex"), ("bypass", "suffix"), ("bypass", "suffix"), ("bypass", "suffix"),  # Always Allow
    ]


def test_one_compiler_counts_an_unchanged_category_once_across_compiles(conn):
    """The sync loop keeps one PolicyCompiler (DnsPolicySync.for_directory), so an unchanged category
    is counted once, not every cycle (internal #357)."""
    category = conn.execute(
        "INSERT INTO categories (name, is_global, created_at) VALUES ('Big', 1, ?)", (db.now_iso(),),
    ).lastrowid
    conn.execute(
        r"INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, 'big\.example', 'manual', ?)",
        (category, db.now_iso()),
    )
    conn.commit()
    compiler = dns_policy.PolicyCompiler(conn, contract.BLOCK_PAGE_IP)
    statements = []
    conn.set_trace_callback(statements.append)

    for _ in range(2):
        compiler.compile(contract.NOW)

    conn.set_trace_callback(None)
    assert len([s for s in statements if "COUNT(*)" in s and "category_domains" in s]) == 1


def test_the_version_is_the_sha256_of_the_body_and_ignores_generated_at(conn):
    contract.create_household(conn)
    first = _compile(conn, generated_at="2026-10-07T12:00:00Z")
    second = _compile(conn, generated_at="2026-10-07T13:00:00Z")

    body = {key: value for key, value in first.items() if key not in ("version", "generated_at")}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    assert first["version"] == hashlib.sha256(canonical).hexdigest() == second["version"]


def test_the_version_changes_with_the_rules_and_with_the_block_page_address(conn):
    contract.create_household(conn)
    before = _compile(conn)["version"]

    assert _compile(conn, block_page_ip=None)["version"] != before
    conn.execute(
        "INSERT INTO domains (pattern, mode, kind, is_global, created_at) VALUES (?, 'splice', 'generic', 0, ?)",
        (r"games\.example", db.now_iso()),
    )
    assert _compile(conn)["version"] != before


def test_the_compiler_refuses_a_block_page_address_that_is_not_ipv4_and_a_naive_clock(conn):
    with pytest.raises(ValueError):
        dns_policy.PolicyCompiler(conn, "box.lan")
    with pytest.raises(ValueError):
        dns_policy.PolicyCompiler(conn, None).compile(contract.NOW.replace(tzinfo=None))


def test_generated_at_defaults_to_now(conn):
    policy = dns_policy.PolicyCompiler(conn, None).compile(contract.NOW)
    assert policy["generated_at"].endswith("Z") and len(policy["generated_at"]) == 20


def test_the_writer_creates_policy_json_readable_by_everyone_and_leaves_no_temp_file(conn, tmp_path):
    policy = _compile(conn)

    assert dns_policy.PolicyFileWriter(str(tmp_path)).write(policy) is True

    assert _policy_file(tmp_path) == policy
    assert not (tmp_path / "policy.json.tmp").exists()
    if os.name == "posix":
        assert stat.S_IMODE(os.stat(tmp_path / "policy.json").st_mode) == 0o644


def test_an_unchanged_version_leaves_the_file_bytes_and_mtime_alone(conn, tmp_path):
    writer = dns_policy.PolicyFileWriter(str(tmp_path))
    writer.write(_compile(conn, generated_at="2026-10-07T12:00:00Z"))
    path = tmp_path / "policy.json"
    before = (path.read_bytes(), os.stat(path).st_mtime_ns)

    assert writer.write(_compile(conn, generated_at="2026-10-07T12:05:00Z")) is False

    assert (path.read_bytes(), os.stat(path).st_mtime_ns) == before
    assert _policy_file(tmp_path)["generated_at"] == "2026-10-07T12:00:00Z"


def test_an_unreadable_policy_file_is_replaced(conn, tmp_path):
    (tmp_path / "policy.json").write_text("{not json", encoding="utf-8")

    assert dns_policy.PolicyFileWriter(str(tmp_path)).write(_compile(conn)) is True
    assert _policy_file(tmp_path)["schema"] == 1


def test_a_cycle_writes_the_file_then_records_its_version_and_an_unchanged_cycle_writes_nothing(conn, tmp_path):
    contract.create_household(conn)
    sync = _sync(conn, tmp_path, contract.BLOCK_PAGE_IP)

    assert sync.run_once(contract.NOW) is True
    version = _policy_file(tmp_path)["version"]
    assert db.get_setting(conn, dns_layout.POLICY_VERSION_SETTING) == version

    assert sync.run_once(contract.NOW) is False
    assert db.get_setting(conn, dns_layout.POLICY_VERSION_SETTING) == version


def test_a_missing_version_setting_is_restored_even_when_the_file_is_current(conn, tmp_path):
    sync = _sync(conn, tmp_path, None)
    sync.run_once(contract.NOW)
    conn.execute("DELETE FROM settings WHERE key = ?", (dns_layout.POLICY_VERSION_SETTING,))

    assert sync.run_once(contract.NOW) is False
    assert db.get_setting(conn, dns_layout.POLICY_VERSION_SETTING) == _policy_file(tmp_path)["version"]


def test_run_loop_writes_the_policy_from_its_own_thread_and_records_the_version(conn, tmp_path, wait_until):
    threads = []
    task = dns_policy.run_loop(0.05, str(tmp_path), None, on_success=lambda: threads.append(threading.current_thread().name))
    try:
        assert wait_until(lambda: db.get_setting(conn, dns_layout.POLICY_VERSION_SETTING) is not None)
    finally:
        task.stop()

    assert db.get_setting(conn, dns_layout.POLICY_VERSION_SETTING) == _policy_file(tmp_path)["version"]
    assert set(threads) == {"dns-policy-sync"}


def test_run_loop_reports_a_failed_cycle_and_keeps_trying(conn, tmp_path, wait_until):
    errors = []
    task = dns_policy.run_loop(0.02, str(tmp_path / "missing"), None, on_error=errors.append)
    try:
        assert wait_until(lambda: len(errors) >= 2)
    finally:
        task.stop()

    assert all(isinstance(error, OSError) for error in errors)


def test_quarantine_is_in_the_policy_only_with_a_box_address(conn):
    """With no box address the firewall opens nothing for a quarantined device, so there is no rule."""
    contract.create_household(conn)

    assert _compile(conn)["rules"][0]["clients"] == ["192.168.1.50"]
    assert not [
        rule for rule in _compile(conn, block_page_ip=None)["rules"]
        if rule["action"] == "deny" and rule["match"] == {"regex": "(?i)^.*$"}
    ]


def _run_main(monkeypatch, *flags):
    """controller/main.py main() with ControlLoop replaced; returns its options as a dict."""
    import main as controller_main

    captured = {}

    class FakeLoop:
        def __init__(self, options, provider, health_conn, policy_conn):
            captured.update(vars(options))
            health_conn.close()

        def run(self):
            pass

    monkeypatch.setattr(controller_main, "ControlLoop", FakeLoop)
    assert controller_main.main([
        f"--db-path={db.DB_PATH}", "--gateway-ip=192.0.2.1", "--gateway-mac=aa:bb:cc:dd:ee:01", *flags,
    ]) == 0
    return captured


def test_main_starts_the_policy_writer_with_the_database_alone(conn, monkeypatch):
    run_kwargs = _run_main(monkeypatch, "--dns-dir=/somewhere/dns")
    assert (run_kwargs["dns_policy_interval"], run_kwargs["dns_dir"]) == (10.0, "/somewhere/dns")


def test_main_with_no_dns_policy_sync_skips_the_writer(conn, monkeypatch):
    assert _run_main(monkeypatch, "--no-dns-policy-sync")["dns_policy_interval"] is None


def test_with_an_exporter_each_named_category_has_its_set_written_first_with_the_version_named(conn, tmp_path):
    contract.create_household(conn)

    policy = dns_policy.PolicyCompiler(
        conn, contract.BLOCK_PAGE_IP, sets=dns_sets.CategorySetExporter(str(tmp_path))
    ).compile(contract.NOW)

    for category in policy["categories"]:
        path = tmp_path / "sets" / f"category-{category['id']}.hset"
        assert hashed_set.SetFileHeader(str(path)).version() == category["version"]
    assert policy["categories"] == _compile(conn)["categories"]


def test_a_cycle_deletes_the_set_of_a_category_the_policy_stops_naming(conn, tmp_path):
    contract.create_household(conn)
    sync = dns_policy.DnsPolicySync.for_directory(conn, str(tmp_path), contract.BLOCK_PAGE_IP)
    sync.run_once(contract.NOW)
    social = conn.execute("SELECT id FROM categories WHERE name = 'Social'").fetchone()["id"]
    assert (tmp_path / "sets" / f"category-{social}.hset").exists()

    conn.execute("DELETE FROM category_users WHERE category_id = ?", (social,))
    sync.run_once(contract.NOW)

    assert not (tmp_path / "sets" / f"category-{social}.hset").exists()
    assert [category["name"] for category in _policy_file(tmp_path)["categories"]] == ["Big", "Relay"]


def test_run_loop_writes_the_category_sets_the_policy_names(conn, tmp_path, wait_until):
    contract.create_household(conn)
    task = dns_policy.run_loop(0.05, str(tmp_path), None)
    try:
        assert wait_until(lambda: (tmp_path / "policy.json").exists())
    finally:
        task.stop()

    written = sorted(path.name for path in (tmp_path / "sets").iterdir())
    assert written == [f"category-{category['id']}.hset" for category in _policy_file(tmp_path)["categories"]]


def test_a_cycle_counts_each_category_once_and_the_next_cycle_counts_none_that_did_not_change(conn, tmp_path):
    contract.create_household(conn)
    sync = dns_policy.DnsPolicySync.for_directory(conn, str(tmp_path), contract.BLOCK_PAGE_IP)
    statements = []
    conn.set_trace_callback(statements.append)

    sync.run_once(contract.NOW)
    first = [s for s in statements if "COUNT(*)" in s and "category_domains" in s]
    statements.clear()
    sync.run_once(contract.NOW)
    second = [s for s in statements if "COUNT(*)" in s and "category_domains" in s]

    assert len(first) == conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0]
    assert second == []


def test_with_the_files_a_list_is_named_only_when_both_files_carry_one_version(conn, tmp_path):
    contract.create_household(conn)
    files = FilterListFiles(str(tmp_path))

    def named():
        compiler = dns_policy.PolicyCompiler(conn, contract.BLOCK_PAGE_IP, filter_lists=files)
        return compiler.compile(contract.NOW)["filter_lists"]

    assert named() == []

    files.write(contract.FILTER_LIST_ID, 77, [], [])
    assert named() == [{"id": contract.FILTER_LIST_ID, "name": "Household ads", "version": 77, "own": True}]

    (tmp_path / "sets" / f"filterlist-{contract.FILTER_LIST_ID}.rules").write_text(
        f"# optigate filter list rules v1 id={contract.FILTER_LIST_ID} version=78\n", encoding="utf-8")
    assert named() == []


def test_a_sync_for_a_directory_names_a_list_only_once_its_files_are_there(conn, tmp_path):
    contract.create_household(conn)
    sync = dns_policy.DnsPolicySync.for_directory(conn, str(tmp_path), contract.BLOCK_PAGE_IP)

    sync.run_once(contract.NOW)
    assert _policy_file(tmp_path)["filter_lists"] == []

    FilterListFiles(str(tmp_path)).write(contract.FILTER_LIST_ID, 77, [], [])
    sync.run_once(contract.NOW)
    assert _policy_file(tmp_path)["filter_lists"] == [
        {"id": contract.FILTER_LIST_ID, "name": "Household ads", "version": 77, "own": True},
    ]


def test_without_the_files_a_list_is_named_by_its_database_version_unless_never_compiled_or_off(conn):
    contract.create_household(conn)
    conn.execute(
        "INSERT INTO filter_lists (name, url, created_at) VALUES ('Never compiled', 'https://lists.example/n.txt', ?)",
        (contract.GENERATED_AT,))

    assert [entry["name"] for entry in _compile(conn)["filter_lists"]] == ["Household ads", "Shared list"]

    conn.execute("UPDATE filter_lists SET enabled = 0")
    assert _compile(conn)["filter_lists"] == []


def test_run_loop_names_the_lists_compiled_into_its_directory(conn, tmp_path, wait_until):
    contract.create_household(conn)
    contract.write_filter_list_files(str(tmp_path))

    task = dns_policy.run_loop(0.05, str(tmp_path), None)
    try:
        assert wait_until(lambda: (tmp_path / "policy.json").exists())
    finally:
        task.stop()

    assert _policy_file(tmp_path)["filter_lists"] == [
        {"id": contract.FILTER_LIST_ID, "name": "Household ads", "version": contract.FILTER_LIST_VERSION, "own": True},
        {"id": contract.SHARED_LIST_ID, "name": "Shared list", "version": contract.SHARED_LIST_VERSION, "own": False},
    ]


def test_safesearch_follows_the_household_switch_and_each_persons_choice(conn):
    contract.create_household(conn)  # Alex Always on (.10, .20); Sam (.30) inherits; the TV (.40) has no person
    conn.execute("UPDATE users SET safesearch = 'off' WHERE username = 'sam'")
    db.set_setting(conn, "safesearch_enabled", "1")

    safesearch = _compile(conn)["safesearch"]

    assert (safesearch["default"], safesearch["on"], safesearch["off"]) == (
        True, ["192.168.1.10", "192.168.1.20"], ["192.168.1.30"])


def test_safesearch_rewrites_cover_the_chosen_engines_even_with_the_switch_off(conn):
    contract.create_household(conn)
    db.set_setting(conn, safesearch_table.ENGINES_SETTING, "bing,youtube")

    safesearch = _compile(conn)["safesearch"]

    assert safesearch["default"] is False
    assert [rewrite["engine"] for rewrite in safesearch["rewrites"]] == ["youtube", "bing"]
    assert safesearch["rewrites"][1] == {
        "engine": "bing", "hosts": ["edgeservices.bing.com", "www.bing.com"], "cname": "strict.bing.com"}


def test_no_chosen_engine_leaves_no_rewrite(conn):
    contract.create_household(conn)
    db.set_setting(conn, safesearch_table.ENGINES_SETTING, "")

    assert _compile(conn)["safesearch"]["rewrites"] == []


def test_an_address_two_peoples_devices_share_is_on_when_either_has_it_on(conn):
    contract.create_household(conn)
    created = "2026-10-01T00:00:00Z"
    sam = conn.execute("SELECT id FROM users WHERE username = 'sam'").fetchone()["id"]
    conn.execute("UPDATE users SET safesearch = 'off' WHERE id = ?", (sam,))
    device = conn.execute(
        "INSERT INTO devices (mac_address, user_id, is_authenticated, created_at) VALUES ('aa:bb:cc:dd:ee:51', ?, 1, ?)",
        (sam, created)).lastrowid
    conn.execute(
        "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, active) "
        "VALUES (?, 'aa:bb:cc:dd:ee:51', '192.168.1.10', ?, ?, 'active_scan', 1)", (device, created, created))

    safesearch = _compile(conn)["safesearch"]

    assert "192.168.1.10" in safesearch["on"]
    assert safesearch["off"] == ["192.168.1.30"]


def test_local_names_start_with_optigates_hostname_then_follow_name_order(conn):
    contract.create_household(conn)

    assert _compile(conn)["local_names"] == [
        {"name": "optigate.home", "a": "192.168.1.200"},
        {"name": "*.lab.home", "cname": "nas.home"},
        {"name": "files.example.com", "a": "192.168.1.70"},
        {"name": "nas.home", "a": "192.168.1.60"},
        {"name": "printer.home", "a": "192.168.1.50"},
    ]


def test_without_a_block_page_address_optigates_hostname_is_not_answered(conn):
    contract.create_household(conn)

    names = [entry["name"] for entry in _compile(conn, block_page_ip=None)["local_names"]]
    assert names == ["*.lab.home", "files.example.com", "nas.home", "printer.home"]


def test_the_hostname_follows_the_prefix_and_wins_over_a_row_with_its_name(conn):
    db.set_setting(conn, "optigate_hostname_prefix", "gate")
    conn.execute("INSERT INTO dns_local_names (name, answer, created_at) VALUES ('gate.home', '192.168.1.9', ?)",
                 (db.now_iso(),))

    assert _compile(conn)["local_names"] == [{"name": "gate.home", "a": "192.168.1.200"}]


def test_a_row_that_is_not_a_valid_local_name_is_left_out(conn):
    for name, answer in (("Printer.home", "192.168.1.50"), ("v6.home", "fd00::1"), ("ok.home", "192.168.1.51")):
        conn.execute("INSERT INTO dns_local_names (name, answer, created_at) VALUES (?, ?, ?)",
                     (name, answer, db.now_iso()))

    assert _compile(conn, block_page_ip=None)["local_names"] == [{"name": "ok.home", "a": "192.168.1.51"}]


def test_an_unchanged_file_is_not_parsed_again_on_every_cycle(conn, tmp_path, monkeypatch):
    writer = dns_policy.PolicyFileWriter(str(tmp_path))
    policy = _compile(conn)
    writer.write(policy)
    writer.write(policy)
    parses = []
    load = dns_policy.json.load

    def counted(file):
        parses.append(file)
        return load(file)

    monkeypatch.setattr(dns_policy.json, "load", counted)

    assert writer.write(policy) is False
    assert parses == []


def test_a_policy_file_changed_or_removed_by_something_else_is_written_again(conn, tmp_path):
    writer = dns_policy.PolicyFileWriter(str(tmp_path))
    policy = _compile(conn)
    writer.write(policy)
    writer.write(policy)
    path = tmp_path / "policy.json"

    path.write_text('{"version": "someone else"}', encoding="utf-8")
    assert writer.write(policy) is True
    assert _policy_file(tmp_path) == policy

    path.unlink()
    assert writer.write(policy) is True
    assert _policy_file(tmp_path) == policy


def test_each_list_says_whether_it_is_the_households_own_with_the_scope_and_client_refs(conn):
    contract.create_household(conn)
    db.set_setting(conn, REWRITE_SCOPE_SETTING, "all")

    policy = _compile(conn)

    assert [(entry["name"], entry["own"]) for entry in policy["filter_lists"]] == [
        ("Household ads", True), ("Shared list", False)]
    assert policy["rewrite_scope"] == "all"
    assert policy["client_refs"]["person:1"] == ["192.168.1.10", "192.168.1.20"]
    assert policy["client_refs"]["group:1"] == ["192.168.1.40"]
    assert list(policy).index("rewrite_scope") == list(policy).index("filter_lists") + 1


def test_a_changed_scope_or_a_moved_device_is_a_new_policy_without_a_list_compile(conn):
    contract.create_household(conn)
    first = _compile(conn)

    db.set_setting(conn, REWRITE_SCOPE_SETTING, "all")
    second = _compile(conn)
    conn.execute("UPDATE device_bindings SET ipv4_address = '192.168.1.31' WHERE ipv4_address = '192.168.1.30'")
    third = _compile(conn)

    assert len({first["version"], second["version"], third["version"]}) == 3
    assert third["client_refs"]["person:2"] == ["192.168.1.31"]
    assert first["filter_lists"] == third["filter_lists"]

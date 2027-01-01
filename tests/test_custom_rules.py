"""common/filter_lists.CustomRulesList: the household's own rules, the built-in filter list without an address."""
from __future__ import annotations

import db
import dns_policy
import filter_lists_sync
from dns_contract import build_fixture as contract
from filter_lists import CUSTOM_RULES_NAME, CustomRulesList, FilterListFiles

NOW = "2026-11-21T12:00:00Z"


def _custom_rows(conn):
    return [tuple(row) for row in conn.execute(
        "SELECT name, url, rules_text, enabled, builtin FROM filter_lists WHERE builtin = 1 AND url IS NULL")]


def test_ensure_adds_the_list_once_empty_and_turned_on(conn):
    first = CustomRulesList(conn).ensure(NOW)
    second = CustomRulesList(conn).ensure(NOW)

    assert first == second == CustomRulesList(conn).id()
    assert _custom_rows(conn) == [(CUSTOM_RULES_NAME, None, "", 1, 1)]


def test_ensure_finds_the_list_whatever_it_is_called(conn):
    list_id = CustomRulesList(conn).ensure(NOW)
    conn.execute("UPDATE filter_lists SET name = 'Our rules', rules_text = '||mine.example^' WHERE id = ?", (list_id,))

    assert CustomRulesList(conn).ensure(NOW) == list_id
    assert _custom_rows(conn) == [("Our rules", None, "||mine.example^", 1, 1)]


def test_ensure_takes_the_next_free_name_when_an_added_list_has_it(conn):
    for name in (CUSTOM_RULES_NAME, f"{CUSTOM_RULES_NAME} (2)"):
        conn.execute("INSERT INTO filter_lists (name, rules_text, created_at) VALUES (?, '', ?)", (name, NOW))

    CustomRulesList(conn).ensure(NOW)

    assert _custom_rows(conn) == [(f"{CUSTOM_RULES_NAME} (3)", None, "", 1, 1)]


def test_the_controller_compiles_the_empty_list_as_the_households_own(conn, tmp_path):
    list_id = CustomRulesList(conn).ensure(NOW)
    files = FilterListFiles(str(tmp_path))

    filter_lists_sync.FilterListSync(conn, files, lambda url: "").run_once()
    row = conn.execute("SELECT rule_count, last_error FROM filter_lists WHERE id = ?", (list_id,)).fetchone()
    named = dns_policy.PolicyCompiler(conn, contract.BLOCK_PAGE_IP, filter_lists=files).compile(contract.NOW)

    assert tuple(row) == (0, None)
    assert [(item["id"], item["own"]) for item in named["filter_lists"]] == [(list_id, True)]
    assert db.get_setting(conn, "filter_lists_run_now_requested_at") is None

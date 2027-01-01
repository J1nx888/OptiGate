"""The filter lists API (docs/features/filter-lists.md)."""
from __future__ import annotations

import json

import pytest

import db
import seed_defaults
from filter_lists import REWRITE_SCOPE_SETTING, RUN_NOW_SETTING

ADD = {"name": "Extra ads", "url": "https://lists.example/ads.txt", "allowlist": False}


def _q(sql, params=()):
    conn = db.get_conn()
    try:
        return [tuple(row) for row in conn.execute(sql, params)]
    finally:
        conn.close()


def _seed():
    conn = db.get_conn()
    try:
        db.init_db(conn)
        seed_defaults.seed(conn)
    finally:
        conn.close()


def _run_now_requested():
    conn = db.get_conn()
    try:
        return db.get_setting(conn, RUN_NOW_SETTING)
    finally:
        conn.close()


def _err(resp, status=400):
    assert resp.status_code == status, resp.get_json()
    return resp.get_json()["error"]


def test_the_seven_built_in_lists_are_listed_turned_on_in_name_order_whatever_the_capitals(signed_in):
    _seed()

    body = signed_in.get("/api/v1/filter-lists").get_json()

    assert [(item["name"], item["builtin"], item["enabled"], item["local"]) for item in body["items"]] == [
        ("AdGuard DNS filter", True, True, False),
        ("Custom rules", True, True, True),
        ("uBO - Badware", True, True, False),
        ("uBO - filters", True, True, False),
        ("uBO - Privacy", True, True, False),
        ("uBO - Resource abuse", True, True, False),
        ("uBO - Unbreak (exceptions)", True, True, False),
    ]
    assert body["update_requested_at"] is None


def test_added_lists_follow_the_built_in_ones_and_an_accented_capital_sorts_with_its_letter(signed_in):
    for index, name in enumerate(("zebra ads", "Élite ads", "extra ads")):
        assert signed_in.post("/api/v1/filter-lists", json={**ADD, "name": name, "url": f"https://lists.example/{index}.txt"}).status_code == 201

    names = [item["name"] for item in signed_in.get("/api/v1/filter-lists").get_json()["items"]]

    assert names == ["extra ads", "Élite ads", "zebra ads"]


def test_adding_a_list_stores_it_and_asks_the_controller_for_an_update(signed_in):
    resp = signed_in.post("/api/v1/filter-lists", json=ADD)

    assert resp.status_code == 201, resp.get_json()
    assert resp.get_json()["notice"]["code"] == "filter_lists.add.done"
    assert _q("SELECT name, url, rules_text, enabled, allowlist, builtin FROM filter_lists") == [
        ("Extra ads", "https://lists.example/ads.txt", None, 1, 0, 0),
    ]
    assert _run_now_requested() is not None


@pytest.mark.parametrize("url, code", [
    ("http://192.168.1.1/list.txt", "categories.url.private"),
    ("http://localhost/list.txt", "categories.url.private"),
    ("not a url", "categories.url.invalid"),
])
def test_a_list_address_must_be_a_public_web_address(signed_in, url, code):
    error = _err(signed_in.post("/api/v1/filter-lists", json={**ADD, "url": url}))

    assert (error["code"], error["field"]) == (code, "url")
    assert _q("SELECT COUNT(*) FROM filter_lists") == [(0,)]


def test_names_and_addresses_are_unique_and_names_are_bounded(signed_in):
    assert signed_in.post("/api/v1/filter-lists", json=ADD).status_code == 201

    same_name = {**ADD, "url": "https://lists.example/other.txt"}
    assert _err(signed_in.post("/api/v1/filter-lists", json=same_name), 409)["code"] == "filter_lists.add.duplicate"
    same_url = {**ADD, "name": "Other"}
    assert _err(signed_in.post("/api/v1/filter-lists", json=same_url), 409)["code"] == "filter_lists.add.duplicate"
    error = _err(signed_in.post("/api/v1/filter-lists", json={**ADD, "name": "x" * 101}))
    assert (error["code"], error["field"]) == ("validation.too_long", "name")


def test_a_list_is_turned_off_and_on(signed_in):
    signed_in.post("/api/v1/filter-lists", json=ADD)
    list_id = _q("SELECT id FROM filter_lists")[0][0]

    off = signed_in.patch(f"/api/v1/filter-lists/{list_id}", json={"enabled": False})
    assert (off.status_code, off.get_json()["notice"]["code"]) == (200, "filter_lists.disabled")
    assert _q("SELECT enabled FROM filter_lists") == [(0,)]

    on = signed_in.patch(f"/api/v1/filter-lists/{list_id}", json={"enabled": True})
    assert on.get_json()["notice"]["code"] == "filter_lists.enabled"
    assert _q("SELECT enabled FROM filter_lists") == [(1,)]


def _clear_run_now():
    conn = db.get_conn()
    try:
        conn.execute("DELETE FROM settings WHERE key = ?", (RUN_NOW_SETTING,))
        conn.commit()
    finally:
        conn.close()


def test_turning_a_list_off_or_removing_it_asks_the_controller_for_an_update(signed_in):
    signed_in.post("/api/v1/filter-lists", json=ADD)
    list_id = _q("SELECT id FROM filter_lists")[0][0]

    _clear_run_now()
    signed_in.patch(f"/api/v1/filter-lists/{list_id}", json={"enabled": False})
    assert _run_now_requested() is not None

    _clear_run_now()
    signed_in.delete(f"/api/v1/filter-lists/{list_id}")
    assert _run_now_requested() is not None


def test_a_built_in_list_cannot_be_removed_and_an_added_one_can(signed_in):
    _seed()
    builtin = _q("SELECT id FROM filter_lists WHERE name = 'AdGuard DNS filter'")[0][0]
    custom = _q("SELECT id FROM filter_lists WHERE name = 'Custom rules'")[0][0]
    signed_in.post("/api/v1/filter-lists", json=ADD)
    added = _q("SELECT id FROM filter_lists WHERE name = 'Extra ads'")[0][0]

    assert _err(signed_in.delete(f"/api/v1/filter-lists/{builtin}"))["code"] == "filter_lists.delete.builtin"
    assert _err(signed_in.delete(f"/api/v1/filter-lists/{custom}"))["code"] == "filter_lists.delete.builtin"
    assert signed_in.delete(f"/api/v1/filter-lists/{added}").get_json()["notice"]["code"] == "filter_lists.delete.done"
    assert _q("SELECT COUNT(*) FROM filter_lists") == [(7,)]


def test_a_list_that_no_longer_exists_is_a_404(signed_in):
    assert _err(signed_in.patch("/api/v1/filter-lists/999", json={"enabled": True}), 404)["code"] == "filter_lists.not_found"
    assert _err(signed_in.delete("/api/v1/filter-lists/999"), 404)["code"] == "filter_lists.not_found"


def test_update_now_records_the_request(signed_in):
    resp = signed_in.post("/api/v1/filter-lists/update")

    assert resp.get_json()["notice"]["code"] == "filter_lists.update.requested"
    assert _run_now_requested() is not None


def test_the_list_shows_counts_errors_and_the_last_update(signed_in):
    signed_in.post("/api/v1/filter-lists", json=ADD)
    conn = db.get_conn()
    try:
        conn.execute(
            "UPDATE filter_lists SET rule_count = 120, skipped_count = 3, last_synced_at = '2026-10-07T12:00:00Z', "
            "last_error = 'HTTP 503 fetching https://lists.example/ads.txt', skipped_by = ?, excluded_count = 4",
            ('{"cosmetic": 2, "url_path": 1}',),
        )
    finally:
        conn.close()

    [item] = signed_in.get("/api/v1/filter-lists").get_json()["items"]

    keys = ("rule_count", "skipped_count", "skipped_by", "excluded_count", "last_synced_at", "last_error", "builtin", "local")
    assert {key: item[key] for key in keys} == {
        "rule_count": 120, "skipped_count": 3, "skipped_by": {"cosmetic": 2, "url_path": 1}, "excluded_count": 4,
        "last_synced_at": "2026-10-07T12:00:00Z", "last_error": "HTTP 503 fetching https://lists.example/ads.txt",
        "builtin": False, "local": False,
    }


def test_turning_a_list_on_or_off_needs_the_enabled_flag(signed_in):
    signed_in.post("/api/v1/filter-lists", json=ADD)
    list_id = _q("SELECT id FROM filter_lists")[0][0]

    error = _err(signed_in.patch(f"/api/v1/filter-lists/{list_id}", json={}))

    assert (error["code"], error["field"]) == ("validation.required", "enabled")
    assert _q("SELECT enabled FROM filter_lists") == [(1,)]


def test_a_damaged_skip_count_reads_as_no_skips(signed_in):
    signed_in.post("/api/v1/filter-lists", json=ADD)
    conn = db.get_conn()
    try:
        conn.execute("UPDATE filter_lists SET skipped_by = 'not json'")
    finally:
        conn.close()

    [item] = signed_in.get("/api/v1/filter-lists").get_json()["items"]

    assert (item["skipped_by"], item["excluded_count"]) == ({}, 0)


def test_the_list_view_carries_the_rewrite_scope(signed_in):
    assert signed_in.get("/api/v1/filter-lists").get_json()["rewrite_scope"] == "own"


@pytest.mark.parametrize("scope, status", [("all", 200), ("own", 200), ("every", 400)])
def test_setting_the_rewrite_scope(signed_in, scope, status):
    response = signed_in.put("/api/v1/filter-lists/rewrite-scope", json={"scope": scope})

    assert response.status_code == status
    stored = _q("SELECT value FROM settings WHERE key = ?", (REWRITE_SCOPE_SETTING,))
    if status == 200:
        assert stored == [(scope,)]
        assert signed_in.get("/api/v1/filter-lists").get_json()["rewrite_scope"] == scope
    else:
        assert (_err(response)["field"], stored) == ("scope", [])


# ------------------------------------------------- the Custom rules editor

CHECKED = "\n".join([
    "||mine.example^",
    "||kid.example^$client=Nobody",
    "example.com##.ad",
    "!#include more.txt",
    "!#if false",
    "||left-out.example^",
    "!#endif",
])


def _local(name="Notes", rules_text="", allowlist=0):
    conn = db.get_conn()
    try:
        return conn.execute(
            "INSERT INTO filter_lists (name, rules_text, allowlist, created_at) VALUES (?, ?, ?, ?)",
            (name, rules_text, allowlist, db.now_iso()),
        ).lastrowid
    finally:
        conn.close()


def _custom_id():
    return _q("SELECT id FROM filter_lists WHERE builtin = 1 AND url IS NULL")[0][0]


def test_the_rules_view_lists_every_list_without_an_address_custom_rules_first(signed_in):
    _seed()
    _local("Another list", "||x.example^", allowlist=1)

    body = signed_in.get("/api/v1/filter-lists/rules").get_json()

    assert [(item["name"], item["builtin"], item["enabled"], item["allowlist"], item["rules_text"])
            for item in body["items"]] == [
        ("Custom rules", True, True, False, ""),
        ("Another list", False, True, True, "||x.example^"),
    ]
    assert (body["max_kib"], body["max_lines"]) == (2048, 50_000)


def _rule_counts(client) -> dict:
    return {item["name"]: item["rules"] for item in client.get("/api/v1/filter-lists/rules").get_json()["items"]}


def test_the_rules_view_counts_the_rules_before_the_controller_has_and_of_a_list_turned_off(signed_in):
    _seed()
    off = _local("Turned off", CHECKED + "\n||second.example^")
    signed_in.patch(f"/api/v1/filter-lists/{off}", json={"enabled": False})
    signed_in.put(f"/api/v1/filter-lists/{_custom_id()}/rules", json={"rules_text": "||a.example^"})

    assert _rule_counts(signed_in) == {"Custom rules": 1, "Turned off": 2}


def test_the_rules_view_reads_a_text_once_until_the_client_names_change(signed_in, monkeypatch):
    from services.filter_lists import LocalRules

    texts = []
    check = LocalRules.check

    def counted(self, text, allowlist=False):
        texts.append(text)
        return check(self, text, allowlist)

    monkeypatch.setattr(LocalRules, "check", counted)
    rule = "||kid.example^$client='A tablet named only here'"
    _local("Notes", rule)

    assert [_rule_counts(signed_in) for _load in range(3)] == [{"Notes": 0}] * 3
    assert texts == [rule]

    conn = db.get_conn()
    try:
        conn.execute("INSERT INTO devices (mac_address, label, created_at) VALUES (?, ?, ?)",
                     ("aa:bb:cc:dd:ee:01", "A tablet named only here", db.now_iso()))
    finally:
        conn.close()

    assert _rule_counts(signed_in) == {"Notes": 1}


def test_only_the_checks_used_last_are_kept(conn):
    from client_refs import ClientDirectory
    from services.filter_lists import KeptChecks

    checks = KeptChecks(kept=2)
    nobody = ClientDirectory({}, {}, {})
    first = checks.check(nobody, "||a.example^", False)
    checks.check(nobody, "||b.example^", False)
    assert checks.check(nobody, "||a.example^", False) is first

    checks.check(nobody, "||c.example^", False)
    assert checks.check(nobody, "||a.example^", False) is first


def test_a_check_lists_each_line_the_lists_cannot_apply_as_the_controller_reads_it(signed_in):
    body = signed_in.post("/api/v1/filter-lists/rules/check", json={"rules_text": CHECKED}).get_json()

    assert (body["rules"], body["skipped"], body["excluded"]) == (1, 3, 1)
    assert body["skipped_by"] == {"cosmetic": 1, "include_local": 1, "unknown_client": 1}
    assert [(line["number"], line["reason"]) for line in body["diagnostics"]] == [
        (2, "unknown_client"), (3, "cosmetic"), (4, "include_local"), (6, "excluded")]
    assert body["diagnostics_total"] == 4
    assert _run_now_requested() is None


def test_a_check_matches_the_compiled_row(signed_in, tmp_path):
    import filter_lists_sync
    from filter_lists import FilterListFiles

    _seed()
    custom = _custom_id()
    check = signed_in.put(f"/api/v1/filter-lists/{custom}/rules", json={"rules_text": CHECKED}).get_json()["check"]
    conn = db.get_conn()
    try:
        filter_lists_sync.FilterListSync(conn, FilterListFiles(str(tmp_path)), lambda url: "").run_once()
    finally:
        conn.close()

    [(rules, skipped_by, excluded)] = _q(
        "SELECT rule_count, skipped_by, excluded_count FROM filter_lists WHERE id = ?", (custom,))
    assert (rules, json.loads(skipped_by), excluded) == (check["rules"], check["skipped_by"], check["excluded"])


def test_a_check_of_an_allowlist_reads_rules_as_exceptions(signed_in, tmp_path):
    list_id = _local("Allowed", allowlist=1)

    body = signed_in.post("/api/v1/filter-lists/rules/check",
                          json={"rules_text": "||ok.example^", "list_id": list_id}).get_json()
    plain = signed_in.post("/api/v1/filter-lists/rules/check", json={"rules_text": "@@||ok.example^"}).get_json()

    assert body == plain


def test_a_check_shows_the_first_thousand_lines_and_the_total(signed_in):
    text = "\n".join(f"example{n}.com##.ad" for n in range(1500))

    body = signed_in.post("/api/v1/filter-lists/rules/check", json={"rules_text": text}).get_json()

    assert (len(body["diagnostics"]), body["diagnostics_total"], body["skipped"]) == (1000, 1500, 1500)


def test_save_stores_the_text_asks_for_an_update_and_answers_its_check(signed_in):
    _seed()
    custom = _custom_id()
    text = "\n||mine.example^\n"

    body = signed_in.put(f"/api/v1/filter-lists/{custom}/rules", json={"rules_text": text}).get_json()

    assert body["notice"]["code"] == "filter_lists.rules.saved"
    assert body["notice"]["params"] == {"name": "Custom rules"}
    assert (body["check"]["rules"], body["check"]["lines"]) == (1, 2)
    assert _q("SELECT rules_text FROM filter_lists WHERE id = ?", (custom,)) == [(text,)]
    assert _run_now_requested() is not None


def test_save_refuses_a_list_with_an_address_and_an_unknown_list(signed_in):
    signed_in.post("/api/v1/filter-lists", json=ADD)
    fetched = _q("SELECT id FROM filter_lists WHERE name = 'Extra ads'")[0][0]

    refused = _err(signed_in.put(f"/api/v1/filter-lists/{fetched}/rules", json={"rules_text": "||x.example^"}), 409)
    missing = _err(signed_in.put("/api/v1/filter-lists/999/rules", json={"rules_text": "||x.example^"}), 404)

    assert (refused["code"], missing["code"]) == ("filter_lists.rules.not_local", "filter_lists.not_found")
    assert _q("SELECT rules_text FROM filter_lists WHERE id = ?", (fetched,)) == [(None,)]


@pytest.mark.parametrize(("text", "code"), [
    ("x" * (2048 * 1024 + 1), "filter_lists.rules.too_big"),
    ("a\n" * 50_001, "filter_lists.rules.too_many_lines"),
    ("||bad\ud800.example^", "filter_lists.rules.not_text"),
], ids=["too_big", "too_many_lines", "lone_surrogate"])
def test_the_bounds_are_refused_on_the_field(signed_in, text, code):
    list_id = _local()

    for resp in (signed_in.post("/api/v1/filter-lists/rules/check", json={"rules_text": text}),
                 signed_in.put(f"/api/v1/filter-lists/{list_id}/rules", json={"rules_text": text})):
        error = _err(resp)
        assert (error["code"], error["field"]) == (code, "rules_text")
    assert _q("SELECT rules_text FROM filter_lists WHERE id = ?", (list_id,)) == [("",)]


def test_a_request_without_rules_text_is_refused(signed_in):
    list_id = _local(rules_text="||kept.example^")

    for resp in (signed_in.post("/api/v1/filter-lists/rules/check", json={}),
                 signed_in.put(f"/api/v1/filter-lists/{list_id}/rules", json={"rules_text": None})):
        error = _err(resp)
        assert (error["code"], error["field"]) == ("validation.required", "rules_text")
    assert _q("SELECT rules_text FROM filter_lists WHERE id = ?", (list_id,)) == [("||kept.example^",)]


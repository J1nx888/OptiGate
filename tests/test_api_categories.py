"""The Categories API (the internal planning notes section 4)."""
from __future__ import annotations

import json

import pytest

import category_fetch
import db
import matching
from api_factories import make_device, make_schedule, make_user

NOBODY = {"is_global": False, "user_ids": [], "group_ids": [], "device_ids": []}
EVERYONE = {**NOBODY, "is_global": True}


def _q(sql, params=()):
    conn = db.get_conn()
    try:
        return [tuple(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()


def _exec(sql, params=()):
    conn = db.get_conn()
    try:
        conn.execute(sql, params)
    finally:
        conn.close()


def _err(resp, status=400):
    assert resp.status_code == status, resp.get_json()
    return resp.get_json()["error"]


def _add(signed_in, name, url=""):
    return signed_in.post("/api/v1/categories", json={"name": name, "subscription_url": url})


def _cat(signed_in, name="Gambling"):
    assert _add(signed_in, name).status_code == 201
    return _q("SELECT id FROM categories WHERE name = ?", (name,))[0][0]


def _domain(category_id, pattern, source="manual"):
    _exec("INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, ?, ?)",
          (category_id, pattern, source, db.now_iso()))


def _sync_returns(monkeypatch, result):
    def fake(conn, category, timeout=None):
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(category_fetch, "fetch_and_sync_category", fake)


# ---- subscription URL guard (SSRF) ----

@pytest.mark.parametrize("url", ["http://127.0.0.1/x", "http://10.0.0.5/list", "http://192.168.1.1/admin", "localhost/list",
                                 "http://foo.localhost/list", "http://169.254.169.254/latest", "http://224.0.0.1/",
                                 "http://127.1/x", "http://2130706433/x", "http://0x7f000001/x"])
def test_private_subscription_urls_are_refused(signed_in, url):
    error = _err(_add(signed_in, "Cat", url))
    assert error["code"] == "categories.url.private" and error["field"] == "subscription_url"
    assert _q("SELECT COUNT(*) FROM categories") == [(0,)]


@pytest.mark.parametrize("url", ["http://bad_host!/x", "http://[::1]/"])
def test_a_malformed_url_is_refused(signed_in, url):
    # An IPv6 literal fails the hostname check before the address check,
    # as it always has: refused either way.
    assert _err(_add(signed_in, "Cat", url))["code"] == "categories.url.invalid"


def test_a_public_url_is_accepted_and_gets_a_scheme(signed_in, monkeypatch):
    _sync_returns(monkeypatch, 42)
    notice = _add(signed_in, "Cat", "lists.example/gambling.txt").get_json()["notice"]
    assert notice["code"] == "categories.add.done_synced" and notice["params"] == {"name": "Cat", "count": 42}
    assert _q("SELECT subscription_url FROM categories") == [("https://lists.example/gambling.txt",)]


# ---- add ----

@pytest.mark.parametrize("result, code", [
    (category_fetch.CategoryFetchError("HTTP 404"), "categories.add.sync_failed"),
    (0, "categories.add.sync_empty"),
])
def test_first_sync_problems_still_add_but_say_so_in_red(signed_in, monkeypatch, result, code):
    _sync_returns(monkeypatch, result)
    resp = _add(signed_in, "Cat", "https://lists.example/x.txt")
    assert resp.status_code == 201
    notice = resp.get_json()["notice"]
    assert notice["code"] == code and notice["level"] == "error"
    if code == "categories.add.sync_failed":
        assert notice["params"]["detail"] == "HTTP 404"
    assert _q("SELECT name FROM categories") == [("Cat",)]


def test_manual_add_needs_a_name_and_a_unique_one(signed_in):
    assert _err(_add(signed_in, "  "))["code"] == "categories.add.required"
    notice = _add(signed_in, "Gambling").get_json()["notice"]
    assert notice == {"code": "categories.add.done", "text": "Added Gambling.", "params": {"name": "Gambling"},
                      "level": "success"}
    error = _err(_add(signed_in, "Gambling"), 409)
    assert error["code"] == "categories.add.duplicate" and error["field"] == "name"


# ---- list / lookup / csv ----

def test_list_counts_flags_and_catalog(signed_in):
    big = _cat(signed_in, "Big")
    _cat(signed_in, "Small")
    for i in range(3):
        _domain(big, rf"d{i}\.example", "subscription")
    _exec("UPDATE categories SET is_global = 1 WHERE id = ?", (big,))
    _exec("DELETE FROM category_catalog")  # the seeded catalog
    _exec("INSERT INTO category_catalog (slug, display_name, file_path, region, updated_at) VALUES "
          "('category-games', 'Gaming', 'data/category-games', NULL, 'x'), "
          "('cn', 'China', 'data/cn', 'cn', 'x')")
    body = signed_in.get("/api/v1/categories").get_json()
    assert [(c["name"], c["domain_count"], c["is_global"]) for c in body["items"]] == [("Big", 3, True),
                                                                                      ("Small", 0, False)]
    assert body["max_scoped"] == matching.MAX_SCOPED_CATEGORY_DOMAINS
    assert [c["slug"] for c in body["catalog"]] == ["category-games"] and body["show_region_specific"] is False
    assert body["catalog"][0]["url"].startswith("https://")
    _exec("INSERT OR REPLACE INTO settings (key, value) VALUES ('show_region_specific_categories', '1')")
    assert len(signed_in.get("/api/v1/categories").get_json()["catalog"]) == 2


def test_a_row_names_who_it_blocks_at_all_times_and_during_which_schedules(signed_in):
    ava, ben = make_user("ava", "Ava"), make_user("ben", "Ben")
    social = _cat(signed_in, "Social")
    _cat(signed_in, "Unused")
    _exec("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (social, ben))
    school = make_schedule("School", user_ids=[ava])
    bedtime = make_schedule("Bedtime", is_global=1, lockout_all=1)  # blocks everything, whatever is ticked
    for schedule in (school, bedtime):
        _exec("INSERT INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)", (schedule, social))

    row, unused = signed_in.get("/api/v1/categories").get_json()["items"]
    assert row["applies_to"] == {"is_global": False, "users": ["Ben"], "groups": [], "devices": []}
    assert row["schedules"] == [{"id": school, "name": "School", "applies_to": {
        "is_global": False, "users": ["Ava"], "groups": [], "devices": []}}]
    assert unused["schedules"] == [] and unused["applies_to"]["users"] == []


def test_lookup_names_matching_categories_and_overrides(signed_in):
    social = _cat(signed_in, "Social")
    other = _cat(signed_in, "Other")
    _domain(social, r"facebook\.com", "subscription")
    _domain(other, r"facebook\.com")
    _exec("INSERT INTO category_overrides (category_id, pattern, created_at) VALUES (?, ?, ?)",
          (other, r"facebook\.com", db.now_iso()))
    body = signed_in.get("/api/v1/categories/lookup?domain=m.facebook.com").get_json()
    assert body["domain"] == "m.facebook.com"
    assert [(r["category"]["name"], r["pattern_display"], r["overridden"]) for r in body["results"]] == [
        ("Other", "facebook.com", True), ("Social", "facebook.com", False)]
    assert signed_in.get("/api/v1/categories/lookup?domain=nothing.example").get_json()["results"] == []
    assert _err(signed_in.get("/api/v1/categories/lookup?domain=%20"))["code"] == "validation.required"


def test_lookup_takes_a_pasted_web_address_and_refuses_what_is_no_site(signed_in):
    _domain(_cat(signed_in, "Social"), r"social\.example")
    pasted = {"domain": "https://www.Social.example/a/page?ref=1"}

    body = signed_in.get("/api/v1/categories/lookup", query_string=pasted).get_json()

    assert body["domain"] == "www.social.example"
    assert [match["category"]["name"] for match in body["results"]] == ["Social"]
    assert _err(signed_in.get("/api/v1/categories/lookup?domain=social%20media"))["code"] == "kids.check.not_a_site"


def test_csv(signed_in):
    cat = _cat(signed_in, "=Sneaky")
    _domain(cat, r"a\.example")
    resp = signed_in.get("/api/v1/categories/export.csv")
    assert resp.headers["Content-Disposition"] == "attachment; filename=categories.csv"
    lines = resp.get_data(as_text=True).splitlines()
    assert lines == ["Name,Domain count,Blocked for,Subscription URL,Last synced", "'=Sneaky,1,No one yet,,"]


# ---- delete ----

def test_delete_and_bulk_delete_tombstone_the_names(signed_in):
    a, b, c = _cat(signed_in, "A"), _cat(signed_in, "B"), _cat(signed_in, "C")
    assert signed_in.delete(f"/api/v1/categories/{a}").get_json()["notice"]["code"] == "categories.delete.done"
    notice = signed_in.post("/api/v1/categories/bulk-delete", json={"ids": [b, c]}).get_json()["notice"]
    assert notice["code"] == "categories.bulk_delete.done" and notice["params"] == {"count": 2}
    again = signed_in.post("/api/v1/categories/bulk-delete", json={"ids": [b, c]}).get_json()["notice"]
    assert again["params"] == {"count": 0}  # deleted in another tab since the page was read
    assert _q("SELECT COUNT(*) FROM categories") == [(0,)]
    conn = db.get_conn()
    try:
        assert set(db.get_deleted_category_names(conn)) == {"A", "B", "C"}
    finally:
        conn.close()
    assert _err(signed_in.delete(f"/api/v1/categories/{a}"), 404)["code"] == "categories.not_found"
    assert _err(signed_in.post("/api/v1/categories/bulk-delete", json={"ids": []}))["code"] == "common.no_selection"


# ---- access and the size threshold ----

def test_access_is_a_whole_replace(signed_in):
    cat = _cat(signed_in)
    alex, tablet = make_user("kid1"), make_device("aa:bb:cc:dd:ee:01")
    signed_in.put(f"/api/v1/categories/{cat}/access", json={"access": {**NOBODY, "user_ids": [alex]}})
    resp = signed_in.put(f"/api/v1/categories/{cat}/access", json={"access": {**NOBODY, "device_ids": [tablet]}})
    assert resp.get_json()["notice"]["code"] == "categories.access.done"
    assert _q("SELECT COUNT(*) FROM category_users") == [(0,)]
    assert _q("SELECT device_id FROM category_devices") == [(tablet,)]
    body = signed_in.get(f"/api/v1/categories/{cat}").get_json()
    assert body["access"] == {**NOBODY, "device_ids": [tablet]} and body["over_threshold"] is False


def test_a_stale_selection_changes_nothing(signed_in):
    cat = _cat(signed_in)
    error = _err(signed_in.put(f"/api/v1/categories/{cat}/access",
                               json={"access": {**EVERYONE, "user_ids": [9999]}}), 409)
    assert error["code"] == "common.stale_selection"
    assert _q("SELECT is_global FROM categories") == [(0,)]


def test_a_category_over_5000_domains_can_be_blocked_for_one_person(signed_in):
    """The DNS App matches a category's hashed set per client, so any size
    can be scoped; above the threshold it only yields to Always Allow and
    shows no block page."""
    cat = _cat(signed_in)
    conn = db.get_conn()
    try:
        conn.executemany(
            "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
            [(cat, f"site{i}\\.example", db.now_iso()) for i in range(matching.MAX_SCOPED_CATEGORY_DOMAINS + 1)],
        )
        conn.commit()
    finally:
        conn.close()
    alex = make_user("kid1")
    assert signed_in.get(f"/api/v1/categories/{cat}").get_json()["over_threshold"] is True

    resp = signed_in.put(f"/api/v1/categories/{cat}/access", json={"access": {**NOBODY, "user_ids": [alex]}})

    assert resp.status_code == 200
    assert _q("SELECT category_id, user_id FROM category_users") == [(cat, alex)]


def test_bulk_access_scopes_categories_of_any_size(signed_in, monkeypatch):
    monkeypatch.setattr(matching, "MAX_SCOPED_CATEGORY_DOMAINS", 1)
    big, small = _cat(signed_in, "Big"), _cat(signed_in, "Small")
    _domain(big, r"a\.example")
    _domain(big, r"b\.example")
    alex = make_user("kid1")

    notice = signed_in.post("/api/v1/categories/bulk-access",
                            json={"ids": [big, small], "access": {**NOBODY, "user_ids": [alex]}}).get_json()["notice"]

    assert (notice["code"], notice["params"], notice["level"]) == ("categories.bulk_access.done", {"count": 2}, "success")
    assert notice.get("followup") is None
    assert sorted(_q("SELECT category_id FROM category_users")) == sorted([(big,), (small,)])


# ---- sync ----

def test_bulk_sync_names_empty_failed_and_manual_only(signed_in, monkeypatch):
    def fake(conn, category, timeout=None):
        if category["name"] == "Broken":
            raise category_fetch.CategoryFetchError("timed out")
        return {"Good": 10, "Empty": 0}[category["name"]]
    monkeypatch.setattr(category_fetch, "fetch_and_sync_category", fake)
    ids = []
    for name in ("Good", "Empty", "Broken"):
        _exec("INSERT INTO categories (name, subscription_url, created_at) VALUES (?, 'https://l.example/x', ?)",
              (name, db.now_iso()))
        ids.append(_q("SELECT id FROM categories WHERE name = ?", (name,))[0][0])
    ids.append(_cat(signed_in, "Manual"))
    notice = signed_in.post("/api/v1/categories/bulk-sync", json={"ids": ids}).get_json()["notice"]
    assert notice["code"] == "categories.bulk_sync.done" and notice["params"] == {"count": 2, "total": 10}
    chain = []
    part = notice.get("followup")
    while part:
        chain.append((part["code"], part["params"]["names"]))
        part = part.get("followup")
    assert chain == [("categories.bulk_sync.empty", "Empty"), ("categories.bulk_sync.failed", "Broken (timed out)"),
                     ("categories.bulk_sync.manual_only", "Manual")]
    manual = signed_in.post("/api/v1/categories/bulk-sync", json={"ids": [ids[3]]}).get_json()["notice"]
    assert manual["level"] == "error"


def test_sync_all_flags_empty_results(signed_in, monkeypatch):
    monkeypatch.setattr(category_fetch, "sync_categories",
                        lambda conn, ids=None, timeout=None: category_fetch.SyncResult({"A": 5, "B": 0}))
    notice = signed_in.post("/api/v1/categories/sync-all", json={}).get_json()["notice"]
    assert notice["params"] == {"count": 2, "total": 5} and notice["level"] == "error"
    assert notice["followup"]["code"] == "categories.sync_all.empty" and notice["followup"]["params"] == {"names": "B"}


def test_sync_all_names_the_lists_that_failed(signed_in, monkeypatch):
    monkeypatch.setattr(category_fetch, "sync_categories", lambda conn, ids=None, timeout=None:
                        category_fetch.SyncResult({"A": 5}, {7: ("Broken", "timed out")}))
    notice = signed_in.post("/api/v1/categories/sync-all", json={}).get_json()["notice"]
    assert notice["level"] == "error"
    assert notice["followup"]["code"] == "categories.sync_all.failed"
    assert notice["followup"]["params"] == {"names": "Broken (timed out)"}


def test_sync_all_answers_the_download_a_restore_asked_for(signed_in, monkeypatch):
    """internal #356: pressing Sync all after a restore is a full download, so
    Health stops saying the lists are downloading."""
    conn = db.get_conn()
    category_fetch.request_sync(conn)
    conn.commit()
    assert category_fetch.sync_pending(conn) is not None
    monkeypatch.setattr(category_fetch, "sync_categories",
                        lambda conn, ids=None, timeout=None: category_fetch.SyncResult({"A": 5}))
    signed_in.post("/api/v1/categories/sync-all", json={})
    assert category_fetch.sync_pending(conn) is None
    conn.close()


@pytest.mark.parametrize("result, code, level", [
    (7, "categories.sync.done", "success"),
    (0, "categories.sync.empty", "error"),
    (category_fetch.CategoryFetchError("HTTP 500"), "categories.sync.failed", "error"),
])
def test_sync_now(signed_in, monkeypatch, result, code, level):
    _sync_returns(monkeypatch, result)
    cat = _cat(signed_in)
    notice = signed_in.post(f"/api/v1/categories/{cat}/sync", json={}).get_json()["notice"]
    assert notice["code"] == code and notice["level"] == level
    assert _err(signed_in.post("/api/v1/categories/999/sync", json={}), 404)["code"] == "categories.not_found"


# ---- subscription change ----

def test_subscription_change_no_op_set_and_clear(signed_in):
    cat = _cat(signed_in)
    _domain(cat, r"manual\.example")
    put = lambda url: signed_in.put(f"/api/v1/categories/{cat}/subscription",  # noqa: E731
                                    json={"subscription_url": url}).get_json()["notice"]["code"]
    assert put("") == "categories.subscription.no_change"
    assert put("lists.example/a.txt") == "categories.subscription.set"
    _domain(cat, r"synced\.example", "subscription")
    _exec("UPDATE categories SET last_synced_at = '2026-10-01T00:00:00Z'")
    assert put("https://lists.example/a.txt") == "categories.subscription.no_change"
    assert put("https://lists.example/b.txt") == "categories.subscription.set"
    assert _q("SELECT pattern FROM category_domains") == [(r"manual\.example",)]
    assert _q("SELECT last_synced_at FROM categories") == [(None,)]
    assert put("") == "categories.subscription.cleared"
    assert _q("SELECT subscription_url FROM categories") == [(None,)]
    error = _err(signed_in.put(f"/api/v1/categories/{cat}/subscription", json={"subscription_url": "http://10.1.1.1/"}))
    assert error["code"] == "categories.url.private"


def test_a_subscription_change_that_fails_half_way_keeps_the_old_lists_domains(signed_in):
    """internal #166: the delete and the update were two separate commits."""
    import sqlite3

    from services import categories

    cat = _cat(signed_in)
    _exec("UPDATE categories SET subscription_url = 'https://lists.example/a.txt'")
    _domain(cat, r"synced\.example", "subscription")
    _exec("CREATE TRIGGER fail_url_change BEFORE UPDATE ON categories BEGIN SELECT RAISE(ABORT, 'simulated'); END")

    conn = db.get_conn()
    try:
        with pytest.raises(sqlite3.IntegrityError):
            categories.update_subscription(conn, cat, "https://lists.example/b.txt")
    finally:
        conn.close()

    assert _q("SELECT pattern FROM category_domains") == [(r"synced\.example",)]


# ---- a category's domains ----

def test_domains_page_search_counts_and_order(signed_in):
    cat = _cat(signed_in)
    for host in ("zeta.example", "alpha.example", "alphabet.test"):
        _domain(cat, host.replace(".", r"\."), "subscription")
    body = signed_in.get(f"/api/v1/categories/{cat}/domains").get_json()
    assert [d["pattern_display"] for d in body["items"]] == ["alpha.example", "alphabet.test", "zeta.example"]
    assert body["items"][0]["source"] == "subscription" and body["page"]["total"] == 3
    body = signed_in.get(f"/api/v1/categories/{cat}/domains?q=alpha").get_json()
    assert body["page"]["total"] == 2
    assert signed_in.get(f"/api/v1/categories/{cat}").get_json()["domain_count"] == 3  # the true total
    body = signed_in.get(f"/api/v1/categories/{cat}/domains?per_page=25&page=9").get_json()
    assert body["page"]["page"] == 1
    assert _err(signed_in.get("/api/v1/categories/999/domains"), 404)["code"] == "categories.not_found"


def _search(signed_in, cat, q):
    resp = signed_in.get(f"/api/v1/categories/{cat}/domains", query_string={"q": q})
    assert resp.status_code == 200, resp.get_json()
    return [d["pattern_display"] for d in resp.get_json()["items"]]


def test_domains_search_finds_the_text_the_pattern_column_shows_gh196(signed_in):
    """internal #196: patterns are stored as regular expressions
    (`poker\\-site\\.example`) but shown unescaped, and the search ran a
    LIKE on the stored text, so typing what the page shows found nothing.
    Each way a row gets stored is covered: synced (re.escape), pasted in
    bulk (re.escape), typed in the add form (hyphens left alone) and a
    wildcard."""
    cat = _cat(signed_in)
    _domain(cat, r"poker\-site\.example", "subscription")
    assert signed_in.post(f"/api/v1/categories/{cat}/domains/bulk",
                          json={"patterns": "poster-site.example"}).status_code == 201
    for typed in ("my-typed-site.example", "*.casino.example", "edge-*.cdn.example"):
        assert signed_in.post(f"/api/v1/categories/{cat}/domains", json={"pattern": typed}).status_code == 201
    stored = {row[0] for row in _q("SELECT pattern FROM category_domains")}
    assert {r"poker\-site\.example", r"poster\-site\.example", r"my-typed-site\.example"} <= stored

    assert _search(signed_in, cat, "r-site") == ["poker-site.example", "poster-site.example"]
    assert _search(signed_in, cat, "site.example") == ["my-typed-site.example", "poker-site.example",
                                                       "poster-site.example"]
    assert _search(signed_in, cat, "poker-site.example") == ["poker-site.example"]
    assert _search(signed_in, cat, "POKER-SITE.EXAMPLE") == ["poker-site.example"]
    assert _search(signed_in, cat, "my-typed") == ["my-typed-site.example"]
    assert _search(signed_in, cat, "*.casino.example") == ["*.casino.example"]
    assert _search(signed_in, cat, "*.c") == ["*.casino.example", "edge-*.cdn.example"]
    assert _search(signed_in, cat, "edge-*.cdn") == ["edge-*.cdn.example"]
    assert _search(signed_in, cat, "poker.site") == []
    body = signed_in.get(f"/api/v1/categories/{cat}/domains", query_string={"q": "-site."}).get_json()
    assert body["page"]["total"] == 3


def test_domains_search_still_finds_a_pattern_typed_the_way_it_is_stored_gh196(signed_in):
    """A hand-written regex is shown as stored, so its own text has to keep
    working, and so does the escaped spelling of a plain domain."""
    cat = _cat(signed_in)
    _domain(cat, r"poker\-site\.example", "subscription")
    regex = r"(?:ads|track)[0-9]+\.example\.net"
    assert signed_in.post(f"/api/v1/categories/{cat}/domains",
                          json={"pattern": regex, "is_regex": True}).status_code == 201
    assert _search(signed_in, cat, r"poker\-site\.example") == ["poker-site.example"]
    assert _search(signed_in, cat, r"[0-9]+\.example") == [regex]
    assert _search(signed_in, cat, "(?:ads|track)") == [regex]
    assert _search(signed_in, cat, "]+.example.net") == [regex]


def test_domains_search_treats_like_wildcards_as_plain_text_gh196(signed_in):
    """`%` and `_` in the search text are characters to find, not SQL LIKE
    wildcards: `_` used to match any one character."""
    cat = _cat(signed_in)
    for pattern in (r"a_b\.example", r"axb\.example", r"plain\.example"):
        _domain(cat, pattern, "subscription")
    assert _search(signed_in, cat, "a_b") == ["a_b.example"]
    assert _search(signed_in, cat, "a_b.ex") == ["a_b.example"]
    assert _search(signed_in, cat, "%") == []
    assert _search(signed_in, cat, "%.example") == []
    assert _search(signed_in, cat, "\\") == [r"a_b.example", "axb.example", "plain.example"]


def test_add_one_domain_uses_the_shared_pattern_rules(signed_in):
    cat = _cat(signed_in)
    resp = signed_in.post(f"/api/v1/categories/{cat}/domains", json={"pattern": "*.casino.example"})
    assert resp.status_code == 201 and resp.get_json()["notice"]["code"] == "categories.domains.add.done"
    assert _q("SELECT source FROM category_domains") == [("manual",)]
    error = _err(signed_in.post(f"/api/v1/categories/{cat}/domains", json={"pattern": "https://x.example/"}))
    assert error["code"] == "patterns.looks_like_url" and error["field"] == "pattern"
    error = _err(signed_in.post(f"/api/v1/categories/{cat}/domains", json={"pattern": "(", "is_regex": True}))
    assert error["code"] == "patterns.bad_regex"
    assert _err(signed_in.post("/api/v1/categories/999/domains", json={"pattern": "x.example"}), 404)["code"] == \
        "categories.not_found"


def test_bulk_add_strips_www_dedupes_and_escapes(signed_in):
    cat = _cat(signed_in)
    text = "www.Example.com\nhttps://example.com/page\n# a comment\n\nother.example/path\nhttp://[x/y\n"
    notice = signed_in.post(f"/api/v1/categories/{cat}/domains/bulk", json={"patterns": text}).get_json()["notice"]
    assert notice["code"] == "categories.domains.bulk_add.done" and notice["params"] == {"count": 2}
    assert _q("SELECT pattern FROM category_domains ORDER BY pattern") == [(r"example\.com",), (r"other\.example",)]
    error = _err(signed_in.post(f"/api/v1/categories/{cat}/domains/bulk", json={"patterns": "# only\n\n"}))
    assert error["code"] == "categories.domains.bulk_add.none_usable" and error["field"] == "patterns"


def test_only_manual_domains_are_removed(signed_in):
    cat = _cat(signed_in)
    _domain(cat, r"manual\.example")
    _domain(cat, r"synced\.example", "subscription")
    ids = dict(_q("SELECT source, id FROM category_domains"))
    for source in ("manual", "subscription"):
        resp = signed_in.delete(f"/api/v1/category-domains/{ids[source]}")
        assert resp.get_json()["notice"]["code"] == "categories.domains.delete.done"
    assert _q("SELECT source FROM category_domains") == [("subscription",)]  # survives, by design
    assert _err(signed_in.delete(f"/api/v1/category-domains/{ids['manual']}"), 404)["code"] == \
        "categories.domains.not_found"


def test_detail_404(signed_in):
    assert _err(signed_in.get("/api/v1/categories/999"), 404)["code"] == "categories.not_found"
    assert _err(signed_in.put("/api/v1/categories/999/access", json={"access": EVERYONE}), 404)["code"] == \
        "categories.not_found"


def test_categories_need_a_session(api_client):
    assert api_client.get("/api/v1/categories").status_code == 401


def test_categories_need_csrf(api_client, signed_in):
    assert signed_in.client.post("/api/v1/categories", json={"name": "X"}).status_code == 403
    assert _q("SELECT COUNT(*) FROM categories") == [(0,)]


def test_the_paste_is_size_limited(signed_in):
    cat = _cat(signed_in)
    error = _err(signed_in.post(f"/api/v1/categories/{cat}/domains/bulk", json={"patterns": "a" * 1_000_001}))
    assert error["code"] == "validation.too_long"


def test_notice_full_text_joins_every_followup():
    from services.result import chain as _chain
    from services.result import Notice
    chained = _chain(Notice("a", "One."), [Notice("b", " Two."), Notice("c", " Three.")])
    assert chained.full_text == "One. Two. Three."
    assert json.dumps(chained.to_json()).count('"code"') == 3


def test_domains_page_size_and_page_are_sanitized(signed_in):
    cat = _cat(signed_in)
    for i in range(30):
        _domain(cat, rf"site{i:02d}\.example")
    page = signed_in.get(f"/api/v1/categories/{cat}/domains?per_page=999&page=-3").get_json()["page"]
    assert page["per_page"] == 50 and page["page"] == 1  # the default size; never a negative offset
    body = signed_in.get(f"/api/v1/categories/{cat}/domains?per_page=25&page=2").get_json()
    assert [d["pattern_display"] for d in body["items"]] == [f"site{i}.example" for i in range(25, 30)]
    body = signed_in.get(f"/api/v1/categories/{cat}/domains?per_page=25&page=9").get_json()
    assert body["page"]["page"] == 2  # clamped to the last page


def test_bulk_add_ignores_domains_already_listed(signed_in):
    cat = _cat(signed_in)
    signed_in.post(f"/api/v1/categories/{cat}/domains", json={"pattern": r"mangadex\.org", "is_regex": True})
    signed_in.post(f"/api/v1/categories/{cat}/domains/bulk",
                   json={"patterns": "mangadex.org\nwww.mangadex.org\nmangadex.org"})
    assert _q("SELECT COUNT(*) FROM category_domains") == [(1,)]


def test_there_are_no_per_category_override_routes(signed_in):
    """category_overrides is retired as an admin mechanism (Global Always
    Allow replaced it); the API never grew routes for it."""
    cat = _cat(signed_in)
    assert signed_in.post(f"/api/v1/categories/{cat}/overrides", json={"pattern": "x.example"}).status_code in (404, 405)


def test_deleting_a_category_removes_its_domains_and_clears_its_list_hash_first(signed_in):
    """internal #166: the domains go in chunks before the category does; if that
    is cut short, the cleared hash makes the next sync refill the list."""
    cat = _cat(signed_in)
    _exec("UPDATE categories SET last_subscription_hash = 'h'")
    _domain(cat, r"manual\.example")
    _domain(cat, r"synced\.example", "subscription")

    from services import categories

    conn = db.get_conn()
    try:
        categories._empty_before_delete(conn, cat)
    finally:
        conn.close()

    assert _q("SELECT COUNT(*) FROM category_domains") == [(0,)]
    assert _q("SELECT last_subscription_hash FROM categories") == [(None,)]
    assert signed_in.delete(f"/api/v1/categories/{cat}").get_json()["notice"]["code"] == "categories.delete.done"
    assert _q("SELECT COUNT(*) FROM categories") == [(0,)]


# ---- schedules, from the category's page (internal #256) ----

def _schedule_detail(signed_in, schedule_id):
    return signed_in.get(f"/api/v1/schedules/{schedule_id}").get_json()


def _link(signed_in, cat, schedule_id):
    return signed_in.post(f"/api/v1/categories/{cat}/schedules", json={"schedule_id": schedule_id})


def _unlink(signed_in, cat, schedule_id):
    return signed_in.delete(f"/api/v1/categories/{cat}/schedules/{schedule_id}")


def test_a_category_added_to_a_schedule_here_shows_on_the_schedule_page_and_back(signed_in):
    games = _cat(signed_in, "Games")
    bedtime = make_schedule("Bedtime")
    school = make_schedule("School")
    assert [s["name"] for s in signed_in.get(f"/api/v1/categories/{games}").get_json()["other_schedules"]] == \
        ["Bedtime", "School"]

    notice = _link(signed_in, games, bedtime).get_json()["notice"]
    assert notice["code"] == "categories.schedules.added"
    assert notice["params"] == {"name": "Games", "schedule": "Bedtime"}
    assert notice["followup"]["code"].startswith("dns.apply.")
    assert _schedule_detail(signed_in, bedtime)["category_ids"] == [games]

    # ...and one saved from the schedule's page shows here.
    put = {"name": "School", "windows": [{"days": ["mon"], "start_time": "08:00", "end_time": "15:00"}],
           "time_zone": "UTC", "lockout_all": False, "is_fallback": False, "access": NOBODY, "category_ids": [games]}
    assert signed_in.put(f"/api/v1/schedules/{school}", json=put).status_code == 200
    detail = signed_in.get(f"/api/v1/categories/{games}").get_json()
    assert [s["name"] for s in detail["schedules"]] == ["Bedtime", "School"]
    assert detail["other_schedules"] == []
    assert set(detail["schedules"][0]) >= {"windows", "time_zone", "targets", "on_now", "until", "shifted",
                                           "lockout_all", "is_fallback", "is_global"}


def test_adding_or_removing_one_link_leaves_the_rest_of_the_schedule_alone(signed_in):
    alex = make_user("kid1")
    games, social = _cat(signed_in, "Games"), _cat(signed_in, "Social")
    bedtime = make_schedule("Bedtime", user_ids=[alex], windows=(("mon,tue", "21:00", "06:00"),))
    _exec("INSERT INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)", (bedtime, social))
    before = _schedule_detail(signed_in, bedtime)

    assert _link(signed_in, games, bedtime).status_code == 200
    after = _schedule_detail(signed_in, bedtime)
    assert after["category_ids"] == sorted([games, social])
    assert after["access"] == before["access"] and after["schedule"]["windows"] == before["schedule"]["windows"]

    assert _unlink(signed_in, games, bedtime).get_json()["notice"]["code"] == "categories.schedules.removed"
    assert _schedule_detail(signed_in, bedtime)["category_ids"] == [social]


def test_adding_twice_or_removing_what_isnt_there_says_so(signed_in):
    games = _cat(signed_in, "Games")
    bedtime = make_schedule("Bedtime")
    _link(signed_in, games, bedtime)
    assert _link(signed_in, games, bedtime).get_json()["notice"]["code"] == "categories.schedules.already_in"
    _unlink(signed_in, games, bedtime)
    assert _unlink(signed_in, games, bedtime).get_json()["notice"]["code"] == "categories.schedules.not_in"
    assert _q("SELECT COUNT(*) FROM schedule_categories") == [(0,)]


def test_a_schedule_or_category_deleted_since_the_page_loaded_is_a_clear_error(signed_in):
    games = _cat(signed_in, "Games")
    gone = make_schedule("Gone")
    _exec("DELETE FROM schedules WHERE id = ?", (gone,))
    assert _err(_link(signed_in, games, gone), 409)["code"] == "common.stale_selection"
    assert _err(_unlink(signed_in, games, gone), 409)["code"] == "common.stale_selection"
    bedtime = make_schedule("Bedtime")
    assert _err(_link(signed_in, 999, bedtime), 404)["code"] == "categories.not_found"
    assert _err(_unlink(signed_in, 999, bedtime), 404)["code"] == "categories.not_found"
    assert _err(signed_in.post(f"/api/v1/categories/{games}/schedules", json={}))["code"] == "validation.required"


def test_a_full_lockout_schedule_takes_the_category_with_a_warning(signed_in):
    games = _cat(signed_in, "Games")
    lockout = make_schedule("Lockdown", lockout_all=1)
    notice = _link(signed_in, games, lockout).get_json()["notice"]
    assert notice["code"] == "categories.schedules.added"
    assert notice["followup"]["code"] == "categories.schedules.lockout_note"
    assert notice["followup"]["level"] == "warning"
    assert _q("SELECT COUNT(*) FROM schedule_categories") == [(1,)]


def test_a_category_of_any_size_joins_a_schedule_for_some_people(signed_in, monkeypatch):
    monkeypatch.setattr(matching, "MAX_SCOPED_CATEGORY_DOMAINS", 1)
    huge = _cat(signed_in, "Huge")
    _domain(huge, r"a\.example")
    _domain(huge, r"b\.example")
    mine = make_schedule("Mine")
    assert _link(signed_in, huge, mine).get_json()["notice"]["code"] == "categories.schedules.added"
    assert _q("SELECT schedule_id FROM schedule_categories") == [(mine,)]


def test_each_change_is_recorded_on_the_events_page_with_who_made_it(signed_in):
    games = _cat(signed_in, "Games")
    bedtime = make_schedule("Bedtime")
    _link(signed_in, games, bedtime)
    _link(signed_in, games, bedtime)  # no change: nothing recorded
    _unlink(signed_in, games, bedtime)
    events = signed_in.get("/api/v1/events").get_json()["items"]
    assert [(e["source"], e["message"]) for e in events if e["source"] == "schedules"] == [
        ("schedules", "Games removed from the schedule Bedtime by admin."),
        ("schedules", "Games added to the schedule Bedtime by admin."),
    ]


def test_schedule_links_need_csrf(signed_in):
    games = _cat(signed_in, "Games")
    bedtime = make_schedule("Bedtime")
    assert signed_in.client.post(f"/api/v1/categories/{games}/schedules",
                                 json={"schedule_id": bedtime}).status_code == 403
    assert signed_in.client.delete(f"/api/v1/categories/{games}/schedules/{bedtime}").status_code == 403
    assert _q("SELECT COUNT(*) FROM schedule_categories") == [(0,)]


# ---- a blocked service's category ----

def _service_category(signed_in) -> int:
    """Chat turned on through the blocked services API, from a made-up catalog."""
    from service_catalog import CatalogService, ServiceCatalog, ServiceCatalogStore

    conn = db.get_conn()
    try:
        db.init_db(conn)
        service = CatalogService("chat", "Chat", "messenger", ("||chat.example^", "@@||ok.chat.example^"))
        ServiceCatalogStore(conn).replace(ServiceCatalog([service]), db.now_iso())
    finally:
        conn.close()
    assert signed_in.patch("/api/v1/blocked-services/chat", json={"enabled": True}).status_code == 200
    return _q("SELECT id FROM categories WHERE service_id = 'chat'")[0][0]


def test_a_service_categorys_row_and_page_carry_the_service(signed_in):
    _add(signed_in, "Games")
    category_id = _service_category(signed_in)

    rows = {row["name"]: row for row in signed_in.get("/api/v1/categories").get_json()["items"]}
    body = signed_in.get(f"/api/v1/categories/{category_id}").get_json()

    assert (rows["Chat"]["service_id"], rows["Chat"]["service_enabled"]) == ("chat", True)
    assert (rows["Games"]["service_id"], rows["Games"]["service_enabled"]) == (None, True)
    assert (body["category"]["service_id"], body["category"]["service_enabled"]) == ("chat", True)
    assert body["service"] == {"id": "chat", "name": "Chat", "group": "messenger", "listed": True, "entry_count": 1,
                               "skipped": [{"rule": "@@||ok.chat.example^", "reason": "exception"}],
                               "also_blocked_by": []}


def test_an_ordinary_categorys_page_has_no_service(signed_in):
    _add(signed_in, "Games")
    [(category_id,)] = _q("SELECT id FROM categories WHERE name = 'Games'")

    assert signed_in.get(f"/api/v1/categories/{category_id}").get_json()["service"] is None


def test_a_service_categorys_domains_and_subscription_cant_be_edited_by_hand(signed_in):
    category_id = _service_category(signed_in)
    [(row_id,)] = _q("SELECT id FROM category_domains WHERE category_id = ?", (category_id,))
    attempts = [
        signed_in.post(f"/api/v1/categories/{category_id}/domains", json={"pattern": "extra.example", "is_regex": False}),
        signed_in.post(f"/api/v1/categories/{category_id}/domains/bulk", json={"patterns": "extra.example"}),
        signed_in.delete(f"/api/v1/category-domains/{row_id}"),
        signed_in.post(f"/api/v1/categories/{category_id}/sync", json={}),
        signed_in.put(f"/api/v1/categories/{category_id}/subscription", json={"subscription_url": "https://lists.example/a.txt"}),
    ]

    assert [_err(resp, 409)["code"] for resp in attempts] == ["categories.service_managed"] * len(attempts)
    assert _q("SELECT pattern FROM category_domains WHERE category_id = ?", (category_id,)) == [(r"chat\.example",)]
    assert _q("SELECT subscription_url FROM categories WHERE id = ?", (category_id,)) == [(None,)]


def test_bulk_sync_and_sync_all_leave_a_service_category_alone(signed_in, monkeypatch):
    category_id = _service_category(signed_in)
    monkeypatch.setattr(category_fetch, "_fetch", lambda url, timeout=None: "")

    bulk = signed_in.post("/api/v1/categories/bulk-sync", json={"ids": [category_id]}).get_json()["notice"]
    every = signed_in.post("/api/v1/categories/sync-all", json={}).get_json()["notice"]

    assert (bulk["params"]["count"], bulk.get("followup")) == (0, None)  # not named as "manual-only"
    assert every["params"]["count"] == 0
    assert _q("SELECT pattern FROM category_domains WHERE category_id = ?", (category_id,)) == [(r"chat\.example",)]


def test_access_and_schedules_work_on_a_service_category_and_deleting_it_turns_the_service_off(signed_in):
    category_id = _service_category(signed_in)

    resp = signed_in.put(f"/api/v1/categories/{category_id}/access", json={"access": NOBODY})
    assert resp.status_code == 200, resp.get_json()
    assert signed_in.delete(f"/api/v1/categories/{category_id}").status_code == 200

    [item] = signed_in.get("/api/v1/blocked-services").get_json()["items"]
    assert item["category"] is None


def test_deleting_several_turns_a_service_off_and_it_can_be_turned_on_again(signed_in):
    category_id = _service_category(signed_in)
    games = _cat(signed_in, "Games")

    resp = signed_in.post("/api/v1/categories/bulk-delete", json={"ids": [category_id, games]})

    assert resp.status_code == 200, resp.get_json()
    [item] = signed_in.get("/api/v1/blocked-services").get_json()["items"]
    assert item["category"] is None
    assert _q("SELECT COUNT(*) FROM categories") == _q("SELECT COUNT(*) FROM category_domains") == [(0,)]

    assert signed_in.patch("/api/v1/blocked-services/chat", json={"enabled": True}).status_code == 200
    [item] = signed_in.get("/api/v1/blocked-services").get_json()["items"]
    assert (item["category"]["enabled"], item["category"]["access"]) == (True, EVERYONE)


def test_a_category_added_by_hand_never_becomes_a_services(signed_in):
    service = _service_category(signed_in)

    assert _err(_add(signed_in, "Chat"), 409)["code"] == "categories.add.duplicate"
    signed_in.post("/api/v1/categories", json={"name": "Mine", "subscription_url": "", "service_id": "chat"})

    assert _q("SELECT id FROM categories WHERE service_id IS NOT NULL") == [(service,)]

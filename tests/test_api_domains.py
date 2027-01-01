"""The Domains API (the internal planning notes section 4)."""
from __future__ import annotations

import pytest

import db
from api_factories import make_device, make_domain, make_group, make_user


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


NOBODY = {"is_global": False, "user_ids": [], "group_ids": [], "device_ids": []}


def _add(signed_in, pattern, **extra):
    return signed_in.post("/api/v1/domains", json={"pattern": pattern, "mode": "splice", "access": NOBODY, **extra})


# ---- list / filter / search ----

def test_list_excludes_protected_and_shows_patterns(signed_in):
    make_domain(r"example\.com", note="Plain")
    make_domain(r"^cdn[0-9]+\.example$", mode="bump", is_global=1)
    make_domain(r"crunchyroll\.com", protected=1)
    body = signed_in.get("/api/v1/domains").get_json()
    assert [d["pattern_display"] for d in body["items"]] == [r"^cdn[0-9]+\.example$", "example.com"]
    assert body["items"][0]["is_regex"] is True and body["items"][0]["is_global"] is True
    assert body["filter"] is None and body["any_exist"] is True
    assert body["page"]["total"] == 2


@pytest.mark.parametrize("query", ["target=user:{id}", "user_id={id}"])
def test_user_filter_shows_assigned_plus_global(signed_in, query):
    alex = make_user("kid1", "Alex")
    mine = make_domain(r"mine\.example")
    make_domain(r"theirs\.example")
    make_domain(r"global\.example", is_global=1)
    _exec("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (alex, mine))
    body = signed_in.get("/api/v1/domains?" + query.format(id=alex)).get_json()
    assert sorted(d["pattern_display"] for d in body["items"]) == ["global.example", "mine.example"]
    assert body["filter"] == {"kind": "user", "id": alex, "label": "Alex", "target": f"user:{alex}"}


def test_group_and_device_filters(signed_in):
    tvs = make_group("TVs")
    tv = make_device("aa:bb:cc:dd:ee:01", label="Den TV")
    d = make_domain(r"tv\.example")
    _exec("INSERT INTO group_domains (group_id, domain_id) VALUES (?, ?)", (tvs, d))
    _exec("INSERT INTO device_domains (device_id, domain_id) VALUES (?, ?)", (tv, d))
    assert signed_in.get(f"/api/v1/domains?group_id={tvs}").get_json()["filter"]["label"] == "TVs"
    body = signed_in.get(f"/api/v1/domains?target=device:{tv}").get_json()
    assert body["filter"]["label"] == "Den TV" and len(body["items"]) == 1


@pytest.mark.parametrize("query, text", [
    ("target=user:999", "That child no longer exists."),
    ("group_id=999", "That group no longer exists."),
    ("device_id=999", "That device no longer exists."),
])
def test_stale_filter_is_404_with_the_legacy_text(signed_in, query, text):
    assert _err(signed_in.get("/api/v1/domains?" + query), 404)["text"] == text


def test_search_covers_pattern_and_note_across_pages(signed_in):
    for i in range(30):
        make_domain(rf"site{i:02}\.example", note="needle" if i == 27 else None)
    make_domain(r"needle\.example")
    body = signed_in.get("/api/v1/domains?q=NEEDLE&per_page=25").get_json()
    assert sorted(d["pattern_display"] for d in body["items"]) == ["needle.example", "site27.example"]
    assert body["page"]["total"] == 2


def test_search_finds_the_pattern_as_the_page_shows_it_gh196(signed_in):
    """internal #196: the stored text is a regular expression
    (`poker\\-site\\.example`); searching for what the Pattern column
    shows found nothing when it held a dot."""
    make_domain(r"poker\-site\.example")
    make_domain(r"plain\.example")
    assert _add(signed_in, "*.cdn-host.example").status_code == 201
    regex = r"(?:ads|track)[0-9]+\.example\.net"
    assert _add(signed_in, regex, is_regex=True).status_code == 201

    def search(q):
        body = signed_in.get("/api/v1/domains", query_string={"q": q}).get_json()
        return sorted(d["pattern_display"] for d in body["items"])

    assert search("poker-site.example") == ["poker-site.example"]
    assert search("R-SITE.EX") == ["poker-site.example"]
    assert search(r"poker\-site\.example") == ["poker-site.example"]
    assert search("*.cdn-host") == ["*.cdn-host.example"]
    assert search(r"[0-9]+\.example") == [regex]
    assert search("n.example") == ["plain.example"]
    assert search("poker.site") == []


# ---- add ----

def test_add_wildcard_is_stored_as_its_regex(signed_in):
    resp = _add(signed_in, "*.example.com", note="  wild  ")
    assert resp.status_code == 201
    pattern, note = _q("SELECT pattern, note FROM domains")[0]
    assert resp.get_json()["notice"]["params"] == {"pattern": pattern}
    assert note == "wild"
    assert signed_in.get("/api/v1/domains").get_json()["items"][0]["pattern_display"] == "*.example.com"


@pytest.mark.parametrize("raw, code", [
    ("", "patterns.required"),
    ("a" * 201, "patterns.too_long"),
    ("https://example.com/page", "patterns.looks_like_url"),
    ("ex ample.com", "patterns.looks_like_url"),
])
def test_bad_patterns(signed_in, raw, code):
    error = _err(_add(signed_in, raw))
    assert error["code"] == code and error["field"] == "pattern"


@pytest.mark.parametrize("raw, code", [
    ("(unclosed", "patterns.bad_regex"),
    (r"(?i)site\.com", "patterns.bad_regex"),  # compiles alone, not wrapped (internal #111)
    (r"(?=x)site\.com", "patterns.regex_unsupported"),
    (r"(a)\1\.com", "patterns.regex_unsupported"),
    (r"(?a:site)\.com", "patterns.regex_unsupported"),
    (r"a{,3}\.com", "patterns.regex_unsupported"),
    (r"a)|(b", "patterns.bad_regex"),
])
def test_regex_checks(signed_in, raw, code):
    assert _err(_add(signed_in, raw, is_regex=True))["code"] == code


def test_invalid_mode(signed_in):
    assert _err(_add(signed_in, "example.com", mode="open"))["code"] == "validation.invalid"


def test_normalized_duplicate_is_refused(signed_in):
    make_domain(r"app\-measurement\.com")
    error = _err(_add(signed_in, r"app-measurement\.com", is_regex=True), 409)
    assert error["code"] == "domains.add.duplicate" and error["params"] == {"existing": r"app\-measurement\.com"}


def test_access_grants_are_written_with_the_domain(signed_in):
    alex, tvs, tv = make_user("kid1"), make_group("TVs"), make_device()
    resp = _add(signed_in, "example.com", access={"is_global": False, "user_ids": [alex], "group_ids": [tvs],
                                                  "device_ids": [tv]})
    assert resp.status_code == 201
    domain_id = _q("SELECT id FROM domains")[0][0]
    detail = signed_in.get(f"/api/v1/domains/{domain_id}").get_json()
    assert detail["access"] == {"is_global": False, "user_ids": [alex], "group_ids": [tvs], "device_ids": [tv]}


def test_a_deleted_device_leaves_no_domain_behind(signed_in):
    """internal #107: the FK failure rolls the whole add back."""
    error = _err(_add(signed_in, "example.com", access={**NOBODY, "device_ids": [9999]}), 409)
    assert error["code"] == "common.stale_selection"
    assert _q("SELECT COUNT(*) FROM domains")[0][0] == 0


# ---- delete ----

def test_builtin_and_protected_domains_cannot_be_deleted(signed_in):
    cr = make_domain(r"crunchyroll\.com", mode="bump")
    _exec("UPDATE domains SET kind = 'crunchyroll' WHERE id = ?", (cr,))
    infra = make_domain(r"vrv\.co", protected=1)
    assert _err(signed_in.delete(f"/api/v1/domains/{cr}"))["code"] == "domains.delete.crunchyroll_builtin"
    assert _err(signed_in.delete(f"/api/v1/domains/{infra}"))["code"] == "domains.delete.protected"
    plain = make_domain(r"plain\.example")
    assert signed_in.delete(f"/api/v1/domains/{plain}").get_json()["notice"]["code"] == "domains.delete.done"
    assert _q("SELECT COUNT(*) FROM domains")[0][0] == 2


def test_bulk_delete_skips_and_reports_protected(signed_in):
    a, b = make_domain(r"a\.example"), make_domain(r"b\.example")
    infra = make_domain(r"vrv\.co", protected=1)
    notice = signed_in.post("/api/v1/domains/bulk-delete", json={"ids": [a, b, infra]}).get_json()["notice"]
    assert notice["code"] == "domains.bulk_delete.skipped"
    assert notice["params"] == {"count": 2, "skipped": 1} and notice["level"] == "success"
    assert notice["text"] == ("Deleted 2 domains. Skipped 1 domain required for Crunchyroll to work "
                              "(can't be deleted).")
    only = signed_in.post("/api/v1/domains/bulk-delete", json={"ids": [infra]}).get_json()["notice"]
    assert only["level"] == "error"
    assert _err(signed_in.post("/api/v1/domains/bulk-delete", json={"ids": []}))["code"] == "common.no_selection"


# ---- access ----

def test_access_is_a_whole_replace(signed_in):
    alex, sam = make_user("kid1"), make_user("kid2")
    d = make_domain(r"example\.com")
    _exec("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (alex, d))
    resp = signed_in.put(f"/api/v1/domains/{d}/access", json={"access": {**NOBODY, "user_ids": [sam]}})
    assert resp.get_json()["notice"]["code"] == "domains.access.done"
    assert _q("SELECT user_id FROM user_domains") == [(sam,)]


def test_bulk_access(signed_in):
    tvs = make_group("TVs")
    a, b = make_domain(r"a\.example"), make_domain(r"b\.example")
    resp = signed_in.post("/api/v1/domains/bulk-access",
                          json={"ids": [a, b], "access": {**NOBODY, "is_global": True, "group_ids": [tvs]}})
    assert resp.get_json()["notice"]["params"] == {"count": 2}
    assert _q("SELECT COUNT(*) FROM domains WHERE is_global = 1")[0][0] == 2
    assert _q("SELECT COUNT(*) FROM group_domains")[0][0] == 2


# ---- CSV ----

def test_csv(signed_in):
    make_domain(r"example\.com", note="=SUM(1)")
    make_domain(r"vrv\.co", protected=1)
    resp = signed_in.get("/api/v1/domains/export.csv")
    assert resp.headers["Content-Disposition"] == "attachment; filename=domains.csv"
    assert resp.get_data(as_text=True).splitlines() == [
        "Pattern,Mode,Access,Note", r"example\.com,splice,No one yet,'=SUM(1)"]


# ---- approve a page ----

def _approve_page(signed_in, user_id, url, **more):
    return signed_in.post("/api/v1/domains/approve-page", json={"user_id": user_id, "url": url, **more})


def test_approve_page_creates_a_bump_domain_path_and_grant(signed_in):
    alex = make_user("kid1")
    resp = _approve_page(signed_in, alex, "www.youtube.com/watch?v=abc&utm_source=x&si=1&t=30", new_rule=True)
    assert resp.status_code == 201
    assert resp.get_json()["notice"]["params"] == {"host": "www.youtube.com", "page": "/watch?v=abc&t=30"}
    (domain_id, mode), = _q("SELECT id, mode FROM domains")
    assert mode == "bump"
    assert _q("SELECT pattern FROM domain_paths") == [(r"^/watch\?v=abc\&t=30",)]
    assert _q("SELECT user_id, domain_id FROM user_domains") == [(alex, domain_id)]


def test_approve_root_is_anchored(signed_in):
    alex = make_user("kid1")
    _approve_page(signed_in, alex, "https://comics.example/", new_rule=True)
    assert _q("SELECT pattern FROM domain_paths") == [("^/$",)]


def test_approve_page_makes_no_rule_for_a_site_without_being_told_to(signed_in):
    """A new rule blocks the whole site for everyone else (internal #803), so the page asks first."""
    alex = make_user("kid1", "Alex")
    error = _err(_approve_page(signed_in, alex, "https://comics.example/one"), 409)

    assert error["code"] == "domains.approve_page.no_rule"
    assert error["params"] == {"host": "comics.example", "name": "Alex"}
    assert _q("SELECT COUNT(*) FROM domains") == [(0,)]


def test_approve_page_changes_nothing_when_the_site_got_a_rule_after_the_question(signed_in):
    alex = make_user("kid1")
    make_domain(r"comics\.example", mode="bump", is_global=1)
    error = _err(_approve_page(signed_in, alex, "https://comics.example/one", new_rule=True), 409)

    assert (error["code"], error["params"]) == ("domains.approve_page.has_rule", {"host": "comics.example"})
    assert _q("SELECT COUNT(*) FROM domain_paths") == [(0,)]
    assert _q("SELECT COUNT(*) FROM user_domains") == [(0,)]


def test_approve_page_refusals(signed_in):
    alex = make_user("kid1")
    make_domain(r"splice\.example")
    assert _err(signed_in.post("/api/v1/domains/approve-page", json={"user_id": alex, "url": "not a url!"}))[
        "code"] == "domains.approve_page.bad_url"
    assert _err(_approve_page(signed_in, alex, "http://[x/y"))["code"] == "domains.approve_page.bad_url"
    error = _err(signed_in.post("/api/v1/domains/approve-page",
                                json={"user_id": alex, "url": "https://splice.example/x"}))
    assert error["code"] == "domains.approve_page.wrong_mode"
    assert error["params"] == {"host": "splice.example", "mode": "splice"}
    assert _err(signed_in.post("/api/v1/domains/approve-page", json={"user_id": 999, "url": "x.example"}), 404)[
        "code"] == "users.not_found"


# ---- detail / update / paths ----

def test_a_page_rule_from_an_address_that_is_not_one_is_refused(signed_in):
    site = make_domain(r"example\.com", mode="bump")
    error = _err(signed_in.post(f"/api/v1/domains/{site}/paths", json={"path": "http://[x/y"}))
    assert (error["code"], error["field"]) == ("domains.approve_page.bad_url", "path")


def test_detail_and_404(signed_in):
    d = make_domain(r"example\.com", mode="bump", note="N")
    _exec("INSERT INTO domain_paths (domain_id, pattern) VALUES (?, '^/b')", (d,))
    _exec("INSERT INTO domain_paths (domain_id, pattern) VALUES (?, '^/a')", (d,))
    body = signed_in.get(f"/api/v1/domains/{d}").get_json()
    assert body["domain"]["pattern_display"] == "example.com" and body["domain"]["kind"] == "generic"
    assert body["domain"]["protected"] is False and body["domain"]["note"] == "N"
    assert [p["pattern"] for p in body["paths"]] == ["^/a", "^/b"]
    assert _err(signed_in.get("/api/v1/domains/999"), 404)["code"] == "domains.not_found"


def test_update_mode_and_note(signed_in):
    d = make_domain(r"example\.com")
    resp = signed_in.patch(f"/api/v1/domains/{d}", json={"mode": "bump", "note": " x "})
    assert resp.get_json()["notice"]["code"] == "domains.update.done"
    assert _q("SELECT mode, note FROM domains") == [("bump", "x")]
    assert _err(signed_in.patch(f"/api/v1/domains/{d}", json={"mode": "open"}))["code"] == "domains.invalid_mode"
    assert signed_in.patch("/api/v1/domains/999", json={"mode": "bump"}).status_code == 404


def test_paths_are_bump_only_and_take_a_pasted_url(signed_in):
    d = make_domain(r"example\.com")
    error = _err(signed_in.post(f"/api/v1/domains/{d}/paths", json={"path": "/x"}))
    assert error["code"] == "domains.paths.not_bump"
    signed_in.patch(f"/api/v1/domains/{d}", json={"mode": "bump", "note": ""})
    resp = signed_in.post(f"/api/v1/domains/{d}/paths", json={"path": "https://example.com/comics/a.b?x=1"})
    assert resp.status_code == 201 and resp.get_json()["notice"]["params"] == {"pattern": r"^/comics/a\.b"}
    assert _err(signed_in.post(f"/api/v1/domains/{d}/paths", json={"path": " "}))["code"] == "domains.paths.required"
    assert _err(signed_in.post(f"/api/v1/domains/{d}/paths", json={"path": "/" + "a" * 500}))[
        "code"] == "domains.paths.too_long"
    path_id = _q("SELECT id FROM domain_paths")[0][0]
    assert signed_in.delete(f"/api/v1/domain-paths/{path_id}").get_json()["notice"]["code"] == \
        "domains.paths.delete.done"
    assert _err(signed_in.delete(f"/api/v1/domain-paths/{path_id}"), 404)["code"] == "domains.paths.not_found"
    assert _err(signed_in.post("/api/v1/domains/999/paths", json={"path": "/x"}), 404)["code"] == "domains.not_found"


# ---- auth ----

def test_domains_need_a_session(api_client):
    assert api_client.get("/api/v1/domains").status_code == 401
    assert api_client.get("/api/v1/domains/export.csv").status_code == 401


def test_domain_writes_need_the_csrf_token(signed_in):
    d = make_domain(r"example\.com")
    client = signed_in.client
    assert client.post("/api/v1/domains", json={"pattern": "x.com", "access": NOBODY}).status_code == 403
    assert client.patch(f"/api/v1/domains/{d}", json={"mode": "bump"}).status_code == 403
    assert client.delete(f"/api/v1/domains/{d}").status_code == 403
    assert _q("SELECT mode FROM domains") == [("splice",)]


def test_bulk_access_needs_a_selection_and_rolls_back_a_stale_one(signed_in):
    a, b = make_domain(r"a\.example"), make_domain(r"b\.example")
    error = _err(signed_in.post("/api/v1/domains/bulk-access", json={"ids": [], "access": NOBODY}))
    assert error["code"] == "common.no_selection"
    alex = make_user("kid1")
    _exec("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (alex, a))
    error = _err(signed_in.post("/api/v1/domains/bulk-access",
                                json={"ids": [a, b], "access": {**NOBODY, "is_global": True, "device_ids": [9999]}}),
                 409)
    assert error["code"] == "common.stale_selection"
    # One transaction: nothing changed on either domain.
    assert _q("SELECT COUNT(*) FROM domains WHERE is_global = 1") == [(0,)]
    assert _q("SELECT user_id, domain_id FROM user_domains") == [(alex, a)]


def test_approve_page_reuses_an_existing_bump_domain(signed_in):
    alex = make_user("kid1")
    make_domain(r"asurascans\.example", mode="bump", is_global=1)
    resp = signed_in.post("/api/v1/domains/approve-page",
                          json={"user_id": alex, "url": "https://asurascans.example/comics/another-one"})
    assert resp.status_code == 201
    assert _q("SELECT COUNT(*) FROM domains") == [(1,)]
    assert _q("SELECT pattern FROM domain_paths") == [(r"^/comics/another\-one",)]


def test_an_unparseable_target_shows_everything(signed_in):
    make_domain(r"a\.example")
    body = signed_in.get("/api/v1/domains?target=nonsense").get_json()
    assert body["filter"] is None and len(body["items"]) == 1

"""The blocked services API (docs/features/blocked-services.md). Every catalog here is made up."""
from __future__ import annotations

import db
from filter_lists import RUN_NOW_SETTING
from service_catalog import SOURCE_URL, CatalogService, ServiceCatalog, ServiceCatalogStore

NOW = "2026-11-21T12:00:00Z"
CHAT = CatalogService("chat", "Chat", "messenger", ("||chat.example^", "||cdn*.chat.example^", "@@||ok.chat.example^"))
VIDEO = CatalogService("video", "Video", "streaming", ("||video.example^",))


def _q(sql, params=()):
    conn = db.get_conn()
    try:
        return [tuple(row) for row in conn.execute(sql, params)]
    finally:
        conn.close()


def _catalog(*services: CatalogService) -> None:
    conn = db.get_conn()
    try:
        db.init_db(conn)
        ServiceCatalogStore(conn).replace(ServiceCatalog(list(services)), NOW)
    finally:
        conn.close()


def _set(signed_in, service_id: str, enabled: bool):
    return signed_in.patch(f"/api/v1/blocked-services/{service_id}", json={"enabled": enabled})


def _err(resp, status):
    assert resp.status_code == status, resp.get_json()
    return resp.get_json()["error"]


def _item(signed_in, service_id: str) -> dict:
    items = signed_in.get("/api/v1/blocked-services").get_json()["items"]
    return next(item for item in items if item["id"] == service_id)


def test_the_view_lists_every_service_by_name_with_its_entries_and_unused_rules(signed_in):
    _catalog(VIDEO, CHAT)

    body = signed_in.get("/api/v1/blocked-services").get_json()

    assert body["catalog"] == {"source": SOURCE_URL, "updated_at": NOW, "error": None}
    assert body["update_requested_at"] is None
    assert body["items"] == [
        {"id": "chat", "name": "Chat", "group": "messenger", "listed": True, "entry_count": 2,
         "skipped": [{"rule": "@@||ok.chat.example^", "reason": "exception"}], "category": None,
         "also_blocked_by": [], "integration": None},
        {"id": "video", "name": "Video", "group": "streaming", "listed": True, "entry_count": 1,
         "skipped": [], "category": None, "also_blocked_by": [], "integration": None},
    ]


def test_turning_a_service_on_blocks_it_for_everyone_and_says_so(signed_in):
    _catalog(CHAT)

    resp = _set(signed_in, "chat", True)

    assert resp.status_code == 200, resp.get_json()
    notice = resp.get_json()["notice"]
    assert (notice["code"], notice["params"]) == ("blocked_services.enabled.new", {"name": "Chat"})
    [(category_id, is_global, enabled)] = _q("SELECT id, is_global, service_enabled FROM categories WHERE service_id = 'chat'")
    assert (is_global, enabled) == (1, 1)
    assert _q("SELECT pattern, source FROM category_domains WHERE category_id = ? ORDER BY pattern", (category_id,)) == [
        (r"cdn.*\.chat\.example", "subscription"), (r"chat\.example", "subscription")]
    assert _item(signed_in, "chat")["category"] == {
        "id": category_id, "name": "Chat", "enabled": True, "schedule_count": 0,
        "access": {"is_global": True, "user_ids": [], "group_ids": [], "device_ids": []},
    }


def test_off_keeps_who_it_blocked_and_on_again_brings_the_entries_back(signed_in):
    _catalog(CHAT)
    _set(signed_in, "chat", True)
    [(category_id,)] = _q("SELECT id FROM categories WHERE service_id = 'chat'")
    narrowed = signed_in.put(f"/api/v1/categories/{category_id}/access",
                             json={"access": {"is_global": False, "user_ids": [], "group_ids": [], "device_ids": []}})
    assert narrowed.status_code == 200, narrowed.get_json()

    off = _set(signed_in, "chat", False)
    assert off.get_json()["notice"]["code"] == "blocked_services.disabled"
    assert _q("SELECT COUNT(*) FROM category_domains WHERE category_id = ?", (category_id,)) == [(0,)]
    assert _item(signed_in, "chat")["category"]["enabled"] is False

    again = _set(signed_in, "chat", True)
    assert again.get_json()["notice"]["code"] == "blocked_services.enabled.again"
    assert _q("SELECT id, is_global, service_enabled FROM categories WHERE service_id = 'chat'") == [(category_id, 0, 1)]
    assert _q("SELECT COUNT(*) FROM category_domains WHERE category_id = ?", (category_id,)) == [(2,)]


def test_an_unknown_or_malformed_id_is_not_found(signed_in):
    _catalog(CHAT)

    assert _err(_set(signed_in, "nope", True), 404)["code"] == "blocked_services.not_found"
    assert _err(_set(signed_in, "Bad-Id", True), 404)["code"] == "blocked_services.not_found"
    assert _err(signed_in.patch("/api/v1/blocked-services/chat", json={}), 400)["field"] == "enabled"


def test_a_service_the_catalog_dropped_stays_listed_can_be_turned_off_but_not_on(signed_in):
    _catalog(CHAT, VIDEO)
    _set(signed_in, "chat", True)
    _catalog(VIDEO)

    item = _item(signed_in, "chat")
    assert (item["name"], item["listed"], item["entry_count"], item["category"]["enabled"]) == ("Chat", False, 2, True)

    [(category_id,)] = _q("SELECT id FROM categories WHERE service_id = 'chat'")
    service = signed_in.get(f"/api/v1/categories/{category_id}").get_json()["service"]
    assert (service["name"], service["listed"], service["entry_count"]) == ("Chat", False, 2)

    assert _set(signed_in, "chat", False).status_code == 200
    assert _err(_set(signed_in, "chat", True), 409)["code"] == "blocked_services.not_listed"


def test_a_name_taken_twice_is_refused_and_one_taken_once_gets_the_suffix(signed_in):
    _catalog(CHAT, VIDEO)
    for name in ("Chat", "Chat (service)", "Video"):
        signed_in.post("/api/v1/categories", json={"name": name, "subscription_url": ""})

    error = _err(_set(signed_in, "chat", True), 409)
    assert (error["code"], error["params"]) == ("blocked_services.name_taken", {"name": "Chat"})
    assert _set(signed_in, "video", True).get_json()["notice"]["params"] == {"name": "Video (service)"}


def test_update_now_asks_the_controller_for_the_catalog_and_the_lists(signed_in):
    _catalog(CHAT)

    resp = signed_in.post("/api/v1/blocked-services/update", json={})

    assert resp.get_json()["notice"]["code"] == "blocked_services.update.requested"
    conn = db.get_conn()
    try:
        requested = db.get_setting(conn, RUN_NOW_SETTING)
    finally:
        conn.close()
    assert requested is not None
    assert signed_in.get("/api/v1/blocked-services").get_json()["update_requested_at"] == requested


def test_the_two_writes_are_allowed_from_an_admin_phone(api_app):
    from webapi import remote_policy

    assert {"patch_blocked_service", "post_blocked_services_update"} <= remote_policy.remote_ok()


def test_turning_off_a_service_that_was_never_on_changes_nothing_and_says_so(signed_in):
    _catalog(CHAT)

    resp = _set(signed_in, "chat", False)

    assert resp.status_code == 200, resp.get_json()
    notice = resp.get_json()["notice"]
    assert (notice["code"], notice["params"], notice.get("followup")) == ("blocked_services.already_off", {"name": "Chat"}, None)
    assert _q("SELECT COUNT(*) FROM categories") == [(0,)]


def test_a_service_none_of_whose_rules_can_block_a_domain_cant_be_turned_on(signed_in):
    _catalog(CatalogService("odd", "Odd", "software", ("@@||odd.example^", "||odd.example^$dnstype=AAAA")))

    error = _err(_set(signed_in, "odd", True), 409)

    assert (error["code"], error["params"]) == ("blocked_services.no_domains", {"name": "Odd"})
    assert _q("SELECT COUNT(*) FROM categories") == [(0,)]


def _ordinary(signed_in, name: str, patterns: list[str], access: dict | None) -> int:
    signed_in.post("/api/v1/categories", json={"name": name, "subscription_url": ""})
    [(category_id,)] = _q("SELECT id FROM categories WHERE name = ?", (name,))
    for pattern in patterns:
        signed_in.post(f"/api/v1/categories/{category_id}/domains", json={"pattern": pattern, "is_regex": False})
    if access is not None:
        signed_in.put(f"/api/v1/categories/{category_id}/access", json={"access": access})
    return category_id


def test_also_blocked_by_names_the_other_categories_that_block_a_services_domains(signed_in):
    _catalog(CatalogService("chat", "Chat", "messenger",
                            ("||chat.example^", "||talk-app.example^", "||cdn.chat.example^", "||cdn*.chat.example^")))
    nobody = {"is_global": False, "user_ids": [], "group_ids": [], "device_ids": []}
    social = _ordinary(signed_in, "Social", ["chat.example"], {**nobody, "is_global": True})
    talk = _ordinary(signed_in, "Talk", ["talk-app.example"], {**nobody, "is_global": True})
    _ordinary(signed_in, "Unassigned", ["chat.example"], None)
    _set(signed_in, "chat", True)
    [(own_id,)] = _q("SELECT id FROM categories WHERE service_id = 'chat'")

    item = _item(signed_in, "chat")
    detail = signed_in.get(f"/api/v1/categories/{own_id}").get_json()["service"]

    # Social lists chat.example, which covers cdn.chat.example too; the hyphenated hand-added name is found; a
    # category that blocks nobody and the service's own category are left out.
    expected = [{"id": social, "name": "Social", "count": 2}, {"id": talk, "name": "Talk", "count": 1}]
    assert item["also_blocked_by"] == expected
    assert detail["also_blocked_by"] == expected


def test_a_service_turned_off_still_shows_what_else_blocks_its_domains(signed_in):
    _catalog(CHAT)
    _ordinary(signed_in, "Social", ["chat.example"], {"is_global": True, "user_ids": [], "group_ids": [], "device_ids": []})

    assert [c["name"] for c in _item(signed_in, "chat")["also_blocked_by"]] == ["Social"]


def test_a_service_watched_on_the_watch_page_names_its_integration_while_that_is_on(signed_in):
    import integration_registry

    _catalog(CatalogService("youtube", "YouTube", "streaming", ("||youtube.com^",)))
    assert _item(signed_in, "youtube")["integration"] is None

    conn = db.get_conn()
    try:
        db.set_setting(conn, integration_registry.get(integration_registry.YOUTUBE).enabled_setting, "1")
    finally:
        conn.close()

    assert _item(signed_in, "youtube")["integration"] == {
        "key": "youtube", "name": "YouTube", "admin_path": "integrations/youtube"}

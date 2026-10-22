"""The Global Always Allow API: entries and groups
(spa/steps/14-page-domains.md section 4)."""
from __future__ import annotations

import time

import pytest

import db
from api_factories import make_device, make_domain, make_user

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


def _add(signed_in, pattern, **extra):
    return signed_in.post("/api/v1/allowlist", json={"pattern": pattern, "access": NOBODY, **extra})


def _id(pattern):
    return _q("SELECT id FROM adguard_allowlist WHERE pattern = ?", (pattern,))[0][0]


def _controller_up():
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    _exec("INSERT INTO interception_runtime (singleton_id, mode, last_healthy_at, last_reported_at) "
          "VALUES (1, 'running', ?, ?)", (now, now))


@pytest.mark.parametrize("up, code, level", [
    (False, "adguard.apply.not_running", "warning"),
    (True, "adguard.apply.soon", "success"),
])
def test_every_change_carries_the_apply_followup(signed_in, up, code, level):
    if up:
        _controller_up()
    notice = _add(signed_in, "mobalytics.gg").get_json()["notice"]
    assert notice["code"] == "allowlist.add.done" and notice["params"] == {"pattern": "mobalytics.gg"}
    assert notice["followup"]["code"] == code and notice["followup"]["level"] == level


def test_overview_groups_members_and_ungrouped_with_scope(signed_in):
    alex = make_user("kid1", "Alex")
    tablet = make_device("aa:bb:cc:dd:ee:01", label="Tablet")
    _add(signed_in, "a.example", group="Messenger Kids", access={**NOBODY, "user_ids": [alex]})
    _add(signed_in, "b.example", group="messenger   kids")  # joins the existing group (case-insensitive)
    _add(signed_in, "c.example", access={**NOBODY, "device_ids": [tablet]})
    _add(signed_in, "d.example")
    body = signed_in.get("/api/v1/allowlist").get_json()
    (group,) = body["groups"]
    assert group["name"] == "Messenger Kids" and body["group_names"] == ["Messenger Kids"]
    assert group["scope"] == {"is_global": False, "users": ["Alex"], "groups": [], "devices": []}
    assert [m["pattern_display"] for m in group["members"]] == ["a.example", "b.example"]
    by = {e["pattern_display"]: e["scope"] for e in body["ungrouped"]}
    assert by == {"c.example": {"is_global": False, "users": [], "groups": [], "devices": ["Tablet"]},
                  "d.example": {"is_global": False, "users": [], "groups": [], "devices": []}}
    # The joiner took the group's scope, not its own (empty) form selection.
    assert _q("SELECT COUNT(*) FROM user_adguard_allowlist") == [(2,)]


def test_add_in_a_group_names_it(signed_in):
    notice = _add(signed_in, "a.example", group=" Messenger   Kids ").get_json()["notice"]
    assert notice["code"] == "allowlist.add.done_in_group"
    assert notice["params"] == {"pattern": "a.example", "group": "Messenger Kids"}
    assert notice["text"] == "Added a.example to Global Always Allow (group “Messenger Kids”)."


def test_refusals(signed_in):
    _add(signed_in, r"app\-measurement\.com", is_regex=True)
    assert _err(_add(signed_in, r"app-measurement\.com", is_regex=True), 409)["code"] == "allowlist.add.duplicate"
    make_domain(r"curated\.example")
    error = _err(_add(signed_in, "curated.example"), 409)  # internal #45
    assert error["code"] == "allowlist.add.has_domain_row"
    assert "has its own entry on this page" in error["text"]
    assert _err(_add(signed_in, "https://x.example/"))["code"] == "patterns.looks_like_url"
    # A user deleted since the form loaded is skipped, not an error
    # (common/allowlist_groups._grant).
    assert _add(signed_in, "x.example", access={**NOBODY, "user_ids": [9999]}).status_code == 201
    assert _q("SELECT COUNT(*) FROM user_adguard_allowlist") == [(0,)]


def test_entry_detail_update_and_delete(signed_in):
    _add(signed_in, "old.example", note="n")
    entry = _id(r"old\.example")
    body = signed_in.get(f"/api/v1/allowlist/{entry}").get_json()
    assert body["entry"]["pattern_display"] == "old.example" and body["group"] is None
    assert body["access"] == NOBODY and body["all_groups"] == []
    resp = signed_in.patch(f"/api/v1/allowlist/{entry}", json={"pattern": "new.example", "note": " m "})
    assert resp.get_json()["notice"]["code"] == "allowlist.update.done" and "followup" in resp.get_json()["notice"]
    assert _q("SELECT pattern, note FROM adguard_allowlist") == [(r"new\.example", "m")]
    _add(signed_in, "other.example")
    error = _err(signed_in.patch(f"/api/v1/allowlist/{entry}", json={"pattern": "other.example"}), 409)
    assert error["code"] == "allowlist.update.duplicate"
    notice = signed_in.delete(f"/api/v1/allowlist/{entry}").get_json()["notice"]
    assert notice["text"] == "Removed new.example from Global Always Allow."
    assert _err(signed_in.get(f"/api/v1/allowlist/{entry}"), 404)["code"] == "allowlist.not_found"


def test_grouped_entry_access_is_refused(signed_in):
    """internal #27: the group owns who its members apply to."""
    _add(signed_in, "a.example", group="G")
    entry = _id(r"a\.example")
    assert _err(signed_in.put(f"/api/v1/allowlist/{entry}/access", json={"access": EVERYONE}), 409)["code"] == \
        "allowlist.access.in_group"


def test_ungrouped_entry_access_is_a_whole_replace(signed_in):
    a, b = make_device("aa:bb:cc:dd:ee:01"), make_device("aa:bb:cc:dd:ee:02")
    _add(signed_in, "a.example", access={**NOBODY, "device_ids": [a]})
    entry = _id(r"a\.example")
    resp = signed_in.put(f"/api/v1/allowlist/{entry}/access", json={"access": {**NOBODY, "device_ids": [b]}})
    assert resp.get_json()["notice"]["code"] == "allowlist.access.done"
    assert _q("SELECT device_id FROM device_adguard_allowlist") == [(b,)]


def test_put_in_and_take_out_of_a_group(signed_in):
    _add(signed_in, "a.example", group="G", access=EVERYONE)
    _add(signed_in, "b.example")
    group_id = _q("SELECT id FROM allowlist_groups")[0][0]
    b = _id(r"b\.example")
    notice = signed_in.put(f"/api/v1/allowlist/{b}/group", json={"group_id": group_id}).get_json()["notice"]
    assert notice["code"] == "allowlist.group.joined" and notice["params"] == {"name": "G"}
    assert _q("SELECT is_global FROM adguard_allowlist WHERE id = ?", (b,)) == [(1,)]  # took the group's scope
    assert _err(signed_in.put(f"/api/v1/allowlist/{b}/group", json={"group_id": 999}), 404)["code"] == \
        "allowlist.group.gone"
    a = _id(r"a\.example")
    signed_in.delete(f"/api/v1/allowlist/{a}/group")
    signed_in.delete(f"/api/v1/allowlist/{b}/group")
    assert _q("SELECT COUNT(*) FROM allowlist_groups") == [(0,)]  # emptied group removed
    assert _q("SELECT COUNT(*) FROM adguard_allowlist WHERE is_global = 1") == [(2,)]  # same people kept


def test_deleting_the_last_member_deletes_its_group(signed_in):
    _add(signed_in, "a.example", group="G")
    signed_in.delete(f"/api/v1/allowlist/{_id(r'a\.example')}")
    assert _q("SELECT COUNT(*) FROM allowlist_groups") == [(0,)]


def test_group_page_rename_access_and_delete(signed_in):
    alex = make_user("kid1")
    _add(signed_in, "a.example", group="G")
    _add(signed_in, "b.example", group="G")
    _add(signed_in, "c.example", group="Other")
    group_id = _q("SELECT id FROM allowlist_groups WHERE name = 'G'")[0][0]
    body = signed_in.get(f"/api/v1/allowlist-groups/{group_id}").get_json()
    assert body["group"] == {"id": group_id, "name": "G"} and len(body["members"]) == 2
    assert _err(signed_in.patch(f"/api/v1/allowlist-groups/{group_id}", json={"name": "  "}))["code"] == \
        "allowlist_groups.rename.required"
    error = _err(signed_in.patch(f"/api/v1/allowlist-groups/{group_id}", json={"name": "other"}), 409)
    assert error["code"] == "allowlist_groups.rename.taken" and error["params"] == {"name": "Other"}
    assert signed_in.patch(f"/api/v1/allowlist-groups/{group_id}", json={"name": "Renamed"}).status_code == 200
    resp = signed_in.put(f"/api/v1/allowlist-groups/{group_id}/access",
                         json={"access": {**NOBODY, "user_ids": [alex]}})
    assert resp.get_json()["notice"]["params"] == {"count": 2}
    assert _q("SELECT COUNT(*) FROM user_adguard_allowlist WHERE user_id = ?", (alex,)) == [(2,)]  # written through
    notice = signed_in.delete(f"/api/v1/allowlist-groups/{group_id}").get_json()["notice"]
    assert notice["params"] == {"name": "Renamed", "count": 2}
    assert _q("SELECT COUNT(*) FROM adguard_allowlist") == [(1,)]
    assert _err(signed_in.get(f"/api/v1/allowlist-groups/{group_id}"), 404)["code"] == "allowlist_groups.not_found"


def test_allowlist_needs_session_and_csrf(api_client, signed_in):
    client = signed_in.client
    assert client.post("/api/v1/allowlist", json={"pattern": "x.example", "access": NOBODY}).status_code == 403
    assert _q("SELECT COUNT(*) FROM adguard_allowlist") == [(0,)]


def test_allowlist_needs_a_session(api_client):
    assert api_client.get("/api/v1/allowlist").status_code == 401


def test_a_wildcard_covering_a_whole_ending_is_refused(signed_in):
    error = _err(_add(signed_in, "*.com", access=EVERYONE))
    assert error["code"] == "patterns.bad_wildcard" and error["field"] == "pattern"
    assert _q("SELECT COUNT(*) FROM adguard_allowlist") == [(0,)]


def test_unknown_entry_ids_are_404(signed_in):
    for method, path, body in [
        ("delete", "/api/v1/allowlist/999", None),
        ("patch", "/api/v1/allowlist/999", {"pattern": "x.example"}),
        ("put", "/api/v1/allowlist/999/access", {"access": NOBODY}),
        ("delete", "/api/v1/allowlist/999/group", None),
    ]:
        resp = getattr(signed_in, method)(path, **({"json": body} if body is not None else {}))
        assert resp.status_code == 404, path
        assert resp.get_json()["error"]["code"] == "allowlist.not_found"

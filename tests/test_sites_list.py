"""Rules > Sites (dashboard/services/sites.py): sites with a rule of their
own and Always Allow entries as one list."""
from __future__ import annotations

import pytest

import db
import matching
from api_factories import make_device, make_domain, make_group, make_user

NOBODY = {"is_global": False, "user_ids": [], "group_ids": [], "device_ids": []}
EVERYONE = {**NOBODY, "is_global": True}


def _exec(sql, params=()):
    conn = db.get_conn()
    try:
        conn.execute(sql, params)
    finally:
        conn.close()


def _always_allow(signed_in, pattern, access=NOBODY, group="", note=""):
    response = signed_in.post("/api/v1/allowlist", json={"pattern": pattern, "access": access, "group": group,
                                                         "note": note})
    assert response.status_code == 201, response.get_json()


def _list(signed_in, query=""):
    response = signed_in.get(f"/api/v1/domains?{query}")
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def _names(body):
    return [row.get("name") or row["pattern_display"] for row in body["items"]]


def test_a_rule_row_names_who_gets_the_site_and_counts_its_pages(signed_in):
    ava, ben = make_user("ava", "Ava"), make_user("ben", "Ben")
    tvs, tablet = make_group("TVs"), make_device(label="Tablet")
    site = make_domain(r"video\.example", mode="bump")
    for user in (ben, ava):
        _exec("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (user, site))
    _exec("INSERT INTO group_domains (group_id, domain_id) VALUES (?, ?)", (tvs, site))
    _exec("INSERT INTO device_domains (device_id, domain_id) VALUES (?, ?)", (tablet, site))
    for page in ("/a", "/b"):
        _exec("INSERT INTO domain_paths (domain_id, pattern) VALUES (?, ?)", (site, page))

    (row,) = _list(signed_in)["items"]
    assert row["type"] == "site" and row["mode"] == "bump" and row["page_count"] == 2
    assert row["applies_to"] == {"is_global": False, "users": ["Ava", "Ben"], "groups": ["TVs"],
                                 "devices": ["Tablet"]}


def test_rules_and_always_allow_are_one_list_with_everyones_first(signed_in):
    make_domain(r"library\.example")
    _always_allow(signed_in, "school.example", EVERYONE, note="Homework")
    _always_allow(signed_in, "chat-a.example", group="Chat app")
    _always_allow(signed_in, "chat-b.example", group="Chat app")

    body = _list(signed_in)
    assert _names(body) == ["school.example", "Chat app", "library.example"]
    school, chat, _ = body["items"]
    assert school["type"] == "always_allow" and school["note"] == "Homework"
    assert school["applies_to"]["is_global"] is True
    assert (chat["type"], chat["site_count"], chat["found"]) == ("always_allow_group", 2, [])
    assert body["page"]["total"] == 3


@pytest.mark.parametrize("query, names, found", [
    ("chat-b", ["Chat app"], ["chat-b.example"]),
    ("chat app", ["Chat app"], []),
    ("homework", ["school.example"], None),
    ("*.library", ["*.library.example"], None),
    ("nothing", [], None),
])
def test_a_search_finds_a_site_inside_a_group_and_shows_the_group(signed_in, query, names, found):
    make_domain(matching.wildcard_to_pattern("*.library.example"))
    _always_allow(signed_in, "school.example", EVERYONE, note="Homework")
    _always_allow(signed_in, "chat-a.example", group="Chat app")
    _always_allow(signed_in, "chat-b.example", group="Chat app")

    body = _list(signed_in, f"q={query}")
    assert _names(body) == names
    if found is not None:
        assert body["items"][0]["found"] == found


def test_a_person_sees_their_rules_their_always_allow_and_everyones(signed_in):
    ava, ben = make_user("ava", "Ava"), make_user("ben", "Ben")
    hers = make_domain(r"hers\.example")
    make_domain(r"other\.example")
    _exec("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (ava, hers))
    _always_allow(signed_in, "chat.example", {**NOBODY, "user_ids": [ava]}, group="Chat app")
    _always_allow(signed_in, "game.example", {**NOBODY, "user_ids": [ben]}, group="Game")
    _always_allow(signed_in, "mail.example", {**NOBODY, "user_ids": [ben]})
    _always_allow(signed_in, "school.example", EVERYONE)

    assert _names(_list(signed_in, f"target=user:{ava}")) == ["school.example", "Chat app", "hers.example"]


def test_a_never_checked_site_is_everyones_whoever_it_names(signed_in):
    ava, ben = make_user("ava", "Ava"), make_user("ben", "Ben")
    site = make_domain(r"video\.example", mode="trusted")
    _exec("INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", (ava, site))
    make_domain(r"another\.example")

    first, other = _list(signed_in)["items"]
    assert (first["id"], first["applies_to"]["is_global"]) == (site, True), "with Everyone's, at the top"
    assert other["applies_to"]["is_global"] is False
    assert _names(_list(signed_in, f"target=user:{ben}")) == ["video.example"]

    csv = signed_in.get("/api/v1/domains/export.csv").get_data(as_text=True)
    assert "trusted,Everyone," in csv


def test_whether_there_is_a_rule_to_change_leaves_always_allowed_sites_out(signed_in):
    _always_allow(signed_in, "school.example", EVERYONE)
    assert _list(signed_in)["any_rules"] is False

    make_domain(r"library\.example")
    assert _list(signed_in)["any_rules"] is True
    assert _list(signed_in, "q=school")["any_rules"] is False


def test_only_rules_leaves_always_allow_out_of_the_list_and_its_pages(signed_in):
    for number in range(30):
        make_domain(rf"site{number:02}\.example")
    _always_allow(signed_in, "school.example", EVERYONE)

    body = _list(signed_in, "only=rules&per_page=25&page=2")
    assert _names(body) == [f"site{number}.example" for number in range(25, 30)]
    assert body["page"]["total"] == 30
    assert _list(signed_in)["page"]["total"] == 31


def test_an_integrations_own_sites_stay_out(signed_in):
    make_domain(r"player\.example", protected=1)
    assert _list(signed_in)["items"] == [] and _list(signed_in)["any_exist"] is False
    _always_allow(signed_in, "school.example")
    assert _list(signed_in)["any_exist"] is True

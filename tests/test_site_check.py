"""Rules > "Can they open it?" (dashboard/services/site_check.py): the
Kids Dashboard's own answer for each of a person's devices, the rule behind
it, and what "Allow for" would change."""
from __future__ import annotations

import base64

import pytest

import db
import matching
import tunnel
from services import devices, pausing
from services.result import ServiceError
from services.site_check import PersonSiteCheck
from compiled_policy import CompiledPolicy
from test_integration_registry import _with_example_site
from test_kid_home import (
    ADULT_LIST, EVERY_DAY, FRIDAY_1PM, SAFETY_LIST, WEEKDAYS, FakeLists, _category, _device, _gate, _person,
    _schedule, _youtube_on,
)

PHONE = {"label": "Phone", "mac": "aa:bb:cc:dd:ee:22", "ip": "192.168.1.200"}


@pytest.fixture
def ava(conn):
    """Ava, with one tablet."""
    user_id = _person(conn, "Ava", "ava")
    _device(conn, user_id=user_id)
    return user_id


@pytest.fixture
def lists(conn, monkeypatch):
    return FakeLists(conn, monkeypatch, {"adult.example": ADULT_LIST, "ads.example": SAFETY_LIST})


def _checked(conn, user_id, site):
    return PersonSiteCheck(conn, user_id, FRIDAY_1PM).view(site)


def _answer(conn, user_id, site):
    (answer,) = _checked(conn, user_id, site)["answers"]
    return answer


def _insert(conn, sql, *params):
    row_id = conn.execute(sql, params).lastrowid
    conn.commit()
    return row_id


def _domain(conn, pattern, mode="splice", kind="generic"):
    return _insert(conn, "INSERT INTO domains (pattern, mode, kind, created_at) VALUES (?, ?, ?, ?)",
                   pattern, mode, kind, db.now_iso())


def _always_allow(conn, pattern, user_id=None):
    entry = _insert(conn, "INSERT INTO adguard_allowlist (pattern, created_at) VALUES (?, ?)", pattern, db.now_iso())
    if user_id is not None:
        _insert(conn, "INSERT INTO user_adguard_allowlist (user_id, allowlist_id) VALUES (?, ?)", user_id, entry)
    return entry


def test_a_site_nothing_blocks_opens_and_has_no_rule_to_name(conn, ava, lists):
    assert _checked(conn, ava, "https://Fine.example/page") == {
        "host": "fine.example", "person": {"id": ava, "name": "Ava"}, "enforced": False,
        "answers": [{
            "devices": ["Tablet"], "verdict": "allowed", "unsure": None, "cause": None, "until": None, "inside": None,
            "service": None, "rule": None, "allow": None,
        }],
    }


def test_a_category_a_schedule_blocks_names_the_schedule_its_end_and_a_new_always_allow(conn, ava, lists):
    school = _schedule(conn, "School", [(WEEKDAYS, "08:00", "15:00")], user_id=ava)
    _gate(conn, school, _category(conn, "Social media", r"social\.example"))
    answer = _answer(conn, ava, "social.example")

    assert answer["verdict"] == "blocked_now" and answer["until"] == "2026-10-09T19:00:00Z"
    assert answer["cause"] == {"kind": "schedule", "name": "School", "category": "Social media"}
    assert answer["rule"] == {"kind": "schedule", "id": school, "path": None}
    assert answer["allow"] == {
        "how": "new", "id": None, "site": "social.example", "category": "Social media",
    }


def test_a_category_always_blocked_names_the_category(conn, ava, lists):
    games = _category(conn, "Games", r"games\.example", user_id=ava)

    assert _answer(conn, ava, "games.example")["rule"] == {"kind": "category", "id": games, "path": None}


def test_a_name_under_a_blocked_one_offers_the_name_the_category_lists(conn, ava, lists):
    _category(conn, "Games", r"games\.example", user_id=ava)

    assert _answer(conn, ava, "play.games.example")["allow"] == {
        "how": "new", "id": None, "site": "games.example", "category": "Games",
    }


def test_an_always_allow_entry_for_others_is_added_to_and_a_grouped_one_is_opened(conn, ava, lists):
    _category(conn, "Games", r"games\.example", user_id=ava)
    ben = _person(conn, "Ben", "ben")
    entry = _always_allow(conn, r"games\.example", ben)
    assert _answer(conn, ava, "games.example")["allow"] == {
        "how": "entry", "id": entry, "site": "games.example", "category": "Games",
    }

    group = _insert(conn, "INSERT INTO allowlist_groups (name, created_at) VALUES ('Puzzles', ?)", db.now_iso())
    _insert(conn, "UPDATE adguard_allowlist SET allowlist_group_id = ? WHERE id = ?", group, entry)
    offer = _answer(conn, ava, "games.example")["allow"]
    assert (offer["how"], offer["id"]) == ("group", group)


def test_a_site_with_a_rule_of_its_own_is_allowed_on_that_rule(conn, ava, lists):
    site = _domain(conn, r"private\.example")
    answer = _answer(conn, ava, "www.private.example")

    assert answer["cause"]["kind"] == "domain"
    assert answer["rule"] == {"kind": "site", "id": site, "path": None}
    assert answer["allow"] == {"how": "site", "id": site, "site": "private.example", "category": ""}

    _insert(conn, "INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", ava, site)
    given = _answer(conn, ava, "private.example")
    assert (given["verdict"], given["rule"]["id"], given["allow"]) == ("allowed", site, None)


def _give_site(conn, user_id, site):
    _insert(conn, "INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", user_id, site)


def test_a_never_checked_site_opens_for_a_person_it_does_not_name(conn, ava, lists):
    site = _domain(conn, r"video\.example", mode="trusted")
    _give_site(conn, _person(conn, "Ben", "ben"), site)
    answer = _answer(conn, ava, "video.example")

    assert (answer["verdict"], answer["cause"], answer["allow"]) == ("allowed", None, None)
    assert answer["rule"] == {"kind": "site", "id": site, "path": None}


def test_a_never_checked_site_a_category_lists_is_allowed_on_its_own_rule(conn, ava, lists):
    films = _category(conn, "Films", r"video\.example", user_id=ava)
    site = _domain(conn, r"video\.example", mode="trusted")
    _always_allow(conn, r"video\.example", ava)
    answer = _answer(conn, ava, "video.example")

    assert (answer["cause"]["kind"], answer["rule"]["id"]) == ("category", films)
    assert answer["allow"] == {"how": "site", "id": site, "site": "video.example", "category": ""}


def test_a_site_whose_own_rule_leaves_the_child_out_is_blocked_even_when_always_allowed(conn, ava, lists):
    site = _domain(conn, r"private\.example")
    _always_allow(conn, r"private\.example", ava)
    _always_allow(conn, r"www\.private\.example", ava)

    for host in ("private.example", "www.private.example"):
        answer = _answer(conn, ava, host)
        assert (answer["verdict"], answer["cause"]["kind"], answer["rule"]["id"]) == ("blocked", "domain", site)
        assert answer["allow"] == {"how": "site", "id": site, "site": "private.example", "category": ""}


def test_only_the_category_that_blocks_it_decides_which_name_to_allow(conn, ava, lists):
    """Another child's category lists the wider name: no reason to allow all of it for Ava."""
    _category(conn, "Everything there", r"games\.example", user_id=_person(conn, "Ben", "ben"))
    _category(conn, "Chess", r"chess\.games\.example", user_id=ava)

    assert _answer(conn, ava, "chess.games.example")["allow"]["site"] == "chess.games.example"


def _do(conn, offer, user_id):
    """What the page does with an offer."""
    if offer["how"] == "site":
        _give_site(conn, user_id, offer["id"])
    elif offer["how"] == "entry":
        _insert(conn, "INSERT INTO user_adguard_allowlist (user_id, allowlist_id) VALUES (?, ?)", user_id, offer["id"])
    else:
        assert offer["how"] == "new"
        _always_allow(conn, matching.wildcard_to_pattern(offer["site"]), user_id)


@pytest.mark.parametrize("own, always_allowed, listed, host", [
    ("splice", None, None, "www.site.example"),
    ("splice", r"site\.example", None, "site.example"),
    ("trusted", None, r"site\.example", "site.example"),
    ("trusted", r"site\.example", r"site\.example", "www.site.example"),
    ("trusted", None, r"www\.site\.example", "www.site.example"),
    (None, None, r"site\.example", "www.site.example"),
    (None, r"site\.example", r"site\.example", "site.example"),
    (None, r"www\.site\.example", r"site\.example", "www.site.example"),
])
@pytest.mark.parametrize("threshold", [matching.MAX_SCOPED_CATEGORY_DOMAINS, 0], ids=["small", "big"])
def test_what_is_offered_really_opens_the_site_in_the_dns_policy(
    conn, monkeypatch, tmp_path, lists, own, always_allowed, listed, host, threshold,
):
    """Held to the policy the controller compiles, before and after."""
    monkeypatch.setattr(matching, "MAX_SCOPED_CATEGORY_DOMAINS", threshold)
    ben, ava = _person(conn, "Ben", "ben"), _person(conn, "Ava", "ava")
    _device(conn, user_id=ava, **PHONE)
    if own:
        _give_site(conn, ben, _domain(conn, r"site\.example", mode=own))
    if always_allowed:
        _always_allow(conn, always_allowed, ben)
    if listed:
        _category(conn, "Films", listed, user_id=ava)

    def blocked():
        found = CompiledPolicy(conn, tmp_path, FRIDAY_1PM).blocks(PHONE["ip"], host)
        lists.blocked = {host: ADULT_LIST} if found else {}
        return found

    assert blocked()
    answer = _answer(conn, ava, host)
    assert answer["verdict"] == "blocked"
    _do(conn, answer["allow"], ava)

    assert not blocked()
    assert _answer(conn, ava, host)["verdict"] == "allowed"


def test_a_site_open_page_by_page_says_how_many_pages(conn, ava, lists):
    site = _domain(conn, r"shows\.example", mode="bump")
    _insert(conn, "INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", ava, site)
    assert _answer(conn, ava, "shows.example")["inside"] == {"pages": 0, "service": None}

    _insert(conn, "INSERT INTO domain_paths (domain_id, pattern) VALUES (?, '^/one')", site)
    assert _answer(conn, ava, "shows.example")["inside"] == {"pages": 1, "service": None}


def test_a_page_by_page_site_on_a_device_without_the_certificate_offers_no_allow(conn, ava, lists):
    site = _domain(conn, r"shows\.example", mode="bump")
    _insert(conn, "INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", ava, site)
    _insert(conn, "UPDATE devices SET bump_enabled = 0")
    answer = _answer(conn, ava, "shows.example")

    assert (answer["cause"]["kind"], answer["rule"]["kind"], answer["allow"]) == ("needs_certificate", "device", None)


def test_what_an_integration_decides_leads_to_its_page_and_offers_no_allow(conn, ava, lists, monkeypatch):
    entry = _with_example_site(monkeypatch)
    db.set_setting(conn, entry.enabled_setting, "1")
    _insert(conn, "INSERT INTO integration_people (integration, user_id) VALUES (?, ?)", entry.key, ava)
    denied = _answer(conn, ava, "chat.example.net")
    assert denied["rule"] == {"kind": "integration", "id": None, "path": "integrations/examplechat"}
    assert (denied["service"], denied["allow"]) == ("ExampleChat", None)

    site = _domain(conn, entry.site.domain_pattern, mode="bump")
    conn.execute("UPDATE domains SET protected = 1 WHERE id = ?", (site,))
    assert _answer(conn, ava, "chat.example.com")["allow"] is None
    _insert(conn, "INSERT INTO user_domains (user_id, domain_id) VALUES (?, ?)", ava, site)
    assert _answer(conn, ava, "chat.example.com")["inside"] == {"pages": None, "service": "ExampleChat"}

    _youtube_on(conn, ava)
    watched = _answer(conn, ava, "youtube.com")
    assert (watched["verdict"], watched["service"], watched["rule"]["path"]) == (
        "watch_page", "YouTube", "integrations/youtube")


def test_no_internet_and_each_kind_of_pause_name_what_to_open_and_offer_no_allow(conn, ava, lists):
    bedtime = _schedule(conn, "Bedtime", [(EVERY_DAY, "12:00", "14:00")], user_id=ava, lockout=1)

    def rule():
        answer = _answer(conn, ava, "fine.example")
        assert answer["allow"] is None
        return answer["rule"]["kind"], answer["rule"]["id"]

    assert rule() == ("schedule", bedtime)

    # A child's pause and the house's mark each device too, which then isn't the one to resume.
    tablet = conn.execute("SELECT id FROM devices").fetchone()["id"]
    devices.pause_device(conn, tablet)
    assert rule() == ("device", tablet)
    pausing.pause_user(conn, ava)
    assert rule() == ("person", ava)
    devices.pause_all(conn, None)
    assert rule() == ("household", None)


def test_a_filter_list_or_a_category_list_block_can_be_allowed(conn, ava, lists):
    ads = _answer(conn, ava, "ads.example")
    assert (ads["rule"]["kind"], ads["allow"]["how"]) == ("filters", "new")

    adult = conn.execute("SELECT id FROM categories WHERE name = 'Adult'").fetchone()["id"]
    assert _answer(conn, ava, "adult.example")["rule"] == {"kind": "category", "id": adult, "path": None}


def test_devices_that_agree_share_an_answer_and_others_get_their_own(conn, ava, lists):
    _device(conn, user_id=ava, **PHONE)
    (answer,) = _checked(conn, ava, "fine.example")["answers"]
    assert answer["devices"] == ["Phone", "Tablet"]
    assert [client for _, client in lists.asked] == [PHONE["ip"], "127.0.0.1"]

    _insert(conn, "UPDATE devices SET ignored = 1 WHERE label = 'Phone'")
    answers = _checked(conn, ava, "fine.example")["answers"]
    assert [(a["devices"], a["verdict"]) for a in answers] == [(["Phone"], "not_filtered"), (["Tablet"], "allowed")]


def test_when_the_lists_cannot_be_asked_the_answer_is_unknown_and_says_why(conn, ava, lists):
    lists.down = True
    _device(conn, user_id=ava, **PHONE)
    (answer,) = _checked(conn, ava, "fine.example")["answers"]
    assert (answer["verdict"], answer["unsure"]) == ("unknown", "no_answer")
    assert len(lists.asked) == 1, "one failure is enough; a parent is waiting"

    lists.down = False
    _insert(conn, "UPDATE device_bindings SET active = 0")
    (answer,) = _checked(conn, ava, "fine.example")["answers"]
    assert (answer["verdict"], answer["unsure"]) == ("unknown", "no_address")


def _protect_away_from_home(conn, user_id):
    device_id = conn.execute("SELECT id FROM devices WHERE user_id = ?", (user_id,)).fetchone()["id"]
    db.set_setting(conn, tunnel.ENABLED_SETTING, "1")
    return tunnel.create_peer(conn, device_id, base64.b64encode(bytes(32)).decode())


def test_a_phone_away_from_home_is_asked_about_at_its_tunnel_address(conn, ava, lists):
    peer = _protect_away_from_home(conn, ava)
    _insert(conn, "UPDATE device_bindings SET active = 0")
    answer = _answer(conn, ava, "ads.example")

    assert [client for _, client in lists.asked] == [peer]
    assert (answer["verdict"], answer["unsure"], answer["rule"]["kind"]) == ("blocked", None, "filters")

    db.set_setting(conn, tunnel.ENABLED_SETTING, "0")
    assert _answer(conn, ava, "ads.example")["unsure"] == "no_address"


def test_the_dns_policy_judges_a_phones_home_and_tunnel_addresses_alike(conn, ava, lists, tmp_path):
    """So it doesn't matter which one is asked about while an old home
    address still counts as the phone's."""
    ben = _person(conn, "Ben", "ben")
    phone = _device(conn, user_id=ava, **PHONE)
    db.set_setting(conn, tunnel.ENABLED_SETTING, "1")
    peer = tunnel.create_peer(conn, phone, base64.b64encode(bytes(32)).decode())
    school = _schedule(conn, "School", [(WEEKDAYS, "08:00", "15:00")], user_id=ava)
    _gate(conn, school, _category(conn, "Social media", r"social\.example"))
    _category(conn, "Games", r"games\.example", user_id=ava)
    _category(conn, "Chess", r"chess\.example", user_id=ava)
    _always_allow(conn, r"chess\.example", ava)
    _give_site(conn, ben, _domain(conn, r"private\.example"))
    _give_site(conn, ava, _domain(conn, r"library\.example"))
    policy = CompiledPolicy(conn, tmp_path, FRIDAY_1PM)

    sites = ("social.example", "games.example", "chess.example", "private.example", "library.example", "fine.example")
    at_home = [policy.blocks(PHONE["ip"], site) for site in sites]
    assert at_home == [True, True, False, True, False, False]
    assert [policy.blocks(peer, site) for site in sites] == at_home


def test_a_device_nobody_signed_in_on_is_unsure_only_where_the_rules_let_the_site_through(conn, ava, lists):
    _category(conn, "Games", r"games\.example", user_id=ava)
    _insert(conn, "UPDATE devices SET is_authenticated = 0")

    assert _answer(conn, ava, "fine.example")["unsure"] == "signing_in"
    assert _answer(conn, ava, "games.example")["unsure"] is None


def test_a_category_over_the_threshold_is_the_dns_apps_to_decide(conn, ava, lists, monkeypatch):
    big = _category(conn, "Big", r"big\.example", user_id=ava)
    monkeypatch.setattr(matching, "MAX_SCOPED_CATEGORY_DOMAINS", 0)
    assert _answer(conn, ava, "big.example")["verdict"] == "allowed", "an Always Allow entry lifted it there"

    lists.blocked["big.example"] = ADULT_LIST
    blocked = _answer(conn, ava, "big.example")
    assert (blocked["verdict"], blocked["rule"]["id"]) == ("blocked", big)

    lists.down = True
    assert _answer(conn, ava, "big.example")["verdict"] == "unknown"


def test_a_person_with_no_devices_has_no_answers(conn, lists):
    assert _checked(conn, _person(conn, "Chloe", "chloe"), "fine.example")["answers"] == []


def test_a_check_changes_nothing_so_it_never_shows_as_the_childs_activity(conn, ava, lists):
    _category(conn, "Games", r"games\.example", user_id=ava)
    before = "\n".join(conn.iterdump())
    _checked(conn, ava, "games.example")
    _checked(conn, ava, "fine.example")

    assert "\n".join(conn.iterdump()) == before


def test_the_endpoint_answers_a_signed_in_admin_and_refuses_what_it_cannot_check(signed_in):
    conn = db.get_conn()
    ava = _person(conn, "Ava", "ava")
    _device(conn, user_id=ava)
    _category(conn, "Games", r"games\.example", user_id=ava)
    conn.close()
    answer = signed_in.get(f"/api/v1/site-check?user={ava}&site=games.example").get_json()
    assert answer["answers"][0]["cause"]["name"] == "Games"

    not_a_site = signed_in.get(f"/api/v1/site-check?user={ava}&site=games")
    assert not_a_site.status_code == 400 and not_a_site.get_json()["error"]["code"] == "kids.check.not_a_site"
    for user in ("", "x", "9999"):
        nobody = signed_in.get(f"/api/v1/site-check?user={user}&site=games.example")
        assert nobody.status_code == 404 and nobody.get_json()["error"]["code"] == "users.not_found"


def test_the_endpoint_needs_a_signed_in_admin(api_client):
    assert api_client.get("/api/v1/site-check?user=1&site=games.example").status_code == 401


def test_the_dashboards_answer_for_the_same_device_is_the_childs_own(conn, ava, lists):
    from services.dns_list_check import FilterLists
    from services.kid_home import KidDevice, SiteCheck

    _category(conn, "Games", r"games\.example", user_id=ava)
    _domain(conn, r"private\.example")
    for site in ("fine.example", "games.example", "private.example", "adult.example", "ads.example"):
        answer = _answer(conn, ava, site)
        childs = SiteCheck(conn, KidDevice.at(conn, "127.0.0.1"), FRIDAY_1PM, FilterLists(conn, "127.0.0.1")).check(site)
        assert {key: answer[key] for key in ("verdict", "cause", "until")} == {
            key: childs[key] for key in ("verdict", "cause", "until")}


def test_a_site_that_is_not_one_is_refused_with_the_field_at_fault(conn, ava, lists):
    with pytest.raises(ServiceError) as refused:
        _checked(conn, ava, "not a site")

    assert refused.value.field == "site"

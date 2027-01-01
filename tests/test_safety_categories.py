"""Safety scanning's words and categories on the box (internal #534 slice 3a,
the internal design notes 5 and 13): a finding may carry a picture's
words; an admin at home chooses which categories push, are only listed, or
are off; and no choice changes which pictures the box takes."""
from __future__ import annotations

import json

import pytest

import backup
import db
from services.safety_categories import CATEGORIES, HANDLINGS, OF_WORDS, SafetyCategories
from services.safety_findings import Finding
from test_managed_devices import (  # noqa: F401 -- fixtures
    Phone, _row, _token, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready,
)
from test_safety_findings import FOUND_MS, RECORD, _alert, _banner, _deletion, _events, _list, _send, sender  # noqa: F401
from test_safety_media import MARKER, _announce, _code, _photo, _upload, scanning, volumes  # noqa: F401 -- fixtures
from webapi import remote_policy

WORDS = {"words": "a line before\nyou should not be here\na line after", "flagged_lines": ["you should not be here"],
         "categories": ["bullying", "profanity"], "flagged_by": "words"}
BEFORE_QUIET = 4


def _set(client, device, category, handling):
    return client.put(f"/api/v1/devices/{device}/managed/safety/categories",
                      json={"category": category, "handling": handling})


def _managed(client, device) -> dict:
    return client.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]


def _handlings(client, device) -> dict:
    return {row["category"]: row["handling"] for row in _managed(client, device)["safety"]["categories"]}


def _policy(phone) -> dict:
    return phone.heartbeat().get_json()["policy"]


def _changed(device):
    return _row("managed_devices", device)["safety_changed_ms"]


def _words(phone_id="w-1", category="bullying", **changes) -> dict:
    return _alert(phone_id, kind="other_flag", category=category, **{**WORDS, "categories": [category], **changes})


def test_every_category_starts_at_push(enrolled, signed_in):
    device, phone = enrolled

    assert _handlings(signed_in, device) == {category: "push" for category in CATEGORIES}
    assert _policy(phone)["safety_off"] == []


@pytest.mark.parametrize("handling, words", [("list", "to be listed only"), ("off", "off")])
def test_a_choice_is_kept_and_says_who(enrolled, signed_in, handling, words):
    device, _phone = enrolled

    assert _set(signed_in, device, "self_harm", handling).status_code == 200

    assert _handlings(signed_in, device) == {**dict.fromkeys(CATEGORIES, "push"), "self_harm": handling}
    assert _events() == [("info", f"admin set Spare phone's safety alerts for self harm {words}.")]


def test_back_to_push(enrolled, signed_in):
    device, phone = enrolled
    _set(signed_in, device, "drugs", "off")

    assert _set(signed_in, device, "drugs", "push").status_code == 200

    assert _handlings(signed_in, device)["drugs"] == "push"
    assert _policy(phone)["safety_off"] == []
    assert _events()[-1] == ("info", "admin set Spare phone's safety alerts for drugs to push.")


@pytest.mark.parametrize("handling", HANDLINGS)
def test_the_same_choice_again_changes_nothing(scanning, signed_in, handling):
    device, phone = scanning
    _set(signed_in, device, "drugs", handling)
    phone.heartbeat()
    before = _events()

    assert _set(signed_in, device, "drugs", handling).status_code == 200

    assert _events() == before
    assert _changed(device) is None


def test_what_is_off_is_in_the_phones_policy(enrolled, signed_in):
    device, phone = enrolled
    for category in ("profanity", "drugs"):
        _set(signed_in, device, category, "off")
    _set(signed_in, device, "bullying", "list")

    assert _policy(phone)["safety_off"] == ["drugs", "profanity"]


@pytest.mark.parametrize("first, then, woken", [
    ("push", "off", True), ("off", "push", True), ("off", "list", True), ("push", "list", False), ("list", "push", False),
])
def test_the_phone_hears_at_once_only_what_it_applies(scanning, signed_in, first, then, woken):
    device, phone = scanning
    _set(signed_in, device, "drugs", first)
    phone.heartbeat()
    assert _changed(device) is None

    _set(signed_in, device, "drugs", then)

    assert (_changed(device) is not None) is woken


def test_a_phone_that_doesnt_scan_isnt_woken(enrolled, signed_in):
    device, _phone = enrolled

    _set(signed_in, device, "drugs", "off")

    assert _changed(device) is None


def test_possible_sexual_pictures_are_never_off(enrolled, signed_in):
    device, phone = enrolled

    refused = _set(signed_in, device, "nudity", "off")

    assert (refused.status_code, _code(refused)) == (400, "managed.safety.category_never_off")
    assert _set(signed_in, device, "nudity", "list").status_code == 200
    assert _policy(phone)["safety_off"] == []


@pytest.mark.parametrize("category, handling", [("gossip", "push"), ("drugs", "loud"), (None, "push"), ("drugs", None)])
def test_what_isnt_a_choice_is_refused(enrolled, signed_in, category, handling):
    device, _phone = enrolled

    assert _set(signed_in, device, category, handling).status_code == 400
    assert _events() == []


def test_a_phone_that_isnt_managed_is_refused(ready, signed_in):
    refused = _set(signed_in, ready, "drugs", "list")

    assert (refused.status_code, _code(refused)) == (404, "managed.not_managed")


def test_enrolled_again_the_phone_starts_with_everything_pushing(enrolled, signed_in, api_client):
    device, _phone = enrolled
    _set(signed_in, device, "drugs", "off")

    again = Phone(api_client)
    assert again.enrol(_token(device)).status_code == 201

    assert _policy(again)["safety_off"] == []


def test_choices_are_made_at_home_only():
    assert remote_policy.AT_HOME_ONLY["put_device_managed_safety_category"] == "safety"


def test_another_phones_choices_stay_as_they_are(enrolled, signed_in):
    device, _phone = enrolled

    def other(conn):
        second = conn.execute("INSERT INTO devices (mac_address, label, created_at) VALUES ('02:00:00:00:00:97', 'B', ?)",
                              (db.now_iso(),)).lastrowid
        conn.execute("INSERT INTO managed_devices (device_id, signing_key, app_version, enrolled_at) "
                     "VALUES (?, 'x', '1.0', ?)", (second, db.now_iso()))
        return second

    second = _with_conn(other)
    _set(signed_in, device, "drugs", "off")

    assert _handlings(signed_in, second)["drugs"] == "push"


def test_a_listed_finding_makes_no_push_and_no_banner(enrolled, signed_in, sender):
    device, phone = enrolled
    _set(signed_in, device, "bullying", "list")

    assert _send(phone, _words()).get_json() == {"received": ["w-1"]}

    assert sender.sent == []
    assert _banner(signed_in) == []
    alerts = _list(signed_in, device)
    assert [(alert["category"], alert["state"]) for alert in alerts] == [("bullying", "new")]
    assert _events()[-1] == ("info", f"Safety scanning listed an item on Spare phone (alert {alerts[0]['id']}).")


def test_one_that_pushes_among_listed_ones(enrolled, signed_in, sender):
    device, phone = enrolled
    _set(signed_in, device, "profanity", "list")

    _send(phone, _words("w-1", "profanity"), _words("w-2", "self_harm"), _words("w-3", "profanity"))

    loud = {alert["category"]: alert["id"] for alert in _list(signed_in, device)}["self_harm"]
    assert sender.sent == ["OptiGate: an item on Spare phone was flagged. Open OptiGate."]
    assert _banner(signed_in) == [{"device_id": device, "user_id": None, "label": "Spare phone", "new": 1}]
    assert ("error", f"Safety scanning flagged an item on Spare phone (alert {loud}).") in _events()
    assert any(severity == "info" and "listed 2 items" in message for severity, message in _events())


@pytest.mark.parametrize("chosen, pushes", [
    ({"bullying": "list"}, 1), ({"bullying": "list", "profanity": "list"}, 0), ({"bullying": "off"}, 1),
    ({"bullying": "off", "profanity": "list"}, 0),
])
def test_the_loudest_of_its_categories_decides(enrolled, signed_in, sender, chosen, pushes):
    device, phone = enrolled
    for category, handling in chosen.items():
        _set(signed_in, device, category, handling)

    _send(phone, _words(categories=["bullying", "profanity"]))

    assert len(sender.sent) == pushes
    assert len(_list(signed_in, device)) == 1


def test_a_category_the_box_doesnt_know_pushes(enrolled, signed_in, sender):
    device, phone = enrolled

    _send(phone, _words(category="a_newer_one"))

    assert len(sender.sent) == 1


def test_one_that_is_off_is_dropped_and_the_phone_may_forget_it(enrolled, signed_in, sender):
    device, phone = enrolled
    _set(signed_in, device, "bullying", "off")

    assert _send(phone, _words("w-1"), _words("w-2", "drugs")).get_json() == {"received": ["w-1", "w-2"]}

    assert [alert["category"] for alert in _list(signed_in, device)] == ["drugs"]
    assert _with_conn(lambda conn: conn.execute("SELECT COUNT(*) FROM managed_safety_alerts").fetchone()[0]) == 1


def test_a_sexual_path_finding_is_never_dropped(enrolled, signed_in, sender):
    """Even from an app that names something else that is off."""
    device, phone = enrolled
    _set(signed_in, device, "drugs", "off")

    _send(phone, _alert("a-1", category="drugs"))

    assert [alert["kind"] for alert in _list(signed_in, device)] == ["sexual_path"]


def test_deletions_are_told_whatever_is_chosen(enrolled, signed_in, sender):
    device, phone = enrolled
    for category in CATEGORIES:
        _set(signed_in, device, category, "list")

    _send(phone, _deletion("d-1"))

    assert len(sender.sent) == 1
    assert _banner(signed_in) == [{"device_id": device, "user_id": None, "label": "Spare phone", "new": 1}]


def test_the_words_are_shown_only_when_opened(enrolled, signed_in, sender):
    device, phone = enrolled

    _send(phone, _words())

    listed = _list(signed_in, device)
    assert WORDS["flagged_lines"][0] not in json.dumps(listed)
    opened = signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{listed[0]['id']}/open").get_json()["alert"]
    assert {name: opened["record"][name] for name in WORDS} == {**WORDS, "categories": ["bullying"]}


def test_the_words_are_in_no_push_event_backup_or_log(enrolled, signed_in, sender, caplog):
    device, phone = enrolled
    secret = "zebra crossing seventeen"

    _send(phone, _words(words=secret, flagged_lines=[secret]))
    alert_id = _list(signed_in, device)[0]["id"]
    signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert_id}/open")

    assert secret not in " ".join(sender.sent) + json.dumps(_events()) + caplog.text
    assert "managed_safety_alerts" in backup.EXCLUDED_TABLES


@pytest.mark.parametrize("changes", [
    pytest.param({"words": "x" * 2001}, id="too-many-words"),
    pytest.param({"words": ["a"]}, id="words-not-text"),
    pytest.param({"flagged_lines": "a line"}, id="lines-not-a-list"),
    pytest.param({"flagged_lines": ["x"] * 21}, id="too-many-lines"),
    pytest.param({"flagged_lines": ["x" * 513]}, id="line-too-long"),
    pytest.param({"flagged_lines": [1]}, id="line-not-text"),
    pytest.param({"categories": []}, id="no-category"),
    pytest.param({"categories": ["drugs"]}, id="without-its-own-category"),
    pytest.param({"categories": ["bullying", "A B"]}, id="category-not-a-word"),
    pytest.param({"categories": "bullying"}, id="categories-not-a-list"),
    pytest.param({"categories": ["bullying"] + [f"c_{chr(97 + n)}" for n in range(16)]}, id="too-many-categories"),
    pytest.param({"flagged_by": "both"}, id="flagged-by-something-else"),
])
def test_words_that_arent_as_agreed_are_never_kept(enrolled, signed_in, changes):
    device, phone = enrolled

    assert _send(phone, _words(**changes)).status_code == 200
    assert _list(signed_in, device) == []


@pytest.mark.parametrize("name", sorted(WORDS))
def test_only_a_finding_has_words(name):
    with pytest.raises(ValueError):
        Finding("d-1", "deleted_unscanned", None, FOUND_MS, {name: WORDS[name]})


def test_the_longest_words_are_taken(enrolled, signed_in, sender):
    device, phone = enrolled

    assert _send(phone, _words(words="x" * 2000, flagged_lines=["x" * 512] * 20)).status_code == 200


def test_a_batch_waitress_would_write_to_a_file_is_refused(enrolled, signed_in):
    device, phone = enrolled
    batch = [_words(f"w-{n}", words="x" * 2000, flagged_lines=["x" * 512] * 20) for n in range(50)]

    assert _send(phone, *batch).status_code == 413
    assert _list(signed_in, device) == []


@pytest.mark.parametrize("category", OF_WORDS)
def test_one_flagged_for_its_words_may_have_a_photo_whatever_for(scanning, signed_in, category):
    device, phone = scanning
    _send(phone, _words("m-1", category, categories=[category]))

    assert _upload(phone, _photo()).status_code == 200

    alert_id = _list(signed_in, device)[0]["id"]
    shown = signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert_id}/photo")
    assert MARKER in shown.data


def test_words_are_flagged_for_everything_but_nudity():
    assert set(CATEGORIES) - set(OF_WORDS) == {"nudity"}


@pytest.mark.parametrize("changes", [
    pytest.param({"category": "nudity", "categories": ["nudity"]}, id="nudity"),
    pytest.param({"category": "bullying", "categories": ["bullying", "nudity"]}, id="nudity-among-others"),
    pytest.param({"category": "gore", "categories": ["gore"]}, id="unknown"),
    pytest.param({"category": "bullying", "categories": ["bullying", "gore"]}, id="unknown-among-others"),
    pytest.param({"category": "bullying", "categories": ["bullying"], "words": ""}, id="without-words"),
    pytest.param({"category": "weapons", "categories": ["weapons", "nudity"], "flagged_by": "picture"}, id="shows-nudity"),
    pytest.param({"category": "weapons", "categories": ["weapons", "gore"], "flagged_by": "picture"}, id="shows-unknown"),
])
def test_no_photo_for_nudity_an_unknown_category_or_no_words(scanning, changes):
    _device, phone = scanning
    assert _send(phone, _words("m-1", **changes)).status_code == 200

    refused = _announce(phone, _photo())

    assert (refused.status_code, _code(refused)) == (403, "managed.safety.no_media_wanted")


def test_no_photo_for_a_sexual_path_alert_with_flagged_words(scanning):
    _device, phone = scanning
    _send(phone, _alert("m-1", kind="sexual_path", category="bullying", categories=["bullying"], words="x",
                        flagged_lines=["x"], flagged_by="words"))

    assert _announce(phone, _photo()).status_code == 403


@pytest.mark.parametrize("category, categories, taken", [
    ("weapons", ["weapons", "profanity"], True), ("self_harm", ["self_harm", "weapons"], True),
    ("self_harm", ["self_harm", "profanity"], False), ("violence", ["violence"], False),
])
def test_one_flagged_for_what_it_shows_is_taken_for_weapons_or_drugs(scanning, signed_in, category, categories, taken):
    device, phone = scanning
    _send(phone, _words("m-1", category, categories=categories, flagged_by="picture"))

    response = _upload(phone, _photo())

    assert response.status_code == (200 if taken else 403)
    if taken:
        alert_id = _list(signed_in, device)[0]["id"]
        shown = signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert_id}/photo")
        assert MARKER in shown.data


@pytest.mark.parametrize("changes", [
    {"categories": ["nudity", "weapons"]}, {"categories": ["nudity", "weapons"], "flagged_by": "picture"},
])
def test_a_sexual_path_alert_takes_no_photo_whatever_it_names(scanning, changes):
    _device, phone = scanning
    _send(phone, _alert("m-1", **changes))

    assert _announce(phone, _photo()).status_code == 403


def test_a_photo_already_here_isnt_shown_for_one_that_may_have_none(scanning, signed_in):
    """Were a row ever to say so."""
    device, phone = scanning
    _send(phone, _alert("m-1", kind="other_flag", category="weapons"))
    _upload(phone, _photo())
    alert_id = _list(signed_in, device)[0]["id"]
    _with_conn(lambda conn: conn.execute("UPDATE managed_safety_alerts SET record = ?",
                                         (json.dumps({**RECORD, "categories": ["weapons", "nudity"]}),)))

    assert signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert_id}/photo").status_code == 404


def test_one_that_is_off_takes_no_photo_either(scanning, signed_in):
    device, phone = scanning
    _set(signed_in, device, "weapons", "off")
    _send(phone, _alert("m-1", kind="other_flag", category="weapons"))

    refused = _announce(phone, _photo())

    assert (refused.status_code, _code(refused)) == (403, "managed.safety.no_media_wanted")


def test_choices_go_with_the_phones_management(enrolled, signed_in):
    device, _phone = enrolled
    _set(signed_in, device, "drugs", "off")

    _with_conn(lambda conn: conn.execute("DELETE FROM managed_devices WHERE device_id = ?", (device,)))

    assert _with_conn(lambda conn: conn.execute("SELECT COUNT(*) FROM managed_safety_categories").fetchone()[0]) == 0
    assert _with_conn(lambda conn: SafetyCategories(conn).status(device))[0]["handling"] == "push"


def test_they_are_not_in_a_backup():
    assert "managed_safety_categories" in backup.EXCLUDED_TABLES


def test_a_database_before_it_gains_the_column_and_the_table(conn):
    conn.execute("ALTER TABLE managed_safety_alerts DROP COLUMN quiet")
    conn.execute("DROP TABLE managed_safety_categories")
    conn.execute(f"PRAGMA user_version = {BEFORE_QUIET}")

    db.init_db(conn)
    db.init_db(conn)

    assert "quiet" in {row["name"] for row in conn.execute("PRAGMA table_info(managed_safety_alerts)")}
    assert conn.execute("SELECT COUNT(*) FROM managed_safety_categories").fetchone()[0] == 0
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)

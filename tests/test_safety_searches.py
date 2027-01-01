"""Search alerts on the box (internal #535, the internal design notes 11.2):
a flagged search's record, listed only unless a parent wants the phone's
search alerts pushed, the searches after it added once, and records that
aren't a well-formed search refused. Made-up searches only."""
from __future__ import annotations

import pytest

import db
from services.safety_findings import Finding
from test_managed_devices import (  # noqa: F401 -- fixtures
    Phone, _token, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready,
)
from test_safety_findings import FOUND_MS, _alert, _events, _list, _message, _send, sender  # noqa: F401
from webapi import remote_policy

FLAGGED = "OptiGate: an item on Spare phone was flagged. Open OptiGate."
BEFORE_SEARCH_PUSH = 6


def _line(text: str, sent_ms: int, browser: str = "chrome") -> dict:
    return {"text": text, "sent_ms": sent_ms, "browser": browser}


def _search(phone_id: str, category: str = "violence", **record) -> dict:
    search = {"search": True, "text": "made-up search three", "sent_ms": FOUND_MS, "browser": "chrome",
              "engine": "google", "categories": [category], "flagged_by": "words",
              "before": [_line("made-up search one", FOUND_MS - 2, "google_app"), _line("made-up search two", FOUND_MS - 1)]}
    return {"id": phone_id, "kind": "other_flag", "category": category, "found_ms": FOUND_MS,
            "record": {**search, **record}}


def _push(client, device, push):
    return client.put(f"/api/v1/devices/{device}/managed/safety/searches", json={"push": push})


def _pushes(client, device) -> bool:
    return client.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]["safety"]["push_searches"]


def _open(client, device, alert_id) -> dict:
    return client.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert_id}/open").get_json()["alert"]["record"]


def test_a_search_is_kept_and_listed_without_a_push(enrolled, signed_in, sender):
    device, phone = enrolled

    assert _send(phone, _search("s-1")).status_code == 200

    alerts = _list(signed_in, device)
    assert [(a["kind"], a["found_in"], a["has_photo"]) for a in alerts] == [("other_flag", "search", False)]
    assert sender.sent == []
    record = _open(signed_in, device, alerts[0]["id"])
    assert (record["text"], record["browser"], record["engine"]) == ("made-up search three", "chrome", "google")
    assert record["before"][0]["browser"] == "google_app"


def test_search_alerts_push_once_a_parent_wants_them_and_it_says_who(enrolled, signed_in, sender):
    device, phone = enrolled
    assert _pushes(signed_in, device) is False

    assert _push(signed_in, device, True).status_code == 200
    _send(phone, _search("s-1"))

    assert _pushes(signed_in, device) is True
    assert sender.sent == [FLAGGED]
    assert ("info", "admin set Spare phone's search alerts to be pushed.") in _events()


def test_a_listed_category_keeps_a_search_listed_and_one_off_drops_it(enrolled, signed_in, sender):
    device, phone = enrolled
    _push(signed_in, device, True)
    signed_in.put(f"/api/v1/devices/{device}/managed/safety/categories", json={"category": "violence", "handling": "list"})
    signed_in.put(f"/api/v1/devices/{device}/managed/safety/categories", json={"category": "drugs", "handling": "off"})

    _send(phone, _search("s-1"), _search("s-2", category="drugs"))

    assert [a["category"] for a in _list(signed_in, device)] == ["violence"]
    assert sender.sent == []


def test_the_same_choice_again_changes_nothing(enrolled, signed_in):
    device, _phone = enrolled

    assert _push(signed_in, device, False).status_code == 200

    assert _events() == []


def test_texts_still_push_while_searches_are_listed(enrolled, signed_in, sender):
    _device, phone = enrolled

    _send(phone, _message("m-1"))

    assert sender.sent == [FLAGGED]


def test_the_searches_after_are_added_once_without_a_push(enrolled, signed_in, sender):
    device, phone = enrolled
    _push(signed_in, device, True)
    _send(phone, _search("s-1"))
    after = [_line("made-up search four", FOUND_MS + 1, "google_app"), _line("made-up search five", FOUND_MS + 2)]

    _send(phone, _search("s-1", after=after))
    _send(phone, _search("s-1", after=after[:1]))

    assert _open(signed_in, device, _list(signed_in, device)[0]["id"])["after"] == after
    assert len(sender.sent) == 1


def test_enrolled_again_the_phone_lists_search_alerts_again(enrolled, signed_in, api_client):
    device, _phone = enrolled
    _push(signed_in, device, True)

    assert Phone(api_client).enrol(_token(device)).status_code == 201

    assert _pushes(signed_in, device) is False


def test_the_choice_is_made_at_home_only(enrolled, signed_in):
    assert remote_policy.AT_HOME_ONLY["put_device_managed_safety_searches"] == "safety"


def test_a_phone_the_app_doesnt_manage_has_no_search_choice(ready, signed_in):
    assert _push(signed_in, 999, True).status_code == 404


@pytest.mark.parametrize("alert", [
    pytest.param(_search("s-1", flagged_by="picture"), id="not-flagged-for-words"),
    pytest.param({**_search("s-1"), "kind": "sexual_path"}, id="on-the-sexual-path"),
    pytest.param(_search("s-1", browser="firefox"), id="unknown-browser"),
    pytest.param(_search("s-1", engine="Bing!"), id="engine-not-a-word"),
    pytest.param({**_search("s-1"), "record": {k: v for k, v in _search("s-1")["record"].items() if k != "engine"}},
                 id="no-engine"),
    pytest.param(_search("s-1", direction="out"), id="search-with-a-direction"),
    pytest.param(_search("s-1", party="Sam"), id="search-with-a-party"),
    pytest.param(_search("s-1", message=True), id="message-and-search"),
    pytest.param(_search("s-1", before=[{"direction": "in", "text": "a", "sent_ms": 1}]), id="text-line-in-a-search"),
    pytest.param(_search("s-1", before=[_line("a", 1)] * 6), id="too-many-before"),
    pytest.param(_search("s-1", after=[{**_line("a", 1), "engine": "google"}]), id="line-with-more"),
    pytest.param(_message("m-1", before=[_line("a", 1)]), id="search-line-in-a-message"),
    pytest.param(_message("m-1", browser="chrome"), id="message-with-a-browser"),
    pytest.param(_alert("a-1", kind="other_flag", category="weapons", browser="chrome"), id="browser-without-search"),
    pytest.param(_alert("a-1", kind="other_flag", category="weapons", text="made-up"), id="words-without-message-or-search"),
])
def test_a_search_that_isnt_well_formed_is_never_kept(enrolled, signed_in, alert):
    device, phone = enrolled

    assert _send(phone, alert).status_code == 200
    assert _list(signed_in, device) == []


def test_a_search_checks_itself():
    with pytest.raises(ValueError):
        Finding("s-1", "other_flag", "violence", FOUND_MS, {**_search("s-1")["record"], "browser": None})


def test_a_database_before_it_gains_the_column(conn):
    conn.execute("ALTER TABLE managed_devices DROP COLUMN safety_push_searches")
    conn.execute(f"PRAGMA user_version = {BEFORE_SEARCH_PUSH}")

    db.init_db(conn)
    db.init_db(conn)

    assert "safety_push_searches" in {row["name"] for row in conn.execute("PRAGMA table_info(managed_devices)")}
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)

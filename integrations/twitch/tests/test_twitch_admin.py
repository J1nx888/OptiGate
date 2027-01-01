"""Integrations > Twitch, step B7a of internal #152: the admin service
(admin.py) and its API (webapi.py). The Client ID and secret, the
switches, label switches and standing exceptions, approvals, the block
list, requests and one-stream exceptions, and the summarised alert.
Twitch is faked by fake_twitch.py."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

import pytest
from services.access import AccessSelection
from services.result import ServiceError

import db
import integration_registry as registry
import integration_switch as switch
import stored_secrets
from fake_twitch import CLIENT_ID, SECRET, TOKEN, FakeTwitch
from og_integrations.twitch import admin, config, helix
from og_integrations.twitch.decision import StreamPolicy
from og_integrations.twitch.live import LivePoll, iso

TWITCH = "twitch"
CHANNEL = "1001"
NEW_ID = "newclientid00000000000000000dd"
NEW_SECRET = "newsecret0000000000000000000ee"


@pytest.fixture
def twitch(conn, monkeypatch):
    fake = FakeTwitch()
    monkeypatch.setattr(helix._OPENER, "open", fake.open)
    fake.route("users", lambda q: {"data": [_user_answer(q)]} if _user_answer(q) else {"data": []})
    return fake


def _user_answer(query):
    login = (query.get("login") or [None])[0]
    channel_id = (query.get("id") or [None])[0]
    if login == "streamer1001" or channel_id == CHANNEL:
        return {"id": CHANNEL, "login": "streamer1001", "display_name": "Streamer1001",
                "profile_image_url": "https://static-cdn.jtvnw.net/jtv_user_pictures/x.png"}
    return None


def _user(conn, name):
    return conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
                        (name, name.title(), db.now_iso())).lastrowid


def _set_up(conn):
    db.set_setting(conn, config.CLIENT_ID_SETTING, CLIENT_ID)
    stored_secrets.set_secret(conn, config.CLIENT_SECRET_SETTING, SECRET)


@pytest.fixture
def kid(conn):
    """Twitch set up and on for one kid; Twitch's labels read."""
    kid = _user(conn, "kid")
    _set_up(conn)
    with db.transaction(conn):
        switch.set_enabled(conn, TWITCH, True)
        switch.set_person(conn, TWITCH, kid, True)
    for label_id, name in (("MatureGame", "Mature-rated game"), ("Gambling", "Gambling"),
                           ("ProfanityVulgarity", "Significant Profanity or Vulgarity")):
        conn.execute("INSERT INTO tw_labels (label_id, name, read_at) VALUES (?, ?, ?)", (label_id, name, db.now_iso()))
    return kid


def _approve(conn, kid):
    conn.execute("INSERT INTO tw_channels (channel_id, login, display_name, approved_at) "
                 "VALUES (?, 'streamer1001', 'Streamer1001', ?)", (CHANNEL, db.now_iso()))
    conn.execute("INSERT INTO tw_channel_users (channel_id, user_id) VALUES (?, ?)", (CHANNEL, kid))


def _live(conn, *, stream="s1", labels=(), category=("509658", "Just Chatting"), live=True):
    conn.execute(
        "INSERT OR REPLACE INTO tw_live (channel_id, live, stream_id, title, category_id, category_name, labels, "
        "checked_at) VALUES (?, ?, ?, 'Today', ?, ?, ?, ?)",
        (CHANNEL, int(live), stream if live else None, category[0], category[1], json.dumps(list(labels)),
         iso(datetime.now(timezone.utc))))


def _request(conn, kid, kind="stream", *, labels=("MatureGame",), category=(None, None), stream="s1"):
    return conn.execute(
        "INSERT INTO tw_requests (user_id, kind, target_id, title, channel_id, channel_title, labels, category_id, "
        "category_name, created_at) VALUES (?, ?, ?, 'Today', ?, 'Streamer1001', ?, ?, ?, ?)",
        (kid, kind, stream if kind == "stream" else CHANNEL, CHANNEL, json.dumps(list(labels)), category[0],
         category[1], db.now_iso())).lastrowid


def _decide(conn, kid):
    """The decision for the person on none of their devices in particular:
    check 2 (blocked now) is a device's, so it is left out."""
    return StreamPolicy(conn, check_blocked_now=False).decide({"id": None, "user_id": kid, "group_id": None}, CHANNEL)


def _events(conn):
    return [row[0] for row in conn.execute("SELECT message FROM system_events ORDER BY id")]


def _code(call):
    with pytest.raises(ServiceError) as raised:
        call()
    return raised.value.code


# ---- the Client ID and secret ----

def test_a_pasted_pair_is_checked_with_twitch_and_the_secret_stored_encrypted(conn, twitch):
    notice = admin.set_credentials(conn, f" {CLIENT_ID} ", SECRET)
    assert notice.code == "twitch.credentials.saved"
    assert twitch.seen[-1].full_url == helix.TOKEN_URL
    assert db.get_setting(conn, config.CLIENT_ID_SETTING) == CLIENT_ID
    assert SECRET not in db.get_setting(conn, config.CLIENT_SECRET_SETTING)
    assert stored_secrets.get_secret(conn, config.CLIENT_SECRET_SETTING) == SECRET


@pytest.mark.parametrize("client_id, secret, field", [
    ("short", SECRET, "client_id"), (CLIENT_ID, "has spaces in it 000000000", "client_secret"),
    (CLIENT_ID, "", "client_secret"),
])
def test_something_that_isnt_a_pair_is_refused_before_asking_twitch(conn, twitch, client_id, secret, field):
    with pytest.raises(ServiceError) as raised:
        admin.set_credentials(conn, client_id, secret)
    assert raised.value.field == field and twitch.seen == []


def test_a_rejected_pair_is_not_kept_and_the_old_one_comes_back(conn, twitch):
    _set_up(conn)
    twitch.answer(403, {"status": 403, "message": "invalid client"})
    assert _code(lambda: admin.set_credentials(conn, NEW_ID, NEW_SECRET)) == "twitch.credentials.rejected"
    assert db.get_setting(conn, config.CLIENT_ID_SETTING) == CLIENT_ID
    assert stored_secrets.get_secret(conn, config.CLIENT_SECRET_SETTING) == SECRET


def test_a_rejected_first_pair_leaves_nothing(conn, twitch):
    twitch.answer(400, {"status": 400, "message": "invalid client secret"})
    admin_call = lambda: admin.set_credentials(conn, NEW_ID, NEW_SECRET)  # noqa: E731
    assert _code(admin_call) == "twitch.credentials.rejected"
    assert db.get_setting(conn, config.CLIENT_ID_SETTING) is None
    assert db.get_setting(conn, config.CLIENT_SECRET_SETTING) is None


def test_unreachable_twitch_keeps_the_pair_with_a_warning(conn, twitch):
    twitch.answer(500, {})
    notice = admin.set_credentials(conn, NEW_ID, NEW_SECRET)
    assert (notice.code, notice.level) == ("twitch.credentials.saved_unchecked", "warning")


def test_test_connection_asks_for_a_new_token(conn, twitch):
    assert _code(lambda: admin.check_connection(conn)) == "twitch.not_set_up"
    _set_up(conn)
    assert admin.check_connection(conn).code == "twitch.credentials.ok"
    twitch.answer(403, {"status": 403, "message": "invalid client"})
    assert _code(lambda: admin.check_connection(conn)) == "twitch.credentials.rejected"
    twitch.answer(500, {})
    assert _code(lambda: admin.check_connection(conn)) == "twitch.unreachable"


def _worked(conn):
    """Whether the pair in use worked last time, as the page is told."""
    check = admin.view(conn)["credentials_check"]
    return None if check is None else check["worked"]


def test_a_pair_accepted_after_a_rejected_one_works(conn, twitch):
    twitch.answer(403, {"status": 403, "message": "invalid client"})
    assert _code(lambda: admin.set_credentials(conn, CLIENT_ID, NEW_SECRET)) == "twitch.credentials.rejected"
    assert _worked(conn) is None
    admin.set_credentials(conn, CLIENT_ID, SECRET)
    assert _worked(conn) is True


def test_a_passed_check_ends_an_earlier_failure(conn, twitch):
    _set_up(conn)
    twitch.answer(500, {})
    assert _code(lambda: admin.check_connection(conn)) == "twitch.unreachable"
    assert _worked(conn) is False
    admin.check_connection(conn)
    assert _worked(conn) is True


def test_a_new_pair_gets_no_credit_for_the_earlier_ones_success(conn, twitch):
    admin.set_credentials(conn, CLIENT_ID, SECRET)
    twitch.answer(200, {})  # the revoke
    twitch.answer(500, {})
    assert admin.set_credentials(conn, NEW_ID, NEW_SECRET).code == "twitch.credentials.saved_unchecked"
    assert _worked(conn) is False


def test_a_rejected_pair_does_not_mark_the_one_put_back_as_failed(conn, twitch):
    admin.set_credentials(conn, CLIENT_ID, SECRET)
    twitch.answer(200, {})  # the revoke
    twitch.answer(403, {"status": 403, "message": "invalid client"})
    assert _code(lambda: admin.set_credentials(conn, NEW_ID, NEW_SECRET)) == "twitch.credentials.rejected"
    assert _worked(conn) is True


def test_a_failed_live_check_shows_until_the_next_one_works(conn, twitch):
    _set_up(conn)
    client = helix.HelixClient(conn)
    client.token(purpose="setup")
    twitch.answer(503, {})
    with pytest.raises(helix.HelixError):
        client.get("users", {"login": "streamer1001"}, purpose="approval")
    assert _worked(conn) is False
    client.get("users", {"login": "streamer1001"}, purpose="approval")
    assert _worked(conn) is True
    # A full bucket says nothing about the pair.
    twitch.answer(429, {})
    with pytest.raises(helix.RateLimited):
        client.get("users", {"login": "streamer1001"}, purpose="approval")
    assert _worked(conn) is True


def test_remove_revokes_the_token_and_clears_both(conn, twitch, kid):
    admin.check_connection(conn)
    twitch.answer(200, {})  # the revoke
    notice = admin.remove_credentials(conn)
    assert (notice.code, notice.level) == ("twitch.credentials.removed_while_on", "warning")
    assert twitch.seen[-1].full_url == helix.REVOKE_URL
    assert db.get_setting(conn, config.CLIENT_ID_SETTING) is None
    assert db.get_setting(conn, config.CLIENT_SECRET_SETTING) is None
    assert db.get_setting(conn, config.APP_TOKEN_SETTING) is None
    assert db.get_setting(conn, config.CREDENTIALS_CHECK_SETTING) is None


def test_no_answer_or_log_line_carries_the_secret_or_the_token(conn, twitch, kid, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    twitch.answer(400, {"status": 400, "message": f"invalid client secret {NEW_SECRET}"})
    with pytest.raises(ServiceError) as raised:
        admin.set_credentials(conn, NEW_ID, NEW_SECRET)
    admin.check_connection(conn)
    shown = json.dumps(admin.view(conn)) + raised.value.text + caplog.text + "".join(capsys.readouterr())
    for secret in (SECRET, NEW_SECRET, TOKEN, CLIENT_ID):
        assert secret not in shown
    assert admin.view(conn)["credentials_set"] is True


# ---- the household switch and people ----

def test_switching_on_needs_the_pair_and_is_on_the_events_page(conn, twitch):
    assert _code(lambda: admin.set_enabled(conn, True)) == "twitch.enable.needs_credentials"
    _set_up(conn)
    admin.set_enabled(conn, True)
    assert registry.enabled(conn, TWITCH)
    admin.set_enabled(conn, False)
    assert not registry.enabled(conn, TWITCH)
    assert _events(conn) == ["Twitch integration switched on by the admin.", "Twitch integration switched off by the admin."]


def test_a_persons_switch_and_search_settings(conn, kid):
    sib = _user(conn, "sib")
    admin.update_person(conn, sib, enabled=True, search_enabled=True, search_cap=None)
    person = {p["id"]: p for p in admin.view(conn)["people"]}
    assert person[sib]["enabled"] and person[sib]["search_enabled"] and person[sib]["search_cap"] is None
    # No row yet: the defaults.
    assert (person[kid]["search_enabled"], person[kid]["search_cap"]) == (False, 10)
    assert registry.enabled_for_user(conn, TWITCH, sib)
    assert "Twitch integration switched on for sib by the admin." in _events(conn)


def test_a_persons_settings_are_refused_while_twitch_is_off_or_out_of_range(conn, kid):
    assert _code(lambda: admin.update_person(conn, kid, enabled=True, search_enabled=True, search_cap=101)) == \
        "twitch.search_cap.out_of_range"
    admin.set_enabled(conn, False)
    assert _code(lambda: admin.update_person(conn, kid, enabled=True, search_enabled=False, search_cap=5)) == \
        "twitch.disabled"
    assert _code(lambda: admin.update_person(conn, 999, enabled=True, search_enabled=False, search_cap=5)) == \
        "twitch.person.not_found"


def test_more_searches_today_add_up(conn, kid):
    admin.add_search_bonus(conn, kid, 3)
    notice = admin.add_search_bonus(conn, kid, 4)
    assert notice.params == {"name": "Kid", "extra": 4, "total": 7}
    assert {p["id"]: p for p in admin.view(conn)["people"]}[kid]["search_bonus_today"] == 7


# ---- label switches ----

def test_a_persons_labels_are_replaced_and_every_other_is_refused(conn, kid):
    _approve(conn, kid)
    _live(conn, labels=("MatureGame", "Gambling"))
    admin.set_person_labels(conn, kid, ["MatureGame", "Gambling", "MatureGame"])
    assert _decide(conn, kid).allowed
    admin.set_person_labels(conn, kid, ["MatureGame"])
    assert {p["id"]: p for p in admin.view(conn)["people"]}[kid]["labels"] == ["MatureGame"]
    found = _decide(conn, kid)
    assert (found.allowed, found.labels) == (False, ("Gambling",))
    assert _events(conn)[-1] == "Twitch labels kid may watch set to MatureGame by the admin."


def test_a_label_twitch_doesnt_list_is_refused(conn, kid):
    assert _code(lambda: admin.set_person_labels(conn, kid, ["MadeUp"])) == "twitch.labels.unknown"


def test_a_standing_exception_lifts_only_the_labels_it_names(conn, kid):
    _approve(conn, kid)
    _live(conn, labels=("MatureGame", "Gambling"))
    admin.set_label_exceptions(conn, CHANNEL, kid, ["MatureGame"])
    found = _decide(conn, kid)
    assert (found.allowed, found.labels) == (False, ("Gambling",))
    channel = admin.view(conn)["channels"][0]
    assert channel["label_exceptions"] == [{"user_id": kid, "name": "Kid", "labels": ["MatureGame"]}]
    assert admin.set_label_exceptions(conn, CHANNEL, kid, []).code == "twitch.exception.removed"
    assert admin.view(conn)["channels"][0]["label_exceptions"] == []


# ---- approvals ----

@pytest.mark.parametrize("text, login", [
    ("streamer1001", "streamer1001"), ("@Streamer1001", "streamer1001"),
    ("https://www.twitch.tv/streamer1001", "streamer1001"), ("twitch.tv/Streamer1001/videos", "streamer1001"),
    ("m.twitch.tv/streamer1001", "streamer1001"), ("https://evil.example/streamer1001", None),
    ("https://player.twitch.tv/?channel=streamer1001", None), ("not a name", None), ("", None),
    ("ftp://twitch.tv/streamer1001", None), ("https://[x/streamer1001", None),
])
def test_what_a_parent_can_paste_for_a_channel(text, login):
    assert admin.parse_channel(text) == login


def test_approving_a_channel_reads_it_from_twitch_and_tells_the_kid(conn, twitch, kid):
    notice = admin.add_channel(conn, "https://www.twitch.tv/streamer1001", AccessSelection(False, frozenset({kid})))
    assert notice.code == "twitch.channel.approved"
    row = conn.execute("SELECT login, display_name, picture_url FROM tw_channels").fetchone()
    assert tuple(row) == ("streamer1001", "Streamer1001", "https://static-cdn.jtvnw.net/jtv_user_pictures/x.png")
    assert admin.view(conn)["channels"][0]["access"]["user_ids"] == [kid]
    news = conn.execute("SELECT user_id, kind, target_id FROM integration_news").fetchall()
    assert [tuple(n) for n in news] == [(kid, "channel", CHANNEL)]


def test_approving_for_someone_else_keeps_who_had_it(conn, twitch, kid):
    sib = _user(conn, "sib")
    _approve(conn, kid)
    notice = admin.add_channel(conn, "streamer1001", AccessSelection(False, frozenset({sib})))
    assert notice.followup.code == "twitch.approval.kept"
    assert sorted(admin.view(conn)["channels"][0]["access"]["user_ids"]) == sorted([kid, sib])


def test_approving_needs_a_who_a_real_channel_and_not_a_blocked_one(conn, twitch, kid):
    who = AccessSelection(False, frozenset({kid}))
    assert _code(lambda: admin.add_channel(conn, "streamer1001", AccessSelection(False))) == "twitch.access.required"
    assert _code(lambda: admin.add_channel(conn, "nobody", who)) == "twitch.channel.not_found"
    conn.execute("INSERT INTO tw_blocked (kind, target_id, title, created_at) VALUES ('channel', ?, 'S', ?)",
                 (CHANNEL, db.now_iso()))
    assert _code(lambda: admin.add_channel(conn, "streamer1001", who)) == "twitch.blocked.unblock_first"


def test_a_twitch_failure_while_approving_says_so(conn, twitch, kid):
    twitch.answer(200, {"access_token": "t", "expires_in": 100})
    twitch.answer(429, {}, {"Ratelimit-Limit": "800", "Ratelimit-Remaining": "0", "Ratelimit-Reset": "1900000000"})
    assert _code(lambda: admin.add_channel(conn, "streamer1001", AccessSelection(True))) == "twitch.rate_limited"


def test_removing_a_channel_takes_its_exceptions_and_state(conn, kid):
    _approve(conn, kid)
    _live(conn)
    admin.set_label_exceptions(conn, CHANNEL, kid, ["MatureGame"])
    admin.remove_channel(conn, CHANNEL)
    for table in ("tw_channels", "tw_channel_users", "tw_label_exceptions", "tw_live"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    assert _code(lambda: admin.remove_channel(conn, CHANNEL)) == "twitch.channel.gone"


# ---- the block list ----

def test_blocking_a_channel_removes_it_and_declines_its_requests(conn, twitch, kid):
    _approve(conn, kid)
    channel_request = _request(conn, kid, "channel")
    stream_request = _request(conn, kid)
    admin.block_channel(conn, text="twitch.tv/streamer1001")
    assert conn.execute("SELECT COUNT(*) FROM tw_channels").fetchone()[0] == 0
    statuses = dict(conn.execute("SELECT id, status FROM tw_requests").fetchall())
    assert statuses == {channel_request: "declined", stream_request: "declined"}
    assert admin.view(conn)["blocked"][0]["title"] == "Streamer1001"


def test_a_known_channel_is_blocked_by_id_even_when_twitch_is_down(conn, twitch, kid):
    _request(conn, kid, "channel")
    twitch.answer(500, {})
    admin.block_channel(conn, channel_id=CHANNEL)
    assert conn.execute("SELECT title FROM tw_blocked").fetchone()[0] == "Streamer1001"
    assert _code(lambda: admin.block_channel(conn, channel_id="abc")) == "twitch.channel.bad_input"


def test_categories_are_found_by_search_and_blocked_under_twitchs_name(conn, twitch, kid):
    twitch.route("search/categories", lambda q: {"data": [{"id": "29452", "name": "Virtual Casino"},
                                                         {"id": "bad", "name": "x"}]})
    twitch.route("games", lambda q: {"data": [{"id": "29452", "name": "Slots"}]})
    assert admin.search_categories(conn, "casino") == {"categories": [
        {"id": "29452", "name": "Virtual Casino", "blocked": False}]}
    admin.block_category(conn, "29452", "Virtual Casino")
    assert conn.execute("SELECT title FROM tw_blocked WHERE kind = 'category'").fetchone()[0] == "Slots"
    assert admin.search_categories(conn, "casino")["categories"][0]["blocked"] is True
    seen = len(twitch.seen)
    assert admin.search_categories(conn, " ") == {"categories": []} and len(twitch.seen) == seen
    assert _code(lambda: admin.search_categories(conn, "x" * 101)) == "twitch.category.bad_query"


def test_a_category_is_blocked_under_the_searched_name_when_twitch_is_down(conn, twitch, kid):
    twitch.answer(500, {})
    admin.block_category(conn, "29452", "Virtual Casino")
    assert conn.execute("SELECT title FROM tw_blocked WHERE kind = 'category'").fetchone()[0] == "Virtual Casino"
    assert admin.unblock(conn, "category", "29452").code == "twitch.blocked.category_removed"
    assert _code(lambda: admin.unblock(conn, "category", "29452")) == "twitch.blocked.not_found"


# ---- requests and one-stream exceptions ----

def test_a_channel_request_is_approved_for_the_kid(conn, twitch, kid):
    request_id = _request(conn, kid, "channel")
    admin.decide_request(conn, request_id, "approve_channel", note="ok")
    assert conn.execute("SELECT status FROM tw_requests").fetchone()[0] == "approved"
    assert admin.view(conn)["channels"][0]["access"]["user_ids"] == [kid]


def test_a_stream_request_becomes_an_exception_for_that_stream_only(conn, kid):
    _approve(conn, kid)
    _live(conn, labels=("MatureGame",))
    request_id = _request(conn, kid)
    assert admin.view(conn)["requests"][0]["stream_live"] is True
    # The parent's link to the channel on twitch.tv; none on a request
    # made before the login was kept.
    assert admin.view(conn)["requests"][0]["login"] is None
    conn.execute("UPDATE tw_requests SET login = 'streamer1001'")
    assert admin.view(conn)["requests"][0]["login"] == "streamer1001"
    admin.decide_request(conn, request_id, "allow_stream")
    found = _decide(conn, kid)
    assert (found.allowed, found.reason) == (True, "tw_stream_exception")
    assert [e["labels"] for e in admin.view(conn)["exceptions"]] == [["MatureGame"]]
    assert _events(conn)[-1] == "Twitch one-stream exception on Streamer1001 (MatureGame) granted by the admin."
    # A new broadcast: the exception no longer applies, nor is it listed.
    _live(conn, stream="s2", labels=("MatureGame",))
    assert not _decide(conn, kid).allowed
    assert admin.view(conn)["exceptions"] == []


def test_an_exception_names_its_category_after_the_stream_moves_to_another(conn, kid):
    _approve(conn, kid)
    _live(conn, category=("29452", "Slots"))
    admin.decide_request(conn, _request(conn, kid, labels=(), category=("29452", "Slots")), "allow_stream")
    assert admin.view(conn)["exceptions"][0]["category_name"] == "Slots"
    _live(conn, category=("509658", "Just Chatting"))
    assert admin.view(conn)["exceptions"][0]["category_name"] == "Slots"


def test_a_stream_that_ended_cant_be_allowed_but_can_be_declined(conn, kid):
    _approve(conn, kid)
    _live(conn, stream="s2")
    request_id = _request(conn, kid)
    assert _code(lambda: admin.decide_request(conn, request_id, "allow_stream")) == "twitch.request.stream_ended"
    assert admin.decide_request(conn, request_id, "decline", note="not tonight").code == "twitch.request.declined"
    assert conn.execute("SELECT parent_note FROM tw_requests").fetchone()[0] == "not tonight"


def test_each_kind_has_its_own_answers(conn, kid):
    stream_request = _request(conn, kid)
    channel_request = _request(conn, kid, "channel")
    assert _code(lambda: admin.decide_request(conn, stream_request, "approve_channel")) == "twitch.request.bad_action"
    assert _code(lambda: admin.decide_request(conn, channel_request, "allow_stream")) == "twitch.request.bad_action"


def test_an_exception_can_be_withdrawn(conn, kid):
    _approve(conn, kid)
    _live(conn, labels=("MatureGame",))
    admin.decide_request(conn, _request(conn, kid), "allow_stream")
    exception_id = admin.view(conn)["exceptions"][0]["id"]
    admin.withdraw_exception(conn, exception_id)
    assert not _decide(conn, kid).allowed
    assert _code(lambda: admin.withdraw_exception(conn, exception_id)) == "twitch.exception.not_found"


def test_waiting_requests_mark_the_page_only_while_twitch_is_on(conn, kid):
    _request(conn, kid)
    assert admin.pending_request_count(conn) == 1
    admin.set_enabled(conn, False)
    assert admin.pending_request_count(conn) == 0


# ---- what the page shows about channels ----

def test_a_live_stream_with_no_category_is_flagged(conn, kid):
    _approve(conn, kid)
    _live(conn, category=(None, None))
    live = admin.view(conn)["channels"][0]["live"]
    assert live["live"] and live["no_category"]


def _flag(conn, stream, days_ago=0, labels=("MatureGame",)):
    seen = iso(datetime.now(timezone.utc) - timedelta(days=days_ago))
    conn.execute("INSERT INTO tw_stream_flags (channel_id, stream_id, labels, first_seen_at, last_seen_at) "
                 "VALUES (?, ?, ?, ?, ?)", (CHANNEL, stream, json.dumps(list(labels)), seen, seen))


def test_the_summary_counts_streams_in_the_window_and_the_alert_passes_the_threshold(conn, kid):
    _approve(conn, kid)
    _flag(conn, "a", labels=("Gambling",))
    _flag(conn, "b")
    _flag(conn, "old", days_ago=10)
    channel = admin.view(conn)["channels"][0]
    assert channel["flags"] == {"streams": 2, "days": 7, "labels": ["Gambling", "MatureGame"], "categories": []}
    assert channel["alert"] is False
    _flag(conn, "c")
    assert admin.view(conn)["channels"][0]["alert"] is True
    admin.update_settings(conn, 0, 7)
    assert admin.view(conn)["channels"][0]["alert"] is False
    assert _code(lambda: admin.update_settings(conn, 3, 31)) == "twitch.settings.out_of_range"


def test_the_poll_raises_the_alert_once_per_window(conn, kid):
    _approve(conn, kid)
    _flag(conn, "a")
    _flag(conn, "b")
    poll = LivePoll(conn)
    _flag(conn, "c")
    assert poll._alert(CHANNEL) is True
    assert poll._alert(CHANNEL) is False
    assert _events(conn)[-1] == ("Twitch channel Streamer1001 was refused in 3 separate streams in the last 7 days. "
                                 "Review its approval on Integrations > Twitch.")
    conn.execute("UPDATE tw_alerts SET raised_at = ?", (iso(datetime.now(timezone.utc) - timedelta(days=8)),))
    assert poll._alert(CHANNEL) is True


# ---- the API ----

def test_the_api_answers_and_never_returns_the_pair(signed_in, monkeypatch):
    fake = FakeTwitch()
    monkeypatch.setattr(helix._OPENER, "open", fake.open)
    assert signed_in.put("/api/v1/integrations/twitch/credentials",
                         json={"client_id": CLIENT_ID, "client_secret": SECRET}).status_code == 200
    assert signed_in.put("/api/v1/integrations/twitch/enabled", json={"enabled": True}).status_code == 200
    resp = signed_in.get("/api/v1/integrations/twitch")
    assert resp.status_code == 200 and resp.get_json()["credentials_set"] is True
    assert SECRET not in resp.get_data(as_text=True) and CLIENT_ID not in resp.get_data(as_text=True)
    conn = db.get_conn()
    kid = _user(conn, "kid")
    conn.commit()
    resp = signed_in.put(f"/api/v1/integrations/twitch/people/{kid}",
                         json={"enabled": True, "search_enabled": True, "search_cap": None})
    assert resp.status_code == 200
    resp = signed_in.put(f"/api/v1/integrations/twitch/people/{kid}",
                         json={"enabled": True, "search_enabled": True, "search_cap": "lots"})
    assert resp.status_code == 400
    resp = signed_in.put("/api/v1/integrations/twitch/settings", json={"alert_streams": 4, "alert_days": 14})
    assert resp.status_code == 200
    assert signed_in.get("/api/v1/integrations/twitch").get_json()["settings"] == {"alert_streams": 4,
                                                                                    "alert_days": 14}

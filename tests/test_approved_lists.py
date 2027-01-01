"""What is approved for a child in each integration (internal #226):
dashboard/services/approved_lists.py, integration_audience.py, and the
Kids Dashboard routes under /kids/api/v1/approved."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

import db
import integration_registry as registry
import matching
from integration_news import IntegrationNews
from services import integrations, youtube_watch
from services.approved_lists import ApprovedLists, ApprovedSource
from services.integration_audience import IntegrationAudience
from services.kid_home import KidDevice
from services.users import SHOW_APPROVALS
from services.result import Notice

IP = "127.0.0.1"
MARKED = {"X-OptiGate-Kids": "1"}
API = "/kids/api/v1/approved"
CH, CH2 = "UC_x5XG1OV2P6uZZ5FSM9Ttw", "UCaaaaaaaaaaaaaaaaaaaaaa"
VID, DIRECT = "aqz-KE-bpKQ", "YE7VzlLtp-4"
SHOW, SHOW2 = "GYE5K0XVR", "G6NQ5DWZ6"


def _person(conn, name, *, youtube_on=True):
    return conn.execute(
        "INSERT INTO users (username, display_name, password_hash, youtube_stage, created_at) VALUES (?, ?, 'x', ?, ?)",
        (name.lower(), name, "curated" if youtube_on else None, db.now_iso()),
    ).lastrowid


def _device(conn, user_id, *, mac="aa:bb:cc:dd:ee:20", ip=IP):
    now = db.now_iso()
    device_id = conn.execute(
        "INSERT INTO devices (mac_address, label, user_id, bump_enabled, is_authenticated, created_at) "
        "VALUES (?, 'Tablet', ?, 1, 1, ?)", (mac, user_id, now),
    ).lastrowid
    conn.execute(
        "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, "
        "active) VALUES (?, ?, ?, ?, ?, 'snapshot', 1)", (device_id, mac, ip, now, now),
    )
    return device_id


def _youtube(conn, user_id):
    """YouTube on, one channel for everyone (Shorts and live on), one
    channel and one video for the person alone."""
    now = db.now_iso()
    db.set_setting(conn, "yt_enabled", "1")
    conn.execute("INSERT INTO yt_channels (channel_id, title, everyone, include_shorts, include_live, approved_at) "
                 "VALUES (?, 'Blender', 1, 1, 1, ?)", (CH, now))
    # Live streams on for everyone who has it (internal #310).
    conn.execute("INSERT INTO yt_live_access (channel_id, everyone) VALUES (?, 1)", (CH,))
    conn.execute("INSERT INTO yt_channels (channel_id, title, everyone, approved_at) VALUES (?, 'Art Club', 0, ?)",
                 (CH2, now))
    conn.execute("INSERT INTO yt_channel_users (channel_id, user_id) VALUES (?, ?)", (CH2, user_id))
    conn.execute("INSERT INTO yt_videos (video_id, channel_id, channel_title, title, is_short, embeddable, "
                 "last_synced_at) VALUES (?, ?, 'Blender', 'Bunny', 0, 1, ?)", (VID, CH, now))
    conn.execute("INSERT INTO yt_videos (video_id, channel_id, channel_title, title, is_short, embeddable, approved_at, "
                 "last_synced_at) VALUES (?, 'UCother', 'Other', 'Volcanoes', 0, 1, ?, ?)", (DIRECT, now, now))
    conn.execute("INSERT INTO yt_video_users (video_id, user_id) VALUES (?, ?)", (DIRECT, user_id))


def _crunchyroll(conn, *user_ids, shows=((SHOW, "Spy x Family"), (SHOW2, "Bocchi the Rock!"))):
    db.set_setting(conn, "crunchyroll_enabled", "1")

    for user_id in user_ids:
        conn.execute("INSERT OR IGNORE INTO integration_people (integration, user_id) VALUES ('crunchyroll', ?)",
                     (user_id,))
        conn.executemany("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, ?, ?)",
                         [(user_id, series_id, name) for series_id, name in shows])


def _lists(conn, ip=IP):
    return ApprovedLists(conn, KidDevice.at(conn, ip), ip)


def _ids(conn, integration, kind, ip=IP):
    return [(item["target_id"], item["hidden"]) for item in _lists(conn, ip).page(integration, kind, 0)["items"]]


def _viewer(conn):
    return youtube_watch.resolve_viewer(conn, IP)


@pytest.fixture
def alex(conn):
    user_id = _person(conn, "Alex")
    _device(conn, user_id)
    conn.commit()
    return user_id


# ---- YouTube: the Watch page's own lists ----

def test_youtube_lists_the_watch_pages_channels_and_videos_by_title(conn, alex):
    _youtube(conn, alex)

    sections = _lists(conn).sections()
    channels = _lists(conn).page("youtube", "channel", 0)["items"]

    assert [s["integration"] for s in sections] == ["youtube"]
    assert sections[0]["counts"] == [{"kind": "channel", "count": 2}, {"kind": "video", "count": 1}]
    assert [c["title"] for c in channels] == ["Art Club", "Blender"]
    assert channels[1]["notes"] == ["live"] and channels[0]["notes"] == [], "Shorts need the person's option too"
    assert channels[1]["link"] == f"/watch#channel={CH}" and channels[1]["external"] is False
    assert _ids(conn, "youtube", "video") == [(DIRECT, False)]

    conn.execute("UPDATE users SET yt_include_shorts = 1 WHERE id = ?", (alex,))
    assert _lists(conn).page("youtube", "channel", 0)["items"][1]["notes"] == ["shorts", "live"]


def test_youtube_lists_equal_the_watch_catalogue(conn, alex):
    """Parity: the same channels, videos and removed items as the Watch page."""
    _youtube(conn, alex)
    youtube_watch.remove_from_page(conn, _viewer(conn), "channel", CH2)
    youtube_watch.remove_from_page(conn, _viewer(conn), "video", VID)  # hidden inside an approved channel (#155)

    catalog = youtube_watch.catalog(conn, _viewer(conn))
    channels = _ids(conn, "youtube", "channel")
    videos = _ids(conn, "youtube", "video")

    assert {c for c, hidden in channels if not hidden} == {c["channel_id"] for c in catalog["channels"]}
    assert {c for c, hidden in channels if hidden} == {c["channel_id"] for c in catalog["removed"]["channels"]}
    assert {v for v, hidden in videos if not hidden} == {v["video_id"] for v in catalog["approved_videos"]}
    assert {v for v, hidden in videos if hidden} == {v["video_id"] for v in catalog["removed"]["videos"]}


def test_removing_on_the_kids_dashboard_is_the_watch_pages_own_removal(api_client, conn, alex):
    _youtube(conn, alex)
    conn.commit()

    response = api_client.post(API + "/remove", json={"integration": "youtube", "kind": "channel", "target_id": CH},
                               headers=MARKED)

    assert response.status_code == 200 and response.get_json()["notice"]["code"] == "watch.removed.done"
    assert [c["channel_id"] for c in youtube_watch.catalog(conn, _viewer(conn))["removed"]["channels"]] == [CH]

    [blender] = [item for item in api_client.get(API + "/youtube/channel").get_json()["items"]
                 if item["target_id"] == CH]
    assert blender["hidden"] is True and blender["link"] is None

    api_client.post(API + "/put-back", json={"integration": "youtube", "kind": "channel", "target_id": CH},
                    headers=MARKED)
    assert youtube_watch.catalog(conn, _viewer(conn))["removed"]["channels"] == []


def test_a_blocked_channel_is_not_listed(conn, alex):
    _youtube(conn, alex)
    conn.execute("DELETE FROM yt_channels WHERE channel_id = ?", (CH,))  # what blocking does to an approval
    conn.execute("INSERT INTO yt_blocked (kind, target_id, title, created_at) VALUES ('channel', ?, 'Blender', ?)",
                 (CH, db.now_iso()))

    assert _ids(conn, "youtube", "channel") == [(CH2, False)]


# ---- Crunchyroll: the person's shows ----

def test_crunchyroll_lists_exactly_the_shows_the_proxy_allows(conn, alex):
    sam = _person(conn, "Sam")
    _crunchyroll(conn, alex)
    _crunchyroll(conn, sam, shows=(("GSECRET01", "Sams Show"),))

    shows = _lists(conn).page("crunchyroll", "show", 0)["items"]
    held = {r[0] for r in conn.execute("SELECT series_id FROM user_shows WHERE user_id = ?", (alex,))}

    assert [s["title"] for s in shows] == ["Bocchi the Rock!", "Spy x Family"]
    assert {s["target_id"] for s in shows} == held
    assert all(matching.user_has_show(conn, alex, s["target_id"]) for s in shows)
    assert not matching.user_has_show(conn, alex, "GSECRET01")
    assert shows[1]["link"] == f"https://www.crunchyroll.com/series/{SHOW}" and shows[1]["external"] is True


def test_a_removed_show_stays_listed_hidden_and_the_proxy_still_allows_it(conn, alex):
    _crunchyroll(conn, alex)
    audience = IntegrationAudience(conn, SHOW_APPROVALS)

    assert audience.remove(alex, SHOW).code == "kids.approved.removed"
    assert (SHOW, True) in _ids(conn, "crunchyroll", "show")
    assert matching.user_has_show(conn, alex, SHOW), "a removal is a tidy-up, never a restriction"

    audience.put_back(alex, SHOW)
    assert (SHOW, False) in _ids(conn, "crunchyroll", "show")


def test_only_the_persons_own_show_can_be_removed(conn, alex):
    sam = _person(conn, "Sam")
    _crunchyroll(conn, alex, shows=((SHOW, "Spy x Family"),))
    _crunchyroll(conn, sam, shows=(("GSECRET01", "Sams Show"),))

    with pytest.raises(Exception) as refused:
        _lists(conn).remove("crunchyroll", "show", "GSECRET01")

    assert refused.value.code == "kids.approved.not_yours" and refused.value.status == 404
    assert conn.execute("SELECT COUNT(*) FROM integration_removed").fetchone()[0] == 0


# ---- the parent's "Nobody is watching these" card for shows ----

def test_a_show_everyone_removed_goes_on_the_parents_card_and_keep_hides_it(conn, alex):
    sam = _person(conn, "Sam")
    _crunchyroll(conn, alex, sam, shows=((SHOW, "Spy x Family"),))
    audience = IntegrationAudience(conn, SHOW_APPROVALS)

    audience.remove(alex, SHOW)
    assert integrations.crunchyroll_view(conn)["unwatched"] == [], "Sam still has it"

    audience.remove(sam, SHOW)
    [card] = integrations.crunchyroll_view(conn)["unwatched"]
    assert card["title"] == "Spy x Family" and card["removed_by"] == ["Alex", "Sam"]

    assert integrations.keep_unwatched_show(conn, SHOW).code == "integrations.unwatched.kept"
    assert integrations.crunchyroll_view(conn)["unwatched"] == []

    later = IntegrationAudience(conn, SHOW_APPROVALS, now=datetime.now(timezone.utc) + timedelta(days=31))
    assert [item["reminder"] for item in later.unwatched()] == [True]


def test_putting_a_show_back_takes_it_off_the_card(conn, alex):
    _crunchyroll(conn, alex, shows=((SHOW, "Spy x Family"),))
    audience = IntegrationAudience(conn, SHOW_APPROVALS)

    audience.remove(alex, SHOW)
    assert len(audience.unwatched()) == 1

    audience.put_back(alex, SHOW)
    assert audience.unwatched() == []


def test_approving_a_removed_show_again_starts_clean(conn, alex):
    _crunchyroll(conn, alex, shows=((SHOW, "Spy x Family"),))
    audience = IntegrationAudience(conn, SHOW_APPROVALS)
    audience.remove(alex, SHOW)

    integrations.remove_from_one(conn, SHOW, alex)
    audience.reconcile()
    conn.execute("INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, ?, 'Spy x Family')",
                 (alex, SHOW))

    assert _ids(conn, "crunchyroll", "show") == [(SHOW, False)]
    assert audience.unwatched() == []


def test_nothing_is_written_while_the_household_switch_is_off(conn, alex):
    _crunchyroll(conn, alex, shows=((SHOW, "Spy x Family"),))
    db.set_setting(conn, "crunchyroll_enabled", "0")

    assert IntegrationAudience(conn, SHOW_APPROVALS).unwatched() == []
    assert conn.execute("SELECT COUNT(*) FROM integration_unwatched").fetchone()[0] == 0


# ---- off means off ----

def test_a_switched_off_integration_answers_as_an_unknown_one_and_keeps_its_removals(api_client, conn, alex):
    _crunchyroll(conn, alex)
    IntegrationAudience(conn, SHOW_APPROVALS).remove(alex, SHOW)
    db.set_setting(conn, "crunchyroll_enabled", "0")
    conn.commit()

    unknown = api_client.get(API + "/nosuch/show")
    off = api_client.get(API + "/crunchyroll/show")

    assert api_client.get(API).get_json() == {"sections": []}
    assert (off.status_code, off.get_json()) == (unknown.status_code, unknown.get_json()) == (
        404, {"error": unknown.get_json()["error"]})
    assert api_client.post(API + "/remove", json={"integration": "crunchyroll", "kind": "show", "target_id": SHOW2},
                           headers=MARKED).status_code == 404

    db.set_setting(conn, "crunchyroll_enabled", "1")
    conn.commit()
    assert (SHOW, True) in [(i["target_id"], i["hidden"])
                            for i in api_client.get(API + "/crunchyroll/show").get_json()["items"]]


def test_with_everything_off_the_answer_is_that_of_a_fresh_install(api_client, conn, alex):
    fresh = api_client.get(API).get_json()

    _youtube(conn, alex)
    _crunchyroll(conn, alex)
    db.set_setting(conn, "yt_enabled", "0")
    db.set_setting(conn, "crunchyroll_enabled", "0")
    conn.commit()

    assert api_client.get(API).get_json() == fresh == {"sections": []}


def test_a_person_switched_off_has_no_section(conn, alex):
    _youtube(conn, alex)
    conn.execute("UPDATE users SET youtube_stage = NULL WHERE id = ?", (alex,))

    assert _lists(conn).sections() == []


# ---- the routes ----

def test_a_child_sees_only_their_own_list_whatever_they_send(api_client, conn, alex):
    sam = _person(conn, "Sam")
    _device(conn, sam, mac="aa:bb:cc:dd:ee:21", ip="192.168.1.200")
    _crunchyroll(conn, alex, shows=((SHOW, "Spy x Family"),))
    _crunchyroll(conn, sam, shows=(("GSECRET01", "Sams Show"),))
    conn.commit()

    listed = api_client.get(API + f"/crunchyroll/show?user_id={sam}&page=0")
    refused = api_client.post(API + "/remove", json={"integration": "crunchyroll", "kind": "show",
                                                     "target_id": "GSECRET01", "user_id": sam}, headers=MARKED)

    assert [i["title"] for i in listed.get_json()["items"]] == ["Spy x Family"]
    assert listed.headers["Cache-Control"] == "no-store"
    assert refused.status_code == 404
    assert _ids(conn, "crunchyroll", "show", ip="192.168.1.200") == [("GSECRET01", False)]


def test_a_write_needs_the_kids_header(api_client, conn, alex):
    _crunchyroll(conn, alex)
    conn.commit()

    response = api_client.post(API + "/remove", json={"integration": "crunchyroll", "kind": "show",
                                                      "target_id": SHOW})

    assert response.status_code == 403


def test_an_unknown_device_gets_no_list(api_client, conn):
    response = api_client.get(API)

    assert response.status_code == 403 and response.get_json()["error"]["code"] == "kids.unknown_device"


def test_a_device_with_no_person_has_no_sections(api_client, conn):
    _device(conn, None)
    _youtube(conn, _person(conn, "Alex"))
    conn.commit()

    assert api_client.get(API).get_json() == {"sections": []}


def test_long_lists_come_a_page_at_a_time(api_client, conn, alex):
    shows = tuple((f"G{n:08d}", f"Show {n:03d}") for n in range(ApprovedSource.PAGE + 2))
    _crunchyroll(conn, alex, shows=shows)
    conn.commit()

    first = api_client.get(API + "/crunchyroll/show").get_json()
    second = api_client.get(API + "/crunchyroll/show?page=1").get_json()

    assert len(first["items"]) == ApprovedSource.PAGE and first["next_page"] == 1
    assert [i["title"] for i in second["items"]] == ["Show 048", "Show 049"] and second["next_page"] is None
    assert api_client.get(API).get_json()["sections"][0]["counts"] == [{"kind": "show", "count": 50}]


def test_a_section_leads_where_its_tile_does_and_carries_its_blocked_state(conn, alex, monkeypatch):
    _youtube(conn, alex)
    monkeypatch.setattr("services.kid_home.yt_block.block_reason", lambda conn, device: ("schedule", "Bedtime"))

    [section] = _lists(conn).sections()

    assert section["url"] == "/watch" and section["external"] is False
    assert section["blocked"] == {"kind": "schedule", "name": "Bedtime"}

def test_news_entries_name_what_they_are_about(conn, alex):
    _youtube(conn, alex)
    IntegrationNews.record(conn, registry.YOUTUBE, [alex], "channel", CH, "Blender")

    assert IntegrationNews(conn, alex).items()[0]["target_id"] == CH


# ---- another integration needs no change to the shared code ----

def test_every_integration_with_a_list_has_a_source():
    listed = {entry.key for entry in registry.all_integrations() if entry.approved_kinds}

    assert listed <= set(ApprovedLists.SOURCES)


def test_a_third_registered_integration_works_through_the_shared_code(api_client, conn, alex, monkeypatch):
    exampletv = replace(registry.get(registry.CRUNCHYROLL), key="exampletv", name="ExampleTV", enabled_setting="exampletv_enabled",
                     person_sql="SELECT 1 FROM users WHERE id = ?", people_sql="SELECT id FROM users",
                     tile_kind=registry.TILE_SITE, site_url="https://tv.example.com/",
                     item_links=(("channel", "https://tv.example.com/{id}"),), image_hosts=("img.example.com",),
                     approved_kinds=("channel",))
    monkeypatch.setattr(registry, "_REGISTRY", (*registry.all_integrations(), exampletv))
    monkeypatch.setattr(registry, "_BY_KEY", {entry.key: entry for entry in registry._REGISTRY})
    hidden: set[str] = set()

    class ExampleSource(ApprovedSource):
        KEY = "exampletv"

        def items(self, kind):
            return [self._item(kind, "artist", "Artist", thumbnail_url="https://img.example.com/a.png",
                               hidden="artist" in hidden)]

        def remove(self, kind, target_id):
            hidden.add(target_id)
            return Notice("kids.approved.removed", "Removed.")

        def put_back(self, kind, target_id):
            hidden.discard(target_id)
            return Notice("kids.approved.put_back", "Back.")

    monkeypatch.setitem(ApprovedLists.SOURCES, "exampletv", ExampleSource)
    db.set_setting(conn, "exampletv_enabled", "1")
    conn.commit()

    [section] = api_client.get(API).get_json()["sections"]
    [item] = api_client.get(API + "/exampletv/channel").get_json()["items"]
    removed = api_client.post(API + "/remove", json={"integration": "exampletv", "kind": "channel",
                                                     "target_id": "artist"}, headers=MARKED)

    assert section["service"] == "ExampleTV" and section["counts"] == [{"kind": "channel", "count": 1}]
    assert item["link"] == "https://tv.example.com/artist" and item["thumbnail_url"].startswith("https://img.example.com/")
    assert removed.status_code == 200 and hidden == {"artist"}

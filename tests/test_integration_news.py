"""The kids' "New for you" list (internal #224): common/integration_news.py, the
grant paths that write it, and the Kids Dashboard routes that read it."""
from __future__ import annotations

import ast
import re
from dataclasses import replace
from pathlib import Path

import pytest

import db
import integration_registry as registry
import yt_api
from integration_news import IntegrationNews
from services import report, users as users_service, youtube
from services.access import AccessSelection
from services.integrations import approve_for_users
from services.kid_home import KidHome

CH = "UC_x5XG1OV2P6uZZ5FSM9Ttw"
SHOW = "GYE5K0XVR"
IP = "127.0.0.1"
MARKED = {"X-OptiGate-Kids": "1"}
REPO = Path(__file__).resolve().parent.parent


def _person(conn, name, *, youtube_on=True):
    return conn.execute(
        "INSERT INTO users (username, display_name, password_hash, youtube_stage, created_at) VALUES (?, ?, 'x', ?, ?)",
        (name.lower(), name, "curated" if youtube_on else None, db.now_iso()),
    ).lastrowid


def _device(conn, user_id, *, mac="aa:bb:cc:dd:ee:20", ip=IP, group_id=None):
    now = db.now_iso()
    device_id = conn.execute(
        "INSERT INTO devices (mac_address, label, user_id, group_id, bump_enabled, is_authenticated, created_at) "
        "VALUES (?, 'Tablet', ?, ?, 1, 1, ?)", (mac, user_id, group_id, now),
    ).lastrowid
    conn.execute(
        "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, "
        "active) VALUES (?, ?, ?, ?, ?, 'snapshot', 1)", (device_id, mac, ip, now, now),
    )
    return device_id


def _youtube_on(conn):
    db.set_setting(conn, "yt_enabled", "1")


def _crunchyroll_on(conn, *user_ids):
    db.set_setting(conn, "crunchyroll_enabled", "1")
    for user_id in user_ids:
        conn.execute("INSERT OR IGNORE INTO integration_people (integration, user_id) VALUES ('crunchyroll', ?)",
                     (user_id,))


@pytest.fixture
def fake_channel(monkeypatch):
    monkeypatch.setattr(yt_api, "get_channel", lambda conn, **kw: {
        "channel_id": CH, "title": "Blender", "handle": "@Blender",
        "thumbnail_url": "https://yt3.ggpht.com/blender.jpg", "uploads_playlist_id": "UU" + CH[2:]})


def _news(conn, user_id):
    return IntegrationNews(conn, user_id).items()


def _titles(conn, user_id):
    return [item["title"] for item in _news(conn, user_id)]


# ---- the shared record ----

def test_a_recorded_approval_is_new_until_the_list_is_opened(conn):
    _youtube_on(conn)
    alex = _person(conn, "Alex")

    IntegrationNews.record(conn, registry.YOUTUBE, [alex], "channel", CH, "Blender",
                           "https://yt3.ggpht.com/blender.jpg")
    [item] = _news(conn, alex)

    assert item["service"] == "YouTube" and item["kind"] == "channel" and item["seen"] is False
    assert item["link"] == f"/watch#channel={CH}" and item["external"] is False
    assert IntegrationNews(conn, alex).unseen_counts() == {"youtube": 1}

    IntegrationNews(conn, alex).mark_seen()

    assert _news(conn, alex)[0]["seen"] is True
    assert IntegrationNews(conn, alex).unseen_counts() == {}


def test_a_picture_from_anywhere_but_the_integrations_own_hosts_is_dropped(conn):
    _youtube_on(conn)
    alex = _person(conn, "Alex")

    IntegrationNews.record(conn, registry.YOUTUBE, [alex], "channel", "UC1", "One", "https://evil.example/x.jpg")
    IntegrationNews.record(conn, registry.YOUTUBE, [alex], "channel", "UC2", "Two", "http://i.ytimg.com/x.jpg")

    assert [item["thumbnail_url"] for item in _news(conn, alex)] == [None, None]


def test_approving_the_same_thing_again_brings_it_back_as_new_once(conn):
    _youtube_on(conn)
    alex = _person(conn, "Alex")

    IntegrationNews.record(conn, registry.YOUTUBE, [alex], "channel", CH, "Blender")
    IntegrationNews(conn, alex).mark_seen()
    IntegrationNews.record(conn, registry.YOUTUBE, [alex], "channel", CH, "Blender")

    assert [item["seen"] for item in _news(conn, alex)] == [False]


def test_an_unknown_integration_is_a_programming_error(conn):
    with pytest.raises(KeyError):
        IntegrationNews.record(conn, "no-such-service", [1], "thing", "x", "X")


def test_clear_empties_the_list(conn):
    _youtube_on(conn)
    alex = _person(conn, "Alex")
    IntegrationNews.record(conn, registry.YOUTUBE, [alex], "channel", CH, "Blender")

    IntegrationNews(conn, alex).clear()

    assert _news(conn, alex) == []


# ---- YouTube: only the people newly given access ----

def test_adding_a_channel_tells_the_people_it_is_approved_for(conn, fake_channel):
    _youtube_on(conn)
    alex, sam = _person(conn, "Alex"), _person(conn, "Sam")

    youtube.add_channel(conn, CH, AccessSelection(False, user_ids=frozenset({alex})))

    assert _titles(conn, alex) == ["Blender"] and _titles(conn, sam) == []
    assert _news(conn, alex)[0]["thumbnail_url"] == "https://yt3.ggpht.com/blender.jpg"


def test_widening_who_has_a_channel_does_not_tell_those_who_had_it_again(conn, fake_channel):
    _youtube_on(conn)
    alex, sam = _person(conn, "Alex"), _person(conn, "Sam")
    youtube.add_channel(conn, CH, AccessSelection(False, user_ids=frozenset({alex})))
    IntegrationNews(conn, alex).mark_seen()

    youtube.set_channel_access(conn, CH, AccessSelection(False, user_ids=frozenset({alex, sam})))
    youtube.add_channel(conn, CH, AccessSelection(False, user_ids=frozenset({sam})))

    assert [item["seen"] for item in _news(conn, alex)] == [True]
    assert [item["seen"] for item in _news(conn, sam)] == [False]


def test_a_device_approval_tells_the_devices_person(conn, fake_channel):
    _youtube_on(conn)
    alex, sam = _person(conn, "Alex"), _person(conn, "Sam")
    tablet = _device(conn, alex)

    youtube.add_channel(conn, CH, AccessSelection(False, device_ids=frozenset({tablet})))

    assert _titles(conn, alex) == ["Blender"] and _titles(conn, sam) == []


def test_approving_for_everyone_tells_only_the_people_switched_on_now(conn, fake_channel):
    _youtube_on(conn)
    alex = _person(conn, "Alex")
    off = _person(conn, "Sam", youtube_on=False)

    youtube.add_channel(conn, CH, AccessSelection(True))
    later = _person(conn, "Jordan")

    assert _titles(conn, alex) == ["Blender"]
    assert conn.execute("SELECT COUNT(*) FROM integration_news WHERE user_id IN (?, ?)", (off, later)).fetchone()[0] == 0


def test_removing_an_approval_tells_nobody(conn, fake_channel):
    _youtube_on(conn)
    alex = _person(conn, "Alex")
    youtube.add_channel(conn, CH, AccessSelection(False, user_ids=frozenset({alex})))
    IntegrationNews(conn, alex).clear()

    youtube.set_channel_access(conn, CH, AccessSelection(True))
    youtube.set_channel_access(conn, CH, AccessSelection(False, user_ids=frozenset({alex})))
    youtube.remove_channel(conn, CH)

    assert _news(conn, alex) == []


def test_an_answered_request_carries_the_parents_note_to_the_asker_only(conn, fake_channel):
    _youtube_on(conn)
    alex, sam = _person(conn, "Alex"), _person(conn, "Sam")
    request_id = conn.execute(
        "INSERT INTO yt_requests (user_id, kind, target_id, title, created_at) VALUES (?, 'channel', ?, 'Blender', ?)",
        (alex, CH, db.now_iso()),
    ).lastrowid

    youtube.decide_request(conn, request_id, "approve_channel", note="One hour a day",
                           access=AccessSelection(False, user_ids=frozenset({alex, sam})))

    assert _news(conn, alex)[0]["note"] == "One hour a day"
    assert _news(conn, sam)[0]["note"] is None


def test_a_declined_request_is_not_news(conn):
    _youtube_on(conn)
    alex = _person(conn, "Alex")
    request_id = conn.execute(
        "INSERT INTO yt_requests (user_id, kind, target_id, title, created_at) VALUES (?, 'channel', ?, 'Blender', ?)",
        (alex, CH, db.now_iso()),
    ).lastrowid

    youtube.decide_request(conn, request_id, "decline", note="Not now")

    assert _news(conn, alex) == []


# ---- Crunchyroll ----

def test_every_crunchyroll_grant_path_tells_only_the_people_new_to_the_show(conn, monkeypatch):
    alex, sam, jordan = _person(conn, "Alex"), _person(conn, "Sam"), _person(conn, "Jordan")
    _crunchyroll_on(conn, alex, sam)

    users_service.approve_show(conn, alex, url=f"https://www.crunchyroll.com/series/{SHOW}/spy-x-family",
                               name="Spy x Family")
    IntegrationNews(conn, alex).mark_seen()
    approve_for_users(conn, [alex, sam], existing_series_id=SHOW)

    assert [item["seen"] for item in _news(conn, alex)] == [True]
    [item] = _news(conn, sam)
    assert item["title"] == "Spy x Family" and item["link"] == f"https://www.crunchyroll.com/series/{SHOW}"
    assert item["external"] is True
    assert conn.execute("SELECT COUNT(*) FROM integration_news WHERE user_id = ?", (jordan,)).fetchone()[0] == 0


def test_a_report_approval_for_everyone_tells_only_the_people_switched_on(conn, monkeypatch):
    monkeypatch.setattr(report.cr_api, "series_title", lambda series_id: "Spy x Family")
    alex, sam = _person(conn, "Alex"), _person(conn, "Sam")
    _crunchyroll_on(conn, alex)
    row = {"series_id": SHOW, "user_id": alex, "username": "alex"}

    report._approve_show(conn, row, "global")

    assert _titles(conn, alex) == ["Spy x Family"]
    assert conn.execute("SELECT COUNT(*) FROM integration_news WHERE user_id = ?", (sam,)).fetchone()[0] == 0


# ---- off means off ----

def test_a_switched_off_integration_is_neither_shown_nor_counted_and_nothing_is_lost(conn):
    _youtube_on(conn)
    alex = _person(conn, "Alex")
    IntegrationNews.record(conn, registry.YOUTUBE, [alex], "channel", CH, "Blender")

    db.set_setting(conn, "yt_enabled", "0")
    IntegrationNews(conn, alex).mark_seen()
    IntegrationNews(conn, alex).clear()

    assert _news(conn, alex) == [] and IntegrationNews(conn, alex).unseen_counts() == {}

    _youtube_on(conn)

    assert [item["seen"] for item in _news(conn, alex)] == [False]


def test_with_every_integration_off_the_home_answer_has_no_news(conn):
    alex = _person(conn, "Alex")
    _device(conn, alex)
    IntegrationNews.record(conn, registry.YOUTUBE, [alex], "channel", CH, "Blender")

    home = KidHome(conn, IP).to_json()

    assert home["tiles"] == [] and home["news_unseen"] == 0


def test_the_home_tiles_carry_their_own_unseen_count(conn):
    _youtube_on(conn)
    alex = _person(conn, "Alex")
    _crunchyroll_on(conn, alex)
    _device(conn, alex)
    IntegrationNews.record(conn, registry.YOUTUBE, [alex], "channel", CH, "Blender")
    IntegrationNews.record(conn, registry.YOUTUBE, [alex], "video", "aqz-KE-bpKQ", "Bunny")

    home = KidHome(conn, IP).to_json()

    assert {tile["key"]: tile["new"] for tile in home["tiles"]} == {"youtube": 2, "crunchyroll": 0}
    assert home["news_unseen"] == 2


# ---- another integration needs no change to the shared code ----

def test_a_third_registered_integration_works_without_changes(conn, monkeypatch):
    exampletv = replace(registry.get(registry.CRUNCHYROLL), key="exampletv", name="ExampleTV", enabled_setting="exampletv_enabled",
                     person_sql="SELECT 1 FROM users WHERE id = ?", people_sql="SELECT id FROM users",
                     item_links=(("channel", "https://tv.example.com/{id}"),), image_hosts=("img.example.com",))
    monkeypatch.setattr(registry, "_REGISTRY", (*registry.all_integrations(), exampletv))
    monkeypatch.setattr(registry, "_BY_KEY", {entry.key: entry for entry in registry._REGISTRY})
    db.set_setting(conn, "exampletv_enabled", "1")
    alex = _person(conn, "Alex")

    IntegrationNews.record(conn, "exampletv", [alex], "channel", "artist", "Artist",
                           "https://img.example.com/a.png")
    [item] = _news(conn, alex)

    assert item["service"] == "ExampleTV" and item["link"] == "https://tv.example.com/artist"
    assert item["thumbnail_url"] == "https://img.example.com/a.png"
    assert "img.example.com" in registry.image_hosts()


_APPROVAL_INSERT = re.compile(
    r"INSERT\s+(?:OR\s+\w+\s+)?INTO\s+(user_shows|yt_(?:channel|video)_(?:users|groups|devices))\b"
    r"|INSERT\s+INTO\s+\{table\}"
)
# Restoring a backup puts approvals back; it is not news.
_NOT_GRANTS = {"common/backup.py", "common/db.py"}


def test_every_code_path_that_grants_an_approval_writes_news():
    """A new grant path cannot forget the record call: any function that
    inserts into an approval table must call IntegrationNews.record."""
    checked = 0

    for path in sorted([*REPO.glob("common/*.py"), *REPO.glob("dashboard/**/*.py"), *REPO.glob("controller/*.py")]):
        relative = path.relative_to(REPO).as_posix()

        if relative in _NOT_GRANTS:
            continue

        source = path.read_text(encoding="utf-8")

        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue

            body = ast.get_source_segment(source, node) or ""
            match = _APPROVAL_INSERT.search(body)

            if match is None or (match.group(1) is None and ".tables(" not in body):
                continue

            checked += 1
            assert "IntegrationNews.record" in body, f"{relative}:{node.name} grants without telling anyone"

    assert checked >= 2


# ---- the Kids Dashboard routes ----

def test_the_kids_routes_list_mark_seen_and_clear_the_callers_own_news(api_client, conn):
    _youtube_on(conn)
    alex, sam = _person(conn, "Alex"), _person(conn, "Sam")
    _device(conn, alex)
    IntegrationNews.record(conn, registry.YOUTUBE, [alex], "channel", CH, "Blender")
    IntegrationNews.record(conn, registry.YOUTUBE, [sam], "channel", "UCsam", "Secret")
    conn.commit()

    listed = api_client.get("/kids/api/v1/news?user_id=%d" % sam)
    assert [item["title"] for item in listed.get_json()["items"]] == ["Blender"]
    assert listed.headers["Cache-Control"] == "no-store"

    assert api_client.post("/kids/api/v1/news/seen", json={}).status_code == 403
    assert api_client.post("/kids/api/v1/news/seen", json={}, headers=MARKED).status_code == 200
    assert api_client.get("/kids/api/v1/news").get_json()["items"][0]["seen"] is True

    assert api_client.post("/kids/api/v1/news/clear", json={}, headers=MARKED).status_code == 200
    assert api_client.get("/kids/api/v1/news").get_json()["items"] == []
    assert _titles(conn, sam) == ["Secret"]


def test_an_unknown_device_gets_no_news(api_client, conn):
    response = api_client.get("/kids/api/v1/news")

    assert response.status_code == 403 and response.get_json()["error"]["code"] == "kids.unknown_device"


def test_the_kids_page_allows_pictures_from_the_integrations_hosts_only():
    import kids_page

    img = next(part for part in kids_page.KIDS_CSP.split("; ") if part.startswith("img-src"))

    assert img == "img-src 'self' data: " + " ".join(f"https://{h}" for h in registry.image_hosts())
    # The built-in ones, whatever integration folders add (internal #152).
    assert {"https://i.ytimg.com", "https://yt3.ggpht.com"} <= set(img.split())


# ---- a thing renamed later ----

def test_a_rename_reaches_that_thing_only_for_everyone_and_stays_seen(conn):
    alex, sam = _person(conn, "Alex"), _person(conn, "Sam")
    _youtube_on(conn)
    _crunchyroll_on(conn, alex)
    IntegrationNews.record(conn, registry.YOUTUBE, [alex, sam], "channel", CH, "Old")
    IntegrationNews.record(conn, registry.YOUTUBE, [alex], "channel", "UCother", "Other thing")
    IntegrationNews.record(conn, registry.YOUTUBE, [alex], "video", CH, "Other kind")
    IntegrationNews.record(conn, registry.CRUNCHYROLL, [alex], "channel", CH, "Other service")
    IntegrationNews(conn, alex).mark_seen()

    with db.transaction(conn):
        IntegrationNews.retitle(conn, registry.YOUTUBE, "channel", CH, "N" * (IntegrationNews.MAX_TITLE + 1))

    new = "N" * IntegrationNews.MAX_TITLE
    assert sorted(item["title"] for item in _news(conn, alex)) == [new, "Other kind", "Other service", "Other thing"]
    assert all(item["seen"] for item in _news(conn, alex))
    assert [(item["title"], item["seen"]) for item in _news(conn, sam)] == [(new, False)]

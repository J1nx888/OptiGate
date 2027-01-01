"""Golden snapshots of YouTube Curated for one seeded household: the
managed DNS rules, the proxy's decision for a matrix of player requests,
and the JSON the Watch page, the Kids Dashboard and the admin page get.

These pin today's behaviour before the shared curated layer is pulled out
of the YouTube code (the internal planning notes, step A0). A later
refactor must leave every file under tests/golden/youtube/ unchanged; a
deliberate behaviour change rewrites them with

    OG_UPDATE_GOLDEN=1 pytest tests/test_youtube_golden.py

and the diff of those files goes in the same pull request.

Dates and timestamps are replaced by "<ts>" (the seed uses fixed dates,
but some answers carry today's date or the time of the request)."""
from __future__ import annotations

import json
import os
from datetime import datetime
import re
from pathlib import Path

import pytest

import authz_helper
import db
import dns_rules
import identity
import integration_folders
import integration_registry
import yt_api
import yt_policy
from helper_decisions import decided_as_squid_asks

GOLDEN = Path(__file__).parent / "golden" / "youtube"
UPDATE = os.environ.get("OG_UPDATE_GOLDEN") == "1"
WATCH = "https://optigate.home/"
PLAYER = "www.youtube-nocookie.com:443"

CH_ALL, CH_AVA, CH_SHORTS, CH_LIVE, CH_BLOCKED = (
    "UC_x5XG1OV2P6uZZ5FSM9Ttw", "UCaaaaaaaaaaaaaaaaaaaaaa", "UCbbbbbbbbbbbbbbbbbbbbbb",
    "UCcccccccccccccccccccccc", "UCdddddddddddddddddddddd")
VID, VID_OLD, SHORT, AVA_VID, SHORTS_ONLY, LIVE_NOW, ENDED, DIRECT, BLOCKED_VID, FOREIGN = (
    "aqz-KE-bpKQ", "YE7VzlLtp-4", "shortAAAAAA", "avaVIDEO001", "shortsOnly1", "liveNOW0001",
    "liveENDED01", "directVID01", "blockedVID1", "dQw4w9WgXcQ")
SEED_TS = "2026-09-01T12:00:00+00:00"

_TS = re.compile(r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?")


@pytest.fixture(autouse=True)
def _fixed_environment(monkeypatch):
    monkeypatch.delenv("DASHBOARD_URL", raising=False)
    monkeypatch.setattr(yt_api, "resolve_video", lambda conn, video_id: None)


def _scrub(value):
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    if isinstance(value, str):
        return _TS.sub("<ts>", value)
    return value


def _matches_golden(name: str, value) -> None:
    text = json.dumps(_scrub(value), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    path = GOLDEN / f"{name}.json"
    if UPDATE:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return
    assert path.exists(), f"no golden file {path.name}; run with OG_UPDATE_GOLDEN=1 to write it"
    assert text == path.read_text(encoding="utf-8"), f"{path.name} changed"


def _person(conn, name, *, curated=True, search=0, shorts=0):
    return conn.execute(
        "INSERT INTO users (username, display_name, password_hash, youtube_stage, yt_search_enabled, "
        "yt_include_shorts, created_at) VALUES (?, ?, 'x', ?, ?, ?, ?)",
        (name.lower(), name, "curated" if curated else None, search, shorts, SEED_TS),
    ).lastrowid


def _device(conn, user_id, mac, ip, *, bump=1, label="Tablet"):
    device_id = conn.execute(
        "INSERT INTO devices (mac_address, label, user_id, bump_enabled, is_authenticated, created_at) "
        "VALUES (?, ?, ?, ?, 1, ?)", (mac, label, user_id, bump, SEED_TS),
    ).lastrowid
    conn.execute(
        "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, "
        "active) VALUES (?, ?, ?, ?, ?, 'snapshot', 1)", (device_id, mac, ip, SEED_TS, SEED_TS),
    )
    return device_id


def _channel(conn, channel_id, title, *, everyone=0, shorts=0, videos=1, live=0):
    conn.execute(
        "INSERT INTO yt_channels (channel_id, title, handle, everyone, approved_at, last_synced_at, include_shorts, "
        "include_videos, include_live, banner_url) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '')",
        (channel_id, title, "@" + title.replace(" ", ""), everyone, SEED_TS, SEED_TS, shorts, videos, live),
    )


def _video(conn, video_id, channel_id, title, published, *, short=0, live_state=None, everyone=0, approved=False):
    conn.execute(
        "INSERT INTO yt_videos (video_id, channel_id, channel_title, title, published_at, duration_seconds, "
        "embeddable, is_short, everyone, approved_at, last_synced_at, description, live_state, live_starts_at) "
        "VALUES (?, ?, (SELECT title FROM yt_channels WHERE channel_id = ?), ?, ?, 600, 1, ?, ?, ?, ?, '', ?, ?)",
        (video_id, channel_id, channel_id, title, published, short, everyone, SEED_TS if approved else None,
         SEED_TS, live_state, published if live_state else None),
    )


def seed_household(conn, ava_ip: str) -> dict:
    """Ava: switched on, search on, a proxy-checked tablet at `ava_ip`.
    Ben: switched on, his laptop has no proxy check. Cal: switched on,
    a category blocks youtube.com for him. Dee: not switched on. Plus a
    shared TV with nobody's name on it."""
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "1")
    db.set_setting(conn, "local_network", "")
    yt_policy.ensure_embed_domain(conn)

    ava = _person(conn, "Ava", search=1, shorts=1)
    ben = _person(conn, "Ben")
    cal = _person(conn, "Cal")
    dee = _person(conn, "Dee", curated=False)
    ava_tablet = _device(conn, ava, "aa:bb:cc:dd:10:01", ava_ip)
    _device(conn, ben, "aa:bb:cc:dd:10:02", "192.168.1.201", bump=0, label="Laptop")
    _device(conn, cal, "aa:bb:cc:dd:10:03", "192.168.1.202")
    _device(conn, dee, "aa:bb:cc:dd:10:04", "192.168.1.203")
    _device(conn, None, "aa:bb:cc:dd:10:05", "192.168.1.204", label="TV")

    category = conn.execute(
        "INSERT INTO categories (name, is_global, created_at) VALUES ('Video', 0, ?)", (SEED_TS,)).lastrowid
    conn.execute("INSERT INTO category_domains (category_id, pattern, source, created_at) "
                 "VALUES (?, 'youtube\\.com', 'manual', ?)", (category, SEED_TS))
    conn.execute("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (category, cal))

    _channel(conn, CH_ALL, "Blender", everyone=1, shorts=1)
    _channel(conn, CH_AVA, "Ava Only")
    conn.execute("INSERT INTO yt_channel_users (channel_id, user_id) VALUES (?, ?)", (CH_AVA, ava))
    _channel(conn, CH_SHORTS, "Shorts Only", everyone=1, shorts=1, videos=0)
    _channel(conn, CH_LIVE, "Live Show", everyone=1, live=1)
    _channel(conn, CH_BLOCKED, "Blocked Channel", everyone=1)

    _video(conn, VID, CH_ALL, "Big Buck Bunny", "2026-08-20T10:00:00+00:00")
    _video(conn, VID_OLD, CH_ALL, "Sintel", "2026-07-01T10:00:00+00:00")
    _video(conn, SHORT, CH_ALL, "A Short", "2026-08-21T10:00:00+00:00", short=1)
    _video(conn, AVA_VID, CH_AVA, "For Ava", "2026-08-22T10:00:00+00:00")
    _video(conn, SHORTS_ONLY, CH_SHORTS, "Only Short", "2026-08-23T10:00:00+00:00", short=1)
    _video(conn, LIVE_NOW, CH_LIVE, "On Air", "2026-08-24T10:00:00+00:00", live_state="live")
    _video(conn, ENDED, CH_LIVE, "Last Week's Stream", "2026-08-17T10:00:00+00:00", live_state="ended")
    _video(conn, BLOCKED_VID, CH_BLOCKED, "Blocked Video", "2026-08-25T10:00:00+00:00")
    _video(conn, DIRECT, "UCeeeeeeeeeeeeeeeeeeeeee", "Directly Approved", "2026-08-26T10:00:00+00:00",
           approved=True)
    conn.execute("INSERT INTO yt_video_users (video_id, user_id) VALUES (?, ?)", (DIRECT, ava))
    conn.execute("INSERT INTO yt_blocked (kind, target_id, title, created_at) "
                 "VALUES ('channel', ?, 'Blocked Channel', ?)", (CH_BLOCKED, SEED_TS))

    for kind, target, title, status in (("video", FOREIGN, "Never Gonna", "pending"),
                                        ("channel", "UCffffffffffffffffffffff", "Some Channel", "declined"),
                                        ("video", DIRECT, "Directly Approved", "approved")):
        conn.execute(
            "INSERT INTO yt_requests (user_id, device_id, kind, target_id, title, status, parent_note, created_at, "
            "decided_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (ava, ava_tablet, kind, target, title, status, None if status == "pending" else "ok", SEED_TS,
             None if status == "pending" else SEED_TS),
        )
    # Live streams are per person since internal #310: the "Live Show" channel's
    # live=1 becomes on for whoever has it, as the upgrade does.
    db.live_access_from_include_live(conn)
    conn.commit()
    return {"ava": ava, "ben": ben, "cal": cal, "dee": dee, "ava_tablet": ava_tablet}


# ---- the managed DNS rules ----

def _dns_rules(conn) -> dict:
    """policy.json's rules for YouTube's player and the bump hard-deny, at a fixed time (the seed's)."""
    devices = dns_rules.EligibleDevices.load(conn)
    now = datetime.fromisoformat(SEED_TS)
    youtube = dns_rules.EmbeddedPlayerRules(conn, devices, now, (integration_registry.get("youtube"),)).rules()
    return {
        "youtube_player_rules": [rule.to_json() for rule in youtube],
        "bump_deny_rules": [rule.to_json() for rule in dns_rules.DomainDenyRules(conn, devices, "bump").rules()],
    }


def test_the_managed_dns_rules_for_the_seeded_household_are_unchanged(conn):
    seed_household(conn, "192.168.1.200")
    _matches_golden("dns_rules", _dns_rules(conn))


def test_the_managed_dns_rules_with_the_household_switch_off_are_unchanged(conn):
    seed_household(conn, "192.168.1.200")
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "0")
    _matches_golden("dns_rules_switched_off", _dns_rules(conn))


# ---- the proxy's decision for player requests ----

AUTHZ_MATRIX = [
    ("approved for everyone", "192.168.1.200", f"/embed/{VID}?rel=0", WATCH),
    ("approved for this person only", "192.168.1.200", f"/embed/{AVA_VID}", WATCH),
    ("approved directly", "192.168.1.200", f"/embed/{DIRECT}", WATCH),
    ("not approved", "192.168.1.200", f"/embed/{FOREIGN}", WATCH),
    ("blocked channel", "192.168.1.200", f"/embed/{BLOCKED_VID}", WATCH),
    ("short of a channel with shorts on", "192.168.1.200", f"/embed/{SHORT}", WATCH),
    ("short of a shorts-only channel", "192.168.1.200", f"/embed/{SHORTS_ONLY}", WATCH),
    ("live stream", "192.168.1.200", f"/embed/{LIVE_NOW}", WATCH),
    ("recording of a stream", "192.168.1.200", f"/embed/{ENDED}", WATCH),
    ("no referer", "192.168.1.200", f"/embed/{VID}", "-"),
    ("referer from another site", "192.168.1.200", f"/embed/{VID}", "https://evil.example/"),
    ("referer from the admin port", "192.168.1.200", f"/embed/{VID}", "https://optigate.home:8787/"),
    ("plain http referer", "192.168.1.200", f"/embed/{VID}", "http://optigate.home/"),
    ("playlist shape", "192.168.1.200", f"/embed/{VID}?playlist={FOREIGN}", WATCH),
    ("watch shape", "192.168.1.200", f"/watch?v={VID}", WATCH),
    ("player script", "192.168.1.200", "/s/player/8ab5c328/player_embed_es6.vflset/en_US/base.js", "-"),
    ("player api", "192.168.1.200", "/youtubei/v1/player?prettyPrint=false", "-"),
    ("stats for an unapproved video", "192.168.1.200", f"/api/stats/watchtime?docid={FOREIGN}&ns=yt", "-"),
    ("stats for an approved video", "192.168.1.200", f"/api/stats/watchtime?docid={VID}", "-"),
    ("blocked right now by a category", "192.168.1.202", f"/embed/{VID}", WATCH),
    ("person not switched on", "192.168.1.203", f"/embed/{FOREIGN}", "https://some-blog.example/"),
    ("shared device", "192.168.1.204", f"/embed/{FOREIGN}", "https://some-blog.example/"),
]


def test_the_proxys_decisions_for_the_player_request_matrix_are_unchanged(conn):
    seed_household(conn, "192.168.1.200")
    for mac, ip in (("aa:bb:cc:dd:10:01", "192.168.1.200"), ("aa:bb:cc:dd:10:03", "192.168.1.202"),
                    ("aa:bb:cc:dd:10:04", "192.168.1.203"), ("aa:bb:cc:dd:10:05", "192.168.1.204")):
        identity.record_binding(conn, mac, ip, source="rtnetlink")
    results = {}
    for label, ip, path, referer in AUTHZ_MATRIX:
        conn.execute("DELETE FROM access_log")  # each case alone: no log dedupe against the one before
        allowed = decided_as_squid_asks(authz_helper.decide, conn, ip, PLAYER, path, "-", "443", referer)
        rows = conn.execute("SELECT reason, allowed, series_id, series_name FROM access_log ORDER BY id").fetchall()
        results[label] = {"allowed": allowed, "logged": [dict(r) for r in rows]}
    _matches_golden("authz_decisions", results)


# ---- the Watch page, Kids Dashboard and admin JSON ----

WATCH_HEADERS = {"X-OptiGate-Watch": "1"}
KIDS_HEADERS = {"X-OptiGate-Kids": "1"}


@pytest.fixture
def household(api_app):
    conn = db.get_conn()
    try:
        ids = seed_household(conn, "127.0.0.1")
    finally:
        conn.close()
    return ids


def _get(client, url, **kwargs):
    response = client.get(url, base_url="https://optigate.home", **kwargs)
    return {"status": response.status_code, "body": response.get_json()}


def test_the_watch_api_answers_for_the_seeded_household_are_unchanged(household, api_client):
    get = lambda url: _get(api_client, url, headers=WATCH_HEADERS)  # noqa: E731
    me = get("/watch/api/v1/me")
    # A folder's Watch section adds its availability; the snapshot is of
    # the built-in ones, as for the admin overview below.
    for name in integration_folders.FOLDERS.names():
        me["body"]["integrations"].pop(name, None)
    _matches_golden("watch_api", {
        "me": me,
        "catalog": get("/watch/api/v1/catalog"),
        "catalog_search": get("/watch/api/v1/catalog/search?q=blender"),
        "channel_all": get(f"/watch/api/v1/channels/{CH_ALL}"),
        "channel_person_only": get(f"/watch/api/v1/channels/{CH_AVA}"),
        "channel_shorts_only": get(f"/watch/api/v1/channels/{CH_SHORTS}?list=shorts"),
        "channel_shorts_only_summary": get(f"/watch/api/v1/channels/{CH_SHORTS}/summary"),
        "channel_live": get(f"/watch/api/v1/channels/{CH_LIVE}"),
        "channel_blocked": get(f"/watch/api/v1/channels/{CH_BLOCKED}"),
        "video_approved": get(f"/watch/api/v1/videos/{VID}"),
        "video_direct": get(f"/watch/api/v1/videos/{DIRECT}"),
        "video_live": get(f"/watch/api/v1/videos/{LIVE_NOW}"),
        "video_blocked": get(f"/watch/api/v1/videos/{BLOCKED_VID}"),
        "video_unknown": get(f"/watch/api/v1/videos/{FOREIGN}"),
        "requests": get("/watch/api/v1/requests"),
    })


def test_the_kids_dashboard_answers_for_the_seeded_household_are_unchanged(household, api_client):
    get = lambda url: _get(api_client, url, headers=KIDS_HEADERS)  # noqa: E731
    _matches_golden("kids_api", {
        "home": get("/kids/api/v1/home"),
        "approved": get("/kids/api/v1/approved"),
        "requests": get("/kids/api/v1/requests"),
    })


def test_the_admin_answers_for_the_seeded_household_are_unchanged(household, signed_in):
    get = lambda url: {"status": (r := signed_in.get(url)).status_code, "body": r.get_json()}  # noqa: E731
    _matches_golden("admin_api", {
        "youtube": get("/api/v1/integrations/youtube"),
        "youtube_usage": get("/api/v1/integrations/youtube/usage"),
    })

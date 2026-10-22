"""proxy/authz_helper.py's YouTube Curated branch (_decide_youtube):
stage routing, request classes, the Referer gate and the per-video
decision, driven through decide() exactly as Squid's helper loop would."""
from __future__ import annotations

import itertools

import pytest

import authz_helper
import db
import identity
import yt_api
import yt_policy
from helper_decisions import decided

IP = "192.168.1.200"
HOST = "www.youtube-nocookie.com:443"
VID = "aqz-KE-bpKQ"
OTHER = "dQw4w9WgXcQ"
CH = "UC_x5XG1OV2P6uZZ5FSM9Ttw"
WATCH = "https://optigate.home/"
_macs = itertools.count(1)


@pytest.fixture(autouse=True)
def _no_dashboard_url(monkeypatch):
    monkeypatch.delenv("DASHBOARD_URL", raising=False)


def _kid(conn, *, stage="curated", device_stage=None):
    uid = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, youtube_stage, created_at) "
        "VALUES ('kid', 'Kid', 'x', ?, ?)",
        (stage, db.now_iso()),
    ).lastrowid
    mac = f"aa:bb:cc:dd:01:{next(_macs):02x}"
    conn.execute(
        "INSERT INTO devices (mac_address, user_id, youtube_stage, bump_enabled, created_at) VALUES (?, ?, ?, 1, ?)",
        (mac, uid, device_stage, db.now_iso()),
    )
    conn.commit()
    identity.record_binding(conn, mac, IP, source="rtnetlink")
    yt_policy.ensure_embed_domain(conn)
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "1")  # the household switch
    return uid


def _approve_channel(conn):
    conn.execute(
        "INSERT INTO yt_channels (channel_id, title, everyone, approved_at) VALUES (?, 'Blender', 1, ?)",
        (CH, db.now_iso()),
    )
    conn.execute(
        "INSERT INTO yt_videos (video_id, channel_id, title, is_short, last_synced_at) VALUES (?, ?, 'BBB', 0, ?)",
        (VID, CH, db.now_iso()),
    )


def _decide(conn, path, referer=WATCH):
    return decided(authz_helper.decide, conn, IP, HOST, path, "-", "443", referer)


def _last(conn):
    return conn.execute("SELECT * FROM access_log ORDER BY id DESC LIMIT 1").fetchone()


def test_an_approved_embed_from_the_watch_page_is_allowed_and_logged_with_its_title(conn):
    _kid(conn)
    _approve_channel(conn)
    assert _decide(conn, f"/embed/{VID}?rel=0") is True
    row = _last(conn)
    assert (row["reason"], row["series_id"], row["series_name"], row["allowed"]) == (
        "yt_channel_approved", VID, "BBB", 1)


@pytest.mark.parametrize("referer", [
    "-", "https://evil.example/", "http://optigate.home/", "", "https://optigate.home:8787/",
    "https://optigate.home.evil.example/",
])
def test_an_embed_not_from_the_watch_page_is_denied(conn, referer):
    _kid(conn)
    _approve_channel(conn)
    assert _decide(conn, f"/embed/{VID}", referer) is False
    assert _last(conn)["reason"] == "yt_bad_referer"


def test_a_refused_embed_logs_the_referer_origin_only(conn, capsys):
    """internal #266: an approved video refused after a long idle. The log says
    what the browser sent, never its path or query."""
    _kid(conn)
    _approve_channel(conn)

    _decide(conn, f"/embed/{VID}", "https://elsewhere.example:8443/page?kid=1")
    _decide(conn, f"/embed/{VID}", "-")

    err = capsys.readouterr().err
    assert f"video={VID} referer=https://elsewhere.example:8443\n" in err
    assert f"video={VID} referer=absent\n" in err
    assert "kid=1" not in err and "/page" not in err


def test_an_allowed_embed_logs_nothing(conn, capsys):
    _kid(conn)
    _approve_channel(conn)
    _decide(conn, f"/embed/{VID}")
    assert "yt_bad_referer" not in capsys.readouterr().err


@pytest.mark.parametrize(("referer", "described"), [
    (None, "absent"), ("", "absent"), ("-", "absent"),
    ("https://OptiGate.home/watch#x", "https://optigate.home"),
    ("http://optigate.home:8080/a", "http://optigate.home:8080"),
    ("https://optigate.home:99999/", "malformed"),
    ("https://bad host\nnext/", "malformed"),
    ("not a url", "malformed"),
])
def test_describe_referer(referer, described):
    assert yt_policy.describe_referer(referer) == described


def test_an_unapproved_embed_is_denied_after_one_lookup(conn, monkeypatch):
    _kid(conn)
    _approve_channel(conn)
    looked_up = []
    monkeypatch.setattr(yt_api, "resolve_video", lambda c, v: looked_up.append(v))
    assert _decide(conn, f"/embed/{OTHER}") is False
    assert looked_up == [OTHER]
    assert _last(conn)["reason"] == "yt_not_approved"


def test_a_failed_lookup_fails_closed(conn, monkeypatch):
    _kid(conn)

    def boom(c, v):
        raise yt_api.QuotaExceeded("used up")

    monkeypatch.setattr(yt_api, "resolve_video", boom)
    assert _decide(conn, f"/embed/{OTHER}") is False
    assert _last(conn)["reason"] == "yt_resolution_failed"


@pytest.mark.parametrize("path", [f"/embed/{VID}?playlist={OTHER}", "/embed/videoseries?list=PL1", "/watch?v=x"])
def test_shapes_that_could_load_other_videos_are_denied(conn, path):
    _kid(conn)
    _approve_channel(conn)
    assert _decide(conn, path) is False
    assert _last(conn)["reason"] == "yt_blocked_shape"


@pytest.mark.parametrize("path", [
    "/s/player/8ab5c328/player_embed_es6.vflset/en_US/base.js",
    "/youtubei/v1/player?prettyPrint=false",
    "/generate_204",
])
def test_the_players_own_requests_are_allowed_unlogged(conn, path):
    _kid(conn)
    assert _decide(conn, path, "-") is True
    assert conn.execute("SELECT COUNT(*) FROM access_log").fetchone()[0] == 0


def test_stats_for_an_unapproved_video_are_allowed_but_flagged_without_spending_quota(conn, monkeypatch):
    _kid(conn)
    monkeypatch.setattr(yt_api, "resolve_video", lambda c, v: pytest.fail("stats must never look up"))
    assert _decide(conn, f"/api/stats/watchtime?docid={OTHER}&ns=yt", "-") is True
    row = _last(conn)
    assert (row["reason"], row["allowed"], row["series_id"]) == ("yt_unapproved_play", 1, OTHER)


def test_stats_for_an_approved_video_are_not_logged(conn):
    _kid(conn)
    _approve_channel(conn)
    assert _decide(conn, f"/api/stats/watchtime?docid={VID}", "-") is True
    assert conn.execute("SELECT COUNT(*) FROM access_log").fetchone()[0] == 0


@pytest.mark.parametrize("stage", [None, "off", "kids", "app"])
def test_embeds_are_left_alone_for_anyone_not_switched_on(conn, stage):
    """Not switched on (NULL), or a leftover value of a removed stage:
    embedded videos on other websites keep working, unlogged."""
    _kid(conn, stage=stage)
    assert _decide(conn, f"/embed/{OTHER}", "https://some-blog.example/") is True
    assert conn.execute("SELECT COUNT(*) FROM access_log").fetchone()[0] == 0


def test_embeds_are_left_alone_while_the_household_switch_is_off(conn):
    _kid(conn)
    db.set_setting(conn, yt_policy.ENABLED_SETTING, "0")
    assert _decide(conn, f"/embed/{OTHER}", "https://some-blog.example/") is True
    assert conn.execute("SELECT COUNT(*) FROM access_log").fetchone()[0] == 0


def test_a_devices_own_stage_is_not_read(conn):
    _kid(conn, stage=None, device_stage="curated")
    assert _decide(conn, f"/embed/{OTHER}", "https://some-blog.example/") is True


def test_neither_the_admin_port_nor_the_boxs_address_is_a_watch_origin(conn, monkeypatch):
    """The Watch page is served at the kids' origin only (internal #174)."""
    monkeypatch.setenv("DASHBOARD_URL", "https://192.168.1.254:8787")
    _kid(conn)
    _approve_channel(conn)

    for referer in ("https://192.168.1.254:8787/", "https://192.168.1.254/", "https://optigate.home:8787/watch"):
        assert _decide(conn, f"/embed/{VID}", referer) is False
        assert _last(conn)["reason"] == "yt_bad_referer"

    assert _decide(conn, f"/embed/{VID}", "https://optigate.home/watch") is True

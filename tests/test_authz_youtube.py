"""proxy/authz_helper.py's YouTube Curated branch (_decide_youtube):
stage routing, request classes, the Referer gate and the per-video
decision, driven through decide() exactly as Squid's helper loop would."""
from __future__ import annotations

import itertools

import pytest

import authz_helper
import db
import identity
import watch_origin
import yt_api
import yt_policy
import yt_restricted
from helper_decisions import decided, decided_as_squid_asks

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


def _kid(conn, *, stage="curated"):
    uid = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, youtube_stage, created_at) "
        "VALUES ('kid', 'Kid', 'x', ?, ?)",
        (stage, db.now_iso()),
    ).lastrowid
    mac = f"aa:bb:cc:dd:01:{next(_macs):02x}"
    conn.execute(
        "INSERT INTO devices (mac_address, user_id, bump_enabled, created_at) VALUES (?, ?, 1, ?)",
        (mac, uid, db.now_iso()),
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
    return decided_as_squid_asks(authz_helper.decide, conn, IP, HOST, path, "-", "443", referer)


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
    assert watch_origin.describe_referer(referer) == described


@pytest.mark.parametrize("query", ["a=%23&playlist=", "%23&playlist=", "a=%23&list=PL1&v="])
def test_a_hash_in_the_address_hides_no_player_option_gh823(conn, query):
    _kid(conn)
    _approve_channel(conn)
    assert _decide(conn, f"/embed/{VID}?a=%23b") is True
    assert _decide(conn, f"/embed/{VID}?{query}{OTHER}") is False
    assert _last(conn)["reason"] == "yt_blocked_shape"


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


def test_neither_the_admin_port_nor_the_boxs_address_is_a_watch_origin(conn, monkeypatch):
    """The Watch page is served at the kids' origin only (internal #174)."""
    monkeypatch.setenv("DASHBOARD_URL", "https://192.168.1.254:8787")
    _kid(conn)
    _approve_channel(conn)

    for referer in ("https://192.168.1.254:8787/", "https://192.168.1.254/", "https://optigate.home:8787/watch"):
        assert _decide(conn, f"/embed/{VID}", referer) is False
        assert _last(conn)["reason"] == "yt_bad_referer"

    assert _decide(conn, f"/embed/{VID}", "https://optigate.home/watch") is True


def test_every_embedded_player_in_the_registry_has_a_check_and_requests_reach_it(conn, monkeypatch):
    """The proxy routes by the registry's player hosts, never by a name
    written into it; another integration's player gets its own check."""
    import integration_registry
    from test_integration_registry import _with_example_player

    assert set(authz_helper._HOST_DECISIONS) == {entry.key for entry in integration_registry.decrypting()}

    _kid(conn)
    _with_example_player(monkeypatch)
    conn.execute("INSERT INTO domains (pattern, mode, kind, is_global, protected, created_at) "
                 r"VALUES ('player\.example\.com', 'bump', 'generic', 1, 1, ?)", (db.now_iso(),))
    seen = []
    monkeypatch.setitem(authz_helper._HOST_DECISIONS, "exampletv",
                        lambda c, device, user, host, path, referer, ip, local_ip, method="-":
                        seen.append((host, path, method)) or authz_helper.Decision.deny())
    assert decided(authz_helper.decide, conn, IP, "player.example.com:443", "/embed/x", "-", "443", WATCH,
                   "POST") is False
    assert seen == [("player.example.com", "/embed/x", "POST")]


def test_a_check_gets_dash_for_the_method_when_none_is_given(conn, monkeypatch):
    """A caller that passes no method still reaches the check; it sees
    "-", not a missing argument."""
    from test_integration_registry import _with_example_player

    _kid(conn)
    _with_example_player(monkeypatch)
    conn.execute("INSERT INTO domains (pattern, mode, kind, is_global, protected, created_at) "
                 r"VALUES ('player\.example\.com', 'bump', 'generic', 1, 1, ?)", (db.now_iso(),))
    seen = []
    monkeypatch.setitem(authz_helper._HOST_DECISIONS, "exampletv",
                        lambda c, device, user, host, path, referer, ip, local_ip, method="-":
                        seen.append(method) or authz_helper.Decision.deny())
    decided(authz_helper.decide, conn, IP, "player.example.com:443", "/embed/x", "-", "443", WATCH)
    assert seen == ["-"]


def test_a_registered_player_without_a_check_is_denied(conn, monkeypatch):
    """Its host is decrypted, so nothing of it passes unchecked."""
    from test_integration_registry import _with_example_player

    _kid(conn)
    _with_example_player(monkeypatch)
    conn.execute("INSERT INTO domains (pattern, mode, kind, is_global, protected, created_at) "
                 r"VALUES ('player\.example\.com', 'bump', 'generic', 1, 1, ?)", (db.now_iso(),))
    assert "exampletv" not in authz_helper._HOST_DECISIONS
    assert decided(authz_helper.decide, conn, IP, "player.example.com:443", "/embed/x", "-", "443", WATCH) is False


def _example_site_row(conn):
    conn.execute("INSERT INTO domains (pattern, mode, kind, is_global, protected, created_at) "
                 r"VALUES ('chat\.example\.com', 'bump', 'generic', 1, 1, ?)", (db.now_iso(),))


def test_a_site_hosts_requests_reach_its_own_check_with_the_method(conn, monkeypatch):
    """A site an integration owns is routed by host name like a player:
    every request to it goes to that integration's check (internal #140, A2),
    and nothing else -- no path rules, no bare-root-only default."""
    from test_integration_registry import _with_example_site

    _kid(conn)
    _with_example_site(monkeypatch)
    _example_site_row(conn)
    seen = []
    monkeypatch.setitem(authz_helper._HOST_DECISIONS, "examplechat",
                        lambda c, device, user, host, path, referer, ip, local_ip, method="-":
                        seen.append((host, path, method)) or authz_helper.Decision.allow())
    assert decided(authz_helper.decide, conn, IP, "chat.example.com:443", "/api/v9/rooms/1", "-", "443", "-",
                   "POST") is True
    assert decided(authz_helper.decide, conn, IP, "chat.example.com:443", "/app", "-", "443", "-", "GET") is True
    assert seen == [("chat.example.com", "/api/v9/rooms/1", "POST"), ("chat.example.com", "/app", "GET")]


def test_a_registered_site_without_a_check_is_denied(conn, monkeypatch):
    from test_integration_registry import _with_example_site

    _kid(conn)
    _with_example_site(monkeypatch)
    _example_site_row(conn)
    assert "examplechat" not in authz_helper._HOST_DECISIONS
    assert decided(authz_helper.decide, conn, IP, "chat.example.com:443", "/app", "-", "443", "-", "GET") is False


# ---- Restricted Mode (internal #336) ----

STRICT, MODERATE, YOUTUBE_ADDRESS = "216.239.38.120", "216.239.38.119", "142.250.72.14"


@pytest.fixture
def restricted_addresses(monkeypatch):
    answers = {"restrict.youtube.com": {STRICT}, "restrictmoderate.youtube.com": {MODERATE}}
    monkeypatch.setattr(yt_restricted, "ADDRESSES", yt_restricted.RestrictedModeAddresses(
        resolve=answers.get, start=lambda work: work()))


def _decide_at(conn, path, local_ip, referer=WATCH):
    return decided_as_squid_asks(authz_helper.decide, conn, IP, HOST, path, local_ip, "443", referer)


def _rows(conn):
    return [dict(r) for r in conn.execute(
        "SELECT reason, domain, allowed, series_id, series_name FROM access_log ORDER BY id")]


@pytest.mark.parametrize("address, name", [(MODERATE, "restrictmoderate.youtube.com"),
                                           (STRICT, "restrict.youtube.com")])
def test_an_embed_at_a_restricted_mode_address_logs_both_rows_and_keeps_the_verdict(
        conn, restricted_addresses, capsys, address, name):
    _kid(conn)
    _approve_channel(conn)
    assert _decide_at(conn, f"/embed/{VID}?rel=0", address) is True
    assert _rows(conn) == [
        {"reason": "yt_channel_approved", "domain": "www.youtube-nocookie.com", "allowed": 1,
         "series_id": VID, "series_name": "BBB"},
        {"reason": "yt_restricted_mode", "domain": name, "allowed": 1, "series_id": VID, "series_name": "BBB"},
    ]
    assert "authz yt_restricted_mode: device=" in capsys.readouterr().err


def test_an_embed_at_youtubes_usual_address_logs_no_restricted_mode_row(conn, restricted_addresses):
    _kid(conn)
    _approve_channel(conn)
    assert _decide_at(conn, f"/embed/{VID}", YOUTUBE_ADDRESS) is True
    assert [r["reason"] for r in _rows(conn)] == ["yt_channel_approved"]


def test_an_unapproved_video_at_a_restricted_mode_address_is_still_denied_for_its_own_reason(
        conn, restricted_addresses, monkeypatch):
    _kid(conn)
    _approve_channel(conn)
    monkeypatch.setattr(yt_api, "resolve_video", lambda c, v: None)
    assert _decide_at(conn, f"/embed/{OTHER}", MODERATE) is False
    assert [(r["reason"], r["allowed"]) for r in _rows(conn)] == [
        ("yt_not_approved", 0), ("yt_restricted_mode", 0)]


def test_a_refused_referer_is_not_also_called_restricted_mode(conn, restricted_addresses):
    _kid(conn)
    _approve_channel(conn)
    assert _decide_at(conn, f"/embed/{VID}", MODERATE, referer="https://evil.example/") is False
    assert [r["reason"] for r in _rows(conn)] == ["yt_bad_referer"]


@pytest.mark.parametrize("resolve", [lambda name: None, lambda name: 1 / 0])
def test_restricted_mode_names_that_dont_resolve_change_nothing_and_never_raise(conn, monkeypatch, resolve):
    monkeypatch.setattr(yt_restricted, "ADDRESSES", yt_restricted.RestrictedModeAddresses(
        resolve=resolve, start=lambda work: work()))
    _kid(conn)
    _approve_channel(conn)
    assert _decide_at(conn, f"/embed/{VID}", MODERATE) is True
    assert [r["reason"] for r in _rows(conn)] == ["yt_channel_approved"]


@pytest.mark.parametrize("path", [
    "/s/player/8ab5c328/player_embed_es6.vflset/en_US/base.js",
    "/youtubei/v1/player?prettyPrint=false",
    f"/api/stats/watchtime?docid={OTHER}&ns=yt",
    f"/api/stats/watchtime?docid={VID}&ns=yt",
])
def test_only_the_embed_page_is_checked_for_restricted_mode(conn, restricted_addresses, path):
    _kid(conn)
    _approve_channel(conn)
    assert _decide_at(conn, path, MODERATE, referer="-") is True
    assert "yt_restricted_mode" not in [r["reason"] for r in _rows(conn)]


@pytest.mark.parametrize("path", [
    f"/embed/{VID}%3Fx/../{OTHER}",
    f"/s/../embed/{OTHER}",
    f"/s/%2e%2e/embed/{OTHER}",
], ids=["approved-then-other", "static-then-other", "encoded-dots"])
def test_a_path_that_hides_another_video_is_denied(conn, path):
    _kid(conn)
    _approve_channel(conn)

    assert decided_as_squid_asks(authz_helper.decide, conn, IP, HOST, path, "-", "443", WATCH) is False
    assert _last(conn)["reason"] == "yt_blocked_shape"

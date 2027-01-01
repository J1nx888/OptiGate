"""The dashboard's public, server-rendered routes: the kid-facing /blocked
page and its Request approval button, /ca-cert and /sw.js. They stayed
when the classic interface was removed (the internal planning notes); these tests moved
here from the classic interface's test file with them."""
from __future__ import annotations

import html

import pytest

from api_factories import make_user


@pytest.fixture
def db_conn(api_app):
    import db as db_mod
    conn = db_mod.get_conn()
    yield conn
    conn.close()


def _insert_recent_denial(db_conn, user_id, domain="newsite.example", path=None, ip_address="127.0.0.1",
                          reason="unknown_domain"):
    # Must match db.now_iso()'s exact format (T/Z, not SQLite's datetime('now')
    # 'YYYY-MM-DD HH:MM:SS') -- /blocked's lookback filters with `ts >= ?`
    # against db.iso_secs_ago(), and the two formats don't compare correctly
    # against each other lexicographically (space sorts before 'T').
    import db as db_mod
    db_conn.execute(
        "INSERT INTO access_log (ts, user_id, username, domain, path, allowed, reason, ip_address) "
        "VALUES (?, ?, 'kid1', ?, ?, 0, ?, ?)",
        (db_mod.now_iso(), user_id, domain, path, reason, ip_address),
    )
    db_conn.commit()
    return db_conn.execute("SELECT id FROM access_log ORDER BY id DESC LIMIT 1").fetchone()[0]


# ---- /ca-cert and /sw.js

def test_ca_cert_route_requires_no_auth(api_client):
    # Public endpoint; 404 is expected here (no cert generated in this
    # sandbox) but it must NOT be 401 -- that would mean auth leaked onto it.
    resp = api_client.get("/ca-cert")
    assert resp.status_code != 401


def test_service_worker_is_revalidated_and_never_caches_navigations(api_client):
    resp = api_client.get("/sw.js")
    assert resp.status_code == 200
    assert "no-cache" in resp.headers.get("Cache-Control", "")
    body = resp.get_data(as_text=True)
    # bumped cache version so browsers force-update off any older revision
    assert 'CACHE = "pp-static-v5"' in body
    # the fetch handler must only ever respondWith for /static/ -- a
    # blanket cache-first would let a stale page persist
    assert 'url.pathname.startsWith("/static/")' in body
    assert body.count("event.respondWith") == 1


def test_every_asset_the_service_worker_installs_exists(api_app, api_client):
    """cache.addAll() fails the worker's whole install on one 404, which
    would leave every browser on the previous worker for good (the internal planning notes
    deleted two of the files it used to list)."""
    import re
    # A Windows checkout (core.autocrlf) serves sw.js with CRLF, and the
    # "\r" would keep ",?$" from matching any line.
    body = api_client.get("/sw.js").get_data(as_text=True).replace("\r\n", "\n")
    assets = re.findall(r'^\s*"(/static/[^"]+)",?$', body.split("STATIC_ASSETS", 1)[1].split("];", 1)[0], re.M)
    assert assets
    for asset in assets:
        assert api_client.get(asset).status_code == 200, asset


# ---- /blocked: "Request approval"

def test_blocked_page_offers_request_button_for_a_recent_denial(api_client, db_conn):
    user_id = make_user()
    _insert_recent_denial(db_conn, user_id)

    resp = api_client.get("/blocked")
    assert resp.status_code == 403
    assert b"Request approval" in resp.data


def test_blocked_page_links_a_recognized_device_to_the_kids_dashboard(api_client, db_conn):
    """internal #210: the Kids Dashboard knows why and keeps what was asked
    for. The link opens its Check screen."""
    import db as db_mod
    import identity

    mac = "aa:bb:cc:dd:ee:44"
    db_mod.set_setting(db_conn, "local_network", "127.0.0.0/8")  # the test client's address
    db_conn.execute("INSERT INTO devices (mac_address, created_at) VALUES (?, ?)", (mac, db_mod.now_iso()))
    db_conn.commit()
    identity.record_binding(db_conn, mac, "127.0.0.1", source="rtnetlink")

    resp = api_client.get("/blocked")

    assert resp.status_code == 403
    assert b'<a href="https://optigate.home/kids#check">Open the Kids Dashboard</a>' in resp.data
    assert b"<script" not in resp.data


def test_blocked_page_has_no_kids_dashboard_link_for_a_device_it_does_not_know(api_client):
    assert b"Kids Dashboard" not in api_client.get("/blocked").data


def test_blocked_page_has_no_button_with_no_recent_denial(api_client):
    resp = api_client.get("/blocked")
    assert b"Request approval" not in resp.data
    assert b"Request sent" not in resp.data


def test_blocked_page_is_sent_no_store_and_can_never_be_framed(api_client):
    resp = api_client.get("/blocked")
    assert "no-store" in resp.headers["Cache-Control"]
    assert resp.headers["X-Frame-Options"] == "DENY"


def test_request_approval_sets_flag_and_blocked_page_reflects_it(api_client, db_conn):
    user_id = make_user()
    log_id = _insert_recent_denial(db_conn, user_id)

    resp = api_client.post("/blocked/request-approval", data={"log_id": log_id})
    assert resp.status_code == 302

    row = db_conn.execute("SELECT approval_requested_at FROM access_log WHERE id = ?", (log_id,)).fetchone()
    assert row["approval_requested_at"] is not None

    # No admin auth needed for either the page or the click -- the kid on
    # the blocked device isn't signed in to the dashboard.
    resp = api_client.get("/blocked")
    assert b"Request sent" in resp.data
    assert b"Request approval" not in resp.data


def test_request_approval_from_another_site_is_refused(api_client, db_conn):
    """The Origin check covers the one public form: a page elsewhere can't
    press the button for a child."""
    log_id = _insert_recent_denial(db_conn, make_user())
    resp = api_client.post(
        "/blocked/request-approval", data={"log_id": log_id}, headers={"Origin": "https://evil.example"},
    )
    assert resp.status_code == 403
    row = db_conn.execute("SELECT approval_requested_at FROM access_log WHERE id = ?", (log_id,)).fetchone()
    assert row["approval_requested_at"] is None


def test_blocked_page_offers_no_request_for_a_denial_no_approval_can_fix(api_client, db_conn):
    """internal #266: a refused YouTube player (the video was approved; it just
    didn't start from the Watch page) left a request the parent could do
    nothing with. The page says to try again instead."""
    _insert_recent_denial(db_conn, make_user(), domain="www.youtube-nocookie.com", reason="yt_bad_referer")

    body = html.unescape(api_client.get("/blocked").get_data(as_text=True))

    assert "Request approval" not in body
    assert "didn't start properly" in body
    assert "isn't approved" not in body


def test_blocked_page_keeps_the_button_when_the_page_then_asks_for_something_unapprovable(api_client, db_conn):
    """internal #612 (K40): an unknown path refused right after a book took its
    place and the button with it."""
    user_id = make_user()
    older = _insert_recent_denial(db_conn, user_id, domain="reader.example", reason="show_not_approved")
    book = _insert_recent_denial(db_conn, user_id, domain="reader.example", reason="show_not_approved")
    _insert_recent_denial(db_conn, user_id, domain="reader.example", reason="blocked_shape")
    _insert_recent_denial(db_conn, user_id, domain="reader.example", reason="resolution_failed")

    assert f'name="log_id" value="{book}"'.encode() in api_client.get("/blocked").data

    # Once sent, the page says so instead of moving on to the older one.
    api_client.post("/blocked/request-approval", data={"log_id": book})
    body = api_client.get("/blocked").get_data(as_text=True)
    assert "Request sent" in body
    assert "Request approval" not in body
    assert db_conn.execute("SELECT approval_requested_at FROM access_log WHERE id = ?", (older,)).fetchone()[0] is None


def test_blocked_page_offers_the_newest_denial_that_can_be_asked_for(api_client, db_conn):
    user_id = make_user()
    for reason in ("show_not_approved", "blocked_shape"):
        _insert_recent_denial(db_conn, user_id, domain="reader.example", reason=reason)
    newest = _insert_recent_denial(db_conn, user_id, domain="newsite.example")

    assert f'name="log_id" value="{newest}"'.encode() in api_client.get("/blocked").data


@pytest.mark.parametrize("other", ["another site", "another person", "another device", "too old", "allowed"])
def test_blocked_page_never_offers_a_denial_that_is_not_the_same_visits(api_client, db_conn, other):
    import db as db_mod
    import dashboard
    user_id = make_user()
    row = _insert_recent_denial(db_conn, user_id, domain="reader.example", reason="show_not_approved")
    changed = {
        "another site": ("domain", "www.reader.example"),
        "another person": ("user_id", user_id + 1),
        "another device": ("ip_address", "192.168.1.200"),
        "too old": ("ts", db_mod.iso_secs_ago(2 * dashboard.BLOCKED_REQUEST_LOOKBACK_SECONDS)),
        "allowed": ("allowed", 1),
    }
    column, value = changed[other]
    db_conn.execute(f"UPDATE access_log SET {column} = ? WHERE id = ?", (value, row))
    db_conn.commit()
    _insert_recent_denial(db_conn, user_id, domain="reader.example", reason="blocked_shape")

    assert b"Request approval" not in api_client.get("/blocked").data


def test_blocked_page_passes_over_a_denial_with_no_person(api_client, db_conn):
    own = _insert_recent_denial(db_conn, make_user(), domain="reader.example")
    _insert_recent_denial(db_conn, None, domain="reader.example")

    assert f'name="log_id" value="{own}"'.encode() in api_client.get("/blocked").data


def test_blocked_page_keeps_a_denials_own_wording(api_client, db_conn):
    user_id = make_user()
    _insert_recent_denial(db_conn, user_id, domain="www.youtube-nocookie.com")
    _insert_recent_denial(db_conn, user_id, domain="www.youtube-nocookie.com", reason="yt_bad_referer")

    body = html.unescape(api_client.get("/blocked").get_data(as_text=True))

    assert "didn't start properly" in body
    assert "Request approval" not in body


def test_request_approval_refuses_a_denial_no_approval_can_fix(api_client, db_conn):
    """A page left open, or a hand-made POST, can't add one either."""
    log_id = _insert_recent_denial(db_conn, make_user(), reason="blocked_shape")

    api_client.post("/blocked/request-approval", data={"log_id": log_id})

    row = db_conn.execute("SELECT approval_requested_at FROM access_log WHERE id = ?", (log_id,)).fetchone()
    assert row["approval_requested_at"] is None


def test_blocked_page_only_attaches_the_requesting_devices_own_denial(api_client, db_conn):
    """internal #71: the newest denial household-wide was usually another
    device's DNS block, so the kid's request attached to the wrong row. The
    test client's address is 127.0.0.1."""
    user_id = make_user()
    own = _insert_recent_denial(db_conn, user_id, domain="mine.example")
    other = _insert_recent_denial(db_conn, user_id, domain="tracker.example", ip_address="192.168.1.99")

    resp = api_client.get("/blocked")
    assert f'name="log_id" value="{own}"'.encode() in resp.data

    api_client.post("/blocked/request-approval", data={"log_id": other})
    assert db_conn.execute(
        "SELECT approval_requested_at FROM access_log WHERE id = ?", (other,)
    ).fetchone()[0] is None


def _requested(db_conn, log_id):
    return db_conn.execute("SELECT approval_requested_at FROM access_log WHERE id = ?", (log_id,)).fetchone()[0]


def test_the_block_page_button_waits_a_week_after_a_parent_said_no_like_the_kids_dashboard_gh463(api_client, db_conn):
    import db as db_mod
    user_id = make_user()
    earlier = _insert_recent_denial(db_conn, user_id, domain="game.example")
    db_conn.execute("UPDATE access_log SET approval_answer = 'dismissed', approval_answered_at = ? WHERE id = ?",
                    (db_mod.now_iso(), earlier))
    db_conn.commit()
    log_id = _insert_recent_denial(db_conn, user_id, domain="game.example")

    resp = api_client.post("/blocked/request-approval", data={"log_id": log_id}, follow_redirects=True)

    assert _requested(db_conn, log_id) is None
    assert "A parent already said no to this." in resp.get_data(as_text=True)
    assert b"Request approval" not in resp.data


def test_the_block_page_button_stops_at_the_kids_dashboards_limit_of_waiting_requests_gh463(api_client, db_conn):
    from services.kid_home import AskLimits
    user_id = make_user()
    for n in range(AskLimits.MAX_WAITING):
        waiting = _insert_recent_denial(db_conn, user_id, domain=f"site{n}.example")
        api_client.post("/blocked/request-approval", data={"log_id": waiting})
    log_id = _insert_recent_denial(db_conn, user_id, domain="one-more.example")

    resp = api_client.post("/blocked/request-approval", data={"log_id": log_id}, follow_redirects=True)

    assert _requested(db_conn, log_id) is None
    assert "Wait for a parent to answer some first." in resp.get_data(as_text=True)


def test_the_block_page_button_adds_no_second_request_for_what_already_waits_gh463(api_client, db_conn):
    user_id = make_user()
    first = _insert_recent_denial(db_conn, user_id, domain="game.example")
    api_client.post("/blocked/request-approval", data={"log_id": first})
    again = _insert_recent_denial(db_conn, user_id, domain="game.example")

    api_client.post("/blocked/request-approval", data={"log_id": again})

    assert _requested(db_conn, first) is not None and _requested(db_conn, again) is None


def test_the_block_page_shows_only_its_own_refusal_texts(api_client):
    body = api_client.get("/blocked?ask=<script>alert(1)</script>").get_data(as_text=True)

    assert "<script>" not in body and "alert(1)" not in body

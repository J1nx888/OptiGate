"""dashboard/landing_page.py and the server kids-tls reaches it on in
dashboard/block_page_server.py (internal #153, internal #174): the household's page
at optigate.home, the same over http and https. TLS itself is kids-tls's
(tests/test_kids_front.py; live checks in the internal design notes)."""
from __future__ import annotations

import http.client
import sqlite3

import pytest

import block_page_server
import db
import identity
from landing_page import LandingPage

MAC = "aa:bb:cc:dd:ee:10"


def _device(conn, *, label="Tablet", person=None, stage=None):
    user_id = None
    if person is not None:
        user_id = conn.execute(
            "INSERT INTO users (username, password_hash, display_name, youtube_stage, created_at) "
            "VALUES ('kid1', 'x', ?, ?, ?)", (person, stage, db.now_iso()),
        ).lastrowid
    conn.execute(
        "INSERT INTO devices (mac_address, label, user_id, bump_enabled, is_authenticated, created_at) "
        "VALUES (?, ?, ?, 1, 1, ?)", (MAC, label, user_id, db.now_iso()),
    )
    conn.commit()
    identity.record_binding(conn, MAC, "127.0.0.1", source="rtnetlink")


def _page(conn, secure=False):
    return LandingPage.for_client(conn, "127.0.0.1", secure=secure).html()


def test_a_known_device_is_greeted_by_name_with_its_own_details(conn):
    _device(conn, person="Alex")
    page = _page(conn)

    assert "<h1>Hi, Alex</h1>" in page and "Tablet" in page
    assert "<th>Assigned to</th><td>Alex</td>" in page
    assert "<th>IP address</th><td>127.0.0.1</td>" in page and f"<td>{MAC}</td>" in page
    assert "Show this page to a parent." in page
    assert "<a href='https://optigate.home:8787/'>Parents: open the dashboard</a>" in page


def test_it_is_the_troubleshooting_page_and_names_how_the_device_is_treated(conn):
    _device(conn, person="Alex")
    page = _page(conn)

    assert "<title>OptiGate Troubleshooting Page: optigate.home</title>" in page
    assert "<p class='page'>OptiGate Troubleshooting Page</p>" in page
    assert "<th>Status</th><td>Filtered</td>" in page

    conn.execute("UPDATE devices SET quarantined_at = ?", (db.now_iso(),))
    assert "<th>Status</th><td>Paused by a parent</td>" in _page(conn)

    conn.execute("UPDATE devices SET quarantined_at = NULL, ignored = 1")
    assert "<th>Status</th><td>Ignored (never filtered)</td>" in _page(conn)


def test_a_known_device_is_offered_the_kids_dashboard_and_no_watch_card(conn):
    """The Watch page is reached from the Kids Dashboard's tiles (internal #174)."""
    _device(conn, person="Alex", stage="curated")
    db.set_setting(conn, "yt_enabled", "1")

    for secure in (False, True):
        page = _page(conn, secure=secure)
        assert "<a class='button' href='https://optigate.home/kids'>Open the Kids Dashboard</a>" in page
        assert "Watch page" not in page and "/watch" not in page


def test_the_page_has_no_script(conn):
    _device(conn, person="Alex")
    page = _page(conn).lower()

    assert "<script" not in page and "javascript:" not in page and " onclick" not in page


def test_certificate_help_is_only_on_the_plain_http_page(conn):
    _device(conn)
    plain = _page(conn, secure=False)

    assert "<a href='http://optigate.home/ca-cert'>Download the certificate</a>" in plain
    assert "https://optigate.home</a>" in plain
    assert "certificate" not in _page(conn, secure=True)


def test_an_unknown_device_gets_the_page_without_a_name_or_watch_link(conn):
    db.set_setting(conn, "yt_enabled", "1")
    page = _page(conn)

    assert "<h1>optigate.home</h1>" in page and "Not recognized on this network yet" in page
    assert "Kids Dashboard" not in page and "MAC address" not in page and "Status" not in page


def test_names_and_labels_are_escaped(conn):
    _device(conn, label="<script>alert(1)</script>", person="<b>Al</b>")
    page = _page(conn)

    assert "<script>" not in page and "<b>" not in page
    assert "&lt;b&gt;Al&lt;/b&gt;" in page


@pytest.fixture
def front_server(conn):
    server = block_page_server.start_behind_front(host="127.0.0.1", port=0)
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


def _get(server, *, host_header="optigate.home", forwarded_for=None, path="/"):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    headers = {"Host": host_header}
    if forwarded_for is not None:
        headers["X-Forwarded-For"] = forwarded_for
    try:
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        return response.status, response.read().decode("utf-8"), dict(response.getheaders())
    finally:
        connection.close()


def test_behind_the_kids_front_the_landing_page_has_no_certificate_help(front_server, conn):
    _device(conn, person="Alex")
    status, body, headers = _get(front_server, forwarded_for="127.0.0.1")

    assert status == 200 and "<h1>Hi, Alex</h1>" in body
    assert "certificate" not in body
    assert headers["Content-Security-Policy"] == "default-src 'none'; style-src 'unsafe-inline'"


def test_behind_the_kids_front_the_device_is_the_one_the_front_names(front_server, conn):
    """The connection itself always comes from the box (internal #174)."""
    _device(conn, person="Alex")
    status, body, _ = _get(front_server, forwarded_for="192.168.1.200")

    assert status == 200 and "Hi, Alex" not in body
    assert "<th>IP address</th><td>192.168.1.200</td>" in body


def test_behind_the_kids_front_a_garbled_forwarded_address_is_not_shown(front_server, conn):
    status, body, _ = _get(front_server, forwarded_for="<script>alert(1)</script>")

    assert status == 200 and "<script>" not in body
    assert "<th>IP address</th><td>127.0.0.1</td>" in body


def test_behind_the_kids_front_every_path_is_the_landing_page_never_a_block_page(front_server, conn):
    for path, host in (("/", "crunchyroll.com"), ("/api/v1/users", "optigate.home"), ("/kids", "optigate.home")):
        status, body, headers = _get(front_server, host_header=host, path=path)
        assert status == 200 and "Not recognized on this network yet" in body and "Location" not in headers

    assert conn.execute("SELECT COUNT(*) FROM access_log").fetchone()[0] == 0


def _lockout(conn, name="Bedtime"):
    schedule_id = conn.execute(
        "INSERT INTO schedules (name, time_zone, lockout_all, is_global, is_fallback, created_at) "
        "VALUES (?, 'America/New_York', 1, 1, 0, ?)", (name, db.now_iso()),
    ).lastrowid
    conn.execute(
        "INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) "
        "VALUES (?, 'mon,tue,wed,thu,fri,sat,sun', '00:00', '00:00')", (schedule_id,),
    )
    conn.commit()


class TestADeviceWithTheInternetOff:
    """A paused or locked-out device reaches this page and the Kids
    Dashboard and nothing else (internal #174), so the page says why."""

    def test_a_lockout_schedule_is_named_in_the_status(self, conn):
        _device(conn, person="Alex")
        _lockout(conn)
        page = LandingPage.for_client(conn, "127.0.0.1", secure=False)

        assert page.internet_off
        assert "<th>Status</th><td>The internet is off right now (Bedtime)</td>" in page.html()

    def test_a_pause_counts_as_off_and_ordinary_filtering_does_not(self, conn):
        _device(conn, person="Alex")
        assert not LandingPage.for_client(conn, "127.0.0.1", secure=False).internet_off

        conn.execute("UPDATE users SET paused_at = ?", (db.now_iso(),))
        page = LandingPage.for_client(conn, "127.0.0.1", secure=False)

        assert page.internet_off
        assert "<th>Status</th><td>Paused by a parent</td>" in page.html()

    def test_an_unknown_device_is_not_called_off(self, conn):
        assert not LandingPage.for_client(conn, "127.0.0.1", secure=False).internet_off

    def test_any_site_it_asks_for_over_http_answers_with_this_page(self, conn, port80_server):
        # Every name resolves to the box for such a device, so the Host is
        # whatever site it was trying to open.
        _device(conn, person="Alex")
        conn.execute("UPDATE users SET paused_at = ?", (db.now_iso(),))
        conn.execute(
            "INSERT INTO domains (pattern, mode, kind, is_global, created_at) "
            "VALUES ('games\\.example', 'bump', 'generic', 1, ?)", (db.now_iso(),),
        )
        conn.commit()

        status, body, _ = _get(port80_server, host_header="games.example", path="/play?level=2")

        assert status == 200
        assert "OptiGate Troubleshooting Page" in body and "Paused by a parent" in body
        assert "games.example" not in body
        assert conn.execute("SELECT COUNT(*) FROM access_log").fetchone()[0] == 0

    def test_a_device_that_is_not_off_still_gets_the_blocked_page_for_a_site(self, conn, port80_server):
        _device(conn, person="Alex")

        status, body, _ = _get(port80_server, host_header="games.example")

        assert status == 403 and "OptiGate Troubleshooting Page" not in body


@pytest.fixture
def port80_server():
    srv = block_page_server.start(host="127.0.0.1", port=0)
    try:
        yield srv
    finally:
        srv.shutdown()
        srv.server_close()



def test_behind_the_kids_front_an_unreadable_database_still_gives_a_page(front_server, monkeypatch):
    """internal #463: the household address was read outside any guard."""
    def locked():
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(block_page_server.db, "get_conn", locked)
    status, body, _ = _get(front_server, forwarded_for="127.0.0.1")

    assert status == 200 and "optigate.home" in body

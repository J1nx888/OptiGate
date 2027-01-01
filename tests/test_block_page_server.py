"""dashboard/block_page_server.py: the tiny stdlib-only HTTP server for
the DNS-side friendly block page. Real integration test -- binds an
ephemeral port and makes real HTTP requests, since this module has no
pure logic worth unit-testing in isolation (it's a handful of lines of
stdlib http.server wiring; the actual "does the request produce the
right page" behavior is what matters).

This server also writes to access_log (see its own module docstring) --
tests exercising that need the `conn` fixture (tests/conftest.py) so
db.DB_PATH points at an isolated test DB; the page-rendering tests above
don't need it at all (the DB write is wrapped in its own try/except
specifically so a missing/broken DB can never break the actual page
response -- see `test_page_still_renders_even_if_logging_is_unreachable`
below).
"""
from __future__ import annotations

import http.client

import pytest

import block_page_server
import db
import identity
from rate_limit import RateLimiter


@pytest.fixture(autouse=True)
def _crunchyroll_is_managed(conn):
    """The block page only logs hosts OptiGate itself blocks (internal #121);
    the tests below use crunchyroll.com as that host."""
    conn.execute(
        "INSERT OR IGNORE INTO domains (pattern, mode, kind, is_global, created_at) "
        r"VALUES ('crunchyroll\.com', 'bump', 'crunchyroll', 1, ?)",
        (db.now_iso(),),
    )
    conn.commit()


@pytest.fixture
def server():
    srv = block_page_server.start(host="127.0.0.1", port=0)  # port=0 -> OS picks a free one
    try:
        yield srv
    finally:
        srv.shutdown()
        srv.server_close()


def _get(server, path="/", host_header="crunchyroll.com", method="GET"):
    conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    try:
        conn.request(method, path, headers={"Host": host_header})
        resp = conn.getresponse()
        return resp.status, resp.read().decode("utf-8"), dict(resp.getheaders())
    finally:
        conn.close()


def test_returns_403_with_html_body(server):
    status, body, headers = _get(server)
    assert status == 403
    assert "text/html" in headers["Content-Type"]
    assert "isn't approved" in body


def test_shows_the_requested_host_in_the_page(server):
    _, body, _ = _get(server, host_header="netflix.com")
    assert "netflix.com" in body


def test_strips_a_nonstandard_port_from_the_displayed_host(server):
    _, body, _ = _get(server, host_header="netflix.com:8080")
    assert "netflix.com" in body
    assert "8080" not in body


def _known_device(conn, mac="aa:bb:cc:dd:ee:31"):
    conn.execute("INSERT INTO devices (mac_address, created_at) VALUES (?, ?)", (mac, db.now_iso()))
    conn.commit()
    identity.record_binding(conn, mac, "127.0.0.1", source="rtnetlink")


def test_a_recognized_device_gets_the_kids_dashboard_with_the_site_filled_in(server, conn):
    """internal #210. The Troubleshooting Page is offered beside it, for a
    device that does not trust the certificate yet."""
    _known_device(conn)

    _, body, _ = _get(server, host_header="Blocked.Example.com:80")

    assert "<a href='https://optigate.home/kids#check=blocked.example.com'>Open the Kids Dashboard</a>" in body
    assert "<a href='http://optigate.home/'>Open the Troubleshooting Page</a>" in body
    assert "<script" not in body


def test_a_device_the_household_does_not_know_gets_no_kids_dashboard_link(server, conn):
    _, body, _ = _get(server, host_header="blocked.example.com")

    assert "Kids Dashboard" not in body


@pytest.mark.parametrize("host_header", ["192.168.1.200", "localhost", "a'><b>.example.com", "x" * 300 + ".example.com"])
def test_a_host_that_is_not_a_site_name_is_left_out_of_the_link(server, conn, host_header):
    _known_device(conn)

    _, body, _ = _get(server, host_header=host_header)

    assert "<a href='https://optigate.home/kids#check'>Open the Kids Dashboard</a>" in body


def test_the_page_still_renders_when_the_link_cannot_be_built(server, conn, monkeypatch):
    _known_device(conn)

    def boom(*args, **kwargs):
        raise RuntimeError("no database")

    monkeypatch.setattr(block_page_server.KidsDashboardLink, "for_client", boom)

    status, body, _ = _get(server, host_header="blocked.example.com")

    assert status == 403
    assert "This site isn't approved." in body
    assert "Kids Dashboard" not in body


@pytest.mark.parametrize(("host_header", "expected"), [("netflix.com", 403), ("optigate.home", 200)])
def test_a_malformed_address_still_gets_a_page(server, host_header, expected):
    """The handler died on it, so the device got no answer at all."""
    status, body, _ = _get(server, path="http://[bad/ca-cert", host_header=host_header)

    assert status == expected
    assert "</html>" in body


def test_falls_back_to_a_generic_label_with_no_host_header(server):
    conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    try:
        # http.client always sends a Host header for HTTP/1.1 -- send a
        # raw HTTP/1.0 request instead, which doesn't require one, to
        # genuinely exercise the missing-Host-header fallback.
        conn._http_vsn = 10
        conn._http_vsn_str = "HTTP/1.0"
        conn.request("GET", "/")
        resp = conn.getresponse()
        body = resp.read().decode("utf-8")
    finally:
        conn.close()
    assert "this site" in body


def test_head_and_post_also_get_the_page(server):
    status, body, _ = _get(server, method="HEAD")
    assert status == 403
    status, body, _ = _get(server, method="POST")
    assert status == 403
    assert "isn't approved" in body


def test_any_path_gets_the_same_page(server):
    status, body, _ = _get(server, path="/some/deep/path?query=1")
    assert status == 403
    assert "isn't approved" in body


# ============================================================
# access_log writes (see module docstring)
# ============================================================

def _logged(conn) -> list[str]:
    return [row["domain"] for row in conn.execute("SELECT domain FROM access_log ORDER BY id")]


def test_a_name_longer_than_dns_allows_is_not_logged(server, conn):
    """One 64,000-character Host header took gigabytes to look up (internal #823)."""
    longest = "a" * (253 - len(".crunchyroll.com")) + ".crunchyroll.com"
    assert _get(server, host_header="a" + longest)[0] == 403
    assert _get(server, host_header="a." * 30000 + "crunchyroll.com")[0] == 403
    assert _get(server, host_header=longest)[0] == 403
    assert _logged(conn) == [longest]


def test_made_up_names_stop_adding_rows_and_repeats_do_not_count(server, conn, monkeypatch):
    monkeypatch.setattr(block_page_server._BlockPageHandler, "rows_added", RateLimiter(3, 60))
    for _ in range(5):
        _get(server)
    for n in range(5):
        assert _get(server, host_header=f"made-up-{n}.crunchyroll.com")[0] == 403
    assert _logged(conn) == ["crunchyroll.com", "made-up-0.crunchyroll.com", "made-up-1.crunchyroll.com"]

def test_writes_access_log_row_for_a_known_device(server, conn):
    mac = "aa:bb:cc:dd:ee:01"
    conn.execute("INSERT INTO devices (mac_address, created_at) VALUES (?, ?)", (mac, db.now_iso()))
    conn.commit()
    identity.record_binding(conn, mac, "127.0.0.1", source="rtnetlink")

    _get(server, host_header="crunchyroll.com")

    row = conn.execute("SELECT * FROM access_log ORDER BY id DESC LIMIT 1").fetchone()
    assert row is not None
    assert row["domain"] == "crunchyroll.com"
    assert row["allowed"] == 0
    assert row["reason"] == "dns_tier_denied"
    assert row["device_id"] is not None
    assert row["user_id"] is None  # bare device, no user assigned


def test_writes_the_raw_source_ip_alongside_the_placeholder_row(server, conn):
    """The Report page's Device column would otherwise be empty for a
    never-recognized device with nothing to track it down by -- this is
    the write side of that fix."""
    _get(server, host_header="crunchyroll.com")
    row = conn.execute("SELECT * FROM access_log ORDER BY id DESC LIMIT 1").fetchone()
    assert row["ip_address"] == "127.0.0.1"  # the test server binds localhost


def test_writes_placeholder_row_for_an_unrecognized_ip(server, conn):
    """The requesting IP (127.0.0.1, since the test server binds
    localhost) has no device_bindings row at all -- same
    "(unauthenticated)" fallback the Squid helpers use for a never-seen
    device."""
    _get(server, host_header="crunchyroll.com")

    row = conn.execute("SELECT * FROM access_log ORDER BY id DESC LIMIT 1").fetchone()
    assert row is not None
    assert row["username"] == "(unauthenticated)"
    assert row["user_id"] is None
    assert row["device_id"] is None


def test_page_still_renders_even_if_logging_is_unreachable(server, monkeypatch):
    """The block page itself must never break just because the DB write
    failed -- a kid staring at a blank connection error would be strictly
    worse than a working page with a silently-skipped log line."""
    def _boom(*args, **kwargs):
        raise RuntimeError("simulated DB failure")

    monkeypatch.setattr(block_page_server.db, "get_conn", _boom)
    status, body, _ = _get(server, host_header="crunchyroll.com")
    assert status == 403
    assert "isn't approved" in body


# ============================================================
# optigate.home memorable-URL device-info page
# ============================================================

def test_optigate_hostname_shows_a_known_devices_info(server, conn):
    mac = "aa:bb:cc:dd:ee:02"
    conn.execute(
        "INSERT INTO devices (mac_address, label, created_at) VALUES (?, ?, ?)",
        (mac, "Kitchen Cam", db.now_iso()),
    )
    conn.commit()
    identity.record_binding(conn, mac, "127.0.0.1", source="rtnetlink")

    status, body, headers = _get(server, host_header="optigate.home")

    assert status == 200
    assert "text/html" in headers["Content-Type"]
    assert "Kitchen Cam" in body
    assert mac in body
    assert "127.0.0.1" in body
    assert "Show this page to a parent." in body


def test_optigate_hostname_shows_the_assigned_users_display_name(server, conn):
    mac = "aa:bb:cc:dd:ee:03"
    conn.execute(
        "INSERT INTO users (username, password_hash, display_name, created_at) VALUES (?, ?, ?, ?)",
        ("kid1", "x", "Alex", db.now_iso()),
    )
    user_id = conn.execute("SELECT id FROM users WHERE username = 'kid1'").fetchone()["id"]
    conn.execute(
        "INSERT INTO devices (mac_address, user_id, created_at) VALUES (?, ?, ?)",
        (mac, user_id, db.now_iso()),
    )
    conn.commit()
    identity.record_binding(conn, mac, "127.0.0.1", source="rtnetlink")

    _, body, _ = _get(server, host_header="optigate.home")

    assert "Alex" in body


def test_optigate_hostname_shows_the_assigned_groups_name(server, conn):
    mac = "aa:bb:cc:dd:ee:04"
    conn.execute("INSERT INTO groups (name, created_at) VALUES (?, ?)", ("IoT", db.now_iso()))
    group_id = conn.execute("SELECT id FROM groups WHERE name = 'IoT'").fetchone()["id"]
    conn.execute(
        "INSERT INTO devices (mac_address, group_id, created_at) VALUES (?, ?, ?)",
        (mac, group_id, db.now_iso()),
    )
    conn.commit()
    identity.record_binding(conn, mac, "127.0.0.1", source="rtnetlink")

    _, body, _ = _get(server, host_header="optigate.home")

    assert "IoT" in body


def test_optigate_hostname_shows_ignored_for_a_bypassed_device(server, conn):
    mac = "aa:bb:cc:dd:ee:05"
    conn.execute(
        "INSERT INTO devices (mac_address, ignored, created_at) VALUES (?, 1, ?)", (mac, db.now_iso())
    )
    conn.commit()
    identity.record_binding(conn, mac, "127.0.0.1", source="rtnetlink")

    _, body, _ = _get(server, host_header="optigate.home")

    assert "Ignored" in body


def test_optigate_hostname_unrecognized_ip_shows_just_the_ip(server, conn):
    status, body, _ = _get(server, host_header="optigate.home")

    assert status == 200
    assert "127.0.0.1" in body
    assert "Not recognized" in body


def test_optigate_hostname_is_case_insensitive_and_ignores_port(server, conn):
    status, body, _ = _get(server, host_header="OptiGate.Home:8080")
    assert status == 200
    assert "Not recognized" in body


def test_optigate_hostname_respects_custom_prefix_setting(server, conn):
    db.set_setting(conn, "optigate_hostname_prefix", "mynetwork")
    conn.commit()

    status, body, _ = _get(server, host_header="mynetwork.home")
    assert status == 200
    assert "Not recognized" in body

    # The old default no longer matches once the prefix has been changed
    # -- falls through to the ordinary blocked-page response instead.
    status, body, _ = _get(server, host_header="optigate.home")
    assert status == 403


def test_other_hostnames_still_get_the_ordinary_blocked_page(server, conn):
    status, body, _ = _get(server, host_header="crunchyroll.com")
    assert status == 403
    assert "isn't approved" in body


def test_optigate_page_falls_back_to_blocked_page_if_hostname_lookup_fails(server, monkeypatch):
    """A total DB outage means the current hostname setting can't be
    read at all -- falls through to the ordinary blocked-page response
    (which has its own, separate DB-failure fallback, already covered by
    test_page_still_renders_even_if_logging_is_unreachable) rather than
    crashing the request."""
    def _boom(*args, **kwargs):
        raise RuntimeError("simulated DB failure")

    monkeypatch.setattr(block_page_server.db, "get_conn", _boom)
    status, body, _ = _get(server, host_header="optigate.home")
    assert status == 403
    assert "isn't approved" in body



def test_a_host_optigate_does_not_block_is_not_logged(server, conn):
    """internal #121: a parent typing the box's own address (or any Host that
    the DNS server never sent here) used to produce an approvable "blocked" row."""
    _get(server, host_header="192.168.1.200")

    assert conn.execute("SELECT COUNT(*) FROM access_log").fetchone()[0] == 0


def test_plain_http_addresses_of_the_kids_app_lead_to_https(server, conn):
    """The Kids Dashboard and the Watch page are HTTPS only (internal #174)."""
    for path in ("/kids", "/watch", "/watch?from=bookmark"):
        status, _, headers = _get(server, path, host_header="optigate.home")
        assert status == 302 and headers["Location"] == "https://optigate.home" + path.split("?")[0]

    # Anything else at optigate.home is still the landing page.
    status, body, _ = _get(server, "/kids/other", host_header="optigate.home")
    assert status == 200 and "This device" in body


def test_a_blocked_domains_kids_path_is_never_redirected(server, conn):
    status, body, headers = _get(server, "/watch", host_header="crunchyroll.com")

    assert status == 403 and "isn't approved" in body and "Location" not in headers


# ---- the certificate over plain http (internal #209) ----

PEM = "-----BEGIN CERTIFICATE-----\nexample\n-----END CERTIFICATE-----\n"


@pytest.fixture
def certificate(tmp_path, monkeypatch):
    path = tmp_path / "ca_cert.pem"
    path.write_bytes(PEM.encode("ascii"))
    monkeypatch.setenv("OG_CA_CERT_PATH", str(path))

    return path


@pytest.mark.parametrize("host", ["optigate.home", "OptiGate.Home", "192.168.1.200", "192.168.1.200:80"])
def test_the_certificate_is_downloaded_from_optigates_own_name_or_address(server, conn, certificate, host):
    status, body, headers = _get(server, "/ca-cert", host)

    assert (status, body) == (200, PEM)
    assert headers["Content-Type"] == "application/x-x509-ca-cert"
    assert headers["Content-Disposition"] == "attachment; filename=optigate-ca.crt"


def test_a_private_key_in_the_same_file_is_never_sent(server, conn, certificate):
    """internal #819: anyone on the network could fetch the CA's key and forge what every device trusts."""
    key = "-----BEGIN PRIVATE KEY-----\nTm90QVJlYWxLZXk=\n-----END PRIVATE KEY-----\n"
    certificate.write_bytes((key + PEM + key).encode("ascii"))

    assert _get(server, "/ca-cert", "optigate.home")[:2] == (200, PEM)

    certificate.write_text(key)
    status, body, _ = _get(server, "/ca-cert", "optigate.home")
    assert status == 404 and "PRIVATE" not in body


def test_a_blocked_sites_own_ca_cert_path_is_still_the_block_page(server, conn, certificate):
    status, body, _ = _get(server, "/ca-cert", "crunchyroll.com")

    assert status == 403 and "isn't approved" in body and "CERTIFICATE" not in body


def test_only_the_exact_path_is_the_certificate(server, conn, certificate):
    for path in ("/ca-cert/", "/ca-certx", "/x/ca-cert"):
        _, body, _ = _get(server, path, "optigate.home")
        assert "CERTIFICATE" not in body


def test_a_missing_certificate_says_so(server, conn, tmp_path, monkeypatch):
    monkeypatch.setenv("OG_CA_CERT_PATH", str(tmp_path / "nothing.pem"))
    status, body, headers = _get(server, "/ca-cert", "optigate.home")

    assert status == 404 and "hasn't been generated yet" in body
    assert headers["Content-Type"].startswith("text/plain")


def test_a_head_request_for_the_certificate_has_no_body(server, conn, certificate):
    status, body, headers = _get(server, "/ca-cert", "optigate.home", method="HEAD")

    assert (status, body) == (200, "") and headers["Content-Length"] == str(len(PEM))


def test_a_device_whose_internet_is_off_can_still_download_the_certificate(server, conn, certificate):
    mac = "aa:bb:cc:dd:ee:55"
    db.set_setting(conn, "local_network", "127.0.0.0/8")
    conn.execute(
        "INSERT INTO devices (mac_address, quarantined_at, created_at) VALUES (?, ?, ?)",
        (mac, db.now_iso(), db.now_iso()),
    )
    conn.commit()
    identity.record_binding(conn, mac, "127.0.0.1", source="rtnetlink")

    assert _get(server, "/ca-cert", "optigate.home")[:2] == (200, PEM)

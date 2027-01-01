"""dashboard/captive_portal_server.py's captive-portal login server.
Real integration test -- binds an ephemeral port and makes real HTTP
requests, same style as test_block_page_server.py, since a stdlib
http.server handler is what's actually under test, not something worth
mocking. do_POST's DB access uses the `conn` fixture's own db.DB_PATH (a
process-global db.py attribute), so the server's own request-handling
threads -- which open their own connection per request, see the
module's own docstring for why -- land on the exact same on-disk temp
DB these tests set up.
"""
from __future__ import annotations

import http.client
import threading
import time
from urllib.parse import urlencode

import pytest

import auth
import captive_portal_server
import db
import identity
import rate_limit

MAC_A = "aa:bb:cc:dd:ee:01"
# The real source address of every http.client request this test file
# makes -- record_binding() must bind MAC_A to THIS address, not an
# arbitrary LAN-looking one, or resolve_device() correctly finds no
# active binding for the connection that's actually arriving.
IP_1 = "127.0.0.1"


@pytest.fixture(autouse=True)
def _reset_rate_limit():
    """The shared common/rate_limit.RateLimiter instance's own state
    (see captive_portal_server.py's own comment on why it's a
    module-level instance, not per-request) would otherwise leak between
    tests -- every test in this file's real HTTP requests come from the
    same source address (127.0.0.1), so a failed login recorded by one
    test would count against a completely unrelated later test without
    this. Swapping in a fresh instance (rather than reaching into its
    private dict) resets it the same way a real process restart would."""
    captive_portal_server._LOGIN_LIMITER = rate_limit.RateLimiter(
        captive_portal_server._MAX_ATTEMPTS, captive_portal_server._WINDOW_SECONDS
    )
    captive_portal_server._ACCOUNT_LIMITER = rate_limit.RateLimiter(
        captive_portal_server._ACCOUNT_MAX_ATTEMPTS, captive_portal_server._ACCOUNT_WINDOW_SECONDS
    )
    yield


@pytest.fixture
def server(conn):  # noqa: ARG001 -- depended on for its db.DB_PATH monkeypatch side effect
    srv = captive_portal_server.start(host="127.0.0.1", port=0)  # port=0 -> OS picks a free one
    try:
        yield srv
    finally:
        srv.shutdown()
        srv.server_close()


def _get(server, path="/", host_header="captive.apple.com", method="GET"):
    http_conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    try:
        http_conn.request(method, path, headers={"Host": host_header})
        resp = http_conn.getresponse()
        return resp.status, resp.read().decode("utf-8"), dict(resp.getheaders())
    finally:
        http_conn.close()


def _post(server, username, password, label="My Device"):
    """`label="My Device"` by default (every device-claiming action
    requires a name up front) so every existing call site below that
    doesn't care about the label requirement itself keeps working
    unmodified. Pass `label=None` to omit the field entirely (an old
    client / a bare resubmit), or `label=""` to submit it
    present-but-blank -- both distinct from the default, and both
    exercised by this file's own label-requirement tests."""
    fields = {"username": username, "password": password}
    if label is not None:
        fields["label"] = label
    body = urlencode(fields)
    http_conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    try:
        http_conn.request(
            "POST", "/", body=body,
            headers={"Content-Type": "application/x-www-form-urlencoded", "Content-Length": str(len(body))},
        )
        resp = http_conn.getresponse()
        return resp.status, resp.read().decode("utf-8")
    finally:
        http_conn.close()


def _add_user(conn, username, password, display_name=None):
    conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?,?,?,?)",
        (username, display_name or username, auth.hash_password(password), db.now_iso()),
    )
    conn.commit()
    return conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()["id"]


def _add_group(conn, name):
    conn.execute("INSERT INTO groups (name, created_at) VALUES (?, ?)", (name, db.now_iso()))
    conn.commit()
    return conn.execute("SELECT id FROM groups WHERE name = ?", (name,)).fetchone()["id"]


def test_get_returns_the_login_page(server):
    status, body, headers = _get(server)
    assert status == 200
    assert "text/html" in headers["Content-Type"]
    assert "Sign in" in body
    assert "<form" in body


def test_any_path_or_host_gets_the_same_login_page(server):
    """The whole design (see module docstring): every major OS's
    captive-portal probe uses a different hostname/path, but nftables
    redirects by source IP + destination port, not by hostname -- so
    every one of them must land on the exact same response."""
    for host, path in [
        ("captive.apple.com", "/hotspot-detect.html"),
        ("connectivitycheck.gstatic.com", "/generate_204"),
        ("www.msftconnecttest.com", "/connecttest.txt"),
        ("detectportal.firefox.com", "/success.txt"),
        ("example.com", "/"),
    ]:
        status, body, _ = _get(server, path=path, host_header=host)
        assert status == 200, f"{host}{path} did not get the login page"
        assert "Sign in" in body


def test_head_request_gets_a_200_with_no_body_assertion_needed(server):
    status, _, headers = _get(server, method="HEAD")
    assert status == 200
    assert "text/html" in headers["Content-Type"]


def test_responses_are_never_cached(server):
    _, _, headers = _get(server)
    assert headers.get("Cache-Control") == "no-store"


# ============================================================
# POST -- the actual login
# ============================================================

def test_successful_login_authenticates_the_device_and_shows_success(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    device_id = conn.execute("SELECT device_id FROM device_bindings WHERE ipv4_address = ?", (IP_1,)).fetchone()["device_id"]
    user_id = _add_user(conn, "kid1", "correcthorse")

    status, body = _post(server, "kid1", "correcthorse")

    assert status == 200
    assert "signed in" in body.lower()
    row = conn.execute("SELECT is_authenticated, user_id FROM devices WHERE id = ?", (device_id,)).fetchone()
    assert row["is_authenticated"] == 1
    assert row["user_id"] == user_id


def test_a_child_signing_in_on_a_device_without_an_owner_gives_it_one(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    conn.execute("UPDATE devices SET needs_owner = 1 WHERE mac_address = ?", (MAC_A,))
    user_id = _add_user(conn, "kid1", "correcthorse")

    _post(server, "kid1", "correcthorse")

    row = conn.execute("SELECT user_id, needs_owner FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()
    assert (row["user_id"], row["needs_owner"]) == (user_id, 0)


def test_login_matches_username_case_insensitively(server, conn):
    """Nothing else about this login is case-sensitive, so the username
    lookup shouldn't be either."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    user_id = _add_user(conn, "kid1", "correcthorse")

    status, body = _post(server, "KID1", "correcthorse")

    assert status == 200
    assert "signed in" in body.lower()
    row = conn.execute("SELECT user_id FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()
    assert row["user_id"] == user_id


def test_login_is_refused_for_a_paused_kid(server, conn):
    """internal #42: a paused kid logging in a new device (e.g. after toggling
    a private MAC) must not get it authenticated."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    user_id = _add_user(conn, "kid1", "correcthorse")
    conn.execute("UPDATE users SET paused_at = ? WHERE id = ?", (db.now_iso(), user_id))
    conn.commit()

    status, body = _post(server, "kid1", "correcthorse")

    assert status == 200
    assert "paused" in body.lower()
    row = conn.execute("SELECT is_authenticated, user_id FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()
    assert row["is_authenticated"] == 0 and row["user_id"] is None


def test_login_is_refused_while_the_whole_house_is_paused(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")
    db.set_setting(conn, db.HOUSEHOLD_PAUSED_SETTING, db.now_iso())

    status, body = _post(server, "kid1", "correcthorse")

    assert "paused" in body.lower()
    assert conn.execute("SELECT is_authenticated FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()[0] == 0


def test_successful_login_stores_the_submitted_device_name(server, conn):
    """Every device-claiming action on this portal must also capture a
    name for the device -- otherwise a device that arrives here has only
    a bare MAC address to show for itself on the Devices page."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")

    status, body = _post(server, "kid1", "correcthorse", label="Alex's Phone")

    assert status == 200
    assert "signed in" in body.lower()
    row = conn.execute("SELECT label FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()
    assert row["label"] == "Alex's Phone"


def test_login_refuses_to_authenticate_a_nameless_device_with_no_label_submitted(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")

    status, body = _post(server, "kid1", "correcthorse", label=None)

    assert status == 200
    assert "signed in" not in body.lower()
    assert "give this device a name" in body.lower()
    row = conn.execute("SELECT is_authenticated, label FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()
    assert row["is_authenticated"] == 0
    assert row["label"] is None


def test_login_refuses_to_authenticate_a_nameless_device_with_a_blank_label(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")

    status, body = _post(server, "kid1", "correcthorse", label="   ")

    assert "give this device a name" in body.lower()
    row = conn.execute("SELECT is_authenticated FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()
    assert row["is_authenticated"] == 0


def test_login_does_not_ask_for_a_name_when_the_device_already_has_one(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    conn.execute("UPDATE devices SET label = 'Existing Name' WHERE mac_address = ?", (MAC_A,))
    conn.commit()
    _add_user(conn, "kid1", "correcthorse")

    status, body = _post(server, "kid1", "correcthorse", label=None)

    assert status == 200
    assert "signed in" in body.lower()


def test_login_does_not_overwrite_an_existing_device_name(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    conn.execute("UPDATE devices SET label = 'Existing Name' WHERE mac_address = ?", (MAC_A,))
    conn.commit()
    _add_user(conn, "kid1", "correcthorse")

    _post(server, "kid1", "correcthorse", label="Different Name")

    row = conn.execute("SELECT label FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()
    assert row["label"] == "Existing Name"


def test_missing_device_name_does_not_spend_the_rate_limit_budget(server, conn):
    """Same reasoning as the blank-form-submission case: a submission
    that can never succeed as-is shouldn't burn the shared attempts
    budget a real guessing attempt is metered against."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")

    for _ in range(captive_portal_server._MAX_ATTEMPTS + 2):
        _post(server, "kid1", "correcthorse", label=None)

    status, body = _post(server, "kid1", "correcthorse", label="Alex's Phone")
    assert "signed in" in body.lower()


def test_success_page_has_no_bump_reminder_for_a_kid_with_no_other_devices(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")

    _, body = _post(server, "kid1", "correcthorse")

    assert "extra access" not in body


def test_success_page_shows_a_bump_reminder_when_the_same_user_has_a_bump_enabled_device_elsewhere(server, conn):
    """Logging in here only ever grants DNS-tier access -- a kid whose
    usual device has full SSL-Bump refinement would otherwise have no
    idea why this new device is more limited."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    user_id = _add_user(conn, "kid1", "correcthorse")
    conn.execute(
        "INSERT INTO devices (mac_address, user_id, bump_enabled, created_at) VALUES (?,?,1,?)",
        ("aa:bb:cc:dd:ee:77", user_id, db.now_iso()),
    )
    conn.commit()

    _, body = _post(server, "kid1", "correcthorse")

    assert "extra access" in body


def test_success_page_bump_reminder_ignores_a_different_users_bump_enabled_device(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")
    other_user_id = _add_user(conn, "kid2", "somethingelse")
    conn.execute(
        "INSERT INTO devices (mac_address, user_id, bump_enabled, created_at) VALUES (?,?,1,?)",
        ("aa:bb:cc:dd:ee:78", other_user_id, db.now_iso()),
    )
    conn.commit()

    _, body = _post(server, "kid1", "correcthorse")

    assert "extra access" not in body


def test_login_never_sets_bump_enabled(server, conn):
    """The login flow grants DNS-tier access ONLY, never bump_enabled --
    that stays a separate, deliberate admin action."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")

    _post(server, "kid1", "correcthorse")

    row = conn.execute("SELECT bump_enabled FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()
    assert row["bump_enabled"] == 0


def test_login_does_not_overwrite_an_existing_user_assignment(server, conn):
    """COALESCE semantics: an admin who already assigned this device to
    someone else keeps that assignment even if a different login
    happens to succeed against it (e.g. a shared family device)."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    device_id = conn.execute("SELECT device_id FROM device_bindings WHERE ipv4_address = ?", (IP_1,)).fetchone()["device_id"]
    original_owner_id = _add_user(conn, "parent1", "adminpw")
    conn.execute("UPDATE devices SET user_id = ? WHERE id = ?", (original_owner_id, device_id))
    conn.commit()
    _add_user(conn, "kid1", "correcthorse")

    _post(server, "kid1", "correcthorse")

    row = conn.execute("SELECT user_id, is_authenticated FROM devices WHERE id = ?", (device_id,)).fetchone()
    assert row["user_id"] == original_owner_id
    assert row["is_authenticated"] == 1


def test_wrong_password_does_not_authenticate(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")

    status, body = _post(server, "kid1", "wrongpassword")

    assert status == 200
    assert "incorrect" in body.lower()
    row = conn.execute("SELECT is_authenticated FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()
    assert row["is_authenticated"] == 0


def test_failed_login_records_the_attempting_devices_mac(server, conn):
    # dashboard.py's pending-devices card needs to answer "has this
    # device already tried and been denied", which requires the
    # failed-login event to be correlated to a device.
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")

    _post(server, "kid1", "wrongpassword")

    row = conn.execute(
        "SELECT detail FROM system_events WHERE source = 'captive_portal_login' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert row is not None
    assert row["detail"] == MAC_A


def test_unknown_username_does_not_authenticate(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")

    status, body = _post(server, "nosuchkid", "whatever")

    assert status == 200
    assert "incorrect" in body.lower()


def test_login_from_an_ip_with_no_active_binding_fails_gracefully(server, conn):
    """By construction this request could only reach the server via
    nftables' own unauthenticated_v4 redirect, which requires an active
    binding to exist -- but this must still fail closed, not crash, if
    that assumption is ever violated (e.g. a real race)."""
    _add_user(conn, "kid1", "correcthorse")

    status, body = _post(server, "kid1", "correcthorse")

    assert status == 200
    # html.escape() turns the apostrophe into &#x27; -- match on a
    # substring either side of it rather than the raw literal string.
    assert "identify your device" in body


def test_login_ip_is_looked_up_independent_of_which_device_it_belongs_to(server, conn):
    """Two devices, only one of which is making this request -- login
    must only ever touch the device whose IP the request actually came
    from (127.0.0.1, since these are real loopback HTTP requests),
    never a different, unrelated device that merely happens to also be
    active in device_bindings at the same time."""
    identity.record_binding(conn, "aa:bb:cc:dd:ee:03", "192.168.1.99", source="rtnetlink")
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")

    _post(server, "kid1", "correcthorse")

    untouched = conn.execute("SELECT is_authenticated FROM devices WHERE mac_address = 'aa:bb:cc:dd:ee:03'").fetchone()
    touched = conn.execute("SELECT is_authenticated FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()
    assert untouched["is_authenticated"] == 0
    assert touched["is_authenticated"] == 1


# ============================================================
# Brute-force rate limiting -- built alongside the login form itself
# rather than retrofitted later, per this project's standing
# security-by-design practice.
# ============================================================

# Pure sliding-window logic (is_limited/record_failure/clear, window
# expiry) is covered by tests/test_rate_limit.py against
# common/rate_limit.RateLimiter directly, since that's where the logic
# actually lives -- this file keeps only the integration-level coverage
# below (real HTTP requests through the real handler).


def test_rate_limit_blocks_further_attempts_after_the_max(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")

    for _ in range(captive_portal_server._MAX_ATTEMPTS):
        status, body = _post(server, "kid1", "wrongpassword")
        assert status == 200
        assert "incorrect" in body.lower()

    # The (max+1)th attempt is blocked outright -- even with the
    # CORRECT password this time, since a rate limiter that only
    # blocks incorrect guesses would let an attacker use up its own
    # budget testing wrong passwords and slip the right one in at the
    # end unrestricted.
    status, body = _post(server, "kid1", "correcthorse")
    assert status == 200
    assert "too many attempts" in body.lower()
    row = conn.execute("SELECT is_authenticated FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()
    assert row["is_authenticated"] == 0, "the rate-limited attempt must not have logged the device in"


# ============================================================
# Failed-login visibility on the dashboard's own Events page, so an
# admin has somewhere to see a guessing attack besides docker compose
# logs.
# ============================================================

def test_failed_kid_login_logs_a_system_event(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")

    _post(server, "kid1", "wrongpassword")

    row = conn.execute(
        "SELECT source, severity, message FROM system_events ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert row["source"] == "captive_portal_login"
    assert row["severity"] == "error"
    assert IP_1 in row["message"]
    assert "kid1" in row["message"]
    assert "correcthorse" not in row["message"], "the password itself must never be logged"


def test_successful_kid_login_logs_one_info_system_event(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")

    # Baseline taken AFTER setup: record_binding() above is a genuinely
    # brand-new MAC, which logs its own "new device discovered" event
    # (system_events.py's narrow 'info' severity) -- the setup step's
    # business, not the login's.
    before = conn.execute("SELECT COUNT(*) c FROM system_events").fetchone()["c"]

    _post(server, "kid1", "correcthorse")

    after = conn.execute("SELECT COUNT(*) c FROM system_events").fetchone()["c"]
    assert after == before + 1, "a successful portal login is now an auditable Events-page row (the internal development log finding, 2026-09-10)"
    row = conn.execute(
        "SELECT source, severity, message FROM system_events ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert row["source"] == "captive_portal_login"
    assert row["severity"] == "info"
    assert "kid1" in row["message"]
    assert MAC_A in row["message"]
    assert "correcthorse" not in row["message"], "the password itself must never be logged"


def test_blank_form_post_is_not_logged_and_does_not_spend_the_rate_limit_budget(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")
    before = conn.execute("SELECT COUNT(*) c FROM system_events").fetchone()["c"]

    # An OS captive-portal assistant auto-POSTing the empty form, over
    # and over, more times than the rate limiter would normally allow.
    for _ in range(captive_portal_server._MAX_ATTEMPTS + 3):
        _post(server, "", "")

    after = conn.execute("SELECT COUNT(*) c FROM system_events").fetchone()["c"]
    assert after == before, "a blank auto-submit must not write 'username: \\'\\'' error rows (the internal development log, 2026-09-10)"

    # ...and the real login right afterwards still goes through -- the
    # blank probes didn't burn the shared budget.
    status, body = _post(server, "kid1", "correcthorse")
    assert status == 200
    assert "signed in" in body.lower()
    assert conn.execute("SELECT is_authenticated FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()[0] == 1


def test_one_attempt_below_the_limit_still_succeeds_with_the_right_password(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")

    for _ in range(captive_portal_server._MAX_ATTEMPTS - 1):
        _post(server, "kid1", "wrongpassword")
    status, body = _post(server, "kid1", "correcthorse")
    assert "signed in" in body.lower(), "one attempt below the limit must still succeed with the right password"


def test_login_page_has_no_device_name_field_when_no_device_is_identified(server):
    """No `identity.record_binding()` call here -- matches
    `test_login_from_an_ip_with_no_active_binding_fails_gracefully`'s own
    setup, the same "not the common case, but must fail closed rather
    than assume" situation `resolve_device()` documents."""
    _, body, _ = _get(server)
    assert 'name="label"' not in body


def test_login_page_shows_a_device_name_field_for_an_unnamed_device(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _, body, _ = _get(server)
    assert 'name="label"' in body


def test_login_page_has_no_device_name_field_for_an_already_named_device(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    conn.execute("UPDATE devices SET label = 'Existing Name' WHERE mac_address = ?", (MAC_A,))
    conn.commit()

    _, body, _ = _get(server)

    assert 'name="label"' not in body


def test_an_oversized_or_negative_body_is_refused_without_reading_it(server, conn):
    """internal #80: a negative Content-Length meant "read until close" and a
    huge one was read in full -- memory exhaustion from any LAN device."""
    for length in ("-1", str(10 * 1024 * 1024)):
        http_conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        try:
            http_conn.putrequest("POST", "/")
            http_conn.putheader("Content-Type", "application/x-www-form-urlencoded")
            http_conn.putheader("Content-Length", length)
            http_conn.endheaders()
            resp = http_conn.getresponse()
            assert resp.status in (400, 413), length
        finally:
            http_conn.close()


def test_portal_and_block_page_handlers_time_out_idle_connections():
    import block_page_server
    assert captive_portal_server._CaptivePortalHandler.timeout
    assert block_page_server._BlockPageHandler.timeout



def test_guesses_sent_together_are_checked_five_times_at_most_and_two_at_once_gh823(server, conn, monkeypatch):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")
    lock = threading.Lock()
    running, most_at_once, checked = 0, 0, 0

    def slow_check(_password, _encoded):
        nonlocal running, most_at_once, checked
        with lock:
            running, checked = running + 1, checked + 1
            most_at_once = max(most_at_once, running)
        time.sleep(0.1)
        with lock:
            running -= 1
        return False

    monkeypatch.setattr(captive_portal_server.auth, "verify_password", slow_check)
    pages: list[str] = []
    threads = [threading.Thread(target=lambda: pages.append(_post(server, "kid1", "wrong")[1])) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert checked == captive_portal_server._MAX_ATTEMPTS
    assert most_at_once == captive_portal_server._PASSWORD_CHECKS_AT_ONCE
    assert sum("too many attempts" in page.lower() for page in pages) == 12 - checked


def test_right_passwords_never_use_up_the_limit_and_leave_wrong_ones_counted(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")
    for _ in range(captive_portal_server._MAX_ATTEMPTS - 1):
        _post(server, "kid1", "wrong")

    for _ in range(captive_portal_server._ACCOUNT_MAX_ATTEMPTS):
        assert "signed in" in _post(server, "kid1", "correcthorse")[1].lower()

    _post(server, "kid1", "wrong")
    assert "too many attempts" in _post(server, "kid1", "correcthorse")[1].lower()


def test_an_account_is_rate_limited_across_source_ips(server, conn):
    """internal #79: the per-IP limit alone let a device rotate IPs for
    unlimited guesses at one account. Simulated by resetting the per-IP
    limiter between guesses."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")
    for _ in range(captive_portal_server._ACCOUNT_MAX_ATTEMPTS):
        _post(server, "kid1", "wrong")
        captive_portal_server._LOGIN_LIMITER = rate_limit.RateLimiter(
            captive_portal_server._MAX_ATTEMPTS, captive_portal_server._WINDOW_SECONDS
        )

    status, body = _post(server, "kid1", "correcthorse")

    assert "too many attempts" in body.lower()
    assert conn.execute("SELECT is_authenticated FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()[0] == 0


def test_blank_logins_and_made_up_names_hold_no_memory_in_the_account_limiter_gh463(server, conn):
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    for n in range(captive_portal_server._MAX_ATTEMPTS - 1):
        _post(server, f"nobody-{n}-" + "x" * 1000, "")
        _post(server, f"stranger-{n}", "wrong")

    assert captive_portal_server._ACCOUNT_LIMITER.key_count() == 0


def test_admin_check_hashes_even_for_a_wrong_username(monkeypatch):
    """internal #79: skipping the PBKDF2 hash for a wrong username made the
    response faster, revealing the admin username."""
    calls = []
    monkeypatch.setattr(auth, "verify_password", lambda pw, h: calls.append(h) or False)
    assert auth.verify_admin_credentials("wrong-name", "pw", "admin", "somehash") is False
    assert calls == ["somehash"]


def test_a_group_assigned_device_logging_in_does_not_crash(server, conn):
    """internal #121: the login set user_id on a device that already had a
    group_id, violating the user/group CHECK constraint; the uncaught
    IntegrityError just dropped the connection."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _add_user(conn, "kid1", "correcthorse")
    group_id = _add_group(conn, "TVs")
    conn.execute("UPDATE devices SET group_id = ? WHERE mac_address = ?", (group_id, MAC_A))
    conn.commit()

    status, body = _post(server, "kid1", "correcthorse")

    assert status == 200
    row = conn.execute("SELECT user_id, group_id FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()
    assert row["user_id"] is None and row["group_id"] == group_id


def test_login_page_shows_this_devices_ip_and_mac_for_a_parent(server, conn):
    """internal #43: the portal no longer takes the admin password; it shows
    the device's IP and MAC so a parent can find it in the dashboard."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    _, body, _ = _get(server)
    assert IP_1 in body
    assert MAC_A in body
    assert "New on the network" in body


def test_login_page_says_when_the_mac_is_not_known_yet(server):
    _, body, _ = _get(server)
    assert IP_1 in body
    assert "not identified yet" in body


def test_login_page_never_asks_for_the_admin_password(server):
    _, body, _ = _get(server)
    assert "admin_password" not in body
    assert 'action="/admin"' not in body


def test_a_post_to_the_old_admin_path_changes_nothing(server, conn):
    """An old cached page posting admin credentials to /admin must not
    bypass, ignore or regroup the device (internal #43)."""
    identity.record_binding(conn, MAC_A, IP_1, source="rtnetlink")
    body = urlencode({"admin_username": "admin", "admin_password": "adminpw", "action": "ignore", "label": "X"})
    http_conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    try:
        http_conn.request("POST", "/admin", body=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
        resp = http_conn.getresponse()
        resp.read()
    finally:
        http_conn.close()
    row = conn.execute("SELECT ignored, bypass_login, group_id FROM devices WHERE mac_address = ?", (MAC_A,)).fetchone()
    assert (row["ignored"], row["bypass_login"], row["group_id"]) == (0, 0, None)

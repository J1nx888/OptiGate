"""SPA sign-in sessions (the internal planning notes)."""
from __future__ import annotations

import base64
from datetime import timedelta

from conftest import API_ADMIN_PASSWORD, API_ADMIN_USER

LOGIN = "/api/v1/auth/login"


def _login(client, password=API_ADMIN_PASSWORD, **kwargs):
    return client.post(LOGIN, json={"username": API_ADMIN_USER, "password": password}, **kwargs)


def test_login_sets_an_httponly_samesite_strict_session_cookie_and_returns_a_csrf_token(api_client):
    resp = _login(api_client)
    assert resp.status_code == 200
    cookie = resp.headers["Set-Cookie"]
    assert cookie.startswith("og_session=")
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Path=/" in cookie
    assert resp.get_json()["csrf_token"]


def test_session_cookie_is_secure_when_the_request_came_over_https(api_app):
    client = api_app.test_client()
    resp = client.post(
        LOGIN, json={"username": API_ADMIN_USER, "password": API_ADMIN_PASSWORD},
        base_url="https://localhost",
    )
    assert "Secure" in resp.headers["Set-Cookie"]


def test_only_a_hash_of_the_session_token_is_stored(api_client):
    resp = _login(api_client)
    token = resp.headers["Set-Cookie"].split(";", 1)[0].split("=", 1)[1]
    import db
    conn = db.get_conn()
    stored = [row["token_hash"] for row in conn.execute("SELECT token_hash FROM admin_sessions")]
    assert stored and token not in stored


def test_wrong_password_is_401_without_a_basic_auth_prompt_and_logs_an_event(api_client):
    resp = _login(api_client, password="nope")
    assert resp.status_code == 401
    assert "WWW-Authenticate" not in resp.headers
    assert resp.get_json()["error"]["code"] == "auth.invalid_credentials"
    assert "og_session" not in resp.headers.get("Set-Cookie", "")
    import db
    conn = db.get_conn()
    assert conn.execute(
        "SELECT COUNT(*) FROM system_events WHERE source = 'dashboard_admin_login'"
    ).fetchone()[0] == 1


def test_sixth_attempt_within_a_minute_is_rate_limited_even_with_the_right_password(api_client):
    for _ in range(5):
        assert _login(api_client, password="nope").status_code == 401
    resp = _login(api_client)
    assert resp.status_code == 429
    assert resp.headers["Retry-After"] == "60"


def _from(client, address):
    client.environ_base["REMOTE_ADDR"] = address
    return client


def test_ten_wrong_admin_passwords_from_many_addresses_lock_the_account_for_fifteen_minutes_gh463(api_client):
    for n in range(10):
        assert _login(_from(api_client, f"192.168.1.{10 + n}"), password="nope").status_code == 401

    resp = _login(_from(api_client, "192.168.1.200"))

    assert resp.status_code == 429
    assert resp.get_json()["error"]["code"] == "auth.account_rate_limited"
    assert resp.headers["Retry-After"] == str(15 * 60)


def test_guesses_that_name_another_account_never_lock_the_admin_out_gh463(api_client):
    for n in range(20):
        _from(api_client, f"192.168.1.{10 + n}").post(LOGIN, json={"username": "someone", "password": "nope"})

    assert _login(_from(api_client, "192.168.1.200")).status_code == 200


def test_a_refused_sign_in_is_answered_before_its_body_is_read_gh463(api_client):
    for _ in range(5):
        _login(api_client, password="nope")

    resp = api_client.post(LOGIN, data="{not json", content_type="application/json")

    assert resp.status_code == 429


def test_a_sign_in_body_larger_than_a_login_needs_is_refused_gh463(api_client):
    resp = api_client.post(LOGIN, json={"username": API_ADMIN_USER, "password": "x" * (32 * 1024)})

    assert resp.status_code == 413


def test_basic_auth_opens_nothing_even_with_the_right_password(api_client):
    """The classic interface's Basic auth is gone (the internal planning notes): a
    browser's remembered login, or a script's, is never a sign-in, and no
    response asks the browser for one."""
    good = base64.b64encode(f"{API_ADMIN_USER}:{API_ADMIN_PASSWORD}".encode()).decode()
    for url in ("/api/v1/meta", "/api/v1/settings", "/users", "/settings"):
        resp = api_client.get(url, headers={"Authorization": f"Basic {good}"})
        assert resp.status_code in (302, 401), url
        assert "WWW-Authenticate" not in resp.headers, url
    assert api_client.get("/api/v1/meta", headers={"Authorization": f"Basic {good}"}).status_code == 401


def test_session_endpoint_returns_the_csrf_token(signed_in):
    resp = signed_in.get("/api/v1/auth/session")
    assert resp.status_code == 200
    assert resp.get_json()["csrf_token"] == signed_in.csrf_token
    assert resp.get_json()["username"] == API_ADMIN_USER


def test_a_write_without_the_csrf_header_is_refused(signed_in):
    resp = signed_in.client.post("/api/v1/auth/logout", json={})
    assert resp.status_code == 403
    assert resp.get_json()["error"]["code"] == "auth.csrf"


def test_a_write_with_the_wrong_csrf_token_is_refused(signed_in):
    resp = signed_in.client.post("/api/v1/auth/logout", json={}, headers={"X-CSRF-Token": "not-it"})
    assert resp.status_code == 403


def test_signed_in_reads_work(signed_in):
    resp = signed_in.get("/api/v1/meta")
    assert resp.status_code == 200
    assert resp.get_json()["interception_down"] is False


def test_logout_ends_the_session_server_side(signed_in):
    assert signed_in.post("/api/v1/auth/logout").status_code == 200
    assert signed_in.get("/api/v1/meta").status_code == 401


def test_a_replayed_cookie_is_refused_after_logout(api_app, signed_in):
    token = signed_in.client.get_cookie("og_session").value
    assert signed_in.post("/api/v1/auth/logout").status_code == 200
    replay = api_app.test_client()
    replay.set_cookie("og_session", token)
    assert replay.get("/api/v1/meta").status_code == 401


def test_login_rotates_the_session(api_client):
    first = _login(api_client).headers["Set-Cookie"].split(";", 1)[0]
    second = _login(api_client).headers["Set-Cookie"].split(";", 1)[0]
    assert first != second
    import db
    conn = db.get_conn()
    assert conn.execute("SELECT COUNT(*) FROM admin_sessions").fetchone()[0] == 1


def test_an_idle_session_expires(signed_in, monkeypatch):
    import admin_sessions
    real_now = admin_sessions._now
    monkeypatch.setattr(admin_sessions, "_now", lambda: real_now() + timedelta(hours=13))
    assert signed_in.get("/api/v1/meta").status_code == 401


def test_a_session_expires_after_seven_days_even_if_active(signed_in, monkeypatch):
    import admin_sessions
    real_now = admin_sessions._now
    monkeypatch.setattr(admin_sessions, "IDLE_TIMEOUT", timedelta(days=30))
    monkeypatch.setattr(admin_sessions, "_now", lambda: real_now() + timedelta(days=7, minutes=1))
    assert signed_in.get("/api/v1/meta").status_code == 401


def test_live_sessions_are_capped(api_app, monkeypatch):
    import admin_sessions
    monkeypatch.setattr(admin_sessions, "MAX_SESSIONS", 3)
    for _ in range(5):
        assert _login(api_app.test_client()).status_code == 200
    import db
    conn = db.get_conn()
    assert conn.execute("SELECT COUNT(*) FROM admin_sessions").fetchone()[0] == 3


def test_a_bogus_session_cookie_is_signed_out_without_a_basic_auth_prompt(api_app):
    client = api_app.test_client()
    client.set_cookie("og_session", "not-a-real-session")
    resp = client.get("/api/v1/meta")
    assert resp.status_code == 401
    assert "WWW-Authenticate" not in resp.headers


# Changing the admin password, or restoring a backup that changes the
# login, ends the other sessions: tests/test_api_settings.py
# (test_new_password_keeps_this_session_and_ends_the_others and the
# restore tests). The classic-form versions went with the classic
# interface (the internal planning notes).


# ---- the classic Basic-auth login's rules, on the session login (the internal planning notes:
# replacements for tests/test_dashboard.py's rows in the internal planning notes)

def test_four_wrong_passwords_then_the_right_one_still_signs_in(api_client):
    for _ in range(4):
        assert _login(api_client, password="nope").status_code == 401
    assert _login(api_client).status_code == 200


def test_a_successful_sign_in_clears_the_failure_count(api_client):
    for _ in range(4):
        _login(api_client, password="nope")
    assert _login(api_client).status_code == 200
    # Four MORE wrong attempts must not trip the limiter: the earlier
    # failures were cleared, not merely topped up to the boundary.
    for _ in range(4):
        assert _login(api_client, password="nope").status_code == 401
    assert _login(api_client).status_code == 200


def test_signed_out_requests_never_count_against_the_limit_or_log_an_event(api_client):
    """The classic rule was "a request with no credentials isn't a guess".
    Here that is every signed-out read the page makes before the login form
    is used; only a submitted login is an attempt."""
    import db
    for _ in range(10):
        assert api_client.get("/api/v1/meta").status_code == 401
        assert api_client.get("/api/v1/auth/session").status_code == 401
    assert db.get_conn().execute("SELECT COUNT(*) FROM system_events").fetchone()[0] == 0
    assert _login(api_client).status_code == 200


def test_a_successful_sign_in_logs_no_system_event_and_a_failed_one_never_logs_the_password(api_client):
    import db
    assert _login(api_client).status_code == 200
    conn = db.get_conn()
    assert conn.execute("SELECT COUNT(*) FROM system_events").fetchone()[0] == 0
    _login(api_client, password="hunter2-not-it")
    row = conn.execute("SELECT severity, message FROM system_events ORDER BY id DESC LIMIT 1").fetchone()
    assert row["severity"] == "error" and API_ADMIN_USER in row["message"]
    assert "hunter2-not-it" not in row["message"]

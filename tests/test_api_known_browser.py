"""Wrong admin passwords from any device lock the account for 15 minutes
(internal #463), but not for a browser the admin has signed in on before: a
device at home could otherwise keep the admin out for good. That browser
has the same limit of its own (internal #823)."""
from __future__ import annotations

import threading
import time

import pytest

import auth
import db
from conftest import API_ADMIN_PASSWORD, API_ADMIN_USER
from services import sign_in_alert
from webapi import known_browser
from webapi.sign_in_limits import ACCOUNT_ATTEMPTS

LOGIN = "/api/v1/auth/login"
ADMIN_ADDRESS = "192.168.1.200"


def _login(client, password=API_ADMIN_PASSWORD, address=ADMIN_ADDRESS):
    client.environ_base["REMOTE_ADDR"] = address
    return client.post(LOGIN, json={"username": API_ADMIN_USER, "password": password})


def _lock_the_account(api_app) -> None:
    for n in range(ACCOUNT_ATTEMPTS):
        assert _login(api_app.test_client(), password="nope", address=f"192.168.1.{10 + n}").status_code == 401


def _known_cookie(client):
    return client.get_cookie(known_browser.COOKIE_NAME, path="/api/v1")


@pytest.fixture
def ntfy(monkeypatch):
    """Alerts sent, delivered straight away instead of on a thread."""
    sent: list[str] = []

    class Sender:
        def configured(self):
            return True

        def send(self, message, click=""):
            sent.append(message)

    class NowThread:
        def __init__(self, target, args=(), **_kwargs):
            self._run = lambda: target(*args)

        def start(self):
            self._run()

    monkeypatch.setattr(sign_in_alert.NtfySender, "from_settings", classmethod(lambda cls, conn: Sender()))
    monkeypatch.setattr(sign_in_alert.threading, "Thread", NowThread)
    return sent


def test_signing_in_marks_the_browser_known_with_a_private_cookie(api_client):
    resp = _login(api_client)
    assert resp.status_code == 200
    header = next(h for h in resp.headers.getlist("Set-Cookie") if h.startswith(known_browser.COOKIE_NAME))
    assert "HttpOnly" in header and "SameSite=Strict" in header and "Path=/api/v1" in header
    assert _known_cookie(api_client) is not None


def test_a_browser_signed_in_on_before_still_signs_in_while_the_account_is_locked(api_app, ntfy):
    admin = api_app.test_client()
    assert _login(admin).status_code == 200
    admin.post("/api/v1/auth/logout", headers={"X-CSRF-Token": admin.get("/api/v1/auth/session").get_json()["csrf_token"]})
    _lock_the_account(api_app)

    stranger = _login(api_app.test_client())
    known = _login(admin)

    assert stranger.status_code == 429 and stranger.get_json()["error"]["code"] == "auth.account_rate_limited"
    assert known.status_code == 200


def test_guesses_sent_together_are_checked_ten_times_at_most_and_alert_once_gh764(api_app, monkeypatch):
    checked: list[str] = []

    def slow_check(password, _encoded):
        checked.append(password)
        time.sleep(0.2)
        return False

    monkeypatch.setattr(auth, "verify_password", slow_check)
    start = threading.Barrier(ACCOUNT_ATTEMPTS * 3, timeout=20)
    answers: list[int] = []

    def guess(n):
        client = api_app.test_client()
        start.wait()
        answers.append(_login(client, password="nope", address=f"192.168.1.{10 + n}").status_code)

    threads = [threading.Thread(target=guess, args=(n,)) for n in range(ACCOUNT_ATTEMPTS * 3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(checked) == ACCOUNT_ATTEMPTS
    assert sorted(answers) == [401] * ACCOUNT_ATTEMPTS + [429] * (ACCOUNT_ATTEMPTS * 2)
    alerts = db.get_conn().execute(
        "SELECT COUNT(*) FROM system_events WHERE message = ?", (sign_in_alert.LOCKED_ALERT,)).fetchone()[0]
    assert alerts == 1


def test_right_passwords_never_use_up_the_accounts_attempts(api_app):
    for n in range(ACCOUNT_ATTEMPTS + 2):
        assert _login(api_app.test_client(), address=f"192.168.1.{10 + n}").status_code == 200


def test_a_known_browser_still_has_its_own_address_limit(api_app):
    admin = api_app.test_client()
    assert _login(admin).status_code == 200
    for _ in range(5):
        assert _login(admin, password="nope").status_code == 401

    assert _login(admin).status_code == 429


def _copied_cookie_guesses(api_app, value, count, first_address=100):
    """Wrong passwords from `count` addresses, all carrying one known browser's cookie."""
    answers = []
    for n in range(count):
        thief = api_app.test_client()
        thief.set_cookie(known_browser.COOKIE_NAME, value, path="/api/v1")
        answers.append(_login(thief, password="nope", address=f"192.168.1.{first_address + n}").status_code)
    return answers


def test_a_copied_cookie_gets_ten_guesses_from_every_address_together_gh823(api_app, ntfy):
    admin = api_app.test_client()
    assert _login(admin).status_code == 200

    answers = _copied_cookie_guesses(api_app, _known_cookie(admin).value, ACCOUNT_ATTEMPTS + 3)

    assert answers == [401] * ACCOUNT_ATTEMPTS + [429] * 3
    assert ntfy == [sign_in_alert.LOCKED_ALERT]


def test_one_browsers_guesses_dont_use_up_anothers(api_app):
    first, second = api_app.test_client(), api_app.test_client()
    assert _login(first).status_code == _login(second).status_code == 200
    _copied_cookie_guesses(api_app, _known_cookie(first).value, ACCOUNT_ATTEMPTS)

    assert _login(first).status_code == 429
    assert _login(second).status_code == 200


def test_right_passwords_never_use_up_a_known_browsers_attempts(api_app):
    admin = api_app.test_client()
    for n in range(ACCOUNT_ATTEMPTS + 2):
        assert _login(admin, address=f"192.168.1.{10 + n}").status_code == 200


@pytest.mark.parametrize("value", ["", "abc", "abc.def", "abc.\u00e9\u00e9", "."], ids=["empty", "no-mac", "wrong-mac", "non-ascii", "dot"])
def test_a_made_up_cookie_is_not_known(api_app, value):
    _lock_the_account(api_app)
    browser = api_app.test_client()
    browser.set_cookie(known_browser.COOKIE_NAME, value, path="/api/v1")

    assert _login(browser).status_code == 429


def test_a_cookie_from_another_install_is_not_known(api_app):
    admin = api_app.test_client()
    assert _login(admin).status_code == 200
    nonce, _, _mac = _known_cookie(admin).value.partition(".")
    _lock_the_account(api_app)
    forged = api_app.test_client()
    forged.set_cookie(known_browser.COOKIE_NAME, f"{nonce}.{'0' * 64}", path="/api/v1")

    assert _login(forged).status_code == 429


def test_a_new_password_forgets_every_other_browser(api_app, signed_in):
    other = api_app.test_client()
    assert _login(other).status_code == 200

    resp = signed_in.put("/api/v1/settings/admin", json={
        "admin_username": API_ADMIN_USER, "admin_password": "a-whole-new-pass", "current_password": API_ADMIN_PASSWORD})
    assert resp.status_code == 200
    for n in range(ACCOUNT_ATTEMPTS):
        assert _login(api_app.test_client(), password="nope", address=f"192.168.1.{10 + n}").status_code == 401

    assert _login(other, password="a-whole-new-pass").status_code == 429
    signed_in.client.environ_base["REMOTE_ADDR"] = ADMIN_ADDRESS
    assert signed_in.client.post(LOGIN, json={"username": API_ADMIN_USER, "password": "a-whole-new-pass"}).status_code == 200


def test_asking_for_the_password_again_works_from_a_known_browser_while_locked(api_app, signed_in):
    _lock_the_account(api_app)

    resp = signed_in.post("/api/v1/settings/backup", json={
        "kind": "config", "admin_password": API_ADMIN_PASSWORD, "passphrase": ""})

    assert resp.status_code == 200


def test_the_lock_sends_one_alert_and_one_events_row(api_app, ntfy):
    _lock_the_account(api_app)
    admin = api_app.test_client()
    assert _login(admin).status_code == 429  # refused before anything is counted

    assert ntfy == [sign_in_alert.LOCKED_ALERT]
    conn = db.get_conn()
    try:
        rows = conn.execute("SELECT message FROM system_events WHERE source = 'dashboard_admin_login' AND message = ?",
                            (sign_in_alert.LOCKED_ALERT,)).fetchall()
    finally:
        conn.close()
    assert len(rows) == 1

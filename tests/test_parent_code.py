"""The parent code for a managed phone (internal #484): the secret made at
enrolment, the code on the device page behind the admin password, and
what the box keeps."""
from __future__ import annotations

import base64

import pytest

import db
from api_factories import make_device
from conftest import API_ADMIN_PASSWORD
from services.parent_code import ParentCode, ParentSecret, Totp
from test_managed_devices import Phone, _row, _token, _with_conn, ca_file, fresh_enrol_limiter, ready  # noqa: F401

# RFC 6238 appendix B, SHA-1: the secret is "12345678901234567890".
RFC_SECRET = b"12345678901234567890"
RFC_VECTORS = [(59, "94287082"), (1111111109, "07081804"), (1111111111, "14050471"),
               (1234567890, "89005924"), (2000000000, "69279037")]


@pytest.mark.parametrize("now,eight_digits", RFC_VECTORS, ids=[str(v[0]) for v in RFC_VECTORS])
def test_the_code_follows_rfc_6238(now, eight_digits):
    assert Totp(RFC_SECRET).code(now) == eight_digits[-Totp.DIGITS:]


def test_seconds_left_counts_down_to_the_next_step():
    assert Totp.seconds_left(60) == 30
    assert Totp.seconds_left(89) == 1


@pytest.fixture
def enrolled_with_code(ready, api_client):  # noqa: F811
    phone = Phone(api_client)
    response = phone.enrol(_token(ready))
    assert response.status_code == 201, response.get_json()
    return ready, base64.b64decode(response.get_json()["parent_secret"])


def test_enrolment_sends_the_phone_its_secret_and_keeps_it_encrypted(enrolled_with_code):
    device, secret = enrolled_with_code

    assert len(secret) == ParentSecret.BYTES
    stored = _row("managed_devices", device)["parent_secret"]
    assert stored.startswith("enc:v1:")
    assert base64.b64encode(secret).decode() not in stored
    assert _with_conn(lambda conn: ParentSecret(conn, device).read()) == secret


def test_a_secret_cant_be_moved_to_another_phone(enrolled_with_code, api_client):
    device, _ = enrolled_with_code
    other = make_device(mac="aa:bb:cc:dd:ee:02", label="Other")
    stored = _row("managed_devices", device)["parent_secret"]
    _with_conn(lambda conn: conn.execute(
        "INSERT INTO managed_devices (device_id, signing_key, app_version, enrolled_at, parent_secret) "
        "VALUES (?, 'other-key', '1', ?, ?)", (other, db.now_iso(), stored)))

    assert _with_conn(lambda conn: ParentSecret(conn, other).read()) is None


def test_enrolling_again_makes_a_new_secret(enrolled_with_code, api_client):
    device, first = enrolled_with_code

    response = Phone(api_client).enrol(_token(device))

    assert base64.b64decode(response.get_json()["parent_secret"]) != first


def test_the_device_page_says_whether_the_phone_has_a_parent_code(enrolled_with_code, signed_in):
    device, _ = enrolled_with_code

    managed = signed_in.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]

    assert managed["parent_code"] is True


def test_a_parent_sees_the_current_code_after_the_admin_password(enrolled_with_code, signed_in, monkeypatch):
    device, secret = enrolled_with_code
    monkeypatch.setattr("services.parent_code.time.time", lambda: 1_000_000_005.0)

    response = signed_in.post(f"/api/v1/devices/{device}/managed/parent-code",
                              json={"admin_password": API_ADMIN_PASSWORD})

    assert response.status_code == 200, response.get_json()
    body = response.get_json()
    assert body["code"] == Totp(secret).code(1_000_000_005)
    assert body["seconds_left"] == 15
    assert body["authenticator_qr"].startswith("data:image/svg+xml")
    events = _with_conn(lambda conn: conn.execute(
        "SELECT message FROM system_events WHERE source = ?", (ParentCode.EVENT_SOURCE,)).fetchall())
    assert any("was shown" in row["message"] for row in events)


def test_the_wrong_password_shows_nothing_and_is_logged(enrolled_with_code, signed_in):
    device, _ = enrolled_with_code

    response = signed_in.post(f"/api/v1/devices/{device}/managed/parent-code", json={"admin_password": "nope"})

    assert response.status_code == 403
    body = response.get_json()
    assert body["error"]["code"] == "managed.parent_code.wrong_password"
    assert "code" not in body
    events = _with_conn(lambda conn: conn.execute(
        "SELECT message FROM system_events WHERE source = ?", (ParentCode.EVENT_SOURCE,)).fetchall())
    assert any("refused" in row["message"] for row in events)


def test_a_phone_without_a_secret_has_no_code(enrolled_with_code, signed_in):
    device, _ = enrolled_with_code
    _with_conn(lambda conn: conn.execute("UPDATE managed_devices SET parent_secret = NULL"))

    response = signed_in.post(f"/api/v1/devices/{device}/managed/parent-code",
                              json={"admin_password": API_ADMIN_PASSWORD})

    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "managed.no_parent_code"


def test_the_authenticator_link_names_the_phone_and_the_secret(enrolled_with_code, monkeypatch):
    device, secret = enrolled_with_code
    links = []
    monkeypatch.setattr("services.parent_code.QrCode", lambda text: links.append(text) or _Qr())

    _with_conn(lambda conn: ParentCode(conn).show(device, "Spare phone", "192.168.1.201"))

    assert links[0].startswith("otpauth://totp/OptiGate%3ASpare%20phone?")
    assert f"secret={base64.b32encode(secret).decode().rstrip('=')}" in links[0]
    assert "digits=6" in links[0] and "period=30" in links[0]


class _Qr:
    @staticmethod
    def data_uri() -> str:
        return "data:image/svg+xml,"

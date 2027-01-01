"""Phase 2 of protection away from home, slice 1's box side (internal #214,
the internal design notes): enrolment codes, the OptiGate
app's signed API on the kids' front, and Remove management."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

import db
import managed_api
import rate_limit
import stored_secrets
from api_factories import make_device
from kids_front import KidsFront
from services.managed_devices import EnrolmentTokens, SignedRequest
from tunnel_key import KeyPair

SETUP = {"enabled": True, "endpoint": "home.example.net", "range": "10.214.0.0/24", "not_seen_minutes": 15}
HOME_URL = "https://192.168.1.200:8787"
ENDPOINTS = ["home.example.net:51820", "192.168.1.200:51820"]
PHONE_ON_WIFI = "192.168.1.201"
KIDS_FRONT = {KidsFront.HEADER: KidsFront.KIDS}
API = "/managed/api/v1"


@pytest.fixture(autouse=True)
def fresh_enrol_limiter(monkeypatch):
    limiter = rate_limit.RateLimiter(managed_api.ENROL_FAILURES, managed_api.ENROL_WINDOW_SECONDS)
    monkeypatch.setattr(managed_api, "_ENROL_LIMITER", limiter)


@pytest.fixture
def ca_file(tmp_path, monkeypatch):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "OptiGate test CA")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now).not_valid_after(now + timedelta(days=2))
        .sign(key, hashes.SHA256())
    )
    path = tmp_path / "ca_cert.pem"
    path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    monkeypatch.setenv("OG_CA_CERT_PATH", str(path))
    return cert


@pytest.fixture
def ready(signed_in, ca_file, monkeypatch):
    """Away from home on, the box's home address known, one device."""
    monkeypatch.setenv("DASHBOARD_URL", HOME_URL)
    assert signed_in.put("/api/v1/away-from-home/setup", json=SETUP).status_code == 200
    return make_device(label="Spare phone")


class Phone:
    """The OptiGate app as the box sees it: its own keys, and requests
    signed the way the app signs them."""

    def __init__(self, client, address: str = PHONE_ON_WIFI) -> None:
        self.client = client
        self.address = address
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.tunnel = KeyPair()
        self.sent_ms = int(time.time() * 1000)

    def signing_public_key(self) -> str:
        der = self.key.public_key().public_bytes(serialization.Encoding.DER,
                                                  serialization.PublicFormat.SubjectPublicKeyInfo)
        return base64.b64encode(der).decode("ascii")

    def headers(self, method: str, path: str, body: bytes, sent_ms: int | None = None) -> dict:
        if sent_ms is None:
            self.sent_ms += 1
            sent_ms = self.sent_ms
        message = "\n".join([method, path, str(sent_ms), hashlib.sha256(body).hexdigest()]).encode()
        signature = base64.b64encode(self.key.sign(message, ec.ECDSA(hashes.SHA256()))).decode("ascii")
        return {**KIDS_FRONT, SignedRequest.TIME_HEADER: str(sent_ms), SignedRequest.SIGNATURE_HEADER: signature}

    def send(self, method: str, path: str, document: dict | None = None, *, front: dict | None = None,
             sent_ms: int | None = None, address: str | None = None):
        body = json.dumps(document).encode() if document is not None else b""
        headers = self.headers(method, API + path, body, sent_ms)
        if front is not None:
            headers.update(front)
        return self.client.open(API + path, method=method, data=body, headers=headers,
                                content_type="application/json" if document is not None else None,
                                environ_base={"REMOTE_ADDR": address or self.address})

    def enrol(self, token: str, **changes):
        document = {
            "token": token,
            "tunnel_public_key": self.tunnel.public_key,
            "signing_public_key": self.signing_public_key(),
            "app_version": "1.0.0",
            "recovery_set": True,
            **changes,
        }
        response = self.send("POST", "/enrol", document)
        if response.status_code == 201:
            self.address = response.get_json()["address"]
        return response

    def heartbeat(self, **changes):
        document = {
            "always_on": True, "lockdown": True, "policy_version": 1, "app_version": "1.0.0",
            "battery_percent": 80, "battery_unrestricted": True, "phone_time_ms": self.sent_ms,
            "uptime_seconds": 3600, **changes,
        }
        return self.send("POST", "/heartbeat", document)


def _with_conn(work):
    conn = db.get_conn()
    try:
        return work(conn)
    finally:
        conn.close()


def _token(device_id: int) -> str:
    return _with_conn(lambda conn: EnrolmentTokens(conn).issue(device_id)[0])


def _row(table: str, device_id: int):
    row = _with_conn(lambda conn: conn.execute(f"SELECT * FROM {table} WHERE device_id = ?", (device_id,)).fetchone())
    return dict(row) if row else None


@pytest.fixture
def enrolled(ready, api_client):
    phone = Phone(api_client)
    assert phone.enrol(_token(ready)).status_code == 201
    return ready, phone


# ---- the enrolment code ----

def test_a_parent_gets_a_one_time_code_for_the_device(ready, signed_in):
    response = signed_in.post(f"/api/v1/devices/{ready}/managed/enrolment")

    assert response.status_code == 201, response.get_json()
    body = response.get_json()
    assert body["qr"].startswith("data:image/svg+xml")
    assert body["notice"]["code"] == "managed.code_ready"
    assert _row("enrolment_tokens", ready)["expires_at"] == body["expires_at"]


def _enrolment_events() -> list[str]:
    return _with_conn(lambda conn: [row["message"] for row in conn.execute(
        "SELECT message FROM system_events WHERE source = 'managed-enrolment' ORDER BY id")])


def test_events_says_when_a_phone_is_set_up_and_when_one_takes_its_place(enrolled, signed_in, api_client):
    """internal #819: a new phone's keys cut off the one managed until then, and nothing said so."""
    device, _phone = enrolled
    assert _enrolment_events() == ["Spare phone was set up with the OptiGate app, which manages it from now on."]

    refused = signed_in.post(f"/api/v1/devices/{device}/managed/enrolment")
    assert (refused.status_code, refused.get_json()["error"]["code"]) == (409, "managed.replaces_phone")
    assert _row("enrolment_tokens", device) is None
    assert signed_in.post(f"/api/v1/devices/{device}/managed/enrolment", json={"replace": True}).status_code == 201

    assert Phone(api_client).enrol(_token(device)).status_code == 201
    assert _enrolment_events()[1:] == [
        "Spare phone was set up with the OptiGate app again. The phone it managed as Spare phone until now is cut off: "
        "if that was another phone, it has no internet until OptiGate is removed on it with its parent code or "
        "recovery code."]


def test_a_refused_enrolment_says_nothing_in_events(ready, api_client):
    assert Phone(api_client).enrol("wrong").status_code == 403
    assert _enrolment_events() == []


def test_a_new_code_replaces_the_older_one(ready, api_client):
    old = _token(ready)
    new = _token(ready)

    assert Phone(api_client).enrol(old).status_code == 403
    assert Phone(api_client).enrol(new).status_code == 201


def test_no_code_while_away_from_home_is_off(signed_in, ca_file, monkeypatch):
    monkeypatch.setenv("DASHBOARD_URL", HOME_URL)
    device = make_device()

    response = signed_in.post(f"/api/v1/devices/{device}/managed/enrolment")

    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "managed.off"


def test_no_code_without_the_boxs_home_address(ready, signed_in, monkeypatch):
    monkeypatch.setenv("DASHBOARD_URL", "")

    response = signed_in.post(f"/api/v1/devices/{ready}/managed/enrolment")

    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "managed.no_home_address"


def test_the_code_holds_the_box_the_ca_and_the_token(ready, ca_file, monkeypatch):
    from services.managed_devices import Enrolment, EnrolmentCode

    codes = []
    monkeypatch.setattr(EnrolmentCode, "qr_data_uri", lambda self: codes.append(self) or "")
    _with_conn(lambda conn: Enrolment(conn).issue(ready))

    content = json.loads(codes[0].text())
    assert content["v"] == 1
    assert content["host"] == "optigate.home"
    assert content["address"] == "192.168.1.200"
    assert content["ca"] == ca_file.fingerprint(hashes.SHA256()).hex()
    assert _with_conn(lambda conn: EnrolmentTokens(conn).consume(content["token"])) == ready


# ---- enrolment ----

def test_enrolment_gives_the_device_a_peer_with_the_phones_own_key(ready, api_client):
    phone = Phone(api_client)

    response = phone.enrol(_token(ready))

    assert response.status_code == 201, response.get_json()
    body = response.get_json()
    peer = _row("tunnel_peers", ready)
    assert peer["public_key"] == phone.tunnel.public_key
    assert body["address"] == peer["address"]
    assert body["resolver"] == "10.214.0.1"
    assert body["endpoint"] == "home.example.net:51820"
    assert body["policy"] == {"version": 1, "remove": False, "hold": None, "hold_since": None, "location": False,
                              "location_lock": False, "locate": None, "debugging_until_ms": None, "messages": False,
                      "safety_scan": False, "safety_off": []}
    managed = _row("managed_devices", ready)
    assert managed["signing_key"] == phone.signing_public_key()
    assert managed["recovery_set_at"] is not None


def test_a_box_key_that_cant_be_opened_leaves_the_code_and_the_phone_alone(
        enrolled, signed_in, api_client, tmp_path, monkeypatch):
    """The phone was already saved as managed when the key was read."""
    device_id, _ = enrolled
    token = _token(device_id)
    before = [_row(table, device_id) for table in ("enrolment_tokens", "managed_devices", "tunnel_peers")]
    monkeypatch.setenv("OG_SECRETS_KEY_PATH", str(tmp_path / "another-volume.key"))
    stored_secrets.ensure_key()

    scanned = Phone(api_client).enrol(token)
    issued = signed_in.post(f"/api/v1/devices/{device_id}/managed/enrolment", json={"replace": True})

    assert [(r.status_code, r.get_json()["error"]["code"]) for r in (scanned, issued)] == [
        (503, "away.key_unreadable")] * 2
    assert [_row(table, device_id) for table in ("enrolment_tokens", "managed_devices", "tunnel_peers")] == before


def test_a_token_works_once(ready, api_client):
    token = _token(ready)
    assert Phone(api_client).enrol(token).status_code == 201

    response = Phone(api_client).enrol(token)

    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "managed.bad_token"


def test_a_key_on_an_unknown_curve_is_refused_like_any_other_bad_key(ready, api_client):
    phone = Phone(api_client)
    p256, unknown = bytes.fromhex("2a8648ce3d030107"), bytes.fromhex("2a8648ce3d03017f")
    key = base64.b64decode(phone.signing_public_key()).replace(p256, unknown)

    response = phone.enrol(_token(ready), signing_public_key=base64.b64encode(key).decode("ascii"))

    assert response.status_code == 400


def test_a_long_reason_for_a_failed_report_is_cut_and_the_check_in_counts(enrolled):
    device, phone = enrolled

    response = phone.heartbeat(missed_count=1, missed_since_ms=1000, missed_reason="x" * 900)

    assert response.status_code == 200
    assert json.loads(_row("managed_devices", device)["heartbeat"])["missed_reason"] == "x" * 200


def test_the_heartbeat_keeps_the_alerts_the_phone_still_holds(enrolled):
    device, phone = enrolled

    phone.heartbeat(safety_unsent=3, safety_unsent_since_ms=1000)

    heartbeat = json.loads(_row("managed_devices", device)["heartbeat"])
    assert (heartbeat["safety_unsent"], heartbeat["safety_unsent_since_ms"]) == (3, 1000)


def test_an_expired_token_is_refused(ready, api_client):
    token = _token(ready)
    _with_conn(lambda conn: conn.execute("UPDATE enrolment_tokens SET expires_at = '2000-01-01T00:00:00Z'"))

    assert Phone(api_client).enrol(token).status_code == 403


def test_enrolment_must_be_signed_with_the_key_it_sends(ready, api_client):
    token = _token(ready)
    impostor = Phone(api_client)

    response = impostor.enrol(token, signing_public_key=Phone(api_client).signing_public_key())

    assert response.status_code == 401
    assert Phone(api_client).enrol(token).status_code == 201  # a refused signature leaves the token


def test_a_refused_tunnel_key_leaves_the_token(enrolled, api_client):
    _device, other = enrolled
    token = _token(make_device(mac="aa:bb:cc:00:00:02"))
    phone = Phone(api_client)

    refused = phone.enrol(token, tunnel_public_key=other.tunnel.public_key)

    assert refused.status_code == 409
    assert refused.get_json()["error"]["code"] == "managed.key_in_use"
    assert phone.enrol(token).status_code == 201


def test_a_refused_enrolment_keeps_the_phones_tunnel(enrolled, api_client):
    """Enrolled again with another phone's signing key: the box took the new tunnel key, then refused."""
    device, phone = enrolled
    second = make_device(mac="aa:bb:cc:00:00:02")
    other = Phone(api_client)
    assert other.enrol(_token(second)).status_code == 201
    again = Phone(api_client)
    again.key = other.key

    response = again.enrol(_token(device))

    assert response.status_code == 409
    assert _row("tunnel_peers", device)["public_key"] == phone.tunnel.public_key
    assert phone.heartbeat().status_code == 200


def test_a_phase_1_peer_takes_the_phones_key(ready, signed_in, api_client):
    assert signed_in.post(f"/api/v1/devices/{ready}/away").status_code == 201
    address = _row("tunnel_peers", ready)["address"]
    phone = Phone(api_client)

    assert phone.enrol(_token(ready)).status_code == 201

    peer = _row("tunnel_peers", ready)
    assert (peer["address"], peer["public_key"]) == (address, phone.tunnel.public_key)


def test_repeated_failed_enrolments_are_held_off(ready, api_client):
    phone = Phone(api_client)
    for _ in range(managed_api.ENROL_FAILURES):
        assert phone.enrol("wrong").status_code == 403

    response = phone.enrol(_token(ready))

    assert response.status_code == 429
    assert response.get_json()["error"]["code"] == "managed.too_many_tries"


def test_the_api_answers_only_on_the_kids_front(ready, api_client):
    response = Phone(api_client).send("POST", "/enrol", {"token": _token(ready)}, front={KidsFront.HEADER: "admin"})

    assert response.status_code == 404


# ---- signed requests ----

def test_a_heartbeat_is_kept_and_answered_with_the_policy(enrolled):
    device, phone = enrolled

    response = phone.heartbeat(battery_percent=42)

    assert response.status_code == 200, response.get_json()
    policy = response.get_json()["policy"]
    assert len(policy.pop("time")) == 16
    assert len(policy.pop("limits")) == 16
    assert policy == {"version": 1, "remove": False, "apps": "off", "hold": None, "hold_since": None, "app": None,
                      "location": False, "location_lock": False, "locate": None, "debugging_until_ms": None, "bypass_end": False, "single_app_end": None, "messages": False,
                      "safety_scan": False, "safety_off": [], "endpoints": ENDPOINTS, "box": None}
    managed = _row("managed_devices", device)
    assert json.loads(managed["heartbeat"])["battery_percent"] == 42
    assert managed["heartbeat_at"] is not None


def test_a_request_from_another_address_is_refused(enrolled):
    _device, phone = enrolled

    response = phone.send("GET", "/policy", address="10.214.0.9")

    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "managed.unknown_phone"


def test_a_request_signed_by_another_key_is_refused(enrolled, api_client):
    _device, phone = enrolled
    other = Phone(api_client, address=phone.address)

    assert other.send("GET", "/policy").status_code == 401


def test_a_replayed_request_is_refused(enrolled):
    _device, phone = enrolled
    sent_ms = phone.sent_ms + 1

    assert phone.send("GET", "/policy", sent_ms=sent_ms).status_code == 200
    response = phone.send("GET", "/policy", sent_ms=sent_ms)

    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "managed.replayed"


def test_a_request_with_a_clock_far_off_is_refused(enrolled):
    _device, phone = enrolled

    response = phone.send("GET", "/policy", sent_ms=phone.sent_ms + SignedRequest.MAX_SKEW_MS + 60_000)

    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "managed.wrong_clock"
    # The box keeps nothing of it, so the phone gets through as soon as its clock is right again (internal #819).
    assert phone.send("GET", "/policy").status_code == 200


def test_a_wrong_clock_is_told_only_to_the_phone_itself(enrolled, api_client):
    _device, phone = enrolled
    other = Phone(api_client, address=phone.address)

    response = other.send("GET", "/policy", sent_ms=other.sent_ms + SignedRequest.MAX_SKEW_MS + 60_000)

    assert response.get_json()["error"]["code"] == "managed.bad_signature"


def test_the_ca_is_the_one_in_the_code(enrolled, ca_file):
    _device, phone = enrolled

    body = phone.send("GET", "/ca").get_json()

    assert body["sha256"] == ca_file.fingerprint(hashes.SHA256()).hex()
    assert x509.load_pem_x509_certificate(body["pem"].encode()) == ca_file


@pytest.mark.parametrize("key_first", [True, False])
def test_a_phone_never_gets_a_private_key_from_the_certificate_file(enrolled, ca_file, key_first):
    """internal #819: a combined file on disk, whatever its order."""
    _device, phone = enrolled
    path = Path(os.environ["OG_CA_CERT_PATH"])
    certificate = path.read_bytes()
    key = b"-----BEGIN PRIVATE KEY-----\nTm90QVJlYWxLZXk=\n-----END PRIVATE KEY-----\n"
    path.write_bytes(key + certificate if key_first else certificate + key)

    body = phone.send("GET", "/ca").get_json()

    assert body == {"pem": certificate.decode(), "sha256": ca_file.fingerprint(hashes.SHA256()).hex()}


# ---- removing management ----

def test_removing_management_tells_the_phone_then_drops_it(enrolled, signed_in):
    device, phone = enrolled

    assert signed_in.delete(f"/api/v1/devices/{device}/managed").status_code == 200
    policy = phone.send("GET", "/policy").get_json()
    assert len(policy.pop("time")) == 16
    assert len(policy.pop("limits")) == 16
    assert policy == {"version": 1, "remove": True, "apps": "off", "hold": None, "hold_since": None, "app": None,
                      "location": False, "location_lock": False, "locate": None, "debugging_until_ms": None, "bypass_end": False, "single_app_end": None, "messages": False,
                      "safety_scan": False, "safety_off": [], "endpoints": ENDPOINTS, "box": None}
    assert phone.send("POST", "/removed").status_code == 204

    assert _row("managed_devices", device) is None
    assert _row("tunnel_peers", device) is None


def _removal_events() -> list[str]:
    from services.managed_devices import REMOVAL_EVENT_SOURCE

    return _with_conn(lambda conn: [row["message"] for row in conn.execute(
        "SELECT message FROM system_events WHERE source = ? ORDER BY id", (REMOVAL_EVENT_SOURCE,))])


def test_removing_management_goes_into_events_once_asked_and_once_done(enrolled, signed_in):
    device, phone = enrolled

    signed_in.delete(f"/api/v1/devices/{device}/managed")
    signed_in.delete(f"/api/v1/devices/{device}/managed")
    assert _removal_events() == [
        "A parent asked to remove management from Spare phone. The phone does it the next time it checks in.",
    ]

    phone.send("POST", "/removed")
    assert _removal_events()[1:] == [
        "Spare phone removed management: every restriction is lifted. Uninstall the OptiGate app from it.",
    ]


def test_removing_management_from_an_unmanaged_device_is_refused(ready, signed_in):
    response = signed_in.delete(f"/api/v1/devices/{ready}/managed")

    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "managed.not_managed"
    assert _removal_events() == []


def test_a_phone_cant_drop_itself_unasked(enrolled):
    device, phone = enrolled

    assert phone.send("POST", "/removed").status_code == 409
    assert _row("managed_devices", device) is not None


def test_a_removal_on_the_phone_drops_it_and_goes_into_events(enrolled):
    device, phone = enrolled

    response = phone.send("POST", "/removed-on-phone")

    assert response.status_code == 204
    assert _row("managed_devices", device) is None
    assert _row("tunnel_peers", device) is None
    assert _removal_events() == [
        "A parent removed management on Spare phone itself, with the parent code or the recovery code: every "
        "restriction is lifted. Uninstall the OptiGate app from it.",
    ]


def test_only_the_phone_itself_can_say_it_was_removed_on_the_phone(enrolled, api_client):
    device, _phone = enrolled
    stranger = Phone(api_client)

    assert stranger.send("POST", "/removed-on-phone").status_code == 403
    assert _row("managed_devices", device) is not None


def test_phase_1_controls_wait_for_management_to_be_removed(enrolled, signed_in):
    device, _phone = enrolled

    for response in (signed_in.delete(f"/api/v1/devices/{device}/away"),
                     signed_in.post(f"/api/v1/devices/{device}/away/new-qr")):
        assert response.status_code == 409
        assert response.get_json()["error"]["code"] == "away.managed"


# ---- a managed phone isn't cut off by the way (internal #819) ----

def test_a_managed_phones_device_cant_be_deleted(enrolled, signed_in):
    device, phone = enrolled
    other = make_device("aa:bb:cc:dd:ee:07", label="Tablet")

    one = signed_in.delete(f"/api/v1/devices/{device}")
    many = signed_in.post("/api/v1/devices/bulk-delete", json={"ids": [other, device]})

    assert [(r.status_code, r.get_json()["error"]["code"]) for r in (one, many)] == [
        (409, "devices.delete.managed"), (409, "devices.bulk_delete.managed")]
    assert many.get_json()["error"]["params"] == {"names": "Spare phone"}
    assert signed_in.get(f"/api/v1/devices/{other}").status_code == 200  # none of them was deleted
    assert phone.heartbeat().status_code == 200


def test_a_managed_phone_is_never_an_outdated_device(enrolled, signed_in):
    device, phone = enrolled
    long_ago = "2026-01-01T00:00:00Z"

    def seen_long_ago(conn):
        conn.execute(
            "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, source, "
            "active) SELECT id, mac_address, '192.168.1.202', ?, ?, 'snapshot', 0 FROM devices WHERE id = ?",
            (long_ago, long_ago, device))
        db.set_setting(conn, "device_stale_days", "30")

    _with_conn(seen_long_ago)

    assert signed_in.get("/api/v1/settings").get_json()["devices"]["stale_devices"] == []
    assert signed_in.post("/api/v1/devices/cleanup-stale").get_json()["notice"]["code"] == "settings.stale.nothing"
    assert phone.heartbeat().status_code == 200


def test_away_from_home_stays_on_while_phones_are_managed(enrolled, signed_in):
    device, phone = enrolled

    response = signed_in.put("/api/v1/away-from-home/setup", json={**SETUP, "enabled": False})
    assert (response.status_code, response.get_json()["error"]["code"]) == (409, "away.phones_managed")

    signed_in.delete(f"/api/v1/devices/{device}/managed")
    phone.send("POST", "/removed")
    assert signed_in.put("/api/v1/away-from-home/setup", json={**SETUP, "enabled": False}).status_code == 200


def test_a_lost_phone_is_forgotten_and_can_be_set_up_again_or_deleted(enrolled, signed_in):
    device, phone = enrolled

    response = signed_in.post(f"/api/v1/devices/{device}/managed/forget")

    assert response.get_json()["notice"]["code"] == "managed.forgotten"
    assert _row("managed_devices", device) is None and _row("tunnel_peers", device) is None
    assert phone.heartbeat().status_code == 403
    assert _removal_events() == [
        "A parent made OptiGate forget Spare phone. If that phone is still in use, it has no internet until OptiGate "
        "is removed on it with its parent code or recovery code."]
    assert signed_in.post(f"/api/v1/devices/{device}/managed/enrolment").status_code == 201
    assert signed_in.delete(f"/api/v1/devices/{device}").status_code == 200


def test_only_a_managed_phone_can_be_forgotten(ready, signed_in):
    response = signed_in.post(f"/api/v1/devices/{ready}/managed/forget")

    assert (response.status_code, response.get_json()["error"]["code"]) == (404, "managed.not_managed")


# ---- the device page ----

def test_the_device_page_shows_the_last_heartbeat(enrolled, signed_in):
    device, phone = enrolled
    phone.heartbeat(lockdown=False)

    managed = signed_in.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]

    assert managed["app_version"] == "1.0.0"
    assert managed["heartbeat"]["lockdown"] is False
    assert managed["removal_requested_at"] is None


# ---- backups (format 15) ----

def _backup_and_restore(change=None, new_box=False):
    import backup

    def work(conn):
        data = backup.export_config(conn)
        if change:
            change(data)
        if new_box:
            conn.execute("DELETE FROM devices")
        backup.restore_config(conn, data)
        return data

    return _with_conn(work)


def test_backups_carry_managed_phones_without_the_heartbeat(enrolled):
    device, phone = enrolled
    phone.heartbeat()

    data = _backup_and_restore(new_box=True)

    assert set(data["managed_devices"][0]) == {"id", "device_id", "signing_key", "app_version", "last_request_ms",
                                               "recovery_set_at", "enrolled_at", "removal_requested_at"}
    managed = _row("managed_devices", device)
    assert managed["signing_key"] == phone.signing_public_key()
    assert managed["last_request_ms"] == phone.sent_ms
    assert managed["heartbeat"] is None
    assert phone.send("GET", "/policy").status_code == 200


def test_a_request_from_before_the_backup_cant_be_replayed_after_a_restore(enrolled):
    _device, phone = enrolled
    sent_ms = phone.sent_ms + 1
    assert phone.send("GET", "/policy", sent_ms=sent_ms).status_code == 200

    _backup_and_restore()

    assert phone.send("GET", "/policy", sent_ms=sent_ms).status_code == 401


def test_an_older_backup_keeps_this_boxs_managed_phones_by_mac(enrolled):
    device, phone = enrolled

    def as_format_14(data):
        data["format_version"] = 14
        del data["managed_devices"]
        data["devices"][0]["id"] = 41  # the backup's id for the same device differs
        data["tunnel_peers"][0]["device_id"] = 41

    _backup_and_restore(as_format_14)

    assert _row("managed_devices", device) is None
    assert _row("managed_devices", 41)["signing_key"] == phone.signing_public_key()


def test_the_device_page_carries_management_with_the_tunnel(enrolled, signed_in):
    device, _phone = enrolled

    away = signed_in.get(f"/api/v1/devices/{device}").get_json()["away"]

    assert away["peer"] is not None
    assert away["managed"]["protection_alert_open"] is False

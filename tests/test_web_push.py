"""Web Push for alerts on a child's device (internal #265): the endpoint check,
the encryption against RFC 8291 Appendix A, the VAPID token, and the
transport that connects only to the address it checked
(dashboard/services/web_push.py, the internal design notes)."""
from __future__ import annotations

import base64
import socket

import http_ece
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid02

from services.web_push import (PushAnswer, PushCipher, PushEndpoint, PushKeys, PushRefused, PushTransport, VapidKey,
                               WebPush)

FCM = "https://fcm.googleapis.com/fcm/send/abc123:APA91bExample"


def _b64(text: str) -> bytes:
    text = text.replace(" ", "")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _private(text: str) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(_b64(text), "big"), ec.SECP256R1())


# RFC 8291 Appendix A.
RFC_PLAINTEXT = _b64("V2hlbiBJIGdyb3cgdXAsIEkgd2FudCB0byBiZSBhIHdhdGVybWVsb24")
RFC_AS_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
RFC_UA_PUBLIC = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
RFC_UA_PRIVATE = "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"
RFC_SALT = "DGv6ra1nlYgDCS1FRnbzlw"
RFC_AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
RFC_HEADER = ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z 9KsN6nGRTbVYI_c7VJSPQTBtkgcy27ml "
              "mlMoZIIgDll6e3vCYLocInmYWAmS6Tlz AC8wEqKK6PBru3jl7A8")
RFC_CIPHERTEXT = "8pfeW0KbunFT06SuDKoJH9Ql87S1QUrd irN6GcG7sFz1y1sqLgVi1VhjVkHsUoEs bI_0LpXMuGvnzQ"


def _keys() -> PushKeys:
    return PushKeys(RFC_UA_PUBLIC, RFC_AUTH)


class _Response:
    def __init__(self, status: int, headers: dict | None = None) -> None:
        self.status = status
        self._headers = headers or {}

    def read(self, _limit: int) -> bytes:
        return b""

    def getheader(self, name: str):
        return self._headers.get(name)


class _Connections:
    """Stands in for the HTTPS connection and records each one made."""

    def __init__(self, status: int = 201, headers: dict | None = None, error: Exception | None = None) -> None:
        self.made: list[dict] = []
        self._status = status
        self._headers = headers
        self._error = error

    def __call__(self, host: str, address: str, timeout: float):
        record = {"host": host, "address": address, "timeout": timeout}
        self.made.append(record)
        owner = self

        class _Connection:
            def request(self, method, target, body, headers):
                if owner._error is not None:
                    raise owner._error
                record.update(method=method, target=target, body=body, headers=headers)

            def getresponse(self):
                return _Response(owner._status, owner._headers)

            def close(self):
                record["closed"] = True

        return _Connection()


def _resolver(*addresses: str):
    def resolve(host, port, type):
        family = {4: socket.AF_INET, 6: socket.AF_INET6}
        return [(family[6 if ":" in a else 4], socket.SOCK_STREAM, 6, "", (a, port)) for a in addresses]

    return resolve


def test_encryption_matches_the_rfc_8291_appendix_a_example():
    cipher = PushCipher(sender_key=_private(RFC_AS_PRIVATE), salt=_b64(RFC_SALT))

    assert cipher.encrypt(RFC_PLAINTEXT, _keys()) == _b64(RFC_HEADER) + _b64(RFC_CIPHERTEXT)


def test_a_message_with_a_fresh_key_and_salt_opens_with_the_browsers_private_key():
    body = PushCipher().encrypt(b'{"title": "x"}', _keys())

    opened = http_ece.decrypt(body, private_key=_private(RFC_UA_PRIVATE), auth_secret=_b64(RFC_AUTH),
                              version="aes128gcm")

    assert opened == b'{"title": "x"}'


def test_two_messages_never_share_a_salt_or_sender_key():
    first, second = (PushCipher().encrypt(b"same", _keys()) for _ in range(2))

    assert first[:16] != second[:16]
    assert first[21:86] != second[21:86]


def test_the_vapid_token_verifies_with_the_public_key_and_names_the_push_service():
    key = VapidKey.generate()
    authorization = key.authorization(PushEndpoint(FCM), "https://optigate.home", now=1_000_000)

    assert Vapid02.verify(authorization)
    assert f"k={key.public_key()}" in authorization
    token = authorization.split("t=")[1].split(",")[0]
    claims = base64.urlsafe_b64decode(token.split(".")[1] + "==")
    assert b'"aud":"https://fcm.googleapis.com"' in claims.replace(b" ", b"")
    assert b'"exp":1043200' in claims.replace(b" ", b"")


def test_a_stored_vapid_key_comes_back_as_the_same_key():
    key = VapidKey.generate()

    assert VapidKey.from_stored(key.stored()).public_key() == key.public_key()


@pytest.mark.parametrize("url", [
    FCM,
    "https://updates.push.services.mozilla.com/wpush/v2/gAAAA",
    "https://web.push.apple.com/QGuQyavXutnMH",
    "https://wns2-by3p.notify.windows.com/w/?token=BQYAAAB",
])
def test_an_https_address_on_a_known_push_service_is_accepted(url):
    assert PushEndpoint(url).url == url


@pytest.mark.parametrize("url", [
    "http://fcm.googleapis.com/fcm/send/x",
    "https://192.168.1.200/push",
    "https://10.0.0.1/push",
    "https://[::1]/push",
    "https://optigate.home/kids",
    "https://fcm.googleapis.com:8443/fcm/send/x",
    "https://fcm.googleapis.com:443/fcm/send/x",
    "https://user:pw@fcm.googleapis.com/fcm/send/x",
    "https://user@fcm.googleapis.com/fcm/send/x",
    "https://fcm.googleapis.com.evil.example/x",
    "https://evilnotify.windows.com/x",
    "https://notify.windows.com/x",
    "https://FCM.googleapis.com/fcm/send/x",
    "https://fcm.googleapis.com./fcm/send/x",
    "https://fcm.googleapis.com/fcm/send/x#frag",
    "https://fcm.googleapis.com/fcm/send/x\r\nHost: 192.168.1.200",
    "https://fcm.googleapis.com/fcm send",
    "https://fcm.googleapis.com/" + "a" * 1000,
    "",
    "fcm.googleapis.com/fcm/send/x",
])
def test_anything_else_is_refused_as_an_endpoint(url):
    with pytest.raises(PushRefused):
        PushEndpoint(url)


def test_an_endpoint_that_is_not_text_is_refused():
    with pytest.raises(PushRefused):
        PushEndpoint(None)  # type: ignore[arg-type]


@pytest.mark.parametrize("p256dh, auth", [
    ("not-a-point", RFC_AUTH),
    (RFC_UA_PUBLIC[:-4], RFC_AUTH),
    (RFC_UA_PUBLIC, "c2hvcnQ"),
    (RFC_UA_PUBLIC, ""),
    ("", RFC_AUTH),
    (RFC_UA_PUBLIC, "!!!!"),
    (RFC_UA_PUBLIC * 3, RFC_AUTH),
])
def test_keys_that_are_not_a_p256_point_and_a_16_byte_secret_are_refused(p256dh, auth):
    with pytest.raises(PushRefused):
        PushKeys(p256dh, auth)


def test_the_connection_goes_to_the_address_that_was_checked_with_the_push_services_name_for_tls():
    connections = _Connections()
    transport = PushTransport(resolve=_resolver("142.250.80.10"), connection=connections)

    answer = transport.post(PushEndpoint(FCM), {"TTL": "60"}, b"body")

    assert answer.delivered
    assert connections.made == [{
        "host": "fcm.googleapis.com", "address": "142.250.80.10", "timeout": PushTransport.TIMEOUT_SECONDS,
        "method": "POST", "target": "/fcm/send/abc123:APA91bExample", "body": b"body", "headers": {"TTL": "60"},
        "closed": True,
    }]


@pytest.mark.parametrize("addresses", [
    ("192.168.1.200",),
    ("127.0.0.1",),
    ("169.254.169.254",),
    ("10.1.2.3",),
    ("100.64.0.1",),
    ("::1",),
    ("fd00::1",),
    ("142.250.80.10", "192.168.1.200"),
    (),
])
def test_a_known_name_that_resolves_to_a_private_address_is_refused_without_connecting(addresses):
    connections = _Connections()
    transport = PushTransport(resolve=_resolver(*addresses), connection=connections)

    with pytest.raises(PushRefused):
        transport.post(PushEndpoint(FCM), {}, b"body")

    assert connections.made == []


def test_a_name_that_does_not_resolve_is_refused():
    def fails(host, port, type):
        raise socket.gaierror("no such name")

    with pytest.raises(PushRefused):
        PushTransport(resolve=fails, connection=_Connections()).post(PushEndpoint(FCM), {}, b"body")


def test_ipv4_is_preferred_when_the_name_has_both():
    transport = PushTransport(resolve=_resolver("2607:f8b0:4004:c1b::5f", "142.250.80.10"))

    assert transport.public_address(PushEndpoint(FCM)) == "142.250.80.10"


def test_a_redirect_is_not_followed():
    connections = _Connections(status=301, headers={"Location": "https://192.168.1.200/"})

    answer = PushTransport(resolve=_resolver("142.250.80.10"), connection=connections).post(
        PushEndpoint(FCM), {}, b"body")

    assert len(connections.made) == 1
    assert not answer.delivered and not answer.gone and not answer.busy


def test_no_connection_is_an_answer_with_no_status():
    connections = _Connections(error=ConnectionRefusedError())

    answer = PushTransport(resolve=_resolver("142.250.80.10"), connection=connections).post(
        PushEndpoint(FCM), {}, b"body")

    assert answer == PushAnswer(None)
    assert connections.made[0]["closed"]


@pytest.mark.parametrize("status, headers, expected", [
    (201, {}, ("delivered", None)),
    (202, {}, ("delivered", None)),
    (404, {}, ("gone", None)),
    (410, {}, ("gone", None)),
    (429, {"Retry-After": "120"}, ("busy", 120)),
    (503, {"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}, ("busy", None)),
    (400, {}, ("failed", None)),
])
def test_the_push_services_answer_is_read(status, headers, expected):
    answer = PushTransport(resolve=_resolver("142.250.80.10"), connection=_Connections(status, headers)).post(
        PushEndpoint(FCM), {}, b"body")
    kind = "delivered" if answer.delivered else "gone" if answer.gone else "busy" if answer.busy else "failed"

    assert (kind, answer.retry_after) == expected


def test_a_send_is_encrypted_signed_and_short_lived():
    connections = _Connections()
    key = VapidKey.generate()
    push = WebPush(key, "https://optigate.home",
                   transport=PushTransport(resolve=_resolver("142.250.80.10"), connection=connections))

    assert push.send(PushEndpoint(FCM), _keys(), b'{"title": "x"}').delivered

    sent = connections.made[0]
    assert sent["headers"]["Content-Encoding"] == "aes128gcm"
    assert sent["headers"]["TTL"] == "3600"
    assert sent["headers"]["Topic"] == "optigate-alert"
    assert Vapid02.verify(sent["headers"]["Authorization"])
    assert b"title" not in sent["body"]
    assert http_ece.decrypt(sent["body"], private_key=_private(RFC_UA_PRIVATE), auth_secret=_b64(RFC_AUTH),
                            version="aes128gcm") == b'{"title": "x"}'

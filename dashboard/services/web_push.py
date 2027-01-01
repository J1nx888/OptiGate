"""Web Push for alerts on a child's device (internal #265, the internal design notes).

The encryption (RFC 8291, `http_ece`) and the VAPID signature (RFC 8292,
`py_vapid`) come from the web-push-libs libraries. What is written here
is the part that decides where the box connects: the push service's URL
is posted by a device, so it is checked when stored and again before
every send, and the connection goes to the very address that was checked.
"""
from __future__ import annotations

import base64
import http.client
import ipaddress
import socket
import ssl
import string
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import http_ece
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid02

import plain_number


class PushRefused(Exception):
    """A subscription the box will not store or send to."""


def _b64url_decode(text: str) -> bytes:
    padded = text + "=" * (-len(text) % 4)

    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


class PushEndpoint:
    """A push service URL a browser handed out, on one of the known push
    services and nothing else."""

    HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com")
    HOST_SUFFIXES = (".notify.windows.com",)
    PORT = 443
    MAX_LENGTH = 1000
    CHARACTERS = frozenset(string.ascii_letters + string.digits + "-._~:/?[]@!$&'()*+,;=%")

    def __init__(self, url: str) -> None:
        if not isinstance(url, str) or not 0 < len(url) <= self.MAX_LENGTH or not set(url) <= self.CHARACTERS:
            raise PushRefused("not a push service address")

        try:
            parts = urlsplit(url)
            host = parts.hostname
        except ValueError as exc:
            raise PushRefused("not a push service address") from exc

        # A netloc that is exactly the host name has no user name, password or port.
        if parts.scheme != "https" or host is None or parts.netloc != host or parts.fragment:
            raise PushRefused("not a push service address")

        if host not in self.HOSTS and not host.endswith(self.HOST_SUFFIXES):
            raise PushRefused("not a known push service")

        if not parts.path.startswith("/"):
            raise PushRefused("not a push service address")

        self._url = url
        self._host = host
        self._target = parts.path + (f"?{parts.query}" if parts.query else "")

    @property
    def url(self) -> str:
        return self._url

    @property
    def host(self) -> str:
        return self._host

    @property
    def origin(self) -> str:
        return f"https://{self._host}"

    @property
    def target(self) -> str:
        return self._target


class PushKeys:
    """The browser's half of a subscription: its P-256 public key and the
    16-byte authentication secret."""

    AUTH_BYTES = 16
    MAX_TEXT = 200

    def __init__(self, p256dh: str, auth: str) -> None:
        if not all(isinstance(text, str) and 0 < len(text) <= self.MAX_TEXT for text in (p256dh, auth)):
            raise PushRefused("not a browser's push keys")

        try:
            self._public_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _b64url_decode(p256dh))
            self._auth = _b64url_decode(auth)
        except ValueError as exc:
            raise PushRefused("not a browser's push keys") from exc

        if len(self._auth) != self.AUTH_BYTES:
            raise PushRefused("not a browser's push keys")

        self._p256dh = p256dh
        self._auth_text = auth

    @property
    def p256dh(self) -> str:
        return self._p256dh

    @property
    def auth(self) -> str:
        return self._auth_text

    @property
    def public_key(self) -> ec.EllipticCurvePublicKey:
        return self._public_key

    @property
    def auth_secret(self) -> bytes:
        return self._auth


class VapidKey:
    """The box's own signing key (RFC 8292). The private half is a stored
    secret; the public half is what a browser subscribes with."""

    PRIVATE_BYTES = 32
    LIFETIME_SECONDS = 12 * 60 * 60

    def __init__(self, private_key: ec.EllipticCurvePrivateKey) -> None:
        if not isinstance(private_key.curve, ec.SECP256R1):
            raise ValueError("a VAPID key is a P-256 key")

        self._key = private_key

    @classmethod
    def generate(cls) -> "VapidKey":
        return cls(ec.generate_private_key(ec.SECP256R1()))

    @classmethod
    def from_stored(cls, text: str) -> "VapidKey":
        value = int.from_bytes(_b64url_decode(text), "big")

        return cls(ec.derive_private_key(value, ec.SECP256R1()))

    def stored(self) -> str:
        value = self._key.private_numbers().private_value

        return _b64url_encode(value.to_bytes(self.PRIVATE_BYTES, "big"))

    def public_key(self) -> str:
        return _b64url_encode(self._key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))

    def authorization(self, endpoint: PushEndpoint, subject: str, now: float | None = None) -> str:
        claims = {
            "aud": endpoint.origin,
            "sub": subject,
            "exp": int(now if now is not None else time.time()) + self.LIFETIME_SECONDS,
        }

        return Vapid02(self._key).sign(claims)["Authorization"]


class PushCipher:
    """Encrypts one message for one browser (RFC 8291, aes128gcm). A fresh
    sender key and salt for every message, unless a test supplies them."""

    RECORD_SIZE = 4096
    SALT_BYTES = 16

    def __init__(self, sender_key: ec.EllipticCurvePrivateKey | None = None, salt: bytes | None = None) -> None:
        self._sender_key = sender_key
        self._salt = salt

    def encrypt(self, plaintext: bytes, keys: PushKeys) -> bytes:
        return http_ece.encrypt(
            plaintext,
            salt=self._salt,
            private_key=self._sender_key or ec.generate_private_key(ec.SECP256R1()),
            dh=keys.public_key,
            auth_secret=keys.auth_secret,
            rs=self.RECORD_SIZE,
            version="aes128gcm",
        )


@dataclass(frozen=True)
class PushAnswer:
    """What the push service said; `status` None means no answer at all."""

    status: int | None
    retry_after: int | None = None

    CREATED = 201
    ACCEPTED = 202
    NOT_FOUND = 404
    GONE = 410
    TOO_MANY = 429
    SERVER_ERRORS = range(500, 600)

    @property
    def delivered(self) -> bool:
        return self.status in (self.CREATED, self.ACCEPTED)

    @property
    def gone(self) -> bool:
        return self.status in (self.NOT_FOUND, self.GONE)

    @property
    def busy(self) -> bool:
        return self.status == self.TOO_MANY or (self.status is not None and self.status in self.SERVER_ERRORS)


class _CheckedAddressConnection(http.client.HTTPSConnection):
    """HTTPS to `host`, connected to an address checked beforehand rather
    than to whatever the name resolves to at connect time."""

    def __init__(self, host: str, address: str, timeout: float) -> None:
        super().__init__(host, PushEndpoint.PORT, timeout=timeout)
        self._address = address
        self._tls = ssl.create_default_context()

    def connect(self) -> None:
        raw = socket.create_connection((self._address, self.port), self.timeout)
        self.sock = self._tls.wrap_socket(raw, server_hostname=self.host)


class PushTransport:
    """Posts one message: public addresses only, no redirects (http.client
    never follows them), a short timeout and a short read."""

    TIMEOUT_SECONDS = 10
    MAX_READ = 4096

    def __init__(self, resolve=socket.getaddrinfo, connection=_CheckedAddressConnection) -> None:
        self._resolve = resolve
        self._connection = connection

    def public_address(self, endpoint: PushEndpoint) -> str:
        try:
            found = self._resolve(endpoint.host, endpoint.PORT, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise PushRefused("the push service's name does not resolve") from exc

        addresses = [ipaddress.ip_address(entry[4][0]) for entry in found]

        if not addresses or not all(address.is_global for address in addresses):
            raise PushRefused("the push service's name resolves to a private address")

        return str(sorted(addresses, key=lambda address: address.version)[0])

    def post(self, endpoint: PushEndpoint, headers: dict[str, str], body: bytes) -> PushAnswer:
        address = self.public_address(endpoint)
        connection = self._connection(endpoint.host, address, self.TIMEOUT_SECONDS)

        try:
            connection.request("POST", endpoint.target, body=body, headers=headers)
            response = connection.getresponse()
            response.read(self.MAX_READ)

            return PushAnswer(response.status, self._retry_after(response.getheader("Retry-After")))
        except (OSError, http.client.HTTPException):
            return PushAnswer(None)
        finally:
            connection.close()

    @staticmethod
    def _retry_after(value: str | None) -> int | None:
        return plain_number.parse(value)


class WebPush:
    """Sends one encrypted, signed message to one subscription."""

    TTL_SECONDS = 60 * 60
    TOPIC = "optigate-alert"
    URGENCY = "normal"

    def __init__(self, key: VapidKey, subject: str, transport: PushTransport | None = None,
                 cipher: PushCipher | None = None) -> None:
        self._key = key
        self._subject = subject
        self._transport = transport or PushTransport()
        self._cipher = cipher or PushCipher()

    def send(self, endpoint: PushEndpoint, keys: PushKeys, plaintext: bytes) -> PushAnswer:
        body = self._cipher.encrypt(plaintext, keys)
        headers = {
            "Authorization": self._key.authorization(endpoint, self._subject),
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(self.TTL_SECONDS),
            "Topic": self.TOPIC,
            "Urgency": self.URGENCY,
        }

        return self._transport.post(endpoint, headers, body)

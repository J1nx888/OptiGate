"""Phones the OptiGate app manages as device owner (internal #214 Phase 2,
the internal design notes, "The box side").

A managed phone is a tunnel peer with more attached: the app's signing
key, its last heartbeat, and whether a parent asked to remove management.
The phone makes its tunnel and signing keys itself and sends only the
public keys, with a one-time token a parent shows on the device's page as
a QR code. After that every request comes from the phone's own tunnel
address and is signed with its key (SignedRequest).
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import secrets
import sqlite3
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone

import db
import plain_number
import system_events
from services.app_updates import AppUpdateEvents, RefusedUpdate
from services.device_label import DeviceLabel
import tunnel
from stored_secrets import StoredSecretError
from ca_download import CaDownload
from optigate_rewrite import parse_block_page_ip
from phone_protection import protection
from services.parent_code import ParentSecret
from services.phone_bypass import PhoneBypass
from services.phone_check_in import CHECK_IN_ASKS, PhoneCheckIn
from services.phone_single_app import PhoneSingleApp
from services.phone_debugging import PhoneDebugging
from services.phone_safety import ModelReport, PhoneSafety, ReadReport
from services.safety_categories import SafetyCategories
from services.safety_checker import SafetyChecker
from services.safety_search_push import SafetySearchPush
from services.phone_location import PhoneLocation
from services.qr_code import QrCode
from services.result import Notice, ServiceError
from services.screen_time_off import ScreenTimeOff
from services.timefmt import household_tz, moment_label
from services.tunnel_config import box_public_key

# The policy the app applies: slice 1's lock policy. Raised when a parent
# can change what is restricted, so the app knows to fetch it again.
POLICY_VERSION = 1

_ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

# Events' source for a phone coming under management (internal #819).
ENROLMENT_EVENT_SOURCE = "managed-enrolment"
# Events' source for a phone leaving management (internal #487).
REMOVAL_EVENT_SOURCE = "managed-removal"
# A phone's failed check-ins, told by the first that got through (internal #513).
MISSED_EVENT_SOURCE = "managed-checkins"
# One failed check-in is ordinary (a network handover); two in a row are a gap.
MIN_MISSED_LOGGED = 2


def _refused(exc: tunnel.TunnelError) -> ServiceError:
    return ServiceError(f"managed.{exc.code}", str(exc), status=409)


class DeviceKey:
    """The app's signing public key: ECDSA P-256, as SubjectPublicKeyInfo
    DER in base64, the form the Android Keystore exports."""

    MAX_LENGTH = 256
    CURVE = "secp256r1"

    def __init__(self, encoded: str) -> None:
        from cryptography.exceptions import UnsupportedAlgorithm
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.serialization import load_der_public_key

        text = (encoded or "").strip()
        try:
            key = load_der_public_key(base64.b64decode(text, validate=True)) if len(text) <= self.MAX_LENGTH else None
        except (binascii.Error, ValueError, UnsupportedAlgorithm):
            key = None

        if not isinstance(key, ec.EllipticCurvePublicKey) or key.curve.name != self.CURVE:
            raise ServiceError("managed.bad_signing_key", "That isn't a valid signing key.", field="signing_public_key")

        self._key = key
        self._encoded = text

    @property
    def encoded(self) -> str:
        return self._encoded

    def verifies(self, signature: str, message: bytes) -> bool:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec

        try:
            self._key.verify(base64.b64decode(signature or "", validate=True), message, ec.ECDSA(hashes.SHA256()))
        except (InvalidSignature, binascii.Error, ValueError):
            return False

        return True


class SignedRequest:
    """One request as the phone signs it: the method, the path, the phone's
    clock in milliseconds and the body's SHA-256 in hex, one per line."""

    TIME_HEADER = "X-OptiGate-Time"
    SIGNATURE_HEADER = "X-OptiGate-Signature"
    MAX_SKEW_MS = 5 * 60 * 1000

    def __init__(self, method: str, path: str, sent_ms: str | None, signature: str | None, body: bytes,
                 now_ms: int | None = None) -> None:
        self._method = method
        self._path = path
        self._sent_ms = plain_number.parse(sent_ms)
        self._signature = signature or ""
        self._body = body
        self._now_ms = int(time.time() * 1000) if now_ms is None else now_ms

    @property
    def sent_ms(self) -> int:
        return self._sent_ms or 0

    def fresh(self) -> bool:
        return self._sent_ms is not None and abs(self._now_ms - self._sent_ms) <= self.MAX_SKEW_MS

    def message(self) -> bytes:
        lines = [self._method, self._path, str(self._sent_ms), hashlib.sha256(self._body).hexdigest()]
        return "\n".join(lines).encode("utf-8")

    def check(self, key: DeviceKey) -> None:
        """Refuses it unless `key` signed it, at a time close to the box's. A clock that is wrong is told
        apart, and only to the phone itself (internal #819)."""
        if self._sent_ms is None or not key.verifies(self._signature, self.message()):
            raise ServiceError("managed.bad_signature", "This request isn't signed.", status=401)
        if not self.fresh():
            raise ServiceError("managed.wrong_clock",
                               "The phone's clock and the box's clock are more than 5 minutes apart.", status=401)


@dataclass(frozen=True)
class Heartbeat:
    """What the app reports every few minutes."""

    always_on: bool
    lockdown: bool
    policy_version: int
    app_version: str
    battery_percent: int
    battery_unrestricted: bool
    phone_time_ms: int
    uptime_seconds: int
    # Off battery optimization, so deep sleep doesn't hold back reports
    # (internal #446); None from an app before it said.
    doze_exempt: bool | None = None
    # The reports that didn't reach the box since the last that did: how
    # many, when the first failed (the phone's clock) and why the last did
    # (internal #513). None while every report gets through.
    missed_count: int | None = None
    missed_since_ms: int | None = None
    missed_reason: str | None = None
    # What the phone says about its location while sharing is on (GH
    # #532, services/phone_location.STATES); None while it's off. The
    # position itself goes to managed_locations, never here: the device
    # page shows the heartbeat without an Events entry.
    location_state: str | None = None
    # Whether USB debugging is open on the phone right now (internal #549); None
    # from an app before it.
    debugging: bool | None = None
    # How safety scanning stands on the phone (internal #534,
    # services/phone_safety.STATES) and, while degraded, why
    # (phone_safety.REASONS); None from an app before it.
    safety_state: str | None = None
    safety_reasons: tuple[str, ...] | None = None
    # Photos and videos the phone found since scanning was turned on and
    # hasn't checked yet, when it found the oldest of them (the phone's
    # epoch ms), and how many were deleted before they could be checked.
    # Counts only; None before the phone's first unlock, or from an app
    # before slice 2b.
    safety_waiting: int | None = None
    safety_oldest_found_ms: int | None = None
    safety_vanished: int | None = None
    # How many photos the phone checked since scanning was turned on (slice
    # 2d): a count only, never what a check decided; None from an app before it.
    safety_checked: int | None = None
    # The 60-day setup scan (slice 3e): how many photos it set out to
    # check, how many are left, and why it waits (phone_safety.SETUP_WAITING),
    # None while it runs or is done. Counts only; None from an app before it.
    safety_setup_total: int | None = None
    safety_setup_left: int | None = None
    safety_setup_waiting: str | None = None
    # Each model's state (phone_safety.MODEL_STATES); None from an app
    # before slice 2c, or while scanning is off.
    safety_models: tuple[ModelReport, ...] | None = None
    # What each reader of texts and searches read since scanning was
    # turned on (internal #535, design note 11.3): counts and times only; None
    # from an app before it, or while scanning is off.
    safety_reads: tuple[ReadReport, ...] | None = None
    # Safety alerts the phone holds that the box hasn't taken, and when it
    # made the oldest (the phone's epoch ms, None without any; internal #819);
    # both None from an app before it.
    safety_unsent: int | None = None
    safety_unsent_since_ms: int | None = None
    # The app update the phone couldn't take and why (internal #599,
    # services/app_updates.py), both or neither, until it took one or none
    # is offered; and the largest it can take now, None from an app before it.
    update_refused_version: str | None = None
    update_refused_reason: str | None = None
    update_max_bytes: int | None = None
    # When the emergency bypass that is on started (services/phone_bypass.py,
    # the phone's clock): lockdown is off because a parent turned it off, and
    # the protection alert leaves it alone. None while none is on, or from an
    # app before it.
    bypass_since_ms: int | None = None
    # The phone's IPv4 address on the Wi-Fi it is on: how the box knows it
    # at home on a randomized MAC (controller/unintercepted_phones.py). None
    # off Wi-Fi, or from an app before it.
    wifi_address: str | None = None

    def refused_update(self) -> RefusedUpdate | None:
        if self.update_refused_version is None or self.update_refused_reason is None:
            return None
        return RefusedUpdate(self.update_refused_version, self.update_refused_reason)

    def protected(self) -> bool:
        return self.always_on and self.lockdown

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)


@dataclass(frozen=True)
class ManagedPhone:
    """The phone behind one accepted request."""

    id: int
    device_id: int
    removal_requested: bool
    # A parent's pause or lock and when it began, or None (services/phone_hold.py).
    hold: str | None = None
    hold_since: str | None = None

    def policy(self) -> dict:
        return {"version": POLICY_VERSION, "remove": self.removal_requested, "hold": self.hold,
                "hold_since": self.hold_since}


class EnrolmentTokens:
    """One-time tokens. Only a hash is kept, and a new token replaces the
    device's older one."""

    LIFETIME = timedelta(minutes=15)
    TOKEN_BYTES = 32

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def issue(self, device_id: int) -> tuple[str, str]:
        """A new token for `device_id` and when it expires."""
        token = secrets.token_urlsafe(self.TOKEN_BYTES)
        expires_at = (datetime.now(timezone.utc) + self.LIFETIME).strftime(_ISO_FORMAT)

        with db.transaction(self._conn):
            self._conn.execute(
                "INSERT INTO enrolment_tokens (device_id, token_hash, expires_at) VALUES (?, ?, ?) "
                "ON CONFLICT(device_id) DO UPDATE SET token_hash = excluded.token_hash, expires_at = excluded.expires_at",
                (device_id, self._hash(token), expires_at),
            )

        return token, expires_at

    def consume(self, token: str) -> int | None:
        """The device a live token was issued for, used up; None for an
        unknown or expired token. Inside the caller's transaction, so a
        refused enrolment gives the token back (internal #817)."""
        row = self._conn.execute(
            "DELETE FROM enrolment_tokens WHERE token_hash = ? RETURNING device_id, expires_at",
            (self._hash(token),),
        ).fetchone()

        if row is None or row["expires_at"] <= db.now_iso():
            return None

        return row["device_id"]

    @staticmethod
    def _hash(token: str) -> str:
        """A fast hash is enough: the token is random and lives 15 minutes."""
        return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


class BoxCertificate:
    """The box's CA certificate, which the app installs and pins."""

    def __init__(self, download: CaDownload | None = None) -> None:
        self._download = download or CaDownload()

    def pem(self) -> str:
        body = self._download.body()
        if body is None:
            raise ServiceError("managed.no_ca", "The CA certificate hasn't been generated yet.", status=503)

        return body.decode("ascii")

    def sha256(self) -> str:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes

        return x509.load_pem_x509_certificate(self.pem().encode("ascii")).fingerprint(hashes.SHA256()).hex()


@dataclass(frozen=True)
class EnrolmentCode:
    """What the app reads from the QR code: where the box is, the CA it must
    see there, and the token. The phone is at home when it enrols, so it
    reaches the box's home address directly, sending the box's own name."""

    host: str
    address: str
    ca_sha256: str
    token: str

    VERSION = 1

    def text(self) -> str:
        return json.dumps({"v": self.VERSION, "host": self.host, "address": self.address, "ca": self.ca_sha256,
                           "token": self.token}, separators=(",", ":"))

    def qr_data_uri(self) -> str:
        return QrCode(self.text()).data_uri()


class Enrolment:
    """A parent's side of enrolment: the QR code for one device."""

    def __init__(self, conn: sqlite3.Connection, certificate: BoxCertificate | None = None,
                 dashboard_url: str | None = None) -> None:
        self._conn = conn
        self._certificate = certificate or BoxCertificate()
        self._dashboard_url = os.environ.get("DASHBOARD_URL", "") if dashboard_url is None else dashboard_url

    def issue(self, device_id: int, *, replace: bool = False) -> dict:
        """`replace`: a parent agreed that the phone the device stands for now is cut off once the code is
        used (internal #819)."""
        if not replace and ManagedDevices(self._conn).manages(device_id):
            raise ServiceError("managed.replaces_phone",
                               "The OptiGate app already manages this phone. Setting it up again cuts off the "
                               "phone it manages now.", status=409)
        ManagedDevices.check_ready(self._conn)
        address = parse_block_page_ip(self._dashboard_url)
        if not address:
            raise ServiceError("managed.no_home_address",
                               "The box's home address isn't known: DASHBOARD_URL must name it.", status=409)

        ca_sha256 = self._certificate.sha256()
        token, expires_at = EnrolmentTokens(self._conn).issue(device_id)
        code = EnrolmentCode(host=db.optigate_hostname(self._conn), address=address, ca_sha256=ca_sha256, token=token)

        return {"qr": code.qr_data_uri(), "expires_at": expires_at}


class ManagedDevices:
    """The managed_devices rows: enrolment, what each phone reports, and
    removing management."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    @staticmethod
    def check_ready(conn: sqlite3.Connection) -> None:
        if not tunnel.enabled(conn):
            raise ServiceError("managed.off", "Turn on Away from home under Integrations first.", status=409)
        if not tunnel.endpoint(conn):
            raise ServiceError("managed.no_endpoint",
                               "Set the public address phones use under Integrations > Away from home first.",
                               status=409)
        box_public_key(conn)

    def manages_any(self) -> bool:
        return self._conn.execute("SELECT EXISTS (SELECT 1 FROM managed_devices)").fetchone()[0] == 1

    def manages(self, device_id: int) -> bool:
        return self._conn.execute("SELECT 1 FROM managed_devices WHERE device_id = ?", (device_id,)).fetchone() is not None

    def enrol(self, token: str, tunnel_key: str, signing_key: DeviceKey, app_version: str, recovery_set: bool,
              signed: SignedRequest) -> dict:
        """Signed with the new signing key, which proves the phone holds it.
        The device's tunnel peer takes the phone's key (a new peer, or a new
        key for one from Phase 1 or an earlier enrolment), then the phone
        is managed: all of it or, when anything is refused, none, so the
        parent can scan the same code again. Returns what the app needs to
        bring its tunnel up."""
        signed.check(signing_key)
        self.check_ready(self._conn)

        parent_secret = ParentSecret.random()
        with db.transaction(self._conn):
            device_id = EnrolmentTokens(self._conn).consume(token)
            if device_id is None:
                raise ServiceError("managed.bad_token", "That enrolment code is wrong or has expired.", status=403)

            try:
                sealed_secret = ParentSecret(self._conn, device_id).sealed(parent_secret)
            except StoredSecretError:
                raise ServiceError("managed.no_secrets_key",
                                   "The box can't encrypt the phone's parent code: its stored-secrets key is missing.",
                                   status=503) from None

            again = self.manages(device_id)
            try:
                address = tunnel.take_key(self._conn, device_id, tunnel_key)
            except tunnel.TunnelError as exc:
                raise _refused(exc) from None

            self._manage(device_id, signing_key, app_version, recovery_set, signed.sent_ms, sealed_secret)
            self._log_enrolled(device_id, again)

        network = tunnel.configured_range(self._conn)
        return {
            "address": address,
            "resolver": str(tunnel.box_address(network)),
            "box_public_key": box_public_key(self._conn),
            "endpoint": tunnel.endpoint(self._conn),
            "mtu": tunnel.PEER_MTU,
            "keepalive_seconds": tunnel.PEER_KEEPALIVE_SECONDS,
            "policy": {"version": POLICY_VERSION, "remove": False, "hold": None, "hold_since": None,
                       "location": False, "location_lock": False, "locate": None,
                       "debugging_until_ms": None, "messages": False, "safety_scan": False, "safety_off": []},
            # Over the enrolment's pinned TLS, signed by the phone's new key.
            "parent_secret": base64.b64encode(parent_secret).decode("ascii"),
        }

    def _manage(self, device_id: int, signing_key: DeviceKey, app_version: str, recovery_set: bool, enrolled_ms: int,
                sealed_secret: str) -> None:
        """The phone's managed_devices row, new or started again. Inside enrol()'s transaction."""
        now = db.now_iso()
        try:
            self._conn.execute(
                "INSERT INTO managed_devices (device_id, signing_key, app_version, last_request_ms, recovery_set_at, "
                "enrolled_at, parent_secret) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(device_id) DO UPDATE SET "
                "signing_key = excluded.signing_key, app_version = excluded.app_version, "
                "last_request_ms = excluded.last_request_ms, recovery_set_at = excluded.recovery_set_at, "
                "enrolled_at = excluded.enrolled_at, parent_secret = excluded.parent_secret, "
                "heartbeat = NULL, heartbeat_at = NULL, removal_requested_at = NULL, hold = NULL, hold_at = NULL, "
                "location_sharing = 0, location_unlocked = 0, locate_requested_ms = NULL, last_wait_ms = 0, "
                "debugging_until = NULL, safety_scan = 0, safety_changed_ms = NULL, "
                "safety_alerted_at = NULL, safety_acknowledged_at = NULL, safety_push_searches = 0, "
                "checkins_alerted_at = NULL",
                (device_id, signing_key.encoded, app_version, enrolled_ms, now if recovery_set else None, now,
                 sealed_secret),
            )
        except sqlite3.IntegrityError:
            raise ServiceError("managed.key_in_use", "That signing key belongs to another phone.", status=409) from None

        managed_id = self._conn.execute(
            "SELECT id FROM managed_devices WHERE device_id = ?", (device_id,),
        ).fetchone()["id"]
        self._start_over(managed_id, enrolled_ms)

    def _log_enrolled(self, device_id: int, again: bool) -> None:
        label = self._label(device_id)
        message = f"{label} was set up with the OptiGate app, which manages it from now on."
        if again:
            message = (f"{label} was set up with the OptiGate app again. The phone it managed as {label} until now "
                       "is cut off: if that was another phone, it has no internet until OptiGate is removed on it "
                       "with its parent code or recovery code.")
        system_events.log_event(self._conn, ENROLMENT_EVENT_SOURCE, "info", message)

    def _start_over(self, managed_id: int, enrolled_ms: int) -> None:
        """A phone enrolled again starts with every safety category pushing, sharing off and no positions, and
        neither a bypass nor single-app mode on, and no Check in now waiting. Inside enrol()'s transaction."""
        self._conn.execute("DELETE FROM managed_safety_categories WHERE managed_device_id = ?", (managed_id,))
        self._conn.execute("DELETE FROM managed_locations WHERE managed_device_id = ?", (managed_id,))
        PhoneBypass(self._conn).phone_enrolled_again(managed_id, enrolled_ms)
        PhoneSingleApp(self._conn).phone_enrolled_again(managed_id, enrolled_ms)
        CHECK_IN_ASKS.forget(managed_id)

    def authenticate(self, client_address: str, signed: SignedRequest) -> ManagedPhone:
        """The phone a request came from: its source is the phone's own
        tunnel address (anti-spoofing drops a tunnel address arriving any
        other way), it is signed with the phone's key, and it is later than
        the last one accepted."""
        return self._accept(client_address, signed, "last_request_ms")

    def authenticate_wait(self, client_address: str, signed: SignedRequest) -> ManagedPhone:
        """Like authenticate, for the held connection, which keeps its own
        order: it runs beside the phone's other requests, so one of them
        must not make the other look replayed. The path is signed, so
        neither kind can stand in for the other."""
        return self._accept(client_address, signed, "last_wait_ms")

    def _accept(self, client_address: str, signed: SignedRequest, order_column: str) -> ManagedPhone:
        row = None
        if tunnel.in_range(self._conn, client_address):
            row = self._conn.execute(
                "SELECT m.id, m.device_id, m.signing_key, m.removal_requested_at, m.hold, m.hold_at FROM managed_devices m "
                "JOIN tunnel_peers p ON p.device_id = m.device_id WHERE p.address = ?",
                (client_address,),
            ).fetchone()
        if row is None:
            raise ServiceError("managed.unknown_phone", "This phone isn't managed by OptiGate.", status=403)

        signed.check(DeviceKey(row["signing_key"]))
        with db.transaction(self._conn):
            accepted = self._conn.execute(
                f"UPDATE managed_devices SET {order_column} = ? WHERE id = ? AND {order_column} < ?",
                (signed.sent_ms, row["id"], signed.sent_ms),
            ).rowcount
        if not accepted:
            raise ServiceError("managed.replayed", "This request was already received.", status=401)

        return ManagedPhone(id=row["id"], device_id=row["device_id"],
                            removal_requested=row["removal_requested_at"] is not None, hold=row["hold"],
                            hold_since=row["hold_at"])

    def record_heartbeat(self, phone: ManagedPhone, heartbeat: Heartbeat) -> None:
        with db.transaction(self._conn):
            before = self._conn.execute(
                "SELECT app_version, heartbeat FROM managed_devices WHERE id = ?", (phone.id,),
            ).fetchone()
            self._conn.execute(
                "UPDATE managed_devices SET heartbeat = ?, heartbeat_at = ?, app_version = ? WHERE id = ?",
                (heartbeat.to_json(), db.now_iso(), heartbeat.app_version, phone.id),
            )
        if before is not None:
            events = AppUpdateEvents(self._conn)
            events.now_runs(phone.device_id, heartbeat.app_version, before["app_version"])
            events.refused(phone.device_id, heartbeat.refused_update(), RefusedUpdate.in_report(before["heartbeat"]))
        if (heartbeat.missed_count or 0) >= MIN_MISSED_LOGGED:
            self._log_missed(phone.device_id, heartbeat)

    def _log_missed(self, device_id: int, heartbeat: Heartbeat) -> None:
        """Events keeps the gap: the heartbeat row is replaced at the next
        check-in. A gap with no entry means Android didn't wake the app."""
        zone = household_tz(self._conn)
        now = datetime.now(timezone.utc)
        since = datetime.fromtimestamp((heartbeat.missed_since_ms or 0) / 1000, tz=timezone.utc).astimezone(zone)
        system_events.log_event(
            self._conn, MISSED_EVENT_SOURCE, "info",
            f"{self._label(device_id)} missed {heartbeat.missed_count} check-ins from {moment_label(since, now)} "
            f"until it reached the box again. The last one failed with: {heartbeat.missed_reason or 'no reason given'}",
        )

    def request_removal(self, device_id: int) -> Notice:
        """A parent's request; Events records the first one (internal #487)."""
        with db.transaction(self._conn):
            first = self._conn.execute(
                "UPDATE managed_devices SET removal_requested_at = ? WHERE device_id = ? AND removal_requested_at IS NULL",
                (db.now_iso(), device_id),
            ).rowcount
        if first:
            self._log_removal(device_id, "A parent asked to remove management from {label}. The phone does it the "
                                         "next time it checks in.")
        elif not self.manages(device_id):
            raise ServiceError("managed.not_managed", "The OptiGate app doesn't manage this phone.", status=404)

        return Notice("managed.removal_requested",
                      "The phone removes management the next time it checks in, within a few minutes "
                      "while it is on. Then uninstall the OptiGate app from it.")

    def removed(self, phone: ManagedPhone) -> None:
        """The phone lifts every restriction next, whatever this answers. Its management goes, then
        its tunnel peer: the app no longer holds the VPN."""
        if not phone.removal_requested:
            raise ServiceError("managed.removal_not_requested", "No parent asked to remove management.", status=409)

        self._drop(phone.device_id)
        self._log_removal(phone.device_id, "{label} removed management: every restriction is lifted. Uninstall "
                                           "the OptiGate app from it.")

    def removed_on_phone(self, phone: ManagedPhone) -> None:
        """A parent removed management in the app itself, with the parent
        code or the recovery code (internal #487). The app could only do that
        after a correct code, and tells the box just before it lifts every
        restriction, so the box drops it as it would a removal it asked for."""
        self._drop(phone.device_id)
        self._log_removal(phone.device_id, "A parent removed management on {label} itself, with the parent code "
                                           "or the recovery code: every restriction is lifted. Uninstall the "
                                           "OptiGate app from it.")

    def forget(self, device_id: int) -> Notice:
        """For a phone that can't answer any more: lost, wiped, or its removal message never arrived (internal #819).
        One still in use is cut off."""
        if not self.manages(device_id):
            raise ServiceError("managed.not_managed", "The OptiGate app doesn't manage this phone.", status=404)

        self._drop(device_id)
        self._log_removal(device_id, "A parent made OptiGate forget {label}. If that phone is still in use, it has "
                                     "no internet until OptiGate is removed on it with its parent code or recovery "
                                     "code.")
        return Notice("managed.forgotten", "OptiGate has forgotten this phone. The device stays in the list, and "
                                           "you can set it up again or delete it.")

    def _drop(self, device_id: int) -> None:
        """Its management goes, then its tunnel peer: the app no longer holds the VPN."""
        with db.transaction(self._conn):
            self._conn.execute("DELETE FROM managed_devices WHERE device_id = ?", (device_id,))
        tunnel.delete_peer(self._conn, device_id)

    def _log_removal(self, device_id: int, message: str) -> None:
        system_events.log_event(self._conn, REMOVAL_EVENT_SOURCE, "info", message.format(label=self._label(device_id)))

    def _label(self, device_id: int) -> str:
        return DeviceLabel(self._conn).of(device_id)

    def view(self, device_id: int) -> dict | None:
        row = self._conn.execute(
            "SELECT app_version, heartbeat, heartbeat_at, recovery_set_at, enrolled_at, removal_requested_at, "
            "protection_alerted_at, hold, hold_at, parent_secret IS NOT NULL AS has_parent_code "
            "FROM managed_devices WHERE device_id = ?",
            (device_id,),
        ).fetchone()
        if row is None:
            return None

        return {
            "app_version": row["app_version"],
            "heartbeat": json.loads(row["heartbeat"]) if row["heartbeat"] else None,
            "heartbeat_at": row["heartbeat_at"],
            "check_in": PhoneCheckIn(self._conn).state(device_id),
            "protection": protection(row["heartbeat"]),
            "recovery_set_at": row["recovery_set_at"],
            "parent_code": bool(row["has_parent_code"]),
            "enrolled_at": row["enrolled_at"],
            "removal_requested_at": row["removal_requested_at"],
            "protection_alert_open": row["protection_alerted_at"] is not None,
            "hold": {"level": row["hold"], "since": row["hold_at"]} if row["hold"] else None,
            "screen_time_off_until": ScreenTimeOff(self._conn).until(device_id),
            "location": PhoneLocation(self._conn).sharing(device_id),
            "debugging": PhoneDebugging(self._conn).status(device_id),
            "bypass": PhoneBypass(self._conn).status(device_id),
            "single_app": PhoneSingleApp(self._conn).status(device_id),
            "safety": {**PhoneSafety(self._conn).status(device_id),
                       "categories": SafetyCategories(self._conn).status(device_id),
                       "push_searches": SafetySearchPush(self._conn).status(device_id),
                       "checker": SafetyChecker().state()},
        }

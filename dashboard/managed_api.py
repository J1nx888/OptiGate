"""The OptiGate app's API (internal #214 Phase 2, the internal design notes):

  POST /managed/api/v1/enrol      the token from the QR code and the phone's public keys
  POST /managed/api/v1/heartbeat  what the phone reports, with its position while sharing (internal #532), whether USB
                                  debugging is open (internal #549) and how safety scanning stands (internal #534); answers
                                  with its policy
  GET  /managed/api/v1/policy     what the app applies, and whether to remove management
  POST /managed/api/v1/wait       the held connection: answers when the box wants a check-in now (internal #532)
  GET  /managed/api/v1/messages   a parent's recent messages to the phone (internal #532)
  POST /managed/api/v1/messages   which the phone showed, which the child opened or dismissed, and which it
                                  couldn't show (notifications off)
  GET  /managed/api/v1/ca         the box's CA certificate
  POST /managed/api/v1/removed    the phone has removed management
  POST /managed/api/v1/removed-on-phone  a parent removed it in the app itself (internal #487)
  POST /managed/api/v1/overrides  what a parent did on the phone itself: time, an ended hold, bedtime off
  GET  /managed/api/v1/apps       install approvals: the person's list (slice 3)
  POST /managed/api/v1/apps       the apps the phone has; answers like GET
  GET  /managed/api/v1/app        the app release on offer, or none (slice 2)
  GET  /managed/api/v1/app/apk    that release's APK
  GET  /managed/api/v1/safety/models/<sha256>  a safety scanning model file, while scanning is on (internal #534)
  POST /managed/api/v1/safety/alerts  text-only records of what scanning found (internal #534 slice 2e)
  POST /managed/api/v1/safety/conversations  a conversation's last texts, which the phone's filter let through,
                                  for the box to judge (internal #535 step 7)
  POST /managed/api/v1/safety/media/<alert id>  announces the photo or video of an alert the phone sent (internal #534)
  PUT  /managed/api/v1/safety/media/<alert id>/<part>  one part of it
  GET  /managed/api/v1/time       bedtime and downtime: the next two weeks' periods (slice 4)
  GET  /managed/api/v1/limits     daily and per-app limits: today and the next two weeks (slice 5)
  POST /managed/api/v1/usage      the minutes counted today; answers the other phones' and extra time
  POST /managed/api/v1/time-requests  a child asks for more time

Served at https://optigate.home through kids-tls, and only there. No
cookies: every request is signed with the phone's key
(services/managed_devices.py), so nothing acts on ambient credentials.
Enrolment is signed with the key it sends; everything after it comes from
the phone's own tunnel address.
"""
from __future__ import annotations

import ipaddress
import logging
import re

from flask import Blueprint, Flask, Response, jsonify, request, send_file

import rate_limit
from kids_front import KidsFront
from services.managed_devices import (
    BoxCertificate, DeviceKey, Heartbeat, ManagedDevices, ManagedPhone, SignedRequest,
)
from services.app_approvals import AppApprovals, PhoneApp
from services.app_updates import RefusedUpdate
from services.box_location import BoxLocation
from services.managed_app import APK_CONTENT_TYPE, AppReleases
from services.phone_bypass import CODES as BYPASS_CODES
from services.phone_bypass import ENDINGS as BYPASS_ENDINGS
from services.phone_bypass import MAX_ACCEPTED as MAX_BYPASSES
from services.phone_bypass import BypassRecord, PhoneBypass
from services.phone_clock import LATEST_MS
from services.phone_debugging import PhoneDebugging
from services.phone_endpoints import PhoneEndpoints
from services.phone_location import MAX_ACCURACY_M, MAX_LATITUDE_E7, MAX_LONGITUDE_E7, MAX_PROVIDER, Fix, PhoneLocation
from services.phone_clock import PhoneClock
from services.phone_location import STATES as LOCATION_STATES
from services.phone_single_app import MAX_PACKAGE as MAX_SINGLE_APP_PACKAGE
from services.phone_single_app import REPORTED_ENDINGS as SINGLE_APP_ENDINGS
from services.phone_single_app import PhoneSingleApp, SingleAppRecord
from services.phone_messages import MessageReceipt, PhoneMessages
from services.phone_safety import MODEL_REASONS, MODEL_STATES, READERS, ModelReport, PhoneSafety, ReadReport
from services.phone_safety import REASONS as SAFETY_REASONS
from services.phone_safety import SETUP_WAITING
from services.phone_safety import STATES as SAFETY_STATES
from services.safety_alerts import SafetyAlerts
from services.safety_categories import SafetyCategories
from services.safety_conversations import ConversationWindow, SafetyConversations
from services.safety_models import CONTENT_TYPE as MODEL_CONTENT_TYPE
from services.safety_findings import MAX_PER_REQUEST as MAX_FINDINGS
from services.safety_findings import FindingBatch, SafetyFindings
from services.safety_media import (
    MAX_PHOTO_BYTES, MAX_VIDEO_BYTES, PART_BYTES, ROTATIONS, UPRIGHT, Announced, SafetyMedia,
)
from services.safety_models import SafetyModels
from services.phone_check_in import CHECK_IN_ASKS
from services.phone_wake import PHONE_WAKE
from services.phone_overrides import KINDS as OVERRIDE_KINDS
from services.phone_overrides import PhoneOverride, PhoneOverrides
from services.result import ServiceError
from services.screen_limits import MAX_MINUTES, ScreenLimits
from services.screen_time import PhonePlan
from webapi import errors as api_errors
from webapi import payload
from webapi.context import RequestConnection

log = logging.getLogger("dashboard.managed_api")

API_PREFIX = "/managed/api/v1"

# A token is unguessable; this only stops a client hammering the endpoint.
ENROL_FAILURES = 10
ENROL_WINDOW_SECONDS = 10 * 60
_ENROL_LIMITER = rate_limit.RateLimiter(ENROL_FAILURES, ENROL_WINDOW_SECONDS)

MAX_TOKEN = 128
MAX_VERSION = 32
MAX_PERCENT = 100
MAX_UPTIME_SECONDS = 10 * 365 * 24 * 60 * 60
# A year of reports every five minutes; more is a broken phone, not a gap.
MAX_MISSED = 365 * 24 * 12
MAX_MISSED_REASON = 200
MAX_APPS = 1000
# Photos and videos found on one phone (internal #534): far more than any gallery.
MAX_FOUND = 10_000_000
# Texts or searches one reader read since scanning was turned on (internal #535): far more than any phone.
MAX_READS = 1_000_000_000
# Readers in one heartbeat, and a reader's name: room for a newer app's.
MAX_READERS = 16
MAX_READER = 32
# Safety scanning's models in one heartbeat, a model's name, and a model file's size (internal #534).
MAX_MODELS = 16
# A batch of alerts: under the 512 KB over which waitress writes a request to a file.
MAX_ALERTS_BYTES = 256 * 1024
# 20 texts of 512 characters, each escaped to as much as 12 bytes, and their JSON.
MAX_CONVERSATION_BYTES = 256 * 1024
MODEL_NAME = re.compile(r"[a-z0-9-]{1,32}")
SHA256 = re.compile(r"[0-9a-f]{64}")
MAX_MODEL_BYTES = 4 * 1024 * 1024 * 1024
# The largest app update a phone says it can take (internal #599): more than any phone's storage.
MAX_UPDATE_BYTES = 2**40
MAX_OVERRIDES = 100
MAX_OVERRIDE_ID = 64
# The policy's hold_since, sent back: a time in ISO.
MAX_HOLD_SINCE = 32
# Messages one request says something of: more than thirty days of them, the longest the box keeps one.
MAX_RECEIPTS = 10_000
# A held connection's longest wait: under kids-tls's 60-second client timeout.
HOLD_SECONDS = 45


class ManagedApi:
    """The blueprint and its per-request database connection."""

    def blueprint(self) -> Blueprint:
        """A fresh Blueprint per app, like kids_page.KidsPage.blueprint()."""
        bp = Blueprint("managed", __name__)
        api_errors.install(bp)

        bp.before_request(self._only_on_the_kids_front)
        bp.after_request(self._harden)
        bp.teardown_request(self._close)
        bp.add_url_rule(API_PREFIX + "/enrol", "managed_enrol", self._enrol, methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/heartbeat", "managed_heartbeat", self._heartbeat, methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/policy", "managed_policy", self._policy)
        bp.add_url_rule(API_PREFIX + "/wait", "managed_wait", self._wait, methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/messages", "managed_messages", self._messages)
        bp.add_url_rule(API_PREFIX + "/messages", "managed_messages_seen", self._messages_seen, methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/ca", "managed_ca", self._ca)
        bp.add_url_rule(API_PREFIX + "/removed", "managed_removed", self._removed, methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/removed-on-phone", "managed_removed_on_phone", self._removed_on_phone,
                        methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/overrides", "managed_overrides", self._overrides, methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/app", "managed_app", self._app)
        bp.add_url_rule(API_PREFIX + "/app/apk", "managed_app_apk", self._app_apk)
        bp.add_url_rule(API_PREFIX + "/safety/models/<digest>", "managed_safety_model", self._safety_model)
        bp.add_url_rule(API_PREFIX + "/safety/alerts", "managed_safety_alerts", self._safety_alerts, methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/safety/conversations", "managed_safety_conversations",
                        self._safety_conversation, methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/safety/media/<phone_alert_id>", "managed_safety_media", self._safety_media,
                        methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/safety/media/<phone_alert_id>/<int:part>", "managed_safety_media_part",
                        self._safety_media_part, methods=["PUT"])
        bp.add_url_rule(API_PREFIX + "/apps", "managed_apps", self._apps)
        bp.add_url_rule(API_PREFIX + "/apps", "managed_apps_report", self._apps_report, methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/time", "managed_time", self._time)
        bp.add_url_rule(API_PREFIX + "/limits", "managed_limits", self._limits)
        bp.add_url_rule(API_PREFIX + "/usage", "managed_usage", self._usage, methods=["POST"])
        bp.add_url_rule(API_PREFIX + "/time-requests", "managed_time_requests", self._time_request, methods=["POST"])

        return bp

    @staticmethod
    def _only_on_the_kids_front():
        if not KidsFront().passed_this_request():
            return Response("Not found", 404, {"Content-Type": "text/plain; charset=utf-8"})

        return None

    @staticmethod
    def _harden(response: Response) -> Response:
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    _CONNECTION = RequestConnection("managed_db")
    _conn = staticmethod(_CONNECTION.get)
    _close = staticmethod(_CONNECTION.close)

    @staticmethod
    def _signed() -> SignedRequest:
        return SignedRequest(
            request.method,
            request.path,
            request.headers.get(SignedRequest.TIME_HEADER),
            request.headers.get(SignedRequest.SIGNATURE_HEADER),
            request.get_data(),
        )

    def _phone(self) -> ManagedPhone:
        return ManagedDevices(self._conn()).authenticate(request.remote_addr or "", self._signed())

    def _enrol(self):
        client = request.remote_addr or ""
        if not _ENROL_LIMITER.try_acquire(client):
            raise ServiceError("managed.too_many_tries", "Too many tries. Wait a few minutes.", status=429)

        body = payload.json_body()
        result = ManagedDevices(self._conn()).enrol(
            token=body.text("token", required=True, max_len=MAX_TOKEN),
            tunnel_key=body.text("tunnel_public_key", required=True),
            signing_key=DeviceKey(body.text("signing_public_key", required=True)),
            app_version=body.text("app_version", required=True, max_len=MAX_VERSION),
            recovery_set=body.flag("recovery_set", required=True),
            signed=self._signed(),
        )

        _ENROL_LIMITER.clear(client)
        return jsonify(result), 201

    def _heartbeat(self):
        phone = self._phone()
        body = payload.json_body()
        bypasses = self._bypasses(body)
        active = next((record for record in bypasses if record.active()), None)
        heartbeat = Heartbeat(
            always_on=body.flag("always_on", required=True),
            lockdown=body.flag("lockdown", required=True),
            policy_version=body.integer("policy_version", minimum=0),
            app_version=body.text("app_version", required=True, max_len=MAX_VERSION),
            battery_percent=body.integer("battery_percent", minimum=0, maximum=MAX_PERCENT),
            battery_unrestricted=body.flag("battery_unrestricted", required=True),
            phone_time_ms=body.integer("phone_time_ms", minimum=0),
            uptime_seconds=body.integer("uptime_seconds", minimum=0, maximum=MAX_UPTIME_SECONDS),
            doze_exempt=body.flag("doze_exempt") if body.has("doze_exempt") else None,
            location_state=body.choice("location_state", (*LOCATION_STATES, None)),
            debugging=body.flag("debugging") if body.has("debugging") else None,
            safety_state=body.choice("safety_state", (*SAFETY_STATES, None)),
            safety_reasons=self._safety_reasons(body),
            safety_waiting=body.integer("safety_waiting", required=False, minimum=0, maximum=MAX_FOUND),
            safety_oldest_found_ms=body.integer(
                "safety_oldest_found_ms", required=False, minimum=0, maximum=LATEST_MS,
            ),
            safety_vanished=body.integer("safety_vanished", required=False, minimum=0, maximum=MAX_FOUND),
            safety_checked=body.integer("safety_checked", required=False, minimum=0, maximum=MAX_FOUND),
            safety_unsent=body.integer("safety_unsent", required=False, minimum=0, maximum=MAX_FOUND),
            safety_unsent_since_ms=body.integer(
                "safety_unsent_since_ms", required=False, minimum=0, maximum=LATEST_MS,
            ),
            safety_models=self._safety_models(body),
            safety_reads=self._safety_reads(body),
            **self._setup_scan(body),
            update_max_bytes=body.integer("update_max_bytes", required=False, minimum=0, maximum=MAX_UPDATE_BYTES),
            **self._refused_update(body),
            **self._missed(body),
            bypass_since_ms=active.started_ms if active else None,
            wifi_address=self._wifi_address(body),
        )
        PhoneDebugging(self._conn()).check_report(phone.id, phone.device_id, heartbeat.debugging)
        ManagedDevices(self._conn()).record_heartbeat(phone, heartbeat)
        CHECK_IN_ASKS.answered(phone.id)
        PhoneBypass(self._conn()).report(phone.id, phone.device_id, bypasses)
        PhoneSingleApp(self._conn()).report(phone.id, phone.device_id, self._single_app(body))
        SafetyAlerts(self._conn()).report(
            phone.id, phone.device_id, heartbeat.safety_state, heartbeat.safety_reasons or (),
        )
        location = PhoneLocation(self._conn())
        fix = self._fix(body)
        if fix is not None:
            location.record(phone.id, fix)
        if body.has("location_located"):
            location.answered(phone.id, body.integer("location_located", minimum=1, maximum=LATEST_MS))

        # Read before the policy: a switch changed after it stays waiting.
        safety = PhoneSafety(self._conn())
        safety_change = safety.wanted(phone.id)
        policy = self._policy_of(phone)
        if safety_change:
            safety.heard(phone.id, safety_change)

        return jsonify({"policy": policy})

    @classmethod
    def _bypasses(cls, body) -> list[BypassRecord]:
        """The phone's newest emergency bypasses; none from an app before them."""
        return body.readable("bypasses", cls._bypass, max_items=MAX_BYPASSES)

    @staticmethod
    def _bypass(item: payload.Body) -> BypassRecord:
        return BypassRecord(
            started_ms=item.integer("start_ms", minimum=1, maximum=LATEST_MS),
            until_ms=item.integer("until_ms", required=False, minimum=1, maximum=LATEST_MS),
            code=item.choice("code", tuple(BYPASS_CODES)),
            ended_ms=item.integer("end_ms", required=False, minimum=1, maximum=LATEST_MS),
            ending=item.choice("ending", (*BYPASS_ENDINGS, None)),
        )

    @staticmethod
    def _single_app(body) -> SingleAppRecord | None:
        """Single-app mode on, or the last that ended (internal #716); None if never, or from an app before it.

        One this box can't read is skipped, not refused: the phone sends
        the same record until its next session, so a refusal would stop
        all its reports (a newer app's new ending, say)."""
        try:
            item = body.optional_object("single_app")
            if item is None:
                return None
            return SingleAppRecord(
                package=item.text("package", required=True, max_len=MAX_SINGLE_APP_PACKAGE),
                started_ms=item.integer("start_ms", minimum=1, maximum=LATEST_MS),
                ended_ms=item.integer("end_ms", required=False, minimum=1, maximum=LATEST_MS),
                ending=item.choice("ending", (*SINGLE_APP_ENDINGS, None)),
            )
        except (ValueError, api_errors.ApiError) as error:
            log.warning("single_app skipped: %s", error)
            return None

    @staticmethod
    def _wifi_address(body) -> str | None:
        """The phone's own address on its Wi-Fi; None off Wi-Fi, or from an app before it."""
        if not body.has("wifi_address"):
            return None
        try:
            return str(ipaddress.IPv4Address(body.text("wifi_address", required=True)))
        except ipaddress.AddressValueError as error:
            raise api_errors.ApiError(
                400, "validation.invalid", "wifi_address must be an IPv4 address.",
                params={"field": "wifi_address"}, field="wifi_address",
            ) from error

    @staticmethod
    def _missed(body) -> dict:
        """The failed reports a heartbeat may carry (internal #513); all three or none."""
        if not body.has("missed_count"):
            return {}
        return {
            "missed_count": body.integer("missed_count", minimum=1, maximum=MAX_MISSED),
            "missed_since_ms": body.integer("missed_since_ms", minimum=0, maximum=LATEST_MS),
            "missed_reason": body.cut_text("missed_reason", MAX_MISSED_REASON) or None,
        }

    @staticmethod
    def _setup_scan(body) -> dict:
        """The 60-day setup scan's progress (internal #534 slice 3e): the total and what's left, both or neither."""
        if not (body.has("safety_setup_total") or body.has("safety_setup_left")):
            return {}
        total = body.integer("safety_setup_total", required=True, minimum=0, maximum=MAX_FOUND)
        left = body.integer("safety_setup_left", required=True, minimum=0, maximum=total)
        return {"safety_setup_total": total, "safety_setup_left": left,
                "safety_setup_waiting": body.choice("safety_setup_waiting", (*SETUP_WAITING, None))}

    @staticmethod
    def _refused_update(body) -> dict:
        """The app update the phone couldn't take (internal #599); both or neither."""
        if not (body.has("update_refused_version") or body.has("update_refused_reason")):
            return {}
        try:
            refused = RefusedUpdate(body.text("update_refused_version", required=True),
                                    body.text("update_refused_reason", required=True))
        except ValueError as error:
            raise api_errors.ApiError(
                400, "validation.invalid", f"{error}.", params={"field": "update_refused_version"},
                field="update_refused_version",
            ) from error
        return {"update_refused_version": refused.version, "update_refused_reason": refused.reason}

    @staticmethod
    def _safety_reasons(body) -> tuple[str, ...] | None:
        """Why scanning is degraded (internal #534), each a known reason; None from an app before it."""
        if not body.has("safety_reasons"):
            return None
        reasons = body.text_list("safety_reasons", max_items=len(SAFETY_REASONS))
        if any(reason not in SAFETY_REASONS for reason in reasons):
            raise api_errors.ApiError(
                400, "validation.invalid", f"safety_reasons must be among: {', '.join(SAFETY_REASONS)}.",
                params={"field": "safety_reasons"}, field="safety_reasons",
            )
        return tuple(sorted(set(reasons)))

    @staticmethod
    def _safety_models(body) -> tuple[ModelReport, ...] | None:
        """Each model's state (internal #534, design note 4.9); None from an app before slice 2c."""
        if not body.has("safety_models"):
            return None
        reports = []
        for item in body.object_list("safety_models", max_items=MAX_MODELS):
            model = item.text("model", required=True)
            try:
                if not MODEL_NAME.fullmatch(model):
                    raise ValueError("a model's name is a short lowercase word")
                reports.append(ModelReport(
                    model=model,
                    state=item.choice("state", MODEL_STATES),
                    reason=item.choice("reason", (*MODEL_REASONS, None)),
                    received=item.integer("received", required=False, minimum=0, maximum=MAX_MODEL_BYTES),
                    size=item.integer("size", required=False, minimum=1, maximum=MAX_MODEL_BYTES),
                ))
            except ValueError as error:
                raise api_errors.ApiError(
                    400, "validation.invalid", f"safety_models: {error}.",
                    params={"field": "safety_models"}, field="safety_models",
                ) from error
        return tuple(reports)

    @staticmethod
    def _safety_reads(body) -> tuple[ReadReport, ...] | None:
        """Each reader's count of texts and searches (internal #535, design note 11.3); None from an app before it.
        A reader from a newer app is dropped, so its check-in isn't refused."""
        if not body.has("safety_reads"):
            return None
        reports = []
        try:
            for item in body.object_list("safety_reads", max_items=MAX_READERS):
                if item.text("reader", required=True, max_len=MAX_READER) not in READERS:
                    continue
                reports.append(ReadReport(
                    reader=item.choice("reader", READERS),
                    count=item.integer("count", minimum=0, maximum=MAX_READS),
                    last_ms=item.integer("last_ms", required=False, minimum=0, maximum=LATEST_MS),
                ))
            if len({report.reader for report in reports}) != len(reports):
                raise ValueError("each reader is said once")
        except ValueError as error:
            raise api_errors.ApiError(
                400, "validation.invalid", f"safety_reads: {error}.",
                params={"field": "safety_reads"}, field="safety_reads",
            ) from error
        return tuple(reports)

    @staticmethod
    def _fix(body) -> Fix | None:
        """The position a heartbeat may carry while sharing is on (internal #532); all five or none.

        One from the future, taken while the phone's clock was wrong, is
        left out: it would stay the latest until that time came (internal #819)."""
        if not body.has("location_latitude_e7"):
            return None
        fix = Fix(
            latitude_e7=body.integer("location_latitude_e7", minimum=-MAX_LATITUDE_E7, maximum=MAX_LATITUDE_E7),
            longitude_e7=body.integer("location_longitude_e7", minimum=-MAX_LONGITUDE_E7, maximum=MAX_LONGITUDE_E7),
            accuracy_m=body.integer("location_accuracy_m", minimum=0, maximum=MAX_ACCURACY_M),
            fixed_ms=body.integer("location_fixed_ms", minimum=0, maximum=LATEST_MS),
            provider=body.text("location_provider", required=True, max_len=MAX_PROVIDER),
        )
        if PhoneClock.ahead(fix.fixed_ms):
            log.warning("a position dated in the future was left out")
            return None
        return fix

    def _policy(self):
        return jsonify(self._policy_of(self._phone()))

    def _wait(self):
        """`seen`: the mark the phone last heard here. Answers at once when
        the box's mark differs, otherwise when a parent asks or after
        HOLD_SECONDS; `check_in` says whether to check in now: something
        new is waiting (a Check in now, a message), not only gone."""
        signed = self._signed()
        phone = ManagedDevices(self._conn()).authenticate_wait(request.remote_addr or "", signed)
        seen = payload.json_body().integer("seen", minimum=0, maximum=LATEST_MS)
        CHECK_IN_ASKS.heard(phone.id, seen)

        mark = PHONE_WAKE.start(phone.id)
        wanted = self._wanted(phone.id)
        if wanted == seen:
            PHONE_WAKE.wait(phone.id, mark, HOLD_SECONDS)
            wanted = self._wanted(phone.id)

        return jsonify({"check_in": wanted != seen and wanted != 0, "seen": wanted})

    def _wanted(self, managed_id: int) -> int:
        """The held connection's mark: the newest thing waiting for the phone, in milliseconds, or 0."""
        conn = self._conn()
        return max(
            CHECK_IN_ASKS.wanted(managed_id),
            PhoneLocation(conn).wanted(managed_id),
            PhoneMessages(conn).wanted(managed_id),
            PhoneSafety(conn).wanted(managed_id),
            PhoneBypass(conn).wanted(managed_id),
            PhoneSingleApp(conn).wanted(managed_id),
        )

    def _messages(self):
        return jsonify({"messages": PhoneMessages(self._conn()).for_phone(self._phone().id)})

    def _messages_seen(self):
        phone = self._phone()
        body = payload.json_body()
        receipt = MessageReceipt(
            delivered=frozenset(body.id_set("delivered")),
            opened=frozenset(body.id_set("opened")),
            # An older app sends none.
            blocked=frozenset(body.id_set("blocked")),
        )
        if max(len(receipt.delivered), len(receipt.opened), len(receipt.blocked)) > MAX_RECEIPTS:
            raise ServiceError("managed.messages.too_many_ids", "Too many messages at once.")

        PhoneMessages(self._conn()).acknowledge(phone.id, receipt)
        return Response(status=204)

    def _policy_of(self, phone: ManagedPhone) -> dict:
        """The phone's policy with the versions of its install approvals,
        screen time and limits, so it knows to fetch /apps, /time and /limits,
        and the app version on offer, so it knows to update."""
        conn = self._conn()
        return {
            **phone.policy(),
            **PhoneLocation(conn).policy(phone.id),
            **PhoneDebugging(conn).policy(phone.id),
            **PhoneBypass(conn).policy(phone.id),
            **PhoneSingleApp(conn).policy(phone.id),
            **PhoneSafety(conn).policy(phone.id),
            **SafetyCategories(conn).policy(phone.id),
            **PhoneEndpoints(conn).policy(),
            **BoxLocation(conn).policy(),
            "messages": PhoneMessages(conn).waiting(phone.id),
            "apps": AppApprovals(conn).version(phone.device_id),
            "time": PhonePlan(conn, phone.device_id).version(),
            "limits": ScreenLimits(conn).version(phone.device_id),
            "app": AppReleases(conn).offered_version(),
        }

    def _ca(self):
        self._phone()
        certificate = BoxCertificate()

        return jsonify({"pem": certificate.pem(), "sha256": certificate.sha256()})

    def _removed(self):
        ManagedDevices(self._conn()).removed(self._phone())

        return Response(status=204)

    def _overrides(self):
        phone = self._phone()
        body = payload.json_body()
        # The first hundred: the phone sends the rest once it hears these are done.
        overrides = body.readable("overrides", self._override, max_items=MAX_OVERRIDES)

        return jsonify({"done": PhoneOverrides(self._conn()).receive(phone, overrides)})

    @staticmethod
    def _override(item: payload.Body) -> PhoneOverride:
        return PhoneOverride(
            id=item.text("id", required=True, max_len=MAX_OVERRIDE_ID),
            kind=item.choice("kind", OVERRIDE_KINDS),
            at_ms=item.integer("at_ms", minimum=0, maximum=LATEST_MS),
            day=item.optional_text("day"),
            package=item.optional_text("package"),
            minutes=item.integer("minutes", required=False, minimum=1, maximum=MAX_MINUTES),
            until_ms=item.integer("until_ms", required=False, minimum=0, maximum=LATEST_MS),
            hold_since=item.optional_text("hold_since", max_len=MAX_HOLD_SINCE),
        )

    def _removed_on_phone(self):
        ManagedDevices(self._conn()).removed_on_phone(self._phone())

        return Response(status=204)

    def _app(self):
        self._phone()

        return jsonify({"release": AppReleases(self._conn()).offer()})

    def _app_apk(self):
        """The APK on offer; ranges let the phone fetch it in short requests (internal #463)."""
        self._phone()
        releases = AppReleases(self._conn())
        if releases.offer() is None:
            raise ServiceError("managed.no_app", "No app has been uploaded.", status=404)

        return send_file(releases.path, mimetype=APK_CONTENT_TYPE, conditional=True, etag=False, max_age=0)

    def _safety_alerts(self):
        """Text-only records (internal #534, design note 7.1): `{"alerts": [...]}`; answers the ids the phone can forget.
        One the box can't read is among them, and the parents are told (FindingBatch)."""
        request.max_content_length = MAX_ALERTS_BYTES
        phone = self._phone()
        body = payload.json_body()
        items = body.raw("alerts")
        if not isinstance(items, list) or not 1 <= len(items) <= MAX_FINDINGS:
            raise api_errors.ApiError(
                400, "validation.invalid", f"alerts must be a list of 1 to {MAX_FINDINGS} records.",
                params={"field": "alerts"}, field="alerts",
            )
        received = SafetyFindings(self._conn()).take(phone.id, phone.device_id, FindingBatch.from_json(items))
        return jsonify({"received": received})

    def _safety_conversation(self):
        """One window (internal #535 step 7): `{"id", "party", "lines": [{"direction", "text", "sent_ms"}], "risks",
        "tripped"}`. Answers its id once the box holds it; a 503 means send it again later."""
        request.max_content_length = MAX_CONVERSATION_BYTES
        phone = self._phone()
        body = payload.json_body()
        fields = ("id", "party", "lines", "risks", "tripped")
        try:
            window = ConversationWindow.from_json({name: body.raw(name) for name in fields})
        except ValueError as error:
            raise api_errors.ApiError(
                400, "validation.invalid", f"conversation: {error}.", params={"field": "lines"}, field="lines",
            ) from error
        SafetyConversations(self._conn()).receive(phone.id, phone.device_id, window)
        return jsonify({"received": window.phone_id})

    def _safety_media(self, phone_alert_id: str):
        """The photo or video the phone is about to send (internal #534 slice 2f, step 4): answers the part to send next."""
        phone = self._phone()
        body = payload.json_body()
        video = body.flag("video", default=False)
        announced = Announced(
            size_bytes=body.integer("size_bytes", minimum=1, maximum=MAX_VIDEO_BYTES if video else MAX_PHOTO_BYTES),
            sha256=self._sha256(body),
            rotation=UPRIGHT if video else body.integer("rotation", minimum=min(ROTATIONS), maximum=max(ROTATIONS)),
            video=video,
        )
        return jsonify(SafetyMedia(self._conn()).begin(phone.id, phone.device_id, phone_alert_id, announced))

    def _safety_media_part(self, phone_alert_id: str, part: int):
        request.max_content_length = PART_BYTES
        phone = self._phone()
        media = SafetyMedia(self._conn())
        return jsonify(media.receive(phone.id, phone.device_id, phone_alert_id, part, request.get_data()))

    @staticmethod
    def _sha256(body) -> str:
        digest = body.text("sha256", required=True)
        if not SHA256.fullmatch(digest):
            raise api_errors.ApiError(
                400, "validation.invalid", "sha256 must be a SHA-256 in hex.", params={"field": "sha256"},
                field="sha256",
            )
        return digest

    def _safety_model(self, digest: str):
        """A model file by its SHA-256, only while scanning is on; ranges let a download resume (internal #534)."""
        phone = self._phone()
        if not PhoneSafety(self._conn()).policy(phone.id)["safety_scan"]:
            raise ServiceError("managed.safety.not_scanning", "Safety scanning is off for this phone.", status=403)

        path = SafetyModels().path(digest)

        return send_file(path, mimetype=MODEL_CONTENT_TYPE, conditional=True, etag=digest, max_age=0)

    def _apps(self):
        phone = self._phone()

        return jsonify(AppApprovals(self._conn()).policy(phone.device_id))

    def _time(self):
        return jsonify(PhonePlan(self._conn(), self._phone().device_id).answer())

    def _limits(self):
        return jsonify(ScreenLimits(self._conn()).policy(self._phone().device_id))

    def _usage(self):
        phone = self._phone()
        body = payload.json_body()
        apps = dict(body.readable("apps", self._app_minutes, max_items=MAX_APPS))

        answer = ScreenLimits(self._conn()).report(
            phone.id, phone.device_id, body.text("date", required=True), body.flag("usage_access", required=True), apps,
        )
        return jsonify(answer)

    def _time_request(self):
        phone = self._phone()
        body = payload.json_body()
        package = self._package(body) if body.raw("package") is not None else None

        answer = ScreenLimits(self._conn()).ask(phone.device_id, body.text("date", required=True), package)
        return jsonify(answer), 201

    @classmethod
    def _app_minutes(cls, item: payload.Body) -> tuple[str, int]:
        return cls._package(item), item.integer("minutes", minimum=0, maximum=MAX_MINUTES)

    @staticmethod
    def _package(item: payload.Body) -> str:
        """A checked package name, the way an app report checks it."""
        return PhoneApp(item.text("package", required=True), "", preloaded=False, pausable=True).package

    def _apps_report(self):
        phone = self._phone()
        body = payload.json_body()
        apps = body.readable("apps", self._phone_app, max_items=MAX_APPS)

        approvals = AppApprovals(self._conn())
        approvals.report(phone.id, phone.device_id, apps)

        return jsonify(approvals.policy(phone.device_id))

    @staticmethod
    def _phone_app(item: payload.Body) -> PhoneApp:
        return PhoneApp(
            package=item.text("package", required=True),
            label=item.text("label", strip=False),
            preloaded=item.flag("preloaded", required=True),
            pausable=item.flag("pausable", required=True),
        )


def register(app: Flask) -> None:
    app.register_blueprint(ManagedApi().blueprint())

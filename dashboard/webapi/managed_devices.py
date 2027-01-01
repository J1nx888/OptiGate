"""Phones the OptiGate app manages (internal #214 Phase 2,
the internal design notes): the device page's enrolment code,
what the phone last reported, Remove management, install approvals
(slice 3), bedtime apps (slice 4), limits and extra time (slice 5), the parent code (internal #484), location sharing (internal #532),
USB debugging (internal #549), safety scanning (internal #534), every phone's safety alerts (internal #771) and single-app mode (internal #716)."""
from __future__ import annotations

import io
import json
from http import HTTPStatus

from flask import g, jsonify, request, send_file

import db
from services import devices as devices_service
from services.app_approvals import DECISIONS, AppApprovals
from services.managed_devices import Enrolment, ManagedDevices
from services.parent_code import ParentCode
from services.phone_hold import LEVELS, PhoneHold
from services.phone_bypass import PhoneBypass
from services.phone_check_in import PhoneCheckIn
from services.phone_single_app import PhoneSingleApp
from services.phone_debugging import PhoneDebugging
from services.phone_location import PhoneLocation
from services.phone_safety import PhoneSafety
from services.safety_alerts import SafetyAlerts
from services.safety_categories import CATEGORIES, HANDLINGS, SafetyCategories
from services.safety_search_push import SafetySearchPush
from services.safety_findings import STATES as FINDING_STATES
from services.safety_findings import SafetyFindings
from services.safety_media import VIDEO_RANGE_BYTES, SafetyMedia
from services.safety_transcripts import Transcripts
from services.result import Notice
from services.screen_limits import MAX_MINUTES, MIN_GRANT, UNLIMITED, WEEKDAYS, ScreenLimits
from services.screen_time import MAX_APPS as MAX_SCREEN_TIME_APPS
from services.screen_time import ScreenTime
from services.screen_time_off import ScreenTimeOff
from webapi import context, payload, reauth, responses
from webapi.errors import ApiError

# The token is in the same response, shown once.
_CODE_READY = Notice("managed.code_ready", "Scan the code with the OptiGate app within 15 minutes.")

_PARENT_CODE_SHOWN = Notice("managed.parent_code_shown",
                            "Type the code into the OptiGate app on the phone before it changes.")

MAX_DECISIONS = 1000
MAX_ALERTS = 1000

# A photo is only ever drawn by the page that asked for it.
_PHOTO_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Disposition": "attachment",
    "Content-Security-Policy": "default-src 'none'; sandbox",
    "X-Content-Type-Options": "nosniff",
}

# A video plays in the page's own player; it asks for ranges.
_TRANSCRIPT_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
}

_VIDEO_HEADERS = {
    "Accept-Ranges": "bytes",
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; sandbox",
    "X-Content-Type-Options": "nosniff",
}


def _video_range() -> tuple[int, int]:
    """The one range a player asks for: from where, and how much at most. None asked means from the start."""
    asked = request.range
    if asked is None:
        return 0, VIDEO_RANGE_BYTES
    if asked.units != "bytes" or len(asked.ranges) != 1 or asked.ranges[0][0] < 0:
        raise ApiError(416, "managed.safety.video_range", "Ask for one range of the video.")
    start, stop = asked.ranges[0]
    return start, VIDEO_RANGE_BYTES if stop is None else stop - start


def register(bp) -> None:
    @bp.post("/devices/<int:device_id>/managed/enrolment")
    def post_device_managed_enrolment(device_id: int):
        """{"replace": true} to set up a device the app manages already: the phone it manages now is cut off."""
        replace = payload.json_body().flag("replace") if request.content_length else False
        conn = _device(device_id)
        return responses.notice(_CODE_READY, 201, **Enrolment(conn).issue(device_id, replace=replace))

    @bp.delete("/devices/<int:device_id>/managed")
    def delete_device_managed(device_id: int):
        conn = _device(device_id)
        return responses.notice(ManagedDevices(conn).request_removal(device_id))

    @bp.post("/devices/<int:device_id>/managed/forget")
    def post_device_managed_forget(device_id: int):
        conn = _device(device_id)
        return responses.notice(ManagedDevices(conn).forget(device_id))

    @bp.post("/devices/<int:device_id>/managed/parent-code")
    def post_device_managed_parent_code(device_id: int):
        """The phone's current parent code and its authenticator QR code,
        after the admin password again: a signed-in session alone must not
        be enough to open Parent options on a child's phone."""
        conn = context.conn()
        device = devices_service.device_or_404(conn, device_id)
        name = device["label"] or device["mac_address"]
        client_ip = request.remote_addr or "unknown"
        password = payload.json_body().text("admin_password", strip=False, max_len=1000)
        reauth.confirm_admin_password(
            password, error_code="managed.parent_code.wrong_password",
            record_refusal=lambda conn, client_ip: ParentCode(conn).refused(name, client_ip),
        )
        return responses.notice(_PARENT_CODE_SHOWN, **ParentCode(conn).show(device_id, name, client_ip))

    @bp.put("/devices/<int:device_id>/managed/hold")
    def put_device_managed_hold(device_id: int):
        """`hold`: pause, lock, or null to end it (internal #449, #448)."""
        conn = _device(device_id)
        level = payload.json_body().choice("hold", (*LEVELS, None))
        return responses.notice(PhoneHold(conn).set(device_id, level))

    @bp.post("/devices/<int:device_id>/managed/check-in")
    def post_device_managed_check_in(device_id: int):
        """Check in now: the phone sends a fresh report, in seconds over its held connection."""
        conn = _device(device_id)
        return responses.notice(PhoneCheckIn(conn).ask(device_id))

    @bp.put("/devices/<int:device_id>/managed/location")
    def put_device_managed_location(device_id: int):
        """`sharing`, and `unlocked`: the child may turn Location off (internal #532). At home only."""
        conn = _device(device_id)
        body = payload.json_body()
        return responses.notice(PhoneLocation(conn).set(
            device_id, body.flag("sharing", required=True), body.flag("unlocked"),
        ))

    @bp.post("/devices/<int:device_id>/managed/location/view")
    def post_device_managed_location_view(device_id: int):
        """The phone's last position. A POST, not a read: Events records every look."""
        conn = _device(device_id)
        return jsonify(PhoneLocation(conn).latest(device_id))

    @bp.post("/devices/<int:device_id>/managed/location/locate")
    def post_device_managed_location_locate(device_id: int):
        """Locate now: the phone takes a fresh position and checks in with it, in seconds over its held connection."""
        conn = _device(device_id)
        return responses.notice(PhoneLocation(conn).locate(device_id))

    @bp.put("/devices/<int:device_id>/managed/debugging")
    def put_device_managed_debugging(device_id: int):
        """`on`: open USB debugging on the phone for one hour, or close it now (internal #549). At home only."""
        conn = _device(device_id)
        return responses.notice(PhoneDebugging(conn).set(device_id, payload.json_body().flag("on", required=True)))

    @bp.put("/devices/<int:device_id>/managed/safety")
    def put_device_managed_safety(device_id: int):
        """`scanning`: safety scanning on the phone on or off (internal #534). At home only."""
        conn = _device(device_id)
        return responses.notice(PhoneSafety(conn).set(device_id, payload.json_body().flag("scanning", required=True)))

    @bp.put("/devices/<int:device_id>/managed/safety/categories")
    def put_device_managed_safety_category(device_id: int):
        """`category` and `handling`: which of its alerts push, are only listed, or aren't raised. At home only."""
        conn = _device(device_id)
        body = payload.json_body()
        return responses.notice(SafetyCategories(conn).set(
            device_id, body.choice("category", CATEGORIES), body.choice("handling", HANDLINGS), _viewer(conn),
        ))

    @bp.put("/devices/<int:device_id>/managed/safety/searches")
    def put_device_managed_safety_searches(device_id: int):
        """`push`: whether the phone's search alerts push, or are only listed (internal #535). At home only."""
        conn = _device(device_id)
        return responses.notice(SafetySearchPush(conn).set(
            device_id, payload.json_body().flag("push", required=True), _viewer(conn),
        ))

    @bp.post("/devices/<int:device_id>/managed/safety/acknowledge")
    def post_device_managed_safety_acknowledge(device_id: int):
        """Hides the banner that safety scanning can't fully work for a day (internal #534)."""
        conn = _device(device_id)
        return responses.notice(SafetyAlerts(conn).acknowledge(device_id))

    @bp.get("/safety-alerts")
    def get_safety_alerts():
        """Every phone's safety alerts, newest first, without what was found (internal #771)."""
        return jsonify({"alerts": SafetyFindings(context.conn()).list()})

    @bp.put("/safety-alerts/marks")
    def put_safety_alert_marks():
        """`ids`: one alert, or related ones marked together, all or none; `state` (new, reviewed, dismissed,
        talked) and/or `false_alarm`. Events records who, one entry an alert."""
        conn = context.conn()
        body = payload.json_body()
        ids = _alert_ids(body)
        state = body.choice("state", (*FINDING_STATES, None))
        false_alarm = body.flag("false_alarm") if body.has("false_alarm") else None
        if not ids or (state is None and false_alarm is None):
            field = "state" if ids else "ids"
            raise ApiError(400, "validation.invalid", f"{field} is missing.", params={"field": field}, field=field)
        return responses.notice(SafetyFindings(conn).mark(ids, _viewer(conn), state, false_alarm))

    @bp.post("/devices/<int:device_id>/managed/safety/alerts/<int:alert_id>/open")
    def post_device_managed_safety_alert_open(device_id: int, alert_id: int):
        """One alert with its text record; a POST because Events records who opened it."""
        conn = _device(device_id)
        return jsonify({"alert": SafetyFindings(conn).open(device_id, alert_id, _viewer(conn))})

    @bp.delete("/devices/<int:device_id>/managed/safety/alerts/<int:alert_id>")
    def delete_device_managed_safety_alert(device_id: int, alert_id: int):
        """One alert, its text and its photo; Events records who."""
        conn = _device(device_id)
        return responses.notice(SafetyFindings(conn).delete(device_id, alert_id, _viewer(conn)))

    @bp.post("/devices/<int:device_id>/managed/safety/alerts/clear")
    def post_device_managed_safety_alerts_clear(device_id: int):
        """`ids`: the handled alerts the page listed, so one that arrived or changed since is never deleted."""
        conn = _device(device_id)
        ids = _alert_ids(payload.json_body())
        return responses.notice(SafetyFindings(conn).clear(device_id, ids, _viewer(conn)))

    @bp.post("/devices/<int:device_id>/managed/safety/alerts/<int:alert_id>/photo")
    def post_device_managed_safety_photo(device_id: int, alert_id: int):
        """The photo itself; a POST because Events records every look, and so nothing caches or prefetches it.

        Sent as a file in memory: waitress writes any other answer of 1 MB or more to a temporary file."""
        conn = _device(device_id)
        photo = SafetyMedia(conn).view(device_id, alert_id, _viewer(conn))
        response = send_file(io.BytesIO(photo.data), mimetype=photo.content_type, conditional=False, etag=False)
        response.headers.update(_PHOTO_HEADERS)
        return response

    @bp.get("/devices/<int:device_id>/managed/safety/alerts/<int:alert_id>/video")
    def get_device_managed_safety_video(device_id: int, alert_id: int):
        """A range of the video for the alert's player (internal #534 step 4); Events records the look.

        At most 4 MB at a time, sent as a file in memory like the photo, and never cached."""
        conn = _device(device_id)
        start, length = _video_range()
        shown = SafetyMedia(conn).view_video(device_id, alert_id, start, _viewer(conn), length)
        response = send_file(io.BytesIO(shown.data), mimetype=shown.content_type, conditional=False, etag=False)
        response.status_code = HTTPStatus.PARTIAL_CONTENT
        response.content_length = len(shown.data)
        response.headers.update(_VIDEO_HEADERS)
        response.headers["Content-Range"] = f"bytes {shown.start}-{shown.end}/{shown.total}"
        return response

    @bp.get("/devices/<int:device_id>/managed/safety/alerts/<int:alert_id>/transcript")
    def get_device_managed_safety_transcript(device_id: int, alert_id: int):
        """A video's transcript (internal #534 step 4d): each line's times, words and what it was flagged for.

        Sent as a file in memory, never cached: a long one can pass the 1 MB at which waitress would
        write the answer to a temporary file."""
        conn = _device(device_id)
        shown = Transcripts(conn).view(device_id, alert_id, _viewer(conn))
        response = send_file(io.BytesIO(json.dumps(shown).encode("utf-8")), mimetype="application/json",
                             conditional=False, etag=False)
        response.headers.update(_TRANSCRIPT_HEADERS)
        return response

    @bp.delete("/devices/<int:device_id>/managed/safety/alerts/<int:alert_id>/photo")
    def delete_device_managed_safety_photo(device_id: int, alert_id: int):
        """Reviewed, delete now: the photo's key and the photo."""
        conn = _device(device_id)
        return responses.notice(SafetyMedia(conn).delete(device_id, alert_id, _viewer(conn)))

    @bp.delete("/devices/<int:device_id>/managed/screen-time-off")
    def delete_device_managed_screen_time_off(device_id: int):
        """Ends bedtime and downtime off set on the phone itself (internal #214)."""
        conn = _device(device_id)
        return responses.notice(ScreenTimeOff(conn).end(device_id))

    @bp.post("/devices/<int:device_id>/managed/bypass/restore")
    def post_device_managed_bypass_restore(device_id: int):
        """Ends the phone's emergency bypass at its next check-in: OptiGate's filtering is back on."""
        conn = _device(device_id)
        return responses.notice(PhoneBypass(conn).restore(device_id))

    @bp.post("/devices/<int:device_id>/managed/single-app/end")
    def post_device_managed_single_app_end(device_id: int):
        """Ends the phone's single-app mode at its next check-in (internal #716); its screen locks."""
        conn = _device(device_id)
        return responses.notice(PhoneSingleApp(conn).end(device_id))

    @bp.post("/devices/<int:device_id>/managed/apps/decisions")
    def post_device_managed_app_decisions(device_id: int):
        conn = _device(device_id)
        body = payload.json_body()
        decisions = [
            (item.text("package", required=True), item.choice("decision", DECISIONS))
            for item in body.object_list("decisions", max_items=MAX_DECISIONS)
        ]
        return responses.notice(AppApprovals(conn).decide(device_id, decisions))

    @bp.put("/devices/<int:device_id>/managed/apps/approvals")
    def put_device_managed_approvals(device_id: int):
        conn = _device(device_id)
        on = payload.json_body().flag("on", required=True)
        return responses.notice(AppApprovals(conn).turn(device_id, on))

    @bp.put("/devices/<int:device_id>/managed/bedtime-apps")
    def put_device_managed_bedtime_apps(device_id: int):
        conn = _device(device_id)
        packages = payload.json_body().text_list("packages", max_items=MAX_SCREEN_TIME_APPS)
        return responses.notice(ScreenTime(conn).set_bedtime_apps(device_id, packages))

    @bp.patch("/devices/<int:device_id>/managed/limits")
    def patch_device_managed_limits(device_id: int):
        """{"days": seven {"minutes"}, "apps": [{"package", "minutes"}]}: a null "minutes" is no limit.
        Absent days, and apps not named, stay as they are."""
        conn = _device(device_id)
        body = payload.json_body()
        days = [
            item.integer("minutes", required=False, minimum=0, maximum=MAX_MINUTES)
            for item in body.object_list("days", max_items=WEEKDAYS)
        ] if body.has("days") else None
        apps = {
            item.text("package", required=True):
                item.integer("minutes", required=not item.has("minutes"), minimum=0, maximum=MAX_MINUTES)
            for item in body.object_list("apps", max_items=MAX_SCREEN_TIME_APPS)
        }
        return responses.notice(ScreenLimits(conn).change_limits(device_id, days, apps))

    @bp.post("/devices/<int:device_id>/managed/extra-time")
    def post_device_managed_extra_time(device_id: int):
        conn = _device(device_id)
        body = payload.json_body()
        package = body.optional_text("package")
        return responses.notice(ScreenLimits(conn).add_time(device_id, package, _grant(body)))

    @bp.delete("/devices/<int:device_id>/managed/extra-time/<int:extra_id>")
    def delete_device_managed_extra_time(device_id: int, extra_id: int):
        """Takes back time added today, or ends no limit today (internal #483)."""
        conn = _device(device_id)
        return responses.notice(ScreenLimits(conn).take_back(device_id, extra_id))

    @bp.post("/devices/<int:device_id>/managed/time-requests/<int:request_id>")
    def post_device_managed_time_request(device_id: int, request_id: int):
        conn = _device(device_id)
        body = payload.json_body()
        minutes = _grant(body) if body.flag("grant", required=True) else None
        return responses.notice(ScreenLimits(conn).answer(device_id, request_id, minutes))


def _grant(body: payload.Body) -> int:
    """Any whole number of minutes up to a day; a whole day is no limit today."""
    return body.integer("minutes", minimum=MIN_GRANT, maximum=UNLIMITED)


def _device(device_id: int):
    conn = context.conn()
    devices_service.device_or_404(conn, device_id)
    return conn


def _alert_ids(body: payload.Body) -> set[int]:
    ids = body.id_set("ids")
    if len(ids) > MAX_ALERTS:
        raise ApiError(400, "validation.invalid", f"ids must be at most {MAX_ALERTS} alerts.",
                       params={"field": "ids"}, field="ids")
    return ids


def _viewer(conn) -> str:
    """Who an Events entry names: the admin account, and the admin phone when away (internal #247)."""
    name = db.get_setting(conn, "admin_username", "") or "An admin"
    phone = g.get("admin_phone")
    return name if phone is None else f"{name} (from {phone.name})"

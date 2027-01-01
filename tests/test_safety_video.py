"""The flagged videos safety scanning sends to the box (internal #534 step 4,
the internal design notes 13, 4a): taken only for an alert whose record
says it's a video, only when plain, never opened whole, and played to an
admin a range at a time, a look in Events at most every 30 minutes."""
from __future__ import annotations

import hashlib

import pytest

import db
import system_events
from services import safety_media
from services.safety_media import PART_BYTES, VIDEO_RANGE_BYTES, SafetyMedia
from services.safety_vault import SafetyVault
from test_managed_devices import KIDS_FRONT, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready  # noqa: F401
from test_plain_video import Track, box, video
from test_safety_findings import _alert, _events, _list, sender  # noqa: F401 -- fixture
from test_safety_media import _announce, _code, _part, _photo, _report, _row, scanning, volumes  # noqa: F401
from test_safety_photo_view import serve  # noqa: F401 -- fixture
from webapi import remote_policy

VIDEO_RECORD = {"video": True, "duration_ms": 3_000, "frames_checked": 4, "flagged_at_ms": [1_000],
                "mime_type": "video/mp4", "name": "VID_20261202_101500.mp4"}
SAMPLES = [300_000, 300_000, 200_000]


def _video() -> bytes:
    """A plain video of four parts, its samples spanning the parts' edges."""
    return video([Track(b"vide", SAMPLES, [1, 1, 1]), Track(b"soun", [4_000, 4_000], [1, 1])])


def _report_video(phone, phone_id="m-1", category="weapons"):
    response = phone.send("POST", "/safety/alerts", {"alerts": [
        _alert(phone_id, kind="other_flag", category=category, **VIDEO_RECORD)]})
    assert response.status_code == 200, response.get_json()


def _announce_video(phone, data: bytes, phone_id="m-1", **changes):
    return phone.send("POST", f"/safety/media/{phone_id}", {
        "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "video": True, **changes})


def _upload_video(phone, data: bytes, phone_id="m-1"):
    response = _announce_video(phone, data, phone_id)
    if response.status_code != 200:
        return response
    for index in range(response.get_json()["parts"]):
        response = _part(phone, index, data[index * PART_BYTES:(index + 1) * PART_BYTES], phone_id)
    return response


@pytest.fixture
def stored(scanning):
    """A complete video: (device, its alert's id, its bytes)."""
    device, phone = scanning
    data = _video()
    _report_video(phone)
    assert _upload_video(phone, data).get_json()["stored"] is True
    return device, _row()["alert_id"], data


def _url(device: int, alert: int) -> str:
    return f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/video"


def _looks() -> list[str]:
    return [message for _severity, message in _events() if "looked at the video" in message]


def test_a_flagged_video_is_kept_encrypted_as_a_video(stored, signed_in):
    device, alert, data = stored

    assert _row()["content_type"] == "video/mp4" and _row()["sha256"] is None
    opened = signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/open").get_json()["alert"]
    assert opened["photo"]["state"] == "stored" and opened["photo"]["video"] is True
    assert any("The video of safety alert" in message for _severity, message in _events())


def test_a_video_may_be_larger_than_a_photo(scanning):
    _device, phone = scanning
    _report_video(phone)
    large = 400 * 1024 * 1024

    response = phone.send("POST", "/safety/media/m-1", {"size_bytes": large, "sha256": "b" * 64, "video": True})

    assert response.status_code == 200 and response.get_json()["parts"] == -(-large // PART_BYTES)


def test_a_video_over_500_mb_is_refused(scanning):
    _device, phone = scanning
    _report_video(phone)

    response = phone.send("POST", "/safety/media/m-1", {"size_bytes": 501 * 1024 * 1024, "sha256": "b" * 64,
                                                       "video": True})

    assert response.status_code == 400 and _row() is None


def test_a_photos_alert_takes_no_video_and_a_videos_takes_no_photo(scanning):
    _device, phone = scanning
    _report(phone, phone_id="p-1")
    _report_video(phone, phone_id="v-1")

    assert _code(_announce_video(phone, _video(), "p-1")) == "managed.safety.no_media_wanted"
    assert _code(_announce(phone, _photo(), "v-1")) == "managed.safety.no_media_wanted"
    assert _row("p-1") is None and _row("v-1") is None


def test_a_sexual_path_video_takes_no_file(scanning):
    _device, phone = scanning
    response = phone.send("POST", "/safety/alerts", {"alerts": [
        _alert("s-1", kind="sexual_path", category="nudity", **VIDEO_RECORD)]})
    assert response.status_code == 200

    assert _code(_announce_video(phone, _video(), "s-1")) == "managed.safety.no_media_wanted"


def test_a_video_too_large_sends_its_flagged_frame_as_a_photo(scanning, signed_in):
    device, phone = scanning
    response = phone.send("POST", "/safety/alerts", {"alerts": [
        _alert("f-1", kind="other_flag", category="weapons", **VIDEO_RECORD, frame_only=True)]})
    assert response.status_code == 200

    assert _code(_announce_video(phone, _video(), "f-1")) == "managed.safety.no_media_wanted"
    photo = _photo()
    response = _announce(phone, photo, "f-1", rotation=1)
    for index in range(response.get_json()["parts"]):
        response = _part(phone, index, photo[index * PART_BYTES:(index + 1) * PART_BYTES], "f-1")
    assert response.get_json()["stored"] is True

    alert = _row("f-1")["alert_id"]
    opened = signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/open").get_json()["alert"]
    assert opened["photo"]["video"] is False and opened["record"]["frame_only"] is True
    assert signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/photo").status_code == 200
    assert signed_in.get(_url(device, alert)).status_code == 404
    deleted = signed_in.delete(f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/photo").get_json()
    assert deleted["notice"]["code"] == "managed.safety.photo_deleted"


def test_a_video_that_changed_after_its_check_takes_no_file(scanning):
    _device, phone = scanning
    response = phone.send("POST", "/safety/alerts", {"alerts": [
        _alert("c-1", kind="other_flag", category="weapons", **VIDEO_RECORD, file_changed=True)]})
    assert response.status_code == 200

    assert _code(_announce_video(phone, _video(), "c-1")) == "managed.safety.no_media_wanted"
    assert _code(_announce(phone, _photo(), "c-1", rotation=1)) == "managed.safety.no_media_wanted"
    assert _row("c-1") is None


@pytest.mark.parametrize("data", [
    pytest.param(video(moov_extra=box(b"udta", box(b"\xa9xyz", b"+40.7-074.0/"))), id="with-its-place"),
    pytest.param(video(mdat_extra=b"hidden"), id="with-hidden-bytes"),
    pytest.param(_photo(), id="a-photo-called-a-video"),
])
def test_a_video_that_isnt_plain_is_destroyed(scanning, data):
    _device, phone = scanning
    _report_video(phone)

    response = _upload_video(phone, data)

    assert response.status_code == 400 and _code(response) == "managed.safety.media_refused"
    assert _row()["token"] is None


def test_a_video_is_never_opened_whole(scanning, monkeypatch):
    _device, phone = scanning
    _report_video(phone)
    monkeypatch.setattr(SafetyVault, "open", lambda *_args: pytest.fail("a video was opened whole"))

    assert _upload_video(phone, _video()).get_json()["stored"] is True


def test_the_player_gets_a_range_at_a_time(stored, signed_in):
    device, alert, data = stored

    first = signed_in.get(_url(device, alert), headers={"Range": "bytes=0-"})
    across = signed_in.get(_url(device, alert), headers={"Range": f"bytes={PART_BYTES - 50}-{PART_BYTES + 49}"})

    assert first.status_code == 206 and first.data == data[:VIDEO_RANGE_BYTES]
    assert first.headers["Content-Range"] == f"bytes 0-{len(first.data) - 1}/{len(data)}"
    assert (first.mimetype, first.headers["Accept-Ranges"]) == ("video/mp4", "bytes")
    assert across.status_code == 206 and across.data == data[PART_BYTES - 50:PART_BYTES + 50]


def test_no_range_asked_starts_at_the_start(stored, signed_in):
    device, alert, data = stored

    response = signed_in.get(_url(device, alert))

    assert response.status_code == 206 and response.data == data[:VIDEO_RANGE_BYTES]


@pytest.mark.parametrize("asked", ["bytes=999999999-", "bytes=0-9,20-29", "items=0-9"])
def test_a_range_it_doesnt_have_is_refused(stored, signed_in, asked):
    device, alert, _ = stored

    assert signed_in.get(_url(device, alert), headers={"Range": asked}).status_code == 416


def test_a_player_watching_is_one_look_in_events(stored, signed_in):
    device, alert, _ = stored

    for start in (0, PART_BYTES, 2 * PART_BYTES):
        signed_in.get(_url(device, alert), headers={"Range": f"bytes={start}-"})

    assert _looks() == [f"admin looked at the video of safety alert {alert} on Spare phone."]


def test_a_look_that_cant_be_recorded_shows_nothing(stored, monkeypatch):
    device, alert, _ = stored
    opened = []

    def refuse(*_args, **_kwargs):
        raise RuntimeError("Events can't be written")

    monkeypatch.setattr(system_events, "log_event", refuse)
    monkeypatch.setattr(SafetyVault, "open_part", lambda *args: opened.append(args) or b"")

    with pytest.raises(RuntimeError):
        _with_conn(lambda conn: SafetyMedia(conn).view_video(device, alert, 0, "admin"))
    assert opened == []


def test_the_photo_viewer_wont_open_a_video_nor_the_player_a_photo(stored, scanning, signed_in):
    device, alert, _ = stored
    _device, phone = scanning
    _report(phone, phone_id="p-1")
    photo = _photo()
    response = _announce(phone, photo, "p-1")
    for index in range(response.get_json()["parts"]):
        _part(phone, index, photo[index * PART_BYTES:(index + 1) * PART_BYTES], "p-1")

    photo_alert = _row("p-1")["alert_id"]
    assert signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/photo").status_code == 404
    assert signed_in.get(_url(device, photo_alert)).status_code == 404


def test_deleting_a_video_says_so(stored, signed_in):
    device, alert, _ = stored

    response = signed_in.delete(f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/photo")

    assert response.get_json()["notice"]["code"] == "managed.safety.video_deleted"
    assert _row()["token"] is None
    assert any(message.endswith(f"deleted the video of safety alert {alert} on Spare phone.")
               for _severity, message in _events())


def test_only_a_signed_in_admin(stored, api_app):
    device, alert, data = stored

    response = api_app.test_client().get(_url(device, alert))

    assert response.status_code == 401 and data[:PART_BYTES] not in response.data


def test_never_on_the_kids_front_nor_under_another_device(stored, signed_in):
    device, alert, data = stored
    other = _with_conn(lambda conn: conn.execute(
        "INSERT INTO devices (mac_address, created_at) VALUES ('02:00:00:00:00:77', ?)", (db.now_iso(),)).lastrowid)

    assert signed_in.get(_url(device, alert), headers=KIDS_FRONT).status_code == 404
    assert signed_in.get(_url(other, alert)).status_code == 404


def test_watching_works_from_away_like_a_photo():
    """A read: every read is allowed from away (webapi/remote_policy.py)."""
    assert "get_device_managed_safety_video" not in remote_policy.at_home_only()


def test_a_range_never_reaches_a_temporary_file(scanning, signed_in, api_app, serve):
    device, phone = scanning
    data = video([Track(b"vide", [2_000_000] * 3, [1, 1, 1])])
    _report_video(phone)
    assert _upload_video(phone, data).get_json()["stored"] is True
    alert = _row()["alert_id"]
    cookie = signed_in.client.get_cookie("og_session")
    server = serve(api_app)

    status, body, headers = server.get(_url(device, alert), {"Cookie": f"og_session={cookie.value}",
                                                            "Range": "bytes=0-"})

    assert status == 206 and body == data[:VIDEO_RANGE_BYTES] and len(body) == VIDEO_RANGE_BYTES
    assert headers["Cache-Control"] == "no-store" and headers["Content-Length"] == str(len(body))
    assert server.spills == []


def test_a_range_is_at_most_four_megabytes():
    assert safety_media.VIDEO_RANGE_BYTES == 4 * 1024 * 1024


def test_the_list_says_which_file_is_a_video(scanning, signed_in):
    device, phone = scanning
    response = phone.send("POST", "/safety/alerts", {"alerts": [
        _alert("v-1", kind="other_flag", category="weapons", **VIDEO_RECORD),
        _alert("f-1", kind="other_flag", category="weapons", **VIDEO_RECORD, frame_only=True),
        _alert("p-1", kind="other_flag", category="weapons")]})
    assert response.status_code == 200

    assert sorted(alert["found_in"] for alert in _list(signed_in, device)) == ["picture", "video", "video"]

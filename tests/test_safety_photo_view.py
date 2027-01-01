"""A parent looking at, and deleting, a photo safety scanning sent (internal #534
slice 2f-2, the internal design notes 7.4): admins only, every look an
Events entry written first, nothing cached, and no other alert's photo."""
from __future__ import annotations

import http.client
import threading
from datetime import datetime, timedelta

import pytest
import waitress
from waitress.buffers import TempfileBasedBuffer
from waitress.task import WSGITask

import dashboard
import db
import system_events
from services import safety_media
from services.result import ServiceError
from services.safety_vault import SafetyVault
from test_managed_devices import KIDS_FRONT, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready  # noqa: F401
from test_safety_findings import _events, _list, _mark, sender  # noqa: F401 -- fixture
from test_safety_media import (  # noqa: F401 -- fixtures
    _announce, _code, _files, _part, _photo, _report, _row, _upload, scanning, volumes,
)
from webapi import remote_policy

LARGE_PARTS = 33
ANSWER_WAIT_SECONDS = 30


class RealServer:
    """The dashboard's own web server, and every temporary file it makes for an answer."""

    def __init__(self, app, monkeypatch):
        self.spills = []
        self._answered = threading.Event()
        new_file = TempfileBasedBuffer.newfile
        monkeypatch.setattr(TempfileBasedBuffer, "newfile",
                            lambda buffer: self.spills.append(buffer) or new_file(buffer))
        service = WSGITask.service
        monkeypatch.setattr(WSGITask, "service", lambda task: self._serve(service, task))
        self._server = waitress.create_server(app, **dashboard._waitress_options("127.0.0.1", 0))
        threading.Thread(target=self._server.run, daemon=True).start()

    def _serve(self, service, task) -> None:
        try:
            service(task)
        finally:
            self._answered.set()

    def post(self, path: str, headers: dict) -> tuple[int, bytes, dict]:
        return self.ask("POST", path, {"Content-Type": "application/json", **headers}, b"{}")

    def get(self, path: str, headers: dict) -> tuple[int, bytes, dict]:
        return self.ask("GET", path, headers)

    def ask(self, method: str, path: str, headers: dict, body: bytes | None = None) -> tuple[int, bytes, dict]:
        """Read only once the server holds the whole answer, as it does for a phone that reads slowly."""
        self._answered.clear()
        connection = http.client.HTTPConnection("127.0.0.1", self._server.effective_port,
                                                timeout=ANSWER_WAIT_SECONDS)
        connection.request(method, path, body=body, headers=headers)
        assert self._answered.wait(ANSWER_WAIT_SECONDS)

        response = connection.getresponse()
        body = response.read()
        connection.close()
        return response.status, body, dict(response.headers)

    def close(self) -> None:
        self._server.close()


@pytest.fixture
def serve(monkeypatch):
    servers = []

    def start(app) -> RealServer:
        servers.append(RealServer(app, monkeypatch))
        return servers[-1]

    yield start
    for server in servers:
        server.close()


@pytest.fixture
def stored(scanning):
    """A complete photo: (device, its alert's id, its bytes)."""
    device, phone = scanning
    photo = _photo(parts=2)
    _report(phone)
    assert _upload(phone, photo).get_json()["stored"] is True
    return device, _row()["alert_id"], photo


def _url(device: int, alert: int) -> str:
    return f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/photo"


def _kept_until(alert: int) -> str:
    received = _with_conn(lambda conn: conn.execute(
        "SELECT received_at FROM managed_safety_alerts WHERE id = ?", (alert,)).fetchone()[0])
    return (datetime.fromisoformat(received) + timedelta(days=14)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _messages() -> list[str]:
    return [message for _severity, message in _events()]


def _state(alert: int) -> str:
    return _with_conn(lambda conn: conn.execute(
        "SELECT state FROM managed_safety_alerts WHERE id = ?", (alert,)).fetchone()[0])


def test_an_admin_sees_the_photo_and_events_says_who(stored, signed_in):
    device, alert, photo = stored

    response = signed_in.post(_url(device, alert))

    assert (response.status_code, response.data, response.mimetype) == (200, photo, "image/png")
    looks = [message for message in _messages() if "looked at the photo" in message]
    assert len(looks) == 1 and looks[0].endswith(f"looked at the photo of safety alert {alert} on Spare phone.")


def test_every_look_is_its_own_events_entry(stored, signed_in):
    device, alert, _ = stored

    for _look in range(3):
        signed_in.post(_url(device, alert))

    assert sum("looked at the photo" in message for message in _messages()) == 3


def test_a_look_that_cant_be_recorded_shows_nothing(stored, monkeypatch):
    device, alert, photo = stored
    opened = []

    def refuse(*_args, **_kwargs):
        raise RuntimeError("Events can't be written")

    monkeypatch.setattr(system_events, "log_event", refuse)
    monkeypatch.setattr(SafetyVault, "open", lambda *args: opened.append(args) or photo)

    with pytest.raises(RuntimeError):
        _with_conn(lambda conn: safety_media.SafetyMedia(conn).view(device, alert, "admin"))
    assert opened == []


def test_nothing_keeps_or_runs_the_photo(stored, signed_in):
    device, alert, _ = stored

    headers = signed_in.post(_url(device, alert)).headers

    assert headers["Cache-Control"] == "no-store"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Content-Disposition"] == "attachment"
    assert headers["Content-Security-Policy"] == "default-src 'none'; sandbox"
    assert "ETag" not in headers and "Last-Modified" not in headers


def test_a_get_shows_nothing(stored, signed_in):
    """A GET could be prefetched, cached or embedded."""
    device, alert, _ = stored

    assert signed_in.get(_url(device, alert)).status_code == 405
    assert not any("looked at" in message for message in _messages())


@pytest.mark.parametrize("method", ["post", "delete"])
def test_only_a_signed_in_admin(stored, api_app, method):
    device, alert, photo = stored

    response = getattr(api_app.test_client(), method)(_url(device, alert), json={})

    assert response.status_code == 401 and photo not in response.data
    assert _row()["token"] is not None


@pytest.mark.parametrize("method", ["post", "delete"])
def test_never_on_the_kids_front(stored, signed_in, method):
    device, alert, photo = stored

    response = getattr(signed_in, method)(_url(device, alert), headers=KIDS_FRONT, json={})

    assert response.status_code == 404 and photo not in response.data
    assert _row()["token"] is not None


@pytest.mark.parametrize("method", ["post", "delete"])
def test_not_under_another_device(stored, signed_in, method):
    device, alert, photo = stored
    other = _with_conn(lambda conn: conn.execute(
        "INSERT INTO devices (mac_address, created_at) VALUES ('02:00:00:00:00:77', ?)", (db.now_iso(),)).lastrowid)

    response = getattr(signed_in, method)(_url(other, alert))

    assert response.status_code == 404 and photo not in response.data
    assert _row()["token"] is not None


@pytest.mark.parametrize("method", ["post", "delete"])
@pytest.mark.parametrize("kind, category", [
    pytest.param("sexual_path", "nudity", id="sexual-path"),
    pytest.param("sexual_path", "weapons", id="sexual-path-named-weapons"),
    pytest.param("other_flag", "violence", id="violence"),
])
def test_never_of_any_other_alert_even_if_a_row_says_so(stored, signed_in, method, kind, category):
    device, alert, photo = stored
    _with_conn(lambda conn: conn.execute("UPDATE managed_safety_alerts SET kind = ?, category = ?", (kind, category)))

    response = getattr(signed_in, method)(_url(device, alert))

    assert (response.status_code, _code(response)) == (404, "managed.safety.no_photo")
    assert photo not in response.data


def test_not_one_still_on_its_way(scanning, signed_in):
    device, phone = scanning
    photo = _photo(parts=2)
    _report(phone)
    _announce(phone, photo)
    _part(phone, 0, photo[:safety_media.PART_BYTES])
    alert = _row()["alert_id"]

    assert _code(signed_in.post(_url(device, alert))) == "managed.safety.no_photo"
    opened = signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/open").get_json()["alert"]
    assert opened["photo"] == {"state": "receiving", "rotation": 6, "video": False, "transcript": None,
                               "kept_until": _kept_until(alert)}


def test_a_damaged_photo_is_an_error_not_a_picture(stored, signed_in, volumes):
    device, alert, _ = stored
    part = volumes[0] / _row()["token"] / "0"
    stored_bytes = part.read_bytes()
    part.write_bytes(stored_bytes[:-1] + bytes([stored_bytes[-1] ^ 0xFF]))  # always a different byte

    response = signed_in.post(_url(device, alert))

    assert (response.status_code, _code(response)) == (503, "managed.safety.no_vault")


def test_deleting_destroys_it_marks_it_reviewed_and_says_who(stored, signed_in, volumes):
    device, alert, _ = stored

    response = signed_in.delete(_url(device, alert))

    assert (response.status_code, response.get_json()["notice"]["code"]) == (200, "managed.safety.photo_deleted")
    assert [_files(folder) for folder in volumes] == [[], []]
    assert _state(alert) == "reviewed"
    assert _messages()[-1].endswith(f"deleted the photo of safety alert {alert} on Spare phone.")
    assert _code(signed_in.post(_url(device, alert))) == "managed.safety.no_photo"
    assert _code(signed_in.delete(_url(device, alert))) == "managed.safety.no_photo"


def test_deleting_keeps_what_a_parent_marked_before(stored, signed_in):
    device, alert, _ = stored
    _mark(signed_in, alert, state="talked")

    signed_in.delete(_url(device, alert))

    assert _state(alert) == "talked"


def test_deleting_keeps_the_alerts_text(stored, signed_in):
    device, alert, _ = stored
    signed_in.delete(_url(device, alert))

    opened = signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/open").get_json()["alert"]

    assert opened["photo"] == {"state": "deleted", "rotation": 6, "video": False, "transcript": None,
                               "kept_until": _kept_until(alert)}
    assert opened["record"]["folder"] == "DCIM/Camera/"


def test_an_alert_says_whether_its_photo_is_here(stored, signed_in, scanning):
    device, alert, _ = stored
    _device, phone = scanning
    _report(phone, "m-2", category="violence")

    def opened(alert_id):
        return signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert_id}/open").get_json()["alert"]

    assert opened(alert)["photo"] == {"state": "stored", "rotation": 6, "video": False, "transcript": None,
                               "kept_until": _kept_until(alert)}
    violence = next(a["id"] for a in _list(signed_in, device) if a["category"] == "violence")
    assert opened(violence)["photo"] is None


def test_the_list_and_the_open_answer_never_hold_the_photo_or_its_name(stored, signed_in):
    device, alert, _ = stored
    token = _row()["token"]
    base = f"/api/v1/devices/{device}/managed/safety/alerts"

    for response in (signed_in.get("/api/v1/safety-alerts"), signed_in.post(f"{base}/{alert}/open")):
        assert token not in response.get_data(as_text=True)
        assert len(response.data) < 4096


def test_looking_and_deleting_work_from_away_like_opening_an_alert():
    assert {"post_device_managed_safety_photo", "delete_device_managed_safety_photo",
            "post_device_managed_safety_alert_open"} <= set(remote_policy.REMOTE_OK)


def test_a_failed_deletion_never_counts_as_reviewed(stored, monkeypatch):
    """The photo is destroyed before the alert is marked."""
    device, alert, _ = stored

    def refuse(*_args):
        raise ServiceError("managed.safety.no_vault", "x", status=503)

    monkeypatch.setattr(SafetyVault, "destroy", refuse)
    with pytest.raises(ServiceError):
        _with_conn(lambda conn: safety_media.SafetyMedia(conn).delete(device, alert, "admin"))
    assert _state(alert) == "new"


def test_a_large_photo_never_reaches_a_temporary_file(scanning, signed_in, api_app, serve):
    device, phone = scanning
    photo = _photo(parts=LARGE_PARTS)
    _report(phone)
    assert _upload(phone, photo).get_json()["stored"] is True
    cookie = signed_in.client.get_cookie("og_session")
    server = serve(api_app)

    status, body, headers = server.post(_url(device, _row()["alert_id"]), {
        "Cookie": f"og_session={cookie.value}", "X-CSRF-Token": signed_in.csrf_token})

    assert status == 200 and body == photo
    assert headers["Content-Length"] == str(len(photo))
    assert (headers["Cache-Control"], headers["Content-Disposition"]) == ("no-store", "attachment")
    assert server.spills == []


def test_control_an_ordinary_large_answer_does_reach_one(serve):
    """What the test above would see if the photo were an ordinary answer."""
    answer = bytes(LARGE_PARTS * safety_media.PART_BYTES)

    def app(_environ, start_response):
        start_response("200 OK", [("Content-Length", str(len(answer)))])
        return [answer]

    server = serve(app)

    assert server.post("/", {})[1] == answer
    assert server.spills

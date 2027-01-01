"""Transcripts of the flagged videos the box holds (internal #534 step 4d,
services/safety_transcripts.py): one job at a time while the box can spare
it, paused while it can't, the answer sealed beside the video, its
categories on the alert, and the job's key gone once it's answered."""
from __future__ import annotations

import base64
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

import backup
import db
from deploy_copy import DeployCopy
from services import safety_transcripts
from services.safety_transcripts import JobFolder, Transcripts, TranscriptGate
from services.safety_vault import SafetyVault
from test_managed_devices import KIDS_FRONT, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready  # noqa: F401
from test_safety_findings import _alert, _events, _mark, sender  # noqa: F401 -- fixture
from test_safety_media import _holding, _row, scanning, volumes  # noqa: F401
from test_safety_video import VIDEO_RECORD, _report_video, _upload_video, _video, stored  # noqa: F401

VIDEO_MARKER = b"OPTIGATE-VIDEO-CANARY-5c2e8d"
WORDS_MARKER = "optigate transcript canary 9b41f0"

LINES = [{"start_ms": 0, "end_ms": 2500, "text": "first line", "categories": []},
         {"start_ms": 2500, "end_ms": 4000, "text": "second line", "categories": ["bullying"]}]


class _Gate:
    def __init__(self) -> None:
        self.hot = False
        self.spare = True

    def alarm(self) -> bool:
        return self.hot

    def may_start(self) -> bool:
        return self.spare and not self.hot


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    folder = tmp_path / "safety-jobs"
    folder.mkdir()
    monkeypatch.setattr(safety_transcripts, "JOBS", folder)
    (folder / "heartbeat").write_text(str(int(time.time())))
    return folder


def _step(gate: _Gate | None = None) -> None:
    _with_conn(lambda conn: Transcripts(conn, gate=gate or _Gate()).step())


def _job(jobs) -> dict:
    return json.loads((jobs / "job.json").read_text())


def _answer(jobs, **result) -> None:
    (jobs / "result.json").write_text(json.dumps({"id": _job(jobs)["id"], **result}))


def _media(alert: int) -> dict:
    return _with_conn(lambda conn: dict(conn.execute(
        "SELECT transcript, transcript_tries, token FROM managed_safety_media WHERE alert_id = ?", (alert,)).fetchone()))


def _url(device: int, alert: int) -> str:
    return f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/transcript"


def test_a_stored_video_is_left_as_one_job_with_its_own_key(stored, jobs):
    _device, alert, data = stored

    _step()

    job = _job(jobs)
    assert (job["id"], job["size"], job["parts"]) == (alert, len(data), 4)
    assert base64.b64decode(job["key"]) and len(base64.b64decode(job["key"])) == 32
    assert job["key"] == SafetyVault().key(_media(alert)["token"])
    assert _media(alert)["transcript"] == "working" and _media(alert)["transcript_tries"] == 1
    _step()
    assert _media(alert)["transcript_tries"] == 1


def test_no_job_without_a_worker_or_while_the_box_is_busy(stored, jobs):
    _device, alert, _data = stored
    (jobs / "heartbeat").write_text(str(int(time.time()) - 600))
    _step()
    assert not (jobs / "job.json").exists()

    (jobs / "heartbeat").write_text(str(int(time.time())))
    gate = _Gate()
    gate.spare = False
    _step(gate)
    assert not (jobs / "job.json").exists() and _media(alert)["transcript"] is None


def test_the_answer_is_sealed_beside_the_video_and_the_job_goes(stored, jobs, signed_in):
    device, alert, _data = stored
    _step()
    _answer(jobs, segments=LINES, abuse_model=True)

    _step()

    assert not (jobs / "job.json").exists() and not (jobs / "result.json").exists()
    assert _media(alert)["transcript"] == "done"
    sealed = SafetyVault().open_named(_media(alert)["token"], SafetyVault.TRANSCRIPT)
    assert json.loads(sealed)["segments"][1]["text"] == "second line"
    shown = signed_in.get(_url(device, alert))
    assert shown.status_code == 200 and shown.headers["Cache-Control"] == "no-store"
    assert shown.get_json() == {"state": "done", "segments": LINES}
    assert any(message.endswith(f"looked at the transcript of safety alert {alert} on Spare phone.")
               for _severity, message in _events())


def test_its_words_never_reach_the_database(stored, jobs):
    _device, alert, _data = stored
    _step()
    _answer(jobs, segments=LINES, abuse_model=True)
    _step()

    def everything(conn) -> str:
        return " ".join(str(value) for table in ("managed_safety_alerts", "managed_safety_media", "system_events")
                        for row in conn.execute(f"SELECT * FROM {table}") for value in tuple(row))

    assert "second line" not in _with_conn(everything)


def test_a_flag_heard_makes_the_alert_new_again_and_pushes(stored, jobs, signed_in, sender):
    device, alert, _data = stored
    _mark(signed_in, alert, state="reviewed")
    signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/open")
    pushed = len(sender.sent)
    _step()
    _answer(jobs, segments=LINES, abuse_model=True)

    _step()

    opened = signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/open").get_json()["alert"]
    assert opened["heard"] == ["bullying"] and opened["state"] == "new"
    assert opened["photo"]["transcript"] == "done"
    assert len(sender.sent) == pushed + 1
    assert any("heard bullying in the video of alert" in message for _severity, message in _events())


def test_a_category_turned_off_is_not_heard(stored, jobs, signed_in, sender):
    device, alert, _data = stored
    assert signed_in.put(f"/api/v1/devices/{device}/managed/safety/categories",
                         json={"category": "bullying", "handling": "off"}).status_code == 200
    pushed = len(sender.sent)
    _step()
    _answer(jobs, segments=LINES, abuse_model=True)

    _step()

    opened = signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/open").get_json()["alert"]
    assert opened["heard"] == [] and len(sender.sent) == pushed


def test_a_video_without_sound_has_none(stored, jobs):
    _device, alert, _data = stored
    _step()
    _answer(jobs, error="no_sound")

    _step()

    assert _media(alert)["transcript"] == "none"


@pytest.mark.parametrize("answer", [
    pytest.param({"error": "failed"}, id="failed"),
    pytest.param({"segments": [{"start_ms": 0, "end_ms": 1, "text": "x", "categories": ["nudity"]}]}, id="nudity"),
    pytest.param({"segments": [{"start_ms": -1, "end_ms": 1, "text": "x", "categories": []}]}, id="bad-time"),
    pytest.param({"segments": "lines"}, id="not-a-list"),
])
def test_a_failed_job_is_tried_three_times(stored, jobs, answer):
    _device, alert, _data = stored
    for _ in range(3):
        _step()
        _answer(jobs, **answer)
        _step()

    assert _media(alert)["transcript"] == "failed" and _media(alert)["transcript_tries"] == 3
    _step()
    assert not (jobs / "job.json").exists()


def test_a_worker_that_stops_mid_job_gets_it_again_later(stored, jobs):
    _device, alert, _data = stored
    _step()
    (jobs / "heartbeat").write_text(str(int(time.time()) - 600))

    _step()

    assert not (jobs / "job.json").exists() and _media(alert)["transcript"] is None
    (jobs / "heartbeat").write_text(str(int(time.time())))
    _step()
    assert _job(jobs)["id"] == alert and _media(alert)["transcript_tries"] == 2


def test_a_job_lost_with_its_folder_is_tried_again(stored, jobs):
    _device, alert, _data = stored
    _step()
    (jobs / "job.json").unlink()

    _step()

    assert _job(jobs)["id"] == alert and _media(alert)["transcript"] == "working"
    assert _media(alert)["transcript_tries"] == 2


def test_an_answer_for_an_earlier_job_leaves_the_waiting_one(stored, jobs):
    _device, alert, _data = stored
    _step()
    (jobs / "result.json").write_text(json.dumps({"id": alert + 1000, "error": "stopped"}))

    _step()

    assert _job(jobs)["id"] == alert and not (jobs / "result.json").exists()
    assert (_media(alert)["transcript"], _media(alert)["transcript_tries"]) == ("working", 1)


def test_a_refused_job_counts_a_try(stored, jobs):
    _device, alert, _data = stored
    _step()
    (jobs / "result.json").write_text(json.dumps({"id": None, "error": "bad_job"}))

    _step()

    assert _media(alert)["transcript_tries"] == 2 and _job(jobs)["id"] == alert


def test_a_video_whose_key_wont_open_ends_failed_without_holding_up_the_rest(stored, jobs):
    _device, alert, _data = stored
    key_file = SafetyVault()._key_file(_media(alert)["token"])
    key_file.write_text(key_file.read_text(encoding="ascii")[:-8] + "AAAAAAA=", encoding="ascii")

    for _ in range(3):
        _step()

    assert not (jobs / "job.json").exists()
    assert (_media(alert)["transcript"], _media(alert)["transcript_tries"]) == ("failed", 3)


def test_a_running_job_waits_while_the_box_is_hot(stored, jobs):
    gate = _Gate()
    _step(gate)
    gate.hot = True

    _step(gate)
    assert (jobs / "pause").exists()

    gate.hot = False
    _step(gate)
    assert not (jobs / "pause").exists()


def test_deleting_the_video_takes_its_job_away(stored, jobs, signed_in):
    device, alert, _data = stored
    _step()

    signed_in.delete(f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/photo")

    assert not (jobs / "job.json").exists()
    assert signed_in.get(_url(device, alert)).status_code == 404


def test_an_answer_for_a_deleted_video_is_dropped(stored, jobs, signed_in):
    device, alert, _data = stored
    _step()
    answer = {"id": alert, "segments": LINES}
    signed_in.delete(f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/photo")
    (jobs / "result.json").write_text(json.dumps(answer))

    _step()

    assert _media(alert)["token"] is None and _media(alert)["transcript"] == "working"
    assert not (jobs / "result.json").exists()


def test_a_frame_only_alert_and_a_photo_get_no_transcript(scanning, jobs):
    _device, phone = scanning
    response = phone.send("POST", "/safety/alerts", {"alerts": [
        _alert("f-1", kind="other_flag", category="weapons", **VIDEO_RECORD, frame_only=True)]})
    assert response.status_code == 200

    _step()

    assert not (jobs / "job.json").exists()


def test_the_transcript_waits_until_it_is_made(stored, jobs, signed_in):
    device, alert, _data = stored

    assert signed_in.get(_url(device, alert)).get_json() == {"state": "waiting", "segments": []}
    _step()
    assert signed_in.get(_url(device, alert)).get_json() == {"state": "working", "segments": []}
    assert not any("looked at the transcript" in message for _severity, message in _events())


@pytest.mark.parametrize("wanted, shown", [("no", "no_checker"), ("yes", "waiting")])
def test_a_box_without_the_checker_says_no_transcript_will_come(stored, jobs, signed_in, monkeypatch, wanted, shown):
    device, alert, _data = stored
    (jobs / "heartbeat").unlink()
    monkeypatch.setenv("SAFETY_CHECKER", wanted)

    opened = signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/open").get_json()["alert"]

    assert opened["photo"]["transcript"] == shown


def test_only_a_signed_in_admin_and_only_this_phones_video(stored, api_app, signed_in):
    device, alert, _data = stored

    assert api_app.test_client().get(_url(device, alert)).status_code == 401
    assert signed_in.get(_url(device + 1, alert)).status_code in (403, 404)


class _Device:
    def __init__(self, state="ok", warnings=(), busy=5.0):
        self.view = {"state": state, "warnings": list(warnings), "report": {"cpu": {"busy": busy}}}

    def __call__(self) -> dict:
        return self.view


def _gate(conn, device: _Device, hour: int = 14) -> tuple[bool, bool]:
    gate = TranscriptGate(conn, device, lambda: datetime(2026, 12, 2, hour, 0, tzinfo=timezone.utc))
    return gate.may_start(), gate.alarm()


def test_the_gate_starts_when_idle_or_quiet_and_waits_on_alarms(conn):
    assert _gate(conn, _Device()) == (True, False)
    assert _gate(conn, _Device(busy=80.0)) == (False, False)
    assert _gate(conn, _Device(busy=80.0), hour=3) == (True, False)
    assert _gate(conn, _Device(warnings=[{"key": "temp:cpu Package"}])) == (False, True)
    assert _gate(conn, _Device(warnings=[{"key": "mem"}])) == (False, True)
    assert _gate(conn, _Device(warnings=[{"key": "disk:/"}])) == (True, False)
    assert _gate(conn, _Device(state="stale")) == (False, True)
    unknown = _Device(state="not_installed")
    unknown.view["report"] = None
    assert _gate(conn, unknown) == (False, True)


def test_quiet_hours_are_the_households(conn):
    db.set_setting(conn, "household_time_zone", "America/New_York")

    assert _gate(conn, _Device(busy=80.0), hour=3) == (False, False)
    assert _gate(conn, _Device(busy=80.0), hour=8) == (True, False)


def test_the_gate_waits_while_dns_is_in_trouble(conn):
    db.set_setting(conn, "dns_server_alert", json.dumps(
        {"problem": "down", "message": "DNS is down", "since": "2026-12-02T14:00:00Z"}))

    assert _gate(conn, _Device()) == (False, True)


def test_the_job_folder_writes_whole_files_only(tmp_path):
    folder = JobFolder(tmp_path)
    folder.leave(1, "a" * 32, 1, 10, "a2V5")

    assert json.loads((tmp_path / "job.json").read_text())["part_bytes"] == 256 * 1024
    assert oct((tmp_path / "job.json").stat().st_mode)[-3:] in ("600", "666")
    assert not list(tmp_path.glob("*.partial"))
    folder.cancel("b" * 32)
    assert (tmp_path / "job.json").exists()
    folder.cancel("a" * 32)
    assert not (tmp_path / "job.json").exists()


def test_the_canary_video_and_its_words_are_nowhere_readable(scanning, jobs, volumes, tmp_path, caplog, signed_in):
    """A marker video and marker words go through upload, the worker's job, the transcript, every kind
    of copy and deletion (design note 7.2, step 4e). The worker's side is in the container: its tmpfs
    and its layer are searched on the VM."""
    media, keys = volumes
    device, phone = scanning
    plain = _video()
    at = plain.index(b"\x01" * len(VIDEO_MARKER), plain.index(b"mdat"))
    video = plain[:at] + VIDEO_MARKER + plain[at + len(VIDEO_MARKER):]
    words = WORDS_MARKER.encode()

    with caplog.at_level(logging.DEBUG):
        _report_video(phone)
        assert _upload_video(phone, video).get_json()["stored"] is True
        alert = _row()["alert_id"]
        _step()
        key = base64.b64decode(_job(jobs)["key"])
        _answer(jobs, segments=[{"start_ms": 0, "end_ms": 1000, "text": WORDS_MARKER, "categories": ["bullying"]}])
        _step()
        assert signed_in.get(_url(device, alert)).get_json()["segments"][0]["text"] == WORDS_MARKER
        signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/open")

        token = _row()["token"]
        copy = DeployCopy(Path(db.DB_PATH), "pre-canary").make()
        exported = json.dumps(_with_conn(backup.export_config), default=str).encode()
        assert list(jobs.iterdir()) == [jobs / "heartbeat"]
        for secret in (VIDEO_MARKER, words, key):
            assert _holding(tmp_path, secret) == [] and _holding(Path(db.DB_PATH).parent, secret) == []

        signed_in.delete(f"/api/v1/devices/{device}/managed/safety/alerts/{alert}/photo")

    assert not (media / token).exists() and not (keys / f"{token}.key").exists()
    for secret in (VIDEO_MARKER, words, key, token.encode()):
        assert secret not in exported and secret not in copy.read_bytes()
        assert _holding(tmp_path, secret) == [] and _holding(Path(db.DB_PATH).parent, secret) == []
    assert WORDS_MARKER not in caplog.text and VIDEO_MARKER.decode() not in caplog.text and token not in caplog.text

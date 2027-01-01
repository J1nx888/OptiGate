"""Safety scanning's alerts (internal #534 slice 2e, the internal design notes
7.1, 7.2, 7.4 and 7.5): text-only records from the phone, kept once each,
pushed with no content (deletions at most once an hour), on every page's
banner until opened, and every opening or change an Events entry naming who."""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import pytest

import backup
import db
import managed_api
import safety_sweep
from ntfy_sender import NtfyError, NtfySender
from services import safety_findings
from services.alert_numbers import AlertNumbers
from services.device_label import DeviceLabel
from services.phone_safety import EVENT_SOURCE
from services.safety_findings import Finding, SafetyFindings
from test_managed_devices import (  # noqa: F401 -- fixtures
    Phone, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready,
)
from webapi import remote_policy
from webapi.managed_devices import MAX_ALERTS

HASH = "a" * 64
RECORD = {"source": "index", "name": "IMG_20261128_093012.jpg", "folder": "DCIM/Camera/", "mime_type": "image/jpeg", "size_bytes": 2048,
          "width": 4000, "height": 3000, "content_hash": HASH, "level": "STANDARD"}
FOUND_MS = 1_795_800_000_000


class _Sender:
    def __init__(self) -> None:
        self.sent: list[str] = []
        self.refusing = False
        self.set_up = True

    def configured(self) -> bool:
        return self.set_up

    def send(self, message: str, click: str = "") -> None:
        if self.refusing:
            raise NtfyError("ntfy alert not delivered: HTTP 429")
        self.sent.append(message)


@pytest.fixture
def sender(monkeypatch):
    recorder = _Sender()
    monkeypatch.setattr(NtfySender, "from_settings", classmethod(lambda cls, conn, **kwargs: recorder))
    return recorder


def _alert(phone_id: str, kind: str = "sexual_path", category: str | None = "nudity", **record) -> dict:
    return {"id": phone_id, "kind": kind, "category": category, "found_ms": FOUND_MS, "record": {**RECORD, **record}}


def _deletion(phone_id: str) -> dict:
    return {"id": phone_id, "kind": "deleted_unscanned", "category": None, "found_ms": FOUND_MS,
            "record": {"source": "index", "name": "IMG_1.jpg", "folder": "DCIM/Camera/", "size_bytes": 2048,
                       "vanished_ms": FOUND_MS + 1}}


def _expired(phone_id: str) -> dict:
    return {"id": phone_id, "kind": "queue_expired", "category": None, "found_ms": FOUND_MS, "record": {}}


def _send(phone, *alerts):
    return phone.send("POST", "/safety/alerts", {"alerts": list(alerts)})


def _list(client, device) -> list[dict]:
    """The phone's own among every phone's, as its page picks them."""
    alerts = client.get("/api/v1/safety-alerts").get_json()["alerts"]
    return [alert for alert in alerts if alert["device_id"] == device]


def _mark(client, *alert_ids: int, **change):
    return client.put("/api/v1/safety-alerts/marks", json={"ids": list(alert_ids), **change})


def _banner(client) -> list[dict]:
    return client.get("/api/v1/meta").get_json()["safety_findings"]


def _events() -> list[tuple[str, str]]:
    return _with_conn(lambda conn: [(r["severity"], r["message"]) for r in conn.execute(
        "SELECT severity, message FROM system_events WHERE source = ? ORDER BY id", (EVENT_SOURCE,))])


def test_a_finding_is_kept_pushed_and_on_the_banner(enrolled, signed_in, sender):
    device, phone = enrolled

    response = _send(phone, _alert("a-1"))

    assert response.status_code == 200, response.get_json()
    assert response.get_json() == {"received": ["a-1"]}
    alerts = _list(signed_in, device)
    assert [(a["kind"], a["category"], a["confidence"], a["state"], a["opened"]) for a in alerts] == [
        ("sexual_path", "nudity", "possible", "new", False)]
    assert "record" not in alerts[0]
    assert sender.sent == ["OptiGate: an item on Spare phone was flagged. Open OptiGate."]
    assert _banner(signed_in) == [{"device_id": device, "user_id": None, "label": "Spare phone", "new": 1}]
    alert_id = alerts[0]["id"]
    assert ("error", f"Safety scanning flagged an item on Spare phone (alert {alert_id}).") in _events()


def test_each_finding_is_its_own_events_entry(enrolled, sender):
    """Events drops an error identical to a recent one (internal #97): each entry names its alert."""
    _device, phone = enrolled

    _send(phone, _alert("a-1"))
    _send(phone, _alert("a-2", kind="other_flag", category="drugs"))

    flagged = [message for severity, message in _events() if severity == "error"]
    assert len(flagged) == 2 and flagged[0] != flagged[1]


def test_a_number_is_never_used_again(enrolled, signed_in, sender):
    device, phone = enrolled
    base = f"/api/v1/devices/{device}/managed/safety/alerts"
    _send(phone, _alert("a-1"), _alert("a-2"))
    second, first = (alert["id"] for alert in _list(signed_in, device))

    assert signed_in.delete(f"{base}/{second}").status_code == 200
    _send(phone, _alert("a-3"))
    third = _list(signed_in, device)[0]["id"]
    assert third > second

    for alert_id in (first, third):
        signed_in.delete(f"{base}/{alert_id}")
    _send(phone, _deletion("a-4"))
    assert [alert["id"] for alert in _list(signed_in, device)] == [third + 1]

    _with_conn(lambda conn: conn.execute("UPDATE managed_safety_alerts SET received_at = '2020-01-01T00:00:00Z'"))
    _send(phone, _alert("a-5"))
    assert [alert["id"] for alert in _list(signed_in, device)] == [third + 2]


def test_a_page_left_open_cant_act_on_a_newer_alert(enrolled, signed_in, sender):
    device, phone = enrolled
    base = f"/api/v1/devices/{device}/managed/safety/alerts"
    _send(phone, _alert("a-1"))
    shown = _list(signed_in, device)[0]["id"]
    signed_in.delete(f"{base}/{shown}")
    _send(phone, _alert("a-2"))

    assert signed_in.delete(f"{base}/{shown}").status_code == 404
    assert _mark(signed_in, shown, state="dismissed").status_code == 404
    assert signed_in.post(f"{base}/{shown}/open").status_code == 404
    assert [alert["state"] for alert in _list(signed_in, device)] == ["new"]


def test_a_finding_right_after_one_was_deleted_has_its_own_events_entry(enrolled, signed_in, sender):
    device, phone = enrolled
    _send(phone, _alert("a-1"))
    signed_in.delete(f"/api/v1/devices/{device}/managed/safety/alerts/{_list(signed_in, device)[0]['id']}")
    _send(phone, _alert("a-2"))

    assert len([message for severity, message in _events() if severity == "error"]) == 2


def test_a_record_sent_again_uses_no_number(enrolled, signed_in, sender):
    device, phone = enrolled
    _send(phone, _alert("a-1"))
    _send(phone, _alert("a-1"), _alert("a-1"))
    _send(phone, _alert("a-1"), _alert("a-2"))

    newest, oldest = (alert["id"] for alert in _list(signed_in, device))
    assert newest == oldest + 1


@pytest.mark.parametrize("stored", ["0", "2"])
def test_a_number_already_in_the_table_is_passed_over(enrolled, signed_in, sender, stored):
    """A row from before the numbers were kept, or a counter that was set back."""
    device, phone = enrolled
    _send(phone, _alert("a-1"))
    _with_conn(lambda conn: conn.execute("UPDATE managed_safety_alerts SET id = 9"))
    _with_conn(lambda conn: db.set_setting(conn, AlertNumbers.SETTING, stored))
    _send(phone, _alert("a-2"))

    assert [alert["id"] for alert in _list(signed_in, device)] == [10, 9]


def test_numbers_are_given_out_only_inside_a_transaction(ready):
    def outside(conn):
        with pytest.raises(ValueError):
            AlertNumbers(conn)

    _with_conn(outside)


def test_a_restore_never_sets_the_numbers_back():
    assert AlertNumbers.SETTING in backup.EXCLUDED_SETTINGS


def test_a_batch_that_fails_uses_no_number(enrolled, sender, monkeypatch):
    device, phone = enrolled
    managed_id = _with_conn(lambda conn: conn.execute("SELECT id FROM managed_devices").fetchone()["id"])
    finding = Finding.from_json(_alert("a-1"))

    def broken(_self):
        raise RuntimeError("made up")

    monkeypatch.setattr(SafetyFindings, "prune", broken)

    with pytest.raises(RuntimeError):
        _with_conn(lambda conn: SafetyFindings(conn).receive(managed_id, device, [finding]))

    assert _with_conn(lambda conn: db.get_setting(conn, AlertNumbers.SETTING)) is None


def test_the_push_names_no_category_and_no_detail(enrolled, sender):
    _device, phone = enrolled

    _send(phone, _alert("a-1", kind="other_flag", category="weapons"))

    assert "weapons" not in sender.sent[0] and "DCIM" not in sender.sent[0]


def test_a_record_sent_again_is_kept_once(enrolled, signed_in, sender):
    device, phone = enrolled

    _send(phone, _alert("a-1"))
    again = _send(phone, _alert("a-1"), _alert("a-2", kind="other_flag", category="drugs"))

    assert again.get_json() == {"received": ["a-1", "a-2"]}
    assert len(_list(signed_in, device)) == 2
    assert len(sender.sent) == 2


def test_deletions_push_at_most_once_an_hour(enrolled, sender, monkeypatch):
    _device, phone = enrolled
    now = [datetime.now(timezone.utc)]
    monkeypatch.setattr(managed_api, "SafetyFindings", lambda conn: SafetyFindings(conn, now=lambda: now[0]))

    _send(phone, _deletion("d-1"))
    _send(phone, _deletion("d-2"), _deletion("d-3"))
    now[0] += timedelta(hours=1, minutes=1)
    _send(phone, _deletion("d-4"))

    assert sender.sent == [
        "OptiGate: on Spare phone, 1 item was deleted before it could be checked. Open OptiGate.",
        "OptiGate: on Spare phone, 3 items were deleted before they could be checked. Open OptiGate.",
    ]


def test_a_photo_that_never_reached_the_box_is_an_alert_with_no_content(enrolled, signed_in, sender):
    device, phone = enrolled

    assert _send(phone, _expired("e-1")).get_json() == {"received": ["e-1"]}

    alert = _list(signed_in, device)[0]
    assert (alert["kind"], alert["category"], alert["confidence"]) == ("queue_expired", None, None)
    assert sender.sent == ["OptiGate: a flagged item on Spare phone never reached the box. Open OptiGate."]
    assert ("error", f"1 flagged photo(s) on Spare phone never reached the box (alert {alert['id']}).") in _events()


def test_an_expired_photo_is_no_deletion_and_a_deletion_is_no_expired_photo(enrolled, sender):
    _device, phone = enrolled

    _send(phone, _expired("e-1"))
    _send(phone, _deletion("d-1"))
    _send(phone, _alert("a-1"))

    assert sender.sent == [
        "OptiGate: a flagged item on Spare phone never reached the box. Open OptiGate.",
        "OptiGate: on Spare phone, 1 item was deleted before it could be checked. Open OptiGate.",
        "OptiGate: an item on Spare phone was flagged. Open OptiGate.",
    ]


def test_one_batch_with_every_kind_announces_each(enrolled, sender):
    _device, phone = enrolled

    _send(phone, _expired("e-1"), _expired("e-2"), _deletion("d-1"), _alert("a-1"))

    assert len(sender.sent) == 3
    assert any(message.startswith("2 flagged photo(s) on Spare phone") for _severity, message in _events())


def test_an_expired_photo_gets_none_of_the_box(enrolled, sender):
    _device, phone = enrolled
    _send(phone, _expired("e-1"))

    response = phone.send("POST", "/safety/media/e-1", {"size_bytes": 1, "sha256": HASH, "rotation": 1})

    assert response.status_code == 403
    assert response.get_json()["error"]["code"] in ("managed.safety.no_media_wanted", "managed.safety.not_scanning")


def test_opening_one_shows_its_record_and_events_names_who(enrolled, signed_in, sender):
    device, phone = enrolled
    _send(phone, _alert("a-1"))
    alert_id = _list(signed_in, device)[0]["id"]

    response = signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert_id}/open")

    assert response.status_code == 200, response.get_json()
    assert response.get_json()["alert"]["record"] == RECORD
    assert any(message.endswith("opened a safety alert for Spare phone.") for _severity, message in _events())
    assert _banner(signed_in) == []


def test_a_parent_marks_it_and_a_false_alarm(enrolled, signed_in, sender):
    device, phone = enrolled
    _send(phone, _alert("a-1"))
    alert_id = _list(signed_in, device)[0]["id"]

    response = _mark(signed_in, alert_id, state="talked", false_alarm=True)

    assert response.status_code == 200, response.get_json()
    alert = _list(signed_in, device)[0]
    assert (alert["state"], alert["false_alarm"]) == ("talked", True)
    assert _events()[-1][1].endswith("marked it talked about and marked it a false alarm without opening it: "
                                     f"safety alert {alert_id} of Spare phone.")


def test_related_alerts_are_marked_together_each_with_its_own_entry(enrolled, signed_in, sender):
    """internal #771: the entry of one never opened says so."""
    device, phone = enrolled
    _send(phone, _alert("a-1"), _alert("a-2"), _alert("a-3"))
    third, second, first = (alert["id"] for alert in _list(signed_in, device))
    signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{first}/open")

    assert _mark(signed_in, first, second, state="reviewed").status_code == 200

    assert {alert["id"]: alert["state"] for alert in _list(signed_in, device)} == {
        first: "reviewed", second: "reviewed", third: "new"}
    entries = [message for _severity, message in _events()[-2:]]
    assert entries[0].endswith(f"marked it reviewed: safety alert {first} of Spare phone.")
    assert entries[1].endswith(f"marked it reviewed without opening it: safety alert {second} of Spare phone.")


def test_events_says_only_what_a_mark_changed(enrolled, signed_in, sender):
    device, phone = enrolled
    _send(phone, _alert("a-1"))
    alert_id = _list(signed_in, device)[0]["id"]
    signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert_id}/open")

    _mark(signed_in, alert_id, state="talked", false_alarm=False)
    assert _events()[-1][1].endswith(f"marked it talked about: safety alert {alert_id} of Spare phone.")
    _mark(signed_in, alert_id, state="dismissed", false_alarm=True)
    _mark(signed_in, alert_id, state="reviewed", false_alarm=False)

    assert _events()[-1][1].endswith("marked it reviewed and took back its false-alarm mark: "
                                     f"safety alert {alert_id} of Spare phone.")


def test_one_that_is_gone_leaves_all_of_them_unmarked(enrolled, signed_in, sender):
    device, phone = enrolled
    _send(phone, _alert("a-1"), _alert("a-2"))
    second, first = (alert["id"] for alert in _list(signed_in, device))
    signed_in.delete(f"/api/v1/devices/{device}/managed/safety/alerts/{second}")
    before = _events()

    assert _mark(signed_in, first, second, state="reviewed").status_code == 404

    assert [alert["state"] for alert in _list(signed_in, device)] == ["new"]
    assert _events() == before


@pytest.mark.parametrize("change", [
    pytest.param({"ids": [], "state": "reviewed"}, id="no-alert"),
    pytest.param({"ids": [1]}, id="no-mark"),
    pytest.param({"ids": list(range(1, MAX_ALERTS + 2)), "state": "reviewed"}, id="too-many"),
])
def test_a_mark_names_its_alerts_and_what_it_is(signed_in, change):
    assert signed_in.put("/api/v1/safety-alerts/marks", json=change).status_code == 400


def test_the_list_is_every_phones_and_says_whose(enrolled, signed_in, sender):
    device, phone = enrolled
    _send(phone, _alert("a-1"))
    assert [(a["device"], a["user_id"], a["person"]) for a in _list(signed_in, device)] == [("Spare phone", None, None)]

    child = _with_conn(lambda conn: conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES ('ava', 'Ava', 'x', ?)",
        (db.now_iso(),)).lastrowid)
    _with_conn(lambda conn: conn.execute("UPDATE devices SET user_id = ? WHERE id = ?", (child, device)))

    assert [(a["user_id"], a["person"]) for a in _list(signed_in, device)] == [(child, "Ava")]
    assert _banner(signed_in)[0]["user_id"] == child


def test_the_list_looks_a_phones_name_up_once(enrolled, signed_in, sender, monkeypatch):
    device, phone = enrolled
    _send(phone, *(_alert(f"a-{number}") for number in range(3)))
    looked_up = []
    monkeypatch.setattr(DeviceLabel, "of", lambda self, device_id: looked_up.append(device_id) or "Spare phone")

    assert [alert["device"] for alert in _list(signed_in, device)] == ["Spare phone"] * 3
    assert looked_up == [device]


def test_the_list_never_says_what_was_found(enrolled, signed_in, sender):
    device, phone = enrolled
    _send(phone, _message("m-1"), _alert("a-1", kind="other_flag", category="bullying", words="made-up line"))

    listed = signed_in.get("/api/v1/safety-alerts").get_data(as_text=True)

    assert not any(said in listed for said in ("made-up", RECORD["name"], RECORD["folder"]))


def test_self_harm_is_marked_whatever_else_it_was_flagged_for(enrolled, signed_in, sender):
    device, phone = enrolled
    _send(phone, _alert("a-1", kind="other_flag", category="bullying"),
          _alert("a-2", kind="other_flag", category="bullying", categories=["bullying", "self_harm"]),
          _alert("a-3", kind="other_flag", category="bullying"))
    heard = _list(signed_in, device)[0]["id"]
    _with_conn(lambda conn: SafetyFindings(conn).heard(heard, {"self_harm"}))

    assert [alert["self_harm"] for alert in _list(signed_in, device)] == [True, True, False]


def test_another_phones_alert_or_a_bad_state_is_refused(enrolled, signed_in, sender):
    device, phone = enrolled
    _send(phone, _alert("a-1"))
    alert_id = _list(signed_in, device)[0]["id"]

    assert signed_in.post(f"/api/v1/devices/{device + 1000}/managed/safety/alerts/{alert_id}/open").status_code == 404
    assert _mark(signed_in, alert_id, state="deleted").status_code == 400


@pytest.mark.parametrize("alert", [
    pytest.param(_alert("a-1", kind="found"), id="unknown-kind"),
    pytest.param(_alert("a-1", category=None), id="finding-without-category"),
    pytest.param({**_deletion("d-1"), "category": "nudity"}, id="deletion-with-category"),
    pytest.param({**_expired("e-1"), "category": "weapons"}, id="expired-with-category"),
    pytest.param({**_expired("e-1"), "record": {"name": "IMG_1.jpg"}}, id="expired-with-a-record"),
    pytest.param(_alert("a-1", picture="AAAA"), id="a-field-not-in-a-record"),
    pytest.param(_alert("a-1", size_bytes="2048"), id="size-not-a-number"),
    pytest.param(_alert("a-1", content_hash="abc"), id="hash-not-a-sha256"),
    pytest.param(_alert("a 1"), id="id-not-a-word"),
    pytest.param({**_alert("a-1"), "found_ms": True}, id="found-not-a-time"),
    pytest.param(_alert("a-1", setup=False), id="setup-false"),
    pytest.param(_alert("a-1", setup="yes"), id="setup-not-true"),
    pytest.param(_alert("a-1", dated_ms=-1), id="negative-date"),
    pytest.param(_alert("a-1", dated_ms="today"), id="date-not-a-number"),
    pytest.param(_alert("a-1", video=False), id="video-false"),
    pytest.param(_alert("a-1", duration_ms=60_000), id="length-without-video"),
    pytest.param(_alert("a-1", flagged_at_ms=[1_000]), id="flagged-times-without-video"),
    pytest.param(_alert("a-1", video=True, duration_ms="1 min"), id="length-not-a-number"),
    pytest.param(_alert("a-1", video=True, frames_checked=-1), id="negative-frames"),
    pytest.param(_alert("a-1", video=True, flagged_at_ms=[True]), id="flagged-time-not-a-number"),
    pytest.param(_alert("a-1", video=True, flagged_at_ms=list(range(21))), id="too-many-flagged-times"),
    pytest.param(_alert("a-1", video=True, flagged_at_ms="1000"), id="flagged-times-not-a-list"),
    pytest.param(_alert("a-1", frame_only=True), id="frame-only-without-video"),
    pytest.param(_alert("a-1", file_changed=True), id="file-changed-without-video"),
    pytest.param(_alert("a-1", video=True, frame_only=False), id="frame-only-false"),
    pytest.param(_alert("a-1", video=True, file_changed=1), id="file-changed-not-true"),
    pytest.param(_alert("a-1", one_model=True), id="one-model-without-video"),
    pytest.param(_alert("a-1", video=True, one_model=False), id="one-model-false"),
    pytest.param(_alert("a-1", kind="other_flag", category="weapons", video=True, one_model=True),
                 id="one-model-off-the-sexual-path"),
])
def test_a_record_that_isnt_text_only_or_whole_is_never_kept(enrolled, signed_in, sender, alert):
    device, phone = enrolled

    assert _send(phone, alert).status_code == 200
    assert _list(signed_in, device) == []


def test_one_unreadable_alert_holds_back_no_other_and_the_parents_are_told(enrolled, signed_in, sender):
    device, phone = enrolled

    response = _send(phone, _alert("bad-1", size_bytes="2048"), _alert("a-1"))

    assert sorted(response.get_json()["received"]) == ["a-1", "bad-1"]
    assert len(_list(signed_in, device)) == 1
    assert ("error", "A safety alert from Spare phone couldn't be read, so what was found isn't known. "
                     "Look at the phone itself.") in _events()
    assert "OptiGate: a safety alert from Spare phone couldn't be read. Look at the phone." in sender.sent


def test_an_alert_with_no_usable_id_is_neither_kept_nor_confirmed(enrolled, sender):
    _device, phone = enrolled

    response = _send(phone, "not an alert", {**_alert("a-1"), "id": "a 1"}, _alert("a-2"))

    assert response.get_json() == {"received": ["a-2"]}


@pytest.mark.parametrize("field", ["name", "folder", "mime_type"])
def test_a_path_however_long_is_cut_and_the_alert_kept(enrolled, signed_in, sender, field):
    device, phone = enrolled

    response = _send(phone, _alert("a-1", **{field: "n" * 900}))

    assert response.get_json() == {"received": ["a-1"]}
    [listed] = _list(signed_in, device)
    kept = _with_conn(lambda conn: conn.execute(
        f"SELECT json_extract(record, '$.{field}') FROM managed_safety_alerts WHERE id = ?", (listed["id"],),
    ).fetchone()[0])
    assert kept == "n" * 512


def test_too_many_at_once_or_none_is_refused(enrolled):
    _device, phone = enrolled

    assert _send(phone).status_code == 400
    assert _send(phone, *[_alert(f"a-{n}") for n in range(safety_findings.MAX_PER_REQUEST + 1)]).status_code == 400


def test_a_stranger_sends_nothing(ready, api_client):
    assert Phone(api_client).send("POST", "/safety/alerts", {"alerts": [_alert("a-1")]}).status_code == 403


def test_alerts_go_after_fourteen_days(enrolled, signed_in, sender):
    device, phone = enrolled
    _send(phone, _alert("old"))
    _with_conn(lambda conn: conn.execute("UPDATE managed_safety_alerts SET received_at = ?",
                                         (db.iso_secs_ago(15 * 24 * 60 * 60),)))

    _send(phone, _alert("new"))

    assert [a["category"] for a in _list(signed_in, device)] == ["nudity"]
    assert len(_list(signed_in, device)) == 1


def test_opening_and_marking_work_from_away_but_not_turning_it_on():
    assert {"post_device_managed_safety_alert_open", "put_safety_alert_marks"} <= remote_policy.REMOTE_OK
    assert "put_device_managed_safety" not in remote_policy.REMOTE_OK


def test_a_finding_checks_itself():
    with pytest.raises(ValueError):
        Finding("a-1", "sexual_path", "nudity", FOUND_MS, {"thumbnail": "x"})


def _retry() -> None:
    _with_conn(lambda conn: SafetyFindings(conn).retry_pushes())


def test_a_setup_scan_finding_says_so_and_gives_the_files_date(enrolled, signed_in, sender):
    device, phone = enrolled
    _send(phone, _alert("a-1", setup=True, dated_ms=FOUND_MS - 86_400_000))
    alert_id = _list(signed_in, device)[0]["id"]

    record = signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert_id}/open").get_json()["alert"]["record"]

    assert (record["setup"], record["dated_ms"]) == (True, FOUND_MS - 86_400_000)
    assert sender.sent == ["OptiGate: an item on Spare phone was flagged. Open OptiGate."]


def test_a_video_finding_gives_its_length_frames_and_flagged_times(enrolled, signed_in, sender):
    device, phone = enrolled
    video = {"video": True, "duration_ms": 61_500, "frames_checked": 74, "flagged_at_ms": [12_000, 40_500],
             "mime_type": "video/mp4", "name": "VID_20261128_093012.mp4"}
    _send(phone, _alert("a-1", kind="other_flag", category="weapons", **video))
    alert_id = _list(signed_in, device)[0]["id"]

    record = signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert_id}/open").get_json()["alert"]["record"]

    assert {name: record[name] for name in video} == video


_ONE_MODEL = {"video": True, "one_model": True, "duration_ms": 62_000, "frames_checked": 120,
              "flagged_at_ms": [2_900], "mime_type": "video/mp4", "name": "VID_20261202_220455.mp4"}


def test_a_video_only_one_model_called_sexual_is_listed_not_pushed(enrolled, signed_in, sender):
    device, phone = enrolled

    _send(phone, _alert("a-1", **_ONE_MODEL))

    alerts = _list(signed_in, device)
    assert [(a["kind"], a["category"], a["found_in"]) for a in alerts] == [("sexual_path", "nudity", "video")]
    assert sender.sent == []
    assert _banner(signed_in) == []
    assert ("info", f"Safety scanning listed an item on Spare phone (alert {alerts[0]['id']}).") in _events()
    record = signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alerts[0]['id']}/open").get_json()
    assert record["alert"]["record"]["one_model"] is True


def test_a_one_model_video_still_pushes_for_words_that_push(enrolled, signed_in, sender):
    device, phone = enrolled

    _send(phone, _alert("a-1", categories=["nudity", "drugs"], **_ONE_MODEL))

    assert sender.sent == ["OptiGate: an item on Spare phone was flagged. Open OptiGate."]


def test_a_sexual_video_both_models_flagged_pushes(enrolled, signed_in, sender):
    device, phone = enrolled
    both = {name: value for name, value in _ONE_MODEL.items() if name != "one_model"}

    _send(phone, _alert("a-1", **both))

    assert sender.sent == ["OptiGate: an item on Spare phone was flagged. Open OptiGate."]


def _line(direction: str, text: str, sent_ms: int) -> dict:
    return {"direction": direction, "text": text, "sent_ms": sent_ms}


def _message(phone_id: str, category: str = "bullying", **record) -> dict:
    """A made-up text message (internal #535): no real conversation."""
    message = {"message": True, "source": "sms", "direction": "in", "party": "Sam", "text": "made-up text three",
               "sent_ms": FOUND_MS, "categories": [category], "flagged_by": "words",
               "before": [_line("out", "made-up text one", FOUND_MS - 2), _line("in", "made-up text two", FOUND_MS - 1)]}
    return {"id": phone_id, "kind": "other_flag", "category": category, "found_ms": FOUND_MS,
            "record": {**message, **record}}


def test_a_text_message_is_kept_pushed_and_listed_with_who(enrolled, signed_in, sender):
    device, phone = enrolled

    assert _send(phone, _message("m-1")).status_code == 200

    alerts = _list(signed_in, device)
    assert [(a["kind"], a["found_in"], a["party"], a["has_photo"]) for a in alerts] == [("other_flag", "text", "Sam", False)]
    assert sender.sent == ["OptiGate: an item on Spare phone was flagged. Open OptiGate."]
    record = signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alerts[0]['id']}/open").get_json()
    assert record["alert"]["record"]["before"][1]["text"] == "made-up text two"


def test_the_texts_after_are_added_once_without_a_second_push(enrolled, signed_in, sender):
    device, phone = enrolled
    _send(phone, _message("m-1"))
    after = [_line("out", "made-up text four", FOUND_MS + 1), _line("in", "made-up text five", FOUND_MS + 2)]

    _send(phone, _message("m-1", after=after))
    _send(phone, _message("m-1", after=after[:1]))

    alert_id = _list(signed_in, device)[0]["id"]
    record = signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{alert_id}/open").get_json()
    assert record["alert"]["record"]["after"] == after
    assert len(sender.sent) == 1


def test_an_alert_that_isnt_a_message_gains_no_texts_after(enrolled, signed_in, sender):
    device, phone = enrolled
    _send(phone, _alert("a-1", kind="other_flag", category="weapons"))

    _send(phone, _alert("a-1", kind="other_flag", category="weapons", after=[_line("in", "made-up", FOUND_MS)]))

    assert "after" not in _list(signed_in, device)[0]


@pytest.mark.parametrize("alert", [
    pytest.param(_message("m-1", flagged_by="picture"), id="message-not-flagged-for-words"),
    pytest.param({**_message("m-1"), "kind": "sexual_path"}, id="message-on-the-sexual-path"),
    pytest.param(_message("m-1", direction="sideways"), id="unknown-direction"),
    pytest.param(_message("m-1", text=None), id="text-not-text"),
    pytest.param(_message("m-1", before=[_line("in", "a", 1)] * 6), id="too-many-before"),
    pytest.param(_message("m-1", after=[_line("in", "a", 1)] * 3), id="too-many-after"),
    pytest.param(_message("m-1", before=[{"direction": "in", "text": "a"}]), id="line-without-time"),
    pytest.param(_message("m-1", before=[{**_line("in", "a", 1), "photo": "x"}]), id="line-with-more"),
    pytest.param(_message("m-1", sent_ms="now"), id="sent-not-a-time"),
    pytest.param(_alert("a-1", kind="other_flag", category="weapons", party="Sam"), id="conversation-without-message"),
    pytest.param(_message("m-1", flagged_by="conversation"), id="only-the-box-judges-a-conversation"),
    pytest.param(_alert("a-1", kind="other_flag", category="weapons", flagged_by="conversation"),
                 id="a-picture-has-no-conversation"),
])
def test_a_text_message_that_isnt_well_formed_is_never_kept(enrolled, signed_in, alert):
    device, phone = enrolled

    assert _send(phone, alert).status_code == 200
    assert _list(signed_in, device) == []


def test_a_video_deleted_before_its_check_says_its_a_video(enrolled, signed_in, sender):
    device, phone = enrolled
    deletion = _deletion("d-1")
    deletion["record"].update(video=True, duration_ms=30_000)

    assert _send(phone, deletion).status_code == 200
    assert _list(signed_in, device)[0]["kind"] == "deleted_unscanned"


def test_a_refused_push_goes_with_the_next_one(enrolled, sender):
    _device, phone = enrolled
    sender.refusing = True
    _send(phone, _alert("a-1"))
    sender.refusing = False

    _send(phone, _alert("a-2"))
    _send(phone, _alert("a-3"))

    assert sender.sent == ["OptiGate: an item on Spare phone was flagged. Open OptiGate."] * 2


def test_a_refused_push_is_tried_again_without_the_phone(enrolled, sender):
    _device, phone = enrolled
    sender.refusing = True
    _send(phone, _alert("a-1"), _expired("e-1"), _deletion("d-1"))
    sender.refusing = False

    _retry()
    _retry()

    assert sender.sent == [
        "OptiGate: an item on Spare phone was flagged. Open OptiGate.",
        "OptiGate: a flagged item on Spare phone never reached the box. Open OptiGate.",
        "OptiGate: on Spare phone, 1 item was deleted before it could be checked. Open OptiGate.",
    ]


def test_a_delivered_push_is_never_repeated(enrolled, sender):
    _device, phone = enrolled
    _send(phone, _alert("a-1"), _expired("e-1"), _deletion("d-1"))

    _retry()

    assert len(sender.sent) == 3


def test_an_opened_or_listed_alert_is_owed_nothing(enrolled, signed_in, sender):
    device, phone = enrolled
    _with_conn(lambda conn: conn.execute(
        "INSERT INTO managed_safety_categories (managed_device_id, category, handling) "
        "SELECT id, 'profanity', 'list' FROM managed_devices"))
    sender.refusing = True
    _send(phone, _alert("a-1"))
    _send(phone, _alert("a-2", kind="other_flag", category="profanity"))
    signed_in.post(f"/api/v1/devices/{device}/managed/safety/alerts/{_list(signed_in, device)[-1]['id']}/open")
    sender.refusing = False

    _retry()

    assert sender.sent == []


def test_nothing_is_tried_again_while_pushes_arent_set_up(enrolled, sender):
    _device, phone = enrolled
    sender.refusing = True
    _send(phone, _alert("a-1"))
    sender.refusing = False
    sender.set_up = False
    events = len(_events())

    _retry()

    assert sender.sent == [] and len(_events()) == events


def test_a_refused_deletion_push_doesnt_start_the_hour(enrolled, sender, monkeypatch):
    _device, phone = enrolled
    now = [datetime.now(timezone.utc)]
    monkeypatch.setattr(managed_api, "SafetyFindings", lambda conn: SafetyFindings(conn, now=lambda: now[0]))
    sender.refusing = True
    _send(phone, _deletion("d-1"))
    sender.refusing = False
    now[0] += timedelta(minutes=5)

    _send(phone, _deletion("d-2"))

    assert sender.sent == ["OptiGate: on Spare phone, 2 items were deleted before they could be checked. Open OptiGate."]


def test_the_sweep_tries_refused_pushes_again(enrolled, sender):
    _device, phone = enrolled
    sender.refusing = True
    _send(phone, _alert("a-1"))
    sender.refusing = False
    stop = threading.Event()
    stop.set()

    safety_sweep.start(stop_event=stop).join(timeout=30)

    assert sender.sent == ["OptiGate: an item on Spare phone was flagged. Open OptiGate."]

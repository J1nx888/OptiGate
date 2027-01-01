"""What managed phones say about the OptiGate app's updates (internal #599): an
update a phone refuses, or has no room for, is in Events and on the pages,
and so is every upload and every version a phone changes to."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import db
import system_events
from services.app_updates import EVENT_SOURCE, REASONS, AppPhones, RefusedUpdate
from test_managed_app import _upload
from test_managed_devices import (  # noqa: F401 -- fixtures
    Phone, _row, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready,
)

APP_REASONS = Path(__file__).parents[1] / "android/app/src/main/java/org/optigate/app/core/UpdateRefused.kt"
REFUSED = {"update_refused_version": "0.1.120", "update_refused_reason": "no_room"}


def _events() -> list[tuple[str, str]]:
    return _with_conn(lambda conn: [(r["severity"], r["message"]) for r in conn.execute(
        "SELECT severity, message FROM system_events WHERE source = ? ORDER BY id", (EVENT_SOURCE,))])


def _phones(client) -> list[dict]:
    return client.get("/api/v1/away-from-home").get_json()["app_phones"]


def _label(device_id: int) -> str:
    return _with_conn(lambda conn: conn.execute("SELECT label FROM devices WHERE id = ?", (device_id,)).fetchone()[0])


def test_a_refused_update_is_in_events_and_on_the_pages(enrolled, signed_in):
    device, phone = enrolled

    assert phone.heartbeat(**REFUSED).status_code == 200

    assert _events() == [("error", f"{_label(device)} couldn't install version 0.1.120 of the OptiGate app: it hasn't "
                                   "enough free storage.")]
    assert _phones(signed_in) == [{
        "device_id": device, "label": _label(device), "app_version": "1.0.0", "max_bytes": None,
        "refused": {"version": "0.1.120", "reason": "no_room"},
    }]
    heartbeat = json.loads(_row("managed_devices", device)["heartbeat"])
    assert (heartbeat["update_refused_version"], heartbeat["update_refused_reason"]) == ("0.1.120", "no_room")


def test_the_same_refusal_is_one_entry_however_long_it_lasts(enrolled, monkeypatch):
    _device, phone = enrolled
    monkeypatch.setattr(system_events, "_REPEAT_ERROR_WINDOW_SECONDS", -60)

    for _ in range(3):
        phone.heartbeat(**REFUSED)

    assert len(_events()) == 1


@pytest.mark.parametrize("change", [{"update_refused_version": "0.1.121"}, {"update_refused_reason": "other_key"}])
def test_another_refusal_is_another_entry(enrolled, change):
    _device, phone = enrolled

    phone.heartbeat(**REFUSED)
    phone.heartbeat(**{**REFUSED, **change})

    assert len(_events()) == 2


def test_a_refusal_goes_when_the_phone_no_longer_says_it(enrolled, signed_in):
    _device, phone = enrolled

    phone.heartbeat(**REFUSED)
    phone.heartbeat()

    assert _phones(signed_in)[0]["refused"] is None
    assert len(_events()) == 1


@pytest.mark.skipif(not APP_REASONS.exists(), reason="the app isn't in the public release")
def test_the_app_and_the_box_use_the_same_words():
    words = re.findall(r'^        [A-Z_]+\("([a-z_]+)", "', APP_REASONS.read_text(encoding="utf-8"), re.MULTILINE)

    assert len(words) == len(set(words)) and set(words) == set(REASONS)


@pytest.mark.parametrize("reason", sorted(REASONS))
def test_every_reason_has_its_words(reason):
    assert RefusedUpdate("0.1.120", reason).why() == REASONS[reason]


def test_a_reason_from_a_newer_app_doesnt_stop_its_check_ins(enrolled):
    _device, phone = enrolled

    assert phone.heartbeat(**{**REFUSED, "update_refused_reason": "a_new_one"}).status_code == 200

    assert _events()[0][1].endswith("of the OptiGate app: a_new_one.")


@pytest.mark.parametrize("bad", [
    {"update_refused_version": "0.1.120"},
    {"update_refused_reason": "no_room"},
    {**REFUSED, "update_refused_reason": "No room <b>"},
    {**REFUSED, "update_refused_reason": "x" * 33},
    {**REFUSED, "update_refused_version": "9" * 33},
    {**REFUSED, "update_refused_version": "0.1 <b>"},
    {"update_max_bytes": -1},
    {"update_max_bytes": "many"},
    {"update_max_bytes": 2**41},
], ids=["no-reason", "no-version", "reason-text", "reason-long", "version-long", "version-text", "negative", "text", "huge"])
def test_what_isnt_a_report_is_refused(enrolled, bad):
    _device, phone = enrolled

    assert phone.heartbeat(**bad).status_code == 400
    assert _events() == []


@pytest.mark.parametrize("room", [0, 80_000_000])
def test_how_large_an_update_a_phone_can_take_is_shown(enrolled, signed_in, room):
    _device, phone = enrolled

    phone.heartbeat(update_max_bytes=room)

    assert _phones(signed_in)[0]["max_bytes"] == room


def test_a_phone_that_never_checked_in_is_listed_too(enrolled, signed_in):
    device, _phone = enrolled

    assert _phones(signed_in) == [{"device_id": device, "label": _label(device), "app_version": "1.0.0",
                                   "max_bytes": None, "refused": None}]


def test_the_phones_are_listed_by_name(enrolled):
    device, _phone = enrolled

    def names(conn):
        other = conn.execute("INSERT INTO devices (mac_address, label, created_at) VALUES ('02:00:00:00:00:99', "
                             "'aardvark', ?)", (db.now_iso(),)).lastrowid
        conn.execute("INSERT INTO managed_devices (device_id, signing_key, app_version, enrolled_at) "
                     "VALUES (?, 'x', '0.1.1', ?)", (other, db.now_iso()))
        conn.execute("UPDATE devices SET label = 'Zebra' WHERE id = ?", (device,))
        return [row["label"] for row in AppPhones(conn).rows()]

    assert _with_conn(names) == ["aardvark", "Zebra"]


def test_a_new_version_on_a_phone_is_in_events(enrolled):
    device, phone = enrolled

    phone.heartbeat()
    phone.heartbeat(app_version="1.0.1")
    phone.heartbeat(app_version="1.0.1")

    assert _events() == [("info", f"{_label(device)} now runs version 1.0.1 of the OptiGate app (it had 1.0.0).")]


def test_a_check_in_that_isnt_kept_logs_nothing(enrolled):
    _device, phone = enrolled

    assert phone.heartbeat(**REFUSED, battery_percent=400).status_code == 400
    assert _events() == []


def test_an_upload_and_a_removal_name_who(signed_in):
    assert _upload(signed_in, "app-v7-a.apk").status_code == 200
    assert signed_in.delete("/api/v1/away-from-home/app").status_code == 200
    assert signed_in.delete("/api/v1/away-from-home/app").status_code == 200

    assert _events() == [
        ("info", "admin put version 0.1.7 of the OptiGate app on the box. Managed phones install it."),
        ("info", "admin removed version 0.1.7 of the OptiGate app from the box."),
    ]


def test_an_upload_the_box_refuses_logs_nothing(signed_in):
    assert _upload(signed_in, "other-a.apk").status_code == 400

    assert _events() == []


@pytest.mark.parametrize("version, reason", [
    ("", "no_room"), ("0.1.1", ""), ("0.1.1\n", "no_room"), ("0.1.1", "no_room\n"),
], ids=["no-version", "no-reason", "version-line", "reason-line"])
def test_a_refused_update_checks_itself(version, reason):
    with pytest.raises(ValueError):
        RefusedUpdate(version, reason)

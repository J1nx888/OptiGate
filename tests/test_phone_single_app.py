"""Single-app mode on a managed phone (services/phone_single_app.py, GH
#716): the phone reports the one on, or the last that ended, in every
heartbeat; each start and end is one Events entry; a parent can end one
from the device page, and the policy names it by its start."""
from __future__ import annotations

import pytest

from services.phone_single_app import EVENT_SOURCE, KEEP, SingleAppRecord
from test_managed_devices import (  # noqa: F401 -- fixtures
    Phone, _row, _token, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready,
)

START_MS = 1_765_000_000_000
HOUR_MS = 60 * 60 * 1000
GAME = "com.example.game"


def _record(end_ms=None, ending=None, start_ms=START_MS, package=GAME) -> dict:
    return {"package": package, "start_ms": start_ms, "end_ms": end_ms, "ending": ending}


def _events() -> list[str]:
    return _with_conn(lambda conn: [r["message"] for r in conn.execute(
        "SELECT message FROM system_events WHERE source = ? ORDER BY id", (EVENT_SOURCE,))])


def _single_app(client, device) -> dict:
    return client.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]["single_app"]


def _end(client, device):
    return client.post(f"/api/v1/devices/{device}/managed/single-app/end")


def test_none_reported_means_none(enrolled, signed_in):
    device, phone = enrolled

    policy = phone.heartbeat().get_json()["policy"]

    assert policy["single_app_end"] is None
    assert _single_app(signed_in, device) == {"active": None}
    assert _events() == []


def test_a_start_is_logged_once(enrolled, signed_in):
    device, phone = enrolled

    for _ in range(3):
        response = phone.heartbeat(single_app=_record())
        assert response.status_code == 200, response.get_json()

    events = _events()
    assert len(events) == 1
    assert events[0].startswith("Single-app mode started on Spare phone at ")
    assert events[0].endswith(f": only {GAME} and calls work.")
    active = _single_app(signed_in, device)["active"]
    assert active == {"package": GAME, "app": GAME, "since": "2025-12-06T05:46:40Z", "end_requested": False}


def test_the_app_is_named_as_the_phone_reported_it(enrolled, signed_in):
    device, phone = enrolled
    _with_conn(lambda conn: conn.execute(
        "INSERT INTO managed_device_apps (managed_device_id, package, label, preloaded, pausable, first_seen_at) "
        "SELECT id, ?, 'Block Game', 0, 1, '2025-12-06T00:00:00Z' FROM managed_devices", (GAME,)))

    phone.heartbeat(single_app=_record())

    assert _single_app(signed_in, device)["active"]["app"] == "Block Game"
    assert _events()[0].endswith(": only Block Game and calls work.")


def test_an_end_is_logged_once(enrolled, signed_in):
    device, phone = enrolled
    phone.heartbeat(single_app=_record())

    ended = _record(end_ms=START_MS + HOUR_MS, ending="phone")
    phone.heartbeat(single_app=ended)
    phone.heartbeat(single_app=ended)

    events = _events()
    assert len(events) == 2
    assert events[1].startswith("Single-app mode ended on Spare phone at ")
    assert events[1].endswith(": the phone's owner ended it.")
    assert _single_app(signed_in, device) == {"active": None}


def test_one_first_heard_after_it_ended_is_one_entry(enrolled):
    _device, phone = enrolled

    phone.heartbeat(single_app=_record(end_ms=START_MS + HOUR_MS, ending="stopped"))

    events = _events()
    assert len(events) == 1
    assert events[0].startswith(f"Single-app mode ran on Spare phone with {GAME} from ")
    assert events[0].endswith("It ended because the phone restarted.")


def test_a_parent_ends_it_from_the_dashboard(enrolled, signed_in):
    device, phone = enrolled
    phone.heartbeat(single_app=_record())

    response = _end(signed_in, device)

    assert response.status_code == 200, response.get_json()
    assert response.get_json()["notice"]["code"] == "managed.single_app.end_requested"
    assert _single_app(signed_in, device)["active"]["end_requested"] is True
    assert _events()[-1] == "A parent asked to end single-app mode on Spare phone."
    policy = phone.heartbeat(single_app=_record()).get_json()["policy"]
    assert policy["single_app_end"] == START_MS

    policy = phone.heartbeat(single_app=_record(end_ms=START_MS + 1, ending="dashboard")).get_json()["policy"]
    assert policy["single_app_end"] is None


def test_asking_twice_logs_once(enrolled, signed_in):
    device, phone = enrolled
    phone.heartbeat(single_app=_record())

    _end(signed_in, device)
    _end(signed_in, device)

    assert _events().count("A parent asked to end single-app mode on Spare phone.") == 1


def test_ending_on_a_phone_the_app_does_not_manage_is_refused(ready, signed_in):
    response = _end(signed_in, ready)

    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "managed.not_managed"


def test_ending_none_is_refused(enrolled, signed_in):
    device, phone = enrolled
    phone.heartbeat(single_app=_record(end_ms=START_MS + 1, ending="phone"))

    response = _end(signed_in, device)

    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "managed.single_app.none"


def test_a_newer_start_never_inherits_an_old_end(enrolled, signed_in):
    device, phone = enrolled
    phone.heartbeat(single_app=_record())
    _end(signed_in, device)

    policy = phone.heartbeat(single_app=_record(start_ms=START_MS + HOUR_MS)).get_json()["policy"]

    assert policy["single_app_end"] is None
    assert _single_app(signed_in, device)["active"]["since"] == "2025-12-06T06:46:40Z"
    superseded = _with_conn(lambda conn: conn.execute(
        "SELECT ending FROM managed_single_apps WHERE started_ms = ?", (START_MS,)).fetchone()[0])
    assert superseded == "superseded"
    assert _events()[-2].endswith(": a newer one started.")
    assert _events()[-1].startswith("Single-app mode started on Spare phone at ")


def test_the_held_connection_wakes_for_an_end(enrolled, signed_in):
    device, phone = enrolled
    phone.heartbeat(single_app=_record())

    _end(signed_in, device)
    answer = phone.send("POST", "/wait", {"seen": 0}).get_json()

    assert answer["check_in"] is True


@pytest.mark.parametrize("record", [
    pytest.param(_record(end_ms=START_MS + 1), id="end-without-ending"),
    pytest.param(_record(ending="phone"), id="ending-without-end"),
    pytest.param(_record(end_ms=START_MS + 1, ending="superseded"), id="the-boxs-own-ending"),
    pytest.param(_record(end_ms=START_MS + 1, ending="never"), id="unknown-ending"),
    pytest.param(_record(end_ms=START_MS - 1, ending="phone"), id="end-before-start"),
    pytest.param(_record(package=""), id="no-package"),
    pytest.param(_record(package="a" * 256), id="long-package"),
    pytest.param([_record()], id="a-list"),
])
def test_a_bad_record_is_skipped_and_the_rest_stored(enrolled, record):
    _device, phone = enrolled

    response = phone.heartbeat(single_app=record, battery_percent=42)

    assert response.status_code == 200, response.get_json()
    assert _events() == []
    assert '"battery_percent": 42' in _with_conn(
        lambda conn: conn.execute("SELECT heartbeat FROM managed_devices").fetchone()[0])


def test_null_is_none(enrolled):
    _device, phone = enrolled

    assert phone.heartbeat(single_app=None).status_code == 200
    assert _events() == []


def test_old_rows_are_pruned(enrolled):
    _device, phone = enrolled
    phone.heartbeat(single_app=_record(end_ms=START_MS + 1, ending="phone"))
    _with_conn(lambda conn: conn.execute("UPDATE managed_single_apps SET heard_at = '2000-01-01T00:00:00Z'"))
    assert KEEP.days >= 365

    phone.heartbeat()

    assert _with_conn(lambda conn: conn.execute("SELECT COUNT(*) FROM managed_single_apps").fetchone()[0]) == 0


def test_a_record_checks_itself():
    with pytest.raises(ValueError):
        SingleAppRecord(package=GAME, started_ms=0, ended_ms=None, ending=None)
    assert SingleAppRecord(GAME, START_MS, None, None).active()


def test_a_phone_enrolled_again_has_none_on(enrolled, signed_in, api_client):
    device, phone = enrolled
    phone.heartbeat(single_app=_record())
    assert _single_app(signed_in, device)["active"] is not None

    assert Phone(api_client).enrol(_token(device)).status_code == 201

    assert _single_app(signed_in, device)["active"] is None

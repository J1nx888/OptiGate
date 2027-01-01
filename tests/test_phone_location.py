"""Where a managed phone is (internal #532, services/phone_location.py): sharing
per phone, off by default, positions in check-ins, 14 days kept, and every
look an Events entry."""
from __future__ import annotations

import json
import time

from services.phone_location import EVENT_SOURCE
from test_managed_devices import (  # noqa: F401 -- fixtures
    Phone, _row, _token, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready,
)

# Somewhere in Ohio, as degrees times 10^7.
LATITUDE_E7 = 515_007_292
LONGITUDE_E7 = -1_246_254


def _share(client, device, sharing=True, unlocked=False):
    return client.put(f"/api/v1/devices/{device}/managed/location", json={"sharing": sharing, "unlocked": unlocked})


def _look(client, device):
    return client.post(f"/api/v1/devices/{device}/managed/location/view", json={})


def _fix(fixed_ms=None, **changes) -> dict:
    return {"location_state": "sharing", "location_latitude_e7": LATITUDE_E7, "location_longitude_e7": LONGITUDE_E7,
            "location_accuracy_m": 18, "location_fixed_ms": fixed_ms or int(time.time() * 1000) - 30_000,
            "location_provider": "fused", **changes}


def _events() -> list[str]:
    return _with_conn(lambda conn: [r["message"] for r in conn.execute(
        "SELECT message FROM system_events WHERE source = ? ORDER BY id", (EVENT_SOURCE,))])


def _positions() -> int:
    return _with_conn(lambda conn: conn.execute("SELECT COUNT(*) FROM managed_locations").fetchone()[0])


def test_sharing_is_off_until_a_parent_turns_it_on(enrolled, signed_in):
    device, phone = enrolled

    policy = phone.heartbeat().get_json()["policy"]

    assert (policy["location"], policy["location_lock"]) == (False, False)
    managed = signed_in.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]
    assert managed["location"] == {"sharing": False, "unlocked": False, "locating": False}


def test_turned_on_the_phone_hears_it_locked_on(enrolled, signed_in):
    device, phone = enrolled

    response = _share(signed_in, device)

    assert response.status_code == 200, response.get_json()
    assert response.get_json()["notice"]["code"] == "managed.location.on"
    policy = phone.heartbeat().get_json()["policy"]
    assert (policy["location"], policy["location_lock"]) == (True, True)
    assert _events() == ["A parent turned on location sharing for Spare phone, with Location locked on."]


def test_a_parent_can_let_the_child_turn_location_off(enrolled, signed_in):
    device, phone = enrolled

    _share(signed_in, device, unlocked=True)

    policy = phone.heartbeat().get_json()["policy"]
    assert (policy["location"], policy["location_lock"]) == (True, False)
    assert "The child can turn Location off." in _events()[0]


def test_a_position_from_a_check_in_is_shown_to_an_admin_who_looks(enrolled, signed_in):
    device, phone = enrolled
    _share(signed_in, device)

    assert phone.heartbeat(**_fix()).status_code == 200
    response = _look(signed_in, device)

    assert response.status_code == 200, response.get_json()
    position = response.get_json()["position"]
    assert position["latitude"] == LATITUDE_E7 / 10_000_000
    assert position["longitude"] == LONGITUDE_E7 / 10_000_000
    assert (position["accuracy_m"], position["provider"]) == (18, "fused")
    assert position["fixed_at"] and position["received_at"]
    assert _events()[-1] == "An admin looked at where Spare phone is."


def test_the_device_page_never_carries_the_position(enrolled, signed_in):
    device, phone = enrolled
    _share(signed_in, device)
    phone.heartbeat(**_fix())

    managed = signed_in.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]

    assert managed["heartbeat"]["location_state"] == "sharing"
    assert str(LATITUDE_E7) not in json.dumps(managed)
    assert "latitude" not in json.dumps(managed)
    assert not any("looked at" in e for e in _events())


def test_the_same_fix_again_is_kept_once(enrolled, signed_in):
    device, phone = enrolled
    _share(signed_in, device)
    fixed_ms = int(time.time() * 1000) - 60_000

    phone.heartbeat(**_fix(fixed_ms))
    phone.heartbeat(**_fix(fixed_ms))

    assert _positions() == 1


def test_a_position_sent_while_sharing_is_off_is_dropped(enrolled):
    _device, phone = enrolled

    assert phone.heartbeat(**_fix()).status_code == 200

    assert _positions() == 0


def test_turning_sharing_off_deletes_the_positions(enrolled, signed_in):
    device, phone = enrolled
    _share(signed_in, device)
    phone.heartbeat(**_fix())

    response = _share(signed_in, device, sharing=False, unlocked=True)

    assert response.get_json()["notice"]["code"] == "managed.location.off"
    assert _positions() == 0
    assert _row("managed_devices", device)["location_unlocked"] == 0
    assert _look(signed_in, device).get_json()["error"]["code"] == "managed.location.not_sharing"


def test_positions_older_than_14_days_go(enrolled, signed_in):
    device, phone = enrolled
    _share(signed_in, device)
    phone.heartbeat(**_fix(int(time.time() * 1000) - 120_000))
    _with_conn(lambda conn: conn.execute("UPDATE managed_locations SET received_at = '2026-01-01T00:00:00Z'"))

    phone.heartbeat(**_fix())

    assert _positions() == 1


def test_sharing_and_positions_end_when_the_phone_enrols_again(enrolled, signed_in, ready, api_client):
    device, phone = enrolled
    _share(signed_in, device)
    phone.heartbeat(**_fix())

    again = Phone(api_client)
    assert again.enrol(_token(ready)).status_code == 201

    assert _row("managed_devices", device)["location_sharing"] == 0
    assert _positions() == 0


def test_no_position_yet(enrolled, signed_in):
    device, phone = enrolled
    _share(signed_in, device)
    phone.heartbeat(location_state="waiting")

    assert _look(signed_in, device).get_json() == {"position": None}


def test_a_position_from_the_future_is_left_out_and_the_check_in_counts(enrolled, signed_in):
    device, phone = enrolled
    _share(signed_in, device)

    response = phone.heartbeat(**_fix(fixed_ms=int(time.time() * 1000) + 60 * 60 * 1000))

    assert response.status_code == 200
    assert _positions() == 0


def test_bad_positions_are_refused(enrolled, signed_in):
    device, phone = enrolled
    _share(signed_in, device)

    assert phone.heartbeat(**_fix(location_latitude_e7=90 * 10_000_000 + 1)).status_code == 400
    assert phone.heartbeat(**_fix(location_longitude_e7=-180 * 10_000_000 - 1)).status_code == 400
    assert phone.heartbeat(**_fix(location_accuracy_m=-1)).status_code == 400
    assert phone.heartbeat(**_fix(location_provider="x" * 17)).status_code == 400
    assert phone.heartbeat(location_latitude_e7=LATITUDE_E7).status_code == 400
    assert phone.heartbeat(location_state="somewhere").status_code == 400
    assert _positions() == 0


def test_a_phone_that_isnt_managed(ready, signed_in):
    assert _share(signed_in, ready).status_code == 404
    assert _look(signed_in, ready).status_code == 404

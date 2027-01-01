"""Pausing or locking a managed phone on demand (internal #449, #448), and the
heartbeat's battery-optimization reading (internal #446)."""
from __future__ import annotations

import json

from test_managed_devices import _row, ca_file, enrolled, fresh_enrol_limiter, ready  # noqa: F401 -- fixtures


def _hold(client, device, level):
    return client.put(f"/api/v1/devices/{device}/managed/hold", json={"hold": level})


def _managed(client, device):
    return client.get(f"/api/v1/devices/{device}").get_json()["away"]["managed"]


def test_a_parent_pauses_a_phone_and_it_hears_at_its_next_check_in(enrolled, signed_in):
    device, phone = enrolled

    response = _hold(signed_in, device, "pause")

    assert response.status_code == 200, response.get_json()
    assert response.get_json()["notice"]["code"] == "managed.hold.paused"
    assert phone.heartbeat().get_json()["policy"]["hold"] == "pause"
    hold = _managed(signed_in, device)["hold"]
    assert hold["level"] == "pause" and hold["since"]


def test_locking_a_paused_phone_starts_its_own_time_and_ending_clears_it(enrolled, signed_in):
    device, phone = enrolled
    _hold(signed_in, device, "pause")
    paused_at = _row("managed_devices", device)["hold_at"]

    _hold(signed_in, device, "pause")
    assert _row("managed_devices", device)["hold_at"] == paused_at

    assert _hold(signed_in, device, "lock").get_json()["notice"]["code"] == "managed.hold.locked"
    assert phone.heartbeat().get_json()["policy"]["hold"] == "lock"

    assert _hold(signed_in, device, None).get_json()["notice"]["code"] == "managed.hold.ended"
    assert phone.heartbeat().get_json()["policy"]["hold"] is None
    assert _managed(signed_in, device)["hold"] is None
    assert _row("managed_devices", device)["hold_at"] is None


def test_a_hold_is_logged(enrolled, signed_in):
    device, _phone = enrolled

    _hold(signed_in, device, "lock")

    events = signed_in.get("/api/v1/events").get_json()
    assert "A parent locked Spare phone: calls only." in json.dumps(events)


def test_only_pause_lock_or_null(enrolled, signed_in):
    device, _phone = enrolled

    assert _hold(signed_in, device, "wipe").status_code == 400


def test_a_phone_the_app_does_not_manage_is_refused(ready, signed_in):
    response = _hold(signed_in, ready, "pause")

    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "managed.not_managed"


def test_the_heartbeat_keeps_whether_deep_sleep_spares_the_app(enrolled, signed_in):
    device, phone = enrolled

    phone.heartbeat(doze_exempt=False)
    assert _managed(signed_in, device)["heartbeat"]["doze_exempt"] is False

    # An app from before it said.
    phone.heartbeat()
    assert _managed(signed_in, device)["heartbeat"]["doze_exempt"] is None

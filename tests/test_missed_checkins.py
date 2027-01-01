"""A managed phone's failed check-ins (internal #513): the first heartbeat that
gets through says how many failed, since when and why, and Events keeps
it when it's a gap."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from services.managed_devices import MISSED_EVENT_SOURCE
from services.timefmt import clock_label, moment_label
from test_managed_devices import (  # noqa: F401 -- fixtures
    Phone, _row, _token, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready,
)

EASTERN = ZoneInfo("America/New_York")


def _events() -> list[str]:
    return _with_conn(lambda conn: [r["message"] for r in conn.execute(
        "SELECT message FROM system_events WHERE source = ? ORDER BY id", (MISSED_EVENT_SOURCE,))])


def _missed(count: int, reason: str = "failed to connect to /192.168.1.200 (port 443) after 10000ms") -> dict:
    return {"missed_count": count, "missed_since_ms": int(time.time() * 1000) - 20 * 60 * 1000,
            "missed_reason": reason}


def test_a_gap_goes_into_events(enrolled):
    device, phone = enrolled

    response = phone.heartbeat(**_missed(4))

    assert response.status_code == 200, response.get_json()
    [message] = _events()
    assert " missed 4 check-ins from " in message
    assert message.endswith("The last one failed with: failed to connect to /192.168.1.200 (port 443) after 10000ms")
    assert json.loads(_row("managed_devices", device)["heartbeat"])["missed_count"] == 4


def test_one_failed_check_in_is_kept_but_not_logged(enrolled):
    device, phone = enrolled

    phone.heartbeat(**_missed(1))

    assert _events() == []
    assert json.loads(_row("managed_devices", device)["heartbeat"])["missed_count"] == 1


def test_an_ordinary_heartbeat_says_nothing_missed(enrolled):
    device, phone = enrolled

    assert phone.heartbeat().status_code == 200

    assert _events() == []
    assert json.loads(_row("managed_devices", device)["heartbeat"])["missed_count"] is None


def test_an_empty_reason_still_logs_the_gap(enrolled):
    _device, phone = enrolled

    phone.heartbeat(**_missed(2, reason=""))

    assert _events()[0].endswith("The last one failed with: no reason given")


def test_bad_missed_values_are_refused(enrolled):
    _device, phone = enrolled

    assert phone.heartbeat(**_missed(0)).status_code == 400
    assert phone.heartbeat(missed_count=3).status_code == 400
    assert _events() == []


def test_a_long_reason_is_cut_not_refused(enrolled):
    """internal #819: refused, every later check-in would have been too."""
    _device, phone = enrolled

    assert phone.heartbeat(**_missed(3, reason="x" * 201)).status_code == 200

    assert _events()[0].endswith("The last one failed with: " + "x" * 200)


def test_clock_label_has_no_padded_hour():
    assert clock_label(datetime(2026, 11, 19, 13, 5, tzinfo=EASTERN)) == "1:05 PM"
    assert clock_label(datetime(2026, 11, 19, 0, 30, tzinfo=EASTERN)) == "12:30 AM"
    assert clock_label(datetime(2026, 11, 19, 12, 0, tzinfo=EASTERN)) == "12:00 PM"


def test_moment_label_names_another_day():
    now = datetime(2026, 11, 19, 18, 0, tzinfo=timezone.utc)

    assert moment_label(datetime(2026, 11, 19, 8, 14, tzinfo=EASTERN), now) == "8:14 AM"
    assert moment_label(datetime(2026, 11, 18, 20, 27, tzinfo=EASTERN), now) == "Nov 18, 8:27 PM"

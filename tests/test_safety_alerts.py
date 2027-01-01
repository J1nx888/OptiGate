"""The parents' alert that safety scanning on a phone can't fully work
(internal #534, services/safety_alerts.py): raised at once while scanning is
on, in Events, as one push and on every page's banner; acknowledged for
a day; cleared when scanning works again or is turned off."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import db
from ntfy_sender import NtfyError, NtfySender
from services.phone_safety import EVENT_SOURCE, REASONS
from services.safety_alerts import HIDDEN_FOR, REASON_PROBLEM
from test_managed_devices import (  # noqa: F401 -- fixtures
    Phone, _row, _token, _with_conn, ca_file, enrolled, fresh_enrol_limiter, ready,
)
from webapi import remote_policy

DEGRADED = {"safety_state": "degraded", "safety_reasons": ["no_all_files"]}
NO_PERMISSION = {"safety_state": "no_permission", "safety_reasons": []}
WAITING = {"safety_state": "waiting", "safety_reasons": []}
OFF = {"safety_state": "off", "safety_reasons": []}
ALERT_COLUMNS = {"safety_alerted_at", "safety_acknowledged_at"}
BEFORE_ALERT = 2


class _Sender:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        self.fail = False

    def send(self, message: str, click: str = "") -> None:
        if self.fail:
            raise NtfyError("ntfy alert not delivered: timed out")
        self.sent.append((message, click))


@pytest.fixture
def sender(monkeypatch):
    recorder = _Sender()
    monkeypatch.setattr(NtfySender, "from_settings", classmethod(lambda cls, conn, **kwargs: recorder))
    return recorder


@pytest.fixture
def scanning(enrolled, signed_in, sender):
    """A phone with safety scanning turned on."""
    device, phone = enrolled
    response = signed_in.put(f"/api/v1/devices/{device}/managed/safety", json={"scanning": True})
    assert response.status_code == 200, response.get_json()
    return device, phone


def _banner(client) -> list[dict]:
    return client.get("/api/v1/meta").get_json()["safety_alerts"]


def _acknowledge(client, device):
    return client.post(f"/api/v1/devices/{device}/managed/safety/acknowledge")


def _events() -> list[tuple[str, str]]:
    return _with_conn(lambda conn: [(r["severity"], r["message"]) for r in conn.execute(
        "SELECT severity, message FROM system_events WHERE source = ? AND message NOT LIKE 'A parent%' ORDER BY id",
        (EVENT_SOURCE,))])


def test_partial_scanning_raises_it_at_once(scanning, signed_in, sender):
    device, phone = scanning

    assert phone.heartbeat(**DEGRADED).status_code == 200

    assert _banner(signed_in) == [
        {"device_id": device, "label": "Spare phone", "state": "degraded", "reasons": ["no_all_files"]},
    ]
    assert _events() == [("error", "Safety scanning on Spare phone isn't fully working: all-files access was "
                                    "switched off on the phone, so hidden folders can't be checked.")]
    assert len(sender.sent) == 1
    message, click = sender.sent[0]
    assert message == "OptiGate: safety scanning on Spare phone isn't fully working. See the device page."
    assert click.endswith(f"/devices/{device}#safety")


@pytest.mark.parametrize(("reasons", "problem"), [
    pytest.param(["no_screen", "no_notifications"],
                 "the screen reader for Google Messages is off, so RCS and sent texts there aren't checked; "
                 "the notification reader for Google Messages is off", id="texts"),
    pytest.param(["model_failed"], "a model failed its check, so photos wait for it", id="model"),
    pytest.param([], "part of it can't run; the device page says why", id="unnamed"),
])
def test_the_entry_names_each_reason_the_phone_gave(scanning, reasons, problem):
    _device, phone = scanning

    phone.heartbeat(safety_state="degraded", safety_reasons=reasons)

    assert _events() == [("error", f"Safety scanning on Spare phone isn't fully working: {problem}.")]


def test_every_reason_a_phone_may_give_has_its_words():
    assert set(REASON_PROBLEM) == set(REASONS)


def test_no_access_raises_it_too(scanning, signed_in):
    device, phone = scanning

    phone.heartbeat(**NO_PERMISSION)

    assert [alert["state"] for alert in _banner(signed_in)] == ["no_permission"]
    assert _events() == [("error", "Safety scanning on Spare phone isn't fully working: the app has no access "
                                    "to the phone's photos and videos.")]


def test_later_check_ins_raise_nothing_more(scanning, sender):
    _device, phone = scanning

    phone.heartbeat(**DEGRADED)
    phone.heartbeat(**DEGRADED)
    phone.heartbeat(**NO_PERMISSION)

    assert len(sender.sent) == 1
    assert len(_events()) == 1


def test_acknowledged_it_leaves_the_banner_for_a_day(scanning, signed_in):
    device, phone = scanning
    phone.heartbeat(**DEGRADED)

    response = _acknowledge(signed_in, device)

    assert response.status_code == 200, response.get_json()
    assert response.get_json()["notice"]["code"] == "managed.safety.acknowledged"
    assert _banner(signed_in) == []
    phone.heartbeat(**DEGRADED)
    assert _banner(signed_in) == []


def test_a_day_after_acknowledging_it_is_back(scanning, signed_in):
    device, phone = scanning
    phone.heartbeat(**DEGRADED)
    _acknowledge(signed_in, device)
    a_day_ago = datetime.now(timezone.utc) - HIDDEN_FOR - timedelta(minutes=1)
    _with_conn(lambda conn: conn.execute(
        "UPDATE managed_devices SET safety_acknowledged_at = ? WHERE device_id = ?",
        (a_day_ago.strftime("%Y-%m-%dT%H:%M:%SZ"), device)))

    assert [alert["device_id"] for alert in _banner(signed_in)] == [device]


def test_working_again_clears_it_and_events_says_so(scanning, signed_in, sender):
    _device, phone = scanning
    phone.heartbeat(**DEGRADED)

    phone.heartbeat(**WAITING)

    assert _banner(signed_in) == []
    assert _events()[-1] == ("recovery", "Safety scanning on Spare phone works again.")
    phone.heartbeat(**DEGRADED)
    assert len(_banner(signed_in)) == 1
    assert len(sender.sent) == 2


def test_turned_off_it_clears_quietly(scanning, signed_in):
    device, phone = scanning
    phone.heartbeat(**DEGRADED)

    signed_in.put(f"/api/v1/devices/{device}/managed/safety", json={"scanning": False})

    assert _banner(signed_in) == []
    phone.heartbeat(**OFF)
    assert [severity for severity, _message in _events()] == ["error"]
    assert _row("managed_devices", device)["safety_alerted_at"] is None


def test_a_report_from_before_the_switch_raises_nothing(enrolled, signed_in, sender):
    _device, phone = enrolled

    phone.heartbeat(**DEGRADED)

    assert _banner(signed_in) == []
    assert sender.sent == []


def test_an_app_before_it_raises_nothing(scanning, signed_in, sender):
    _device, phone = scanning

    phone.heartbeat()

    assert _banner(signed_in) == []
    assert sender.sent == []


def test_a_push_not_delivered_still_shows_the_banner(scanning, signed_in, sender):
    _device, phone = scanning
    sender.fail = True

    phone.heartbeat(**DEGRADED)

    assert len(_banner(signed_in)) == 1
    assert ("error", "ntfy alert not delivered: timed out") in _events()


def test_nothing_to_acknowledge_is_refused(scanning, signed_in):
    device, _phone = scanning

    assert _acknowledge(signed_in, device).status_code == 404


def test_acknowledging_works_from_away():
    assert "post_device_managed_safety_acknowledge" in remote_policy.REMOTE_OK


def test_enrolled_again_the_phone_starts_with_no_alert(scanning, signed_in, api_client):
    device, phone = scanning
    phone.heartbeat(**DEGRADED)

    again = Phone(api_client)
    assert again.enrol(_token(device)).status_code == 201

    assert _banner(signed_in) == []
    row = _row("managed_devices", device)
    assert (row["safety_alerted_at"], row["safety_acknowledged_at"]) == (None, None)


def test_a_database_at_migration_two_gains_the_columns(conn):
    for column in ALERT_COLUMNS:
        conn.execute(f"ALTER TABLE managed_devices DROP COLUMN {column}")
    conn.execute(f"PRAGMA user_version = {BEFORE_ALERT}")

    db.init_db(conn)

    assert ALERT_COLUMNS <= {row["name"] for row in conn.execute("PRAGMA table_info(managed_devices)")}
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)

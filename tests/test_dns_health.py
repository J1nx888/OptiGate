"""dashboard/services/dns_health.py and services/technitium.py: the DNS
server card's state and facts, and the dashboard's Technitium client, which
reads Technitium's token from its file."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

import pytest

import db
import dns_layout
from services import dns_health, technitium
from technitium_client import TechnitiumClient
from technitium_fakes import TOKEN, FakeTechnitiumApi, use_token

NOW = datetime(2026, 10, 7, 12, 0, 30, tzinfo=timezone.utc)
V1 = "1" * 64
V2 = "2" * 64
STALE = {"at": "2026-10-07T11:58:00Z"}


@pytest.fixture
def dns_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(dns_health, "DNS_DIR", str(tmp_path))
    return tmp_path


def _status(directory, **over) -> None:
    fields = {
        "schema": 1, "at": "2026-10-07T12:00:25Z", "started_at": "2026-10-07T11:00:00Z",
        "plugin_version": "1.0.0", "policy_version": V1, "policy_generated_at": None, "policy_error": None,
        "counters": {"queries": 120, "blocked": 7}, "sets": [], "skipped_regex": [],
        "events_written": 30, "events_dropped": 0,
    }
    fields.update(over)
    (directory / dns_layout.STATUS_FILE).write_text(json.dumps(fields), encoding="utf-8")


def _policy(conn, directory, version: str) -> None:
    path = directory / dns_layout.POLICY_FILE
    path.write_text("{}", encoding="utf-8")
    written = (NOW - timedelta(minutes=10)).timestamp()
    os.utime(path, (written, written))
    db.set_setting(conn, dns_layout.POLICY_VERSION_SETTING, version)


def _view(conn, *, reachable=True, controller_up=True, configured=True):
    return dns_health.DnsHealthView(conn, NOW).to_json(configured=configured, reachable=reachable,
                                                       controller_up=controller_up)


def test_the_card_reports_the_plugin_the_policy_and_its_counters(conn, dns_dir):
    _policy(conn, dns_dir, V1)
    _status(dns_dir, skipped_regex=[f"rule {i}: lookaround" for i in range(25)])

    assert _view(conn) == {
        "state": "skipped_regex", "tone": "warn", "configured": True, "technitium_reachable": True, "status": "fresh",
        "at": "2026-10-07T12:00:25Z", "started_at": "2026-10-07T11:00:00Z", "plugin_version": "1.0.0",
        "policy_version": V1, "policy_applied": True, "policy_error": None,
        "counters": {"queries": 120, "blocked": 7},
        "skipped_regex": [f"rule {i}: lookaround" for i in range(20)], "skipped_regex_count": 25,
        "events_dropped": 0, "technitium": None, "alert": None,
    }


@pytest.mark.parametrize(("reachable", "controller_up", "status", "written", "expected"), [
    (False, True, {}, V1, "unreachable"),
    (False, False, None, V1, "unreachable"),
    (True, False, STALE, V1, "status_stale"),
    (None, False, STALE, V1, "status_stale"),
    (True, False, None, V1, "not_running"),
    (True, False, {"policy_version": None, "policy_error": "policy.json not found"}, None, "not_running"),
    (True, True, None, V1, "status_missing"),
    (True, True, {"policy_error": "rules[2]: bad regex"}, V2, "policy_error"),
    (True, True, {"policy_version": None}, V2, "no_policy"),
    (True, True, {}, V2, "policy_pending"),
    (True, True, {"events_dropped": 3}, V1, "events_dropped"),
    (True, True, {}, V1, "running"),
    (None, True, {}, V1, "running"),
])
def test_each_state(conn, dns_dir, reachable, controller_up, status, written, expected):
    if written is not None:
        _policy(conn, dns_dir, written)
    if status is not None:
        _status(dns_dir, **status)
    assert _view(conn, reachable=reachable, controller_up=controller_up)["state"] == expected


def test_reachability_is_not_asked_without_a_client_and_false_when_technitium_fails(monkeypatch, tmp_path):
    token = use_token(monkeypatch, tmp_path)
    assert dns_health.DnsHealthView.reachable(None) is None
    FakeTechnitiumApi().install(monkeypatch)
    assert dns_health.DnsHealthView.reachable(TechnitiumClient("http://127.0.0.1:5380", token)) is True
    FakeTechnitiumApi(down=True).install(monkeypatch)
    assert dns_health.DnsHealthView.reachable(TechnitiumClient("http://127.0.0.1:5380", token)) is False


def test_the_client_reads_the_token_file_and_asks_loopback(monkeypatch, tmp_path):
    assert technitium.TechnitiumEndpoint().client() is None  # block_network points at a file with no token
    use_token(monkeypatch, tmp_path)
    monkeypatch.setenv("TECHNITIUM_API_PORT", "5399")
    api = FakeTechnitiumApi().install(monkeypatch)

    technitium.TechnitiumEndpoint().client(timeout=technitium.HEALTH_CHECK_TIMEOUT).flush_cache()

    request = api.requests[0]
    assert (request["url"], request["auth"], request["timeout"]) == ("http://127.0.0.1:5399", f"Bearer {TOKEN}", 2.0)


def test_an_unusable_port_falls_back_to_the_default(monkeypatch):
    for value in ("", "abc", "0", "70000"):
        monkeypatch.setenv("TECHNITIUM_API_PORT", value)
        assert technitium.TechnitiumEndpoint().url == "http://127.0.0.1:5380"


def test_a_token_file_without_a_usable_token_gives_no_client(monkeypatch, tmp_path):
    token = use_token(monkeypatch, tmp_path)
    for text in ("", TOKEN.upper(), TOKEN[:-1], "not a token"):
        (tmp_path / "api-token").write_text(text, encoding="ascii")
        assert technitium.TechnitiumEndpoint().client() is None, text
    monkeypatch.setenv("TECHNITIUM_API_TOKEN_FILE", token + ".gone")
    assert technitium.TechnitiumEndpoint().client() is None
    monkeypatch.delenv("TECHNITIUM_API_TOKEN_FILE")
    assert technitium.TechnitiumEndpoint().token_file == "/auth/api-token"


def test_a_token_the_dashboard_cant_read_is_reported_after_the_servers_own_problems(conn, dns_dir):
    """R1 (internal #192): Health reports a missing or unreadable token file."""
    _policy(conn, dns_dir, V1)
    _status(dns_dir)
    assert _view(conn, reachable=None, configured=False)["state"] == "token_missing"
    # Without the controller the policy facts are "not running"; the card's
    # server line still says the token can't be read.
    assert _view(conn, reachable=None, configured=False, controller_up=False)["state"] == "not_running"
    _status(dns_dir, events_dropped=3)
    assert _view(conn, reachable=None, configured=False)["state"] == "token_missing"
    _status(dns_dir, policy_version=V2)
    assert _view(conn, reachable=None, configured=False)["state"] == "policy_pending"
    _status(dns_dir, **STALE)
    assert _view(conn, reachable=None, configured=False)["state"] == "status_stale"
    assert dns_health.TONES["token_missing"] == "warn"

BAD_STATES = [
    (False, {}, V1, "unreachable"),
    (True, None, V1, "status_missing"),
    (True, STALE, V1, "status_stale"),
    (True, {"policy_error": "rules[2]: bad regex"}, V2, "policy_error"),
    (True, {"policy_version": None}, V2, "no_policy"),
]


@pytest.mark.parametrize(("reachable", "status", "written", "state"), BAD_STATES)
def test_technitium_problems_are_bad(conn, dns_dir, reachable, status, written, state):
    """Devices always use Technitium now (16b): its faults are never a standby's."""
    _policy(conn, dns_dir, written)
    if status is not None:
        _status(dns_dir, **status)
    view = _view(conn, reachable=reachable)
    assert (view["state"], view["tone"]) == (state, "bad")
    assert "devices_use" not in view


def test_the_view_carries_the_stored_alert_and_none_for_garbage(conn, dns_dir):
    import technitium_alert
    _policy(conn, dns_dir, V1)
    _status(dns_dir)
    assert _view(conn)["alert"] is None
    alert = technitium_alert.Alert("unreachable", "Technitium isn't working properly: x.", "2026-10-07T12:00:00Z")
    db.set_setting(conn, technitium_alert.ALERT_SETTING, json.dumps(alert.to_json()))
    assert _view(conn)["alert"] == alert.to_json()
    db.set_setting(conn, technitium_alert.ALERT_SETTING, "not json")
    assert _view(conn)["alert"] is None


def test_an_alert_that_cannot_be_read_is_none(conn, dns_dir, monkeypatch):
    import sqlite3

    import technitium_alert

    def broken(_conn):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(technitium_alert.Alert, "stored", staticmethod(broken))
    _policy(conn, dns_dir, V1)
    assert _view(conn, reachable=False)["alert"] is None


def test_the_other_tones(conn, dns_dir):
    _policy(conn, dns_dir, V1)
    _status(dns_dir)
    assert _view(conn)["tone"] == "ok"
    assert _view(conn, controller_up=False)["tone"] == "off"

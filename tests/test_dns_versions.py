"""common/dns_versions.py: the release number, the switch request the
dashboard stores, the JSON settings, and the reader of what the controller
mirrors from the versions volume (docs/server/technitium.md, "Technitium
versions")."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

import backup
import db
import dns_versions
from dns_versions import BUNDLED, Version, VersionRequest, VersionStatus


def test_versions_parse_strictly_and_order_numerically():
    assert Version.parse("15.6.0") == Version(15, 6, 0)
    assert Version.parse("15.6.0") < Version.parse("15.10.0") < Version.parse("16.0.0")
    assert str(Version.parse("16.0.1")) == "16.0.1"
    for text in ("v15.6.0", "15.6", "15.6.0.1", "15.6.0 ", "", "x.y.z", None, 15):
        assert Version.parse(text) is None, text


def test_a_switch_request_round_trips_and_a_bad_one_reads_as_none(conn):
    request = VersionRequest.new("16.0.0", "admin", from_source=True)
    request.save(conn)
    assert VersionRequest.load(conn) == request
    assert set(json.loads(db.get_setting(conn, dns_versions.REQUESTED_SETTING))) == {
        "id", "version", "from_source", "requested_at", "by"}
    assert len(request.id) == 32 and request.requested_at.endswith("Z") and request.from_source is True
    assert (VersionRequest.new(BUNDLED, "admin").version, VersionRequest.new(BUNDLED, "admin").from_source) == (
        BUNDLED, False)
    for bad in (("not-an-id", "16.0.0", "", "admin"), ("a" * 32, "latest", "", "admin"),
                ("a" * 32, "16.0.0", "", "admin", "yes"), ("a" * 32, BUNDLED, "", "admin", True)):
        with pytest.raises(ValueError):
            VersionRequest(*bad)
    db.set_setting(conn, dns_versions.REQUESTED_SETTING, '{"id": "short", "version": "16.0.0"}')
    assert VersionRequest.load(conn) is None
    db.set_setting(conn, dns_versions.REQUESTED_SETTING, json.dumps(
        {"id": "b" * 32, "version": "16.0.0", "from_source": "yes", "requested_at": "", "by": "admin"}))
    assert VersionRequest.load(conn) is None
    db.set_setting(conn, dns_versions.REQUESTED_SETTING, "not json")
    assert VersionRequest.load(conn) is None


def test_json_settings_hold_objects_and_lists_only(conn):
    setting = dns_versions.JsonSetting(dns_versions.HASHES_SETTING)
    assert setting.load(conn) is None
    setting.save(conn, {"16.0.0": {"archive_sha256": "a" * 64}})
    assert setting.load(conn) == {"16.0.0": {"archive_sha256": "a" * 64}}
    db.set_setting(conn, dns_versions.HASHES_SETTING, '"a string"')
    assert setting.load(conn) is None


def test_the_status_reader_reports_what_runs_and_the_last_switch():
    status = VersionStatus({
        "running": {"version": BUNDLED, "bundled_version": "15.6.0", "started_at": "2026-10-09T12:00:00Z"},
        "last_switch": {"id": "1" * 32, "version": "16.0.0", "state": "rolled_back", "detail": "It failed.",
                        "updated_at": "2026-10-09T12:01:00Z"},
        "selected": BUNDLED,
        "previous": "16.0.0",
    })
    assert status.running() == {"version": BUNDLED, "number": "15.6.0", "bundled_version": "15.6.0",
                                "started_at": "2026-10-09T12:00:00Z"}
    a_minute_later = datetime(2026, 10, 9, 12, 2, tzinfo=timezone.utc)
    assert status.health_json(a_minute_later) == {
        "version": "15.6.0", "bundled": True, "bundled_version": "15.6.0",
        "last_switch": {"version": "16.0.0", "state": "rolled_back", "detail": "It failed.", "at": "2026-10-09T12:01:00Z"},
    }
    assert (status.selected(), status.previous()) == (BUNDLED, "16.0.0")
    selected = VersionStatus({"running": {"version": "16.0.0", "bundled_version": "15.6.0"}}).health_json()
    a_day_later = datetime(2026, 10, 10, 12, 2, tzinfo=timezone.utc)
    assert status.health_json(a_day_later)["last_switch"] is None, "Health shows a switch for 24 h"
    assert (selected["version"], selected["bundled"]) == ("16.0.0", False)
    assert VersionStatus(None).health_json() is None
    assert VersionStatus({"running": {"version": "latest"}}).running() is None
    assert VersionStatus({"last_switch": {"state": "odd"}}).last_switch() is None


def test_busy_while_a_job_runs_or_a_request_waits_for_the_controller():
    request = VersionRequest("b" * 32, "16.0.0", "2026-10-09T12:00:00Z", "admin")
    assert VersionStatus({}).busy(request) is True
    assert VersionStatus({"taken_request_id": "b" * 32}).busy(request) is False
    running_job = {"taken_request_id": "b" * 32, "job": {"phase": "building", "log_tail": ["x"] * 50}}
    assert VersionStatus(running_job).busy(request) is True
    assert len(VersionStatus(running_job).job()["log_tail"]) == 40
    assert VersionStatus({"job": {"phase": "done"}}).busy(None) is False


def test_the_seven_settings_stay_out_of_backups():
    keys = {dns_versions.CATALOG_SETTING, dns_versions.CHECKED_AT_SETTING, dns_versions.CHECK_ERROR_SETTING,
            dns_versions.CHECK_REQUESTED_SETTING, dns_versions.REQUESTED_SETTING, dns_versions.STATUS_SETTING,
            dns_versions.HASHES_SETTING}
    assert len(keys) == 7
    assert keys <= set(backup.EXCLUDED_SETTINGS)

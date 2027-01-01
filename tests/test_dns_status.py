"""common/dns_status.py: reading the OptiGate DNS App's status.json and
judging the DNS server against the policy the controller last wrote."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

import db
import dns_layout
import dns_status
from dns_status import DnsServerCheck, PluginStatus

NOW = datetime(2026, 10, 7, 12, 0, 30, tzinfo=timezone.utc)
V1 = "1" * 64
V2 = "2" * 64


def _status(**over) -> dict:
    fields = {
        "schema": 1, "at": "2026-10-07T12:00:25Z", "started_at": "2026-10-07T11:00:00Z",
        "plugin_version": "1.0.0", "policy_version": V1, "policy_generated_at": "2026-10-07T11:59:00Z",
        "policy_error": None, "counters": {"queries": 10, "blocked": 2}, "sets": [], "skipped_regex": [],
        "events_written": 5, "events_dropped": 0,
    }
    fields.update(over)
    return fields


def _check(status: dict | None, *, reachable: bool | None = True, written: str | None = V1,
           written_ago: int | None = 600) -> DnsServerCheck:
    plugin = None if status is None else PluginStatus(status)
    written_at = None if written_ago is None else NOW - timedelta(seconds=written_ago)
    return DnsServerCheck(reachable, plugin, written, written_at, NOW)


def test_a_missing_or_unusable_status_file_reads_as_none(tmp_path):
    assert PluginStatus.read(str(tmp_path)) is None
    path = tmp_path / dns_layout.STATUS_FILE
    for text in ("not json", "[]", json.dumps(_status(schema=2)), json.dumps(_status(at=None)),
                 json.dumps(_status(at="2026-10-07 12:00:25"))):
        path.write_text(text, encoding="utf-8")
        assert PluginStatus.read(str(tmp_path)) is None, text
    path.write_text(json.dumps(_status()), encoding="utf-8")
    assert PluginStatus.read(str(tmp_path)).policy_version == V1


def test_fields_of_the_wrong_type_read_as_absent():
    status = PluginStatus(_status(
        plugin_version=7, policy_version="", counters={"queries": 3, "blocked": "x", "servfail": True, "nodata": -1},
        skipped_regex=["rule 4: lookaround", 9], events_dropped="many",
    ))
    assert (status.plugin_version, status.policy_version, status.policy_error) == (None, None, None)
    assert status.counters == {"queries": 3}
    assert status.skipped_regex == ["rule 4: lookaround"]
    assert status.events_dropped == 0


def test_the_status_is_fresh_for_thirty_seconds():
    assert _check(_status(at="2026-10-07T12:00:00Z")).freshness() == dns_status.FRESH
    assert _check(_status(at="2026-10-07T11:59:59Z")).freshness() == dns_status.STALE
    assert _check(None).freshness() == dns_status.MISSING


def test_problems_come_worst_first():
    assert _check(_status(), reachable=False).problem() == dns_status.UNREACHABLE
    assert _check(None).problem() == dns_status.STATUS_MISSING
    assert _check(_status(at="2026-10-07T11:59:00Z")).problem() == dns_status.STATUS_STALE
    refused = _status(policy_version=V1, policy_error="rules[3]: match has two keys")
    assert _check(refused, written=V2).problem() == dns_status.POLICY_ERROR
    assert _check(_status()).problem() is None
    assert _check(_status(), reachable=None).problem() is None


def test_a_new_policy_gets_a_minute_before_it_counts_as_not_applied():
    assert _check(_status(), written=V2, written_ago=60).problem() is None
    assert _check(_status(), written=V2, written_ago=61).problem() == dns_status.POLICY_PENDING
    assert _check(_status(policy_version=None), written=V2, written_ago=30).problem() is None
    assert _check(_status(policy_version=None), written=V2, written_ago=61).problem() == dns_status.NO_POLICY


def test_no_policy_file_at_all_is_no_policy_not_a_refused_one():
    """Before the controller's first write the plugin reports "policy.json not found"."""
    not_found = _status(policy_version=None, policy_error="policy.json not found")
    assert _check(not_found, written=None, written_ago=None).problem() == dns_status.NO_POLICY


def test_policy_applied_needs_both_sides():
    assert _check(_status()).policy_applied() is True
    assert _check(_status(), written=V2).policy_applied() is False
    assert _check(_status(), written=None).policy_applied() is None
    assert _check(_status(at="2026-10-07T11:59:00Z")).policy_applied() is None


def test_load_reads_the_setting_and_when_policy_json_was_written(conn, tmp_path):
    (tmp_path / dns_layout.STATUS_FILE).write_text(json.dumps(_status()), encoding="utf-8")
    policy = tmp_path / dns_layout.POLICY_FILE
    policy.write_text("{}", encoding="utf-8")
    written = (NOW - timedelta(seconds=120)).timestamp()
    os.utime(policy, (written, written))
    db.set_setting(conn, dns_layout.POLICY_VERSION_SETTING, V2)

    check = DnsServerCheck.load(conn, str(tmp_path), True, NOW)

    assert check.policy_applied() is False
    assert check.problem() == dns_status.POLICY_PENDING


def test_a_loaded_policy_with_no_written_version_is_not_a_problem():
    """Nothing written to compare with (a fresh database over an old DNS
    volume): unknown, as policy_applied() says, not "not the newest"."""
    check = _check(_status(), written=None, written_ago=None)
    assert (check.problem(), check.policy_applied()) == (None, None)
"""dashboard/services/technitium_versions.py: the DNS server version card's
view and its two requests, and the version line on Health's DNS server card
(services/dns_health.py, docs/server/technitium.md, "Technitium versions")."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

import db
import dns_versions
from dns_versions import BUNDLED, VersionRequest
from services import dns_health
from services import technitium_versions as versions
from services.result import ServiceError

CATALOG = {"bundled": "15.6.0", "floor": "15.6.0", "versions": [
    {"version": "16.1.0", "server_commit": "a" * 40, "library_commit": "b" * 40, "archive_sha256": None,
     "known": False, "problem": None},
    {"version": "16.0.0", "server_commit": "c" * 40, "library_commit": "d" * 40, "archive_sha256": None,
     "known": False, "problem": "tag_moved"},
    {"version": "15.6.0", "server_commit": "e" * 40, "library_commit": "f" * 40, "archive_sha256": "1" * 64,
     "known": True, "problem": None},
]}


def _status(conn, running: str = BUNDLED, **over) -> None:
    status = {
        "running": {"version": running, "bundled_version": "15.6.0", "plugin_build_id": "c" * 64,
                    "started_at": "2026-10-09T12:00:00Z", "runtime": []},
        "selected": running, "previous": None, "last_switch": None, "builder": None, "job": None,
        "taken_request_id": None, "handled_switch_id": None,
        "builds": [{"version": "16.1.0", "source": "archive", "trust": "first_use", "archive_sha256": "2" * 64,
                    "runtime": "x", "built_at": "2026-10-09T11:00:00Z", "plugin_build_ids": ["c" * 64]}],
    }
    status.update(over)
    dns_versions.STATUS.save(conn, status)


@pytest.fixture
def controller_up(monkeypatch):
    from services import health
    monkeypatch.setattr(health, "interception_controller_is_up", lambda conn: True)


def test_the_view_lists_the_releases_with_what_runs_and_what_was_built(conn):
    dns_versions.CATALOG.save(conn, CATALOG)
    _status(conn)
    view = versions.TechnitiumVersions(conn).view()
    assert view["bundled_version"] == "15.6.0"
    assert view["running"] == {"version": BUNDLED, "number": "15.6.0", "bundled_version": "15.6.0",
                               "started_at": "2026-10-09T12:00:00Z"}
    rows = [(row["version"], row["bundled"], row["running"], row["built"], row["trust"], row["problem"])
            for row in view["versions"]]
    assert rows == [
        ("16.1.0", False, False, True, "first_use", None),
        ("16.0.0", False, False, False, None, "tag_moved"),
        ("15.6.0", True, True, False, None, None),
    ]
    assert (view["busy"], view["job"], view["controller_up"]) == (False, None, False)


def test_a_switch_request_is_stored_once_and_shows_as_queued(conn, controller_up):
    dns_versions.CATALOG.save(conn, CATALOG)
    _status(conn)
    notice = versions.TechnitiumVersions(conn).request_switch("16.1.0", from_source=True)
    assert (notice.code, notice.params, notice.followup.code) == (
        "dns_versions.requested", {"version": "16.1.0"}, "dns_versions.applies")
    request = VersionRequest.load(conn)
    assert (request.version, request.from_source, request.by) == ("16.1.0", True, "admin")
    view = versions.TechnitiumVersions(conn).view()
    assert view["busy"] is True
    assert (view["job"]["phase"], view["job"]["version"]) == ("queued", "16.1.0")
    # Not taken yet (the controller may be stopped): a new choice replaces it.
    versions.TechnitiumVersions(conn).request_switch("15.6.0")
    assert VersionRequest.load(conn).version == "15.6.0"
    _status(conn, taken_request_id=VersionRequest.load(conn).id,
            job={"phase": "building", "version": "15.6.0", "target": "15.6.0", "log_tail": []})
    with pytest.raises(ServiceError) as busy:
        versions.TechnitiumVersions(conn).request_switch("16.1.0")
    assert (busy.value.code, busy.value.status) == ("dns_versions.busy", 409)


def test_a_switch_is_refused_for_a_bad_unknown_moved_or_running_version(conn):
    dns_versions.CATALOG.save(conn, CATALOG)
    _status(conn)
    for version, code in (("latest", "dns_versions.bad_version"), ("17.0.0", "dns_versions.unknown"),
                          ("16.0.0", "dns_versions.tag_moved"), (BUNDLED, "dns_versions.already_running")):
        with pytest.raises(ServiceError) as refused:
            versions.TechnitiumVersions(conn).request_switch(version)
        assert refused.value.code == code, version
    assert VersionRequest.load(conn) is None


def test_going_back_to_the_bundled_version_names_it_and_warns_without_the_controller(conn):
    dns_versions.CATALOG.save(conn, CATALOG)
    _status(conn, running="16.1.0")
    notice = versions.TechnitiumVersions(conn).request_switch(BUNDLED, from_source=True)
    assert (notice.code, notice.params) == ("dns_versions.requested_bundled", {"version": "15.6.0"})
    assert (notice.followup.code, notice.followup.level) == ("dns_versions.controller_off", "warning")
    assert (VersionRequest.load(conn).version, VersionRequest.load(conn).from_source) == (BUNDLED, False)


def test_check_now_records_the_press(conn, controller_up):
    notice = versions.TechnitiumVersions(conn).request_check()
    assert (notice.code, notice.followup) == ("dns_versions.check_requested", None)
    assert db.get_setting(conn, dns_versions.CHECK_REQUESTED_SETTING).endswith("Z")


def test_the_health_card_names_the_release_that_runs_and_the_last_switch(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(dns_health, "DNS_DIR", str(tmp_path))
    soon = datetime(2026, 10, 9, 12, 10, tzinfo=timezone.utc)
    assert dns_health.DnsHealthView(conn).to_json(configured=True, reachable=True, controller_up=True)["technitium"] is None
    _status(conn, running="16.1.0", last_switch={
        "id": "1" * 32, "version": "16.1.0", "state": "running",
        "detail": "Technitium 16.1.0 passed its start-up check.", "updated_at": "2026-10-09T12:05:00Z",
    })
    assert dns_health.DnsHealthView(conn, soon).to_json(configured=True, reachable=True, controller_up=True)["technitium"] == {
        "version": "16.1.0", "bundled": False, "bundled_version": "15.6.0",
        "last_switch": {"version": "16.1.0", "state": "running",
                        "detail": "Technitium 16.1.0 passed its start-up check.", "at": "2026-10-09T12:05:00Z"},
    }

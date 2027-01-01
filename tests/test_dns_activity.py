"""dashboard/services/dns_activity.py: the Report's DNS activity section
(internal #500), Technitium's part through the real client and a fake API."""
from __future__ import annotations

import zoneinfo
from datetime import datetime, timezone

import pytest

import technitium_sync
from services import dns_activity, report
from services.result import ServiceError
from services.time_range import TimeRange
from technitium_client import TechnitiumClient
from technitium_fakes import FakeTechnitiumApi, use_token

NOW = datetime(2026, 11, 15, 14, 30, tzinfo=timezone.utc)
ZONE = zoneinfo.ZoneInfo("America/New_York")


@pytest.fixture
def client(monkeypatch, tmp_path) -> TechnitiumClient:
    return TechnitiumClient("http://127.0.0.1:5380", use_token(monkeypatch, tmp_path))


def _filters(conn, **args):
    return report.ReportFilters.from_args(conn, args, now=NOW)


def test_the_household_part_asks_for_the_reports_period_and_maps_names_and_cache(conn, monkeypatch, client):
    api = FakeTechnitiumApi().install(monkeypatch)

    household = dns_activity.report_view(conn, _filters(conn, range="24h"), client)["household"]

    assert household == {
        "available": True, "from": "2026-11-14T14:30:00Z", "partial": False, "days": dns_activity.STATS_DAYS,
        "top_domains": [{"name": "www.example.org", "count": 120}, {"name": "cdn.example.net", "count": 80}],
        "top_blocked": [{"name": "ads.example.com", "count": 50}],
        "cached_entries": 4321,
    }
    assert [(r["path"], r["form"]) for r in api.requests] == [
        ("/api/dashboard/stats/get",
         {"type": "Custom", "start": "2026-11-14T14:30:00Z", "end": "2026-11-15T14:30:00Z", "utc": "true"}),
    ]


def test_malformed_statistics_read_as_zero_or_empty_and_top_lists_stop_at_ten(conn, monkeypatch, client):
    domains = [{"name": f"site{i}.example", "hits": 20 - i} for i in range(12)]
    FakeTechnitiumApi(stats={"stats": "many", "topDomains": [{"hits": 3}, *domains]}).install(monkeypatch)

    household = dns_activity.report_view(conn, _filters(conn), client)["household"]

    assert [row["name"] for row in household["top_domains"]] == [f"site{i}.example" for i in range(10)]
    assert (household["top_blocked"], household["cached_entries"]) == ([], 0)


def test_a_period_reaching_back_past_what_technitium_keeps_starts_at_its_oldest_day(monkeypatch, client):
    api = FakeTechnitiumApi().install(monkeypatch)
    period = TimeRange.from_args({"range": "custom", "from": "2026-10-01T00:00", "to": "2026-10-20T00:00"}, ZONE, NOW)

    household = dns_activity.HouseholdNames(client, period).view()

    assert (household["from"], household["partial"]) == ("2026-10-16T14:30:00Z", True)
    assert api.requests[0]["form"]["start"] == "2026-10-16T14:30:00Z"


def test_a_period_that_ended_before_what_technitium_keeps_asks_nothing(monkeypatch, client):
    api = FakeTechnitiumApi().install(monkeypatch)
    period = TimeRange.from_args({"range": "custom", "from": "2026-09-01T00:00", "to": "2026-10-01T00:00"}, ZONE, NOW)

    assert dns_activity.HouseholdNames(client, period).view() == {
        "available": False, "reason": "too_old", "days": dns_activity.STATS_DAYS}
    assert api.requests == []


def test_technitium_keeps_the_days_the_controller_sets():
    assert technitium_sync.FIXED_SETTINGS["maxStatFileDays"] == str(dns_activity.STATS_DAYS)


def test_the_counts_are_shown_without_a_token_or_an_answering_technitium(conn, monkeypatch, client):
    api = FakeTechnitiumApi().install(monkeypatch)
    assert dns_activity.report_view(conn, _filters(conn), None)["household"] == {
        "available": False, "reason": "not_configured"}
    assert api.requests == []

    FakeTechnitiumApi(down=True).install(monkeypatch)
    view = dns_activity.report_view(conn, _filters(conn), client)

    assert view["household"] == {"available": False, "reason": "unreachable"}
    assert set(view["traffic"]) >= {"lookups", "devices", "bars"}


def test_a_token_that_went_missing_reads_as_not_configured(conn, monkeypatch, tmp_path):
    api = FakeTechnitiumApi().install(monkeypatch)
    client = TechnitiumClient("http://127.0.0.1:5380", str(tmp_path / "gone"))

    assert dns_activity.report_view(conn, _filters(conn), client)["household"] == {
        "available": False, "reason": "not_configured"}
    assert api.requests == []


def test_clearing_the_cache_asks_technitium_to_flush_it(monkeypatch, client):
    api = FakeTechnitiumApi().install(monkeypatch)

    assert dns_activity.clear_cache(client).code == "report.dns_cache.cleared"
    assert api.paths() == ["/api/cache/flush"]


@pytest.mark.parametrize("down, code", [(None, "report.dns_cache.not_configured"),
                                        (True, "report.dns_cache.unreachable")], ids=["no_token", "down"])
def test_a_cache_that_cant_be_cleared_says_why(monkeypatch, client, down, code):
    FakeTechnitiumApi(down=True).install(monkeypatch)

    with pytest.raises(ServiceError) as raised:
        dns_activity.clear_cache(client if down else None)

    assert (raised.value.code, raised.value.status) == (code, 503)

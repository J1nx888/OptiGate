"""The Report's DNS activity section (internal #500): OptiGate's own counts,
which follow the person and the period (services/traffic_figures.py),
and what only Technitium knows, for the whole household: the names
looked up and blocked most, and the cache (docs/server/technitium.md,
"Health and statistics"). Read on demand."""
from __future__ import annotations

import logging
import sqlite3
from datetime import timedelta

import dns_status
from services import traffic_figures
from services.result import Notice, ServiceError
from services.time_range import TimeRange
from services.timefmt import iso_utc_dt
from technitium_client import MISSING_TOKEN, TechnitiumClient, TechnitiumError

log = logging.getLogger("dashboard.dns_activity")

TOP_NAMES = 10  # stats/get's own top lists hold 10

# How many days of statistics Technitium keeps (maxStatFileDays, set by
# controller/technitium_sync.py).
STATS_DAYS = 30


class StatsRows:
    """Reads the rows of Technitium's statistics replies, which may hold
    anything: what isn't a count reads as 0, a row without a name is left out."""

    @classmethod
    def top(cls, rows: object) -> list[dict]:
        rows = rows if isinstance(rows, list) else []
        return [
            {"name": row["name"], "count": cls.count(row.get("hits"))}
            for row in rows if isinstance(row, dict) and isinstance(row.get("name"), str)
        ][:TOP_NAMES]

    @staticmethod
    def count(value: object) -> int:
        return value if dns_status.is_count(value) else 0


class HouseholdNames:
    """The household-wide part: the names looked up and blocked most in
    the period, and how many answers Technitium has cached. A period
    reaching back further than Technitium keeps starts at its oldest day;
    one that ended before it has nothing to show."""

    def __init__(self, client: TechnitiumClient, period: TimeRange) -> None:
        self._client = client
        self._period = period
        self._kept_from = period.now - timedelta(days=STATS_DAYS)

    def view(self) -> dict:
        if self._period.end <= self._kept_from:
            return {"available": False, "reason": "too_old", "days": STATS_DAYS}

        start = max(self._period.start, self._kept_from)
        stats = self._client.get_stats_between(start, self._period.end)
        totals = stats.get("stats") if isinstance(stats.get("stats"), dict) else {}

        return {
            "available": True,
            "from": iso_utc_dt(start),
            "partial": start > self._period.start,
            "days": STATS_DAYS,
            "top_domains": StatsRows.top(stats.get("topDomains")),
            "top_blocked": StatsRows.top(stats.get("topBlockedDomains")),
            "cached_entries": StatsRows.count(totals.get("cachedEntries")),
        }


def _unavailable(exc: TechnitiumError) -> dict:
    log.info("DNS activity unavailable: %s", exc)
    # The token file can go between TechnitiumEndpoint.client() and the call
    # (Technitium rotating it): that is still "no token", not a down server.
    return {"available": False, "reason": "not_configured" if exc.status == MISSING_TOKEN else "unreachable"}


def report_view(conn: sqlite3.Connection, f, client: TechnitiumClient | None) -> dict:
    """GET /report/dns-activity for the Report's filters `f`. Technitium's
    part says why when it can't be read; the counts show either way."""
    household = {"available": False, "reason": "not_configured"}
    if client is not None:
        try:
            household = HouseholdNames(client, f.period).view()
        except TechnitiumError as exc:
            household = _unavailable(exc)

    return {"traffic": traffic_figures.TrafficFigures(conn, f).to_json(), "household": household}


def clear_cache(client: TechnitiumClient | None) -> Notice:
    """POST /report/dns-cache/clear: empties Technitium's cache, so every
    name is looked up again the next time a device asks for it."""
    if client is None:
        raise ServiceError("report.dns_cache.not_configured",
                           "OptiGate can't read Technitium's API token, so the cache wasn't cleared.", status=503)
    try:
        client.flush_cache()
    except TechnitiumError as exc:
        log.info("clearing Technitium's cache failed: %s", exc)
        raise ServiceError("report.dns_cache.unreachable",
                           "Technitium didn't answer, so the cache wasn't cleared. Health shows whether it is running.",
                           status=503) from None

    return Notice("report.dns_cache.cleared",
                  "The DNS cache is cleared: each name is looked up again the next time a device asks for it.")

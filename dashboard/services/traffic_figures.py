"""The Report's traffic figures (internal #145): how much ordinary traffic was
unwanted (ads, trackers and malware AdGuard blocks on its own), and how
much the household's own rules stopped.

DNS lookups come from traffic_counts, where every lookup is counted. A
block the proxy made (a site or page not given to the person, a
Crunchyroll show, a YouTube video) is no DNS lookup, so it comes from
access_log, which keeps one row per 5 minutes for a repeat.

The figures follow the Report's person and period. Its Result filter and
its two switches only choose which rows are listed, so they change
nothing here.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, time, timedelta, timezone

import traffic_counts

RULE_CATEGORY = "category"
RULE_SITE = "site"
RULE_CRUNCHYROLL = "crunchyroll"
RULE_YOUTUBE = "youtube"

# Blocks by the proxy that a household rule caused. Left out: what the
# system refuses whatever the rules say (outside_lan, blocked_shape, a
# failed lookup), and the DNS reasons, which traffic_counts already holds.
PROXY_RULE_REASONS = {
    "domain_not_assigned": RULE_SITE,
    "path_not_allowed": RULE_SITE,
    "show_not_approved": RULE_CRUNCHYROLL,
    "show_requires_user": RULE_CRUNCHYROLL,
    "yt_not_approved": RULE_YOUTUBE,
    "yt_short_not_included": RULE_YOUTUBE,
    "yt_video_not_included": RULE_YOUTUBE,
    "yt_live_not_included": RULE_YOUTUBE,
    "yt_blocked_by_parent": RULE_YOUTUBE,
}

UNWANTED_REASON = "dns_native_filter_deny"

RULE_LIMIT = 8
TOP_UNWANTED_LIMIT = 8

HOUR_FORMAT = "%Y-%m-%dT%H"


class TrafficFigures:
    """The figures for one Report view: `f` is its ReportFilters, `tz` the
    household's time zone."""

    def __init__(self, conn, f, tz, now: datetime | None = None) -> None:
        self._conn = conn
        self._f = f
        self._tz = tz
        self._local_hours: dict[str, datetime] = {}

        today = (now or datetime.now(tz)).astimezone(tz).date()
        self._days = [today - timedelta(days=i) for i in range(f.days - 1, -1, -1)]

    def to_json(self) -> dict:
        counted_from = self._counted_from()
        if counted_from is None:
            return self._json(None, Counter(), Counter(), Counter(), [])

        start = max(self._hour(self._days[0]), counted_from)
        lookups = self._lookups(start)
        proxy_blocks = self._proxy_blocks(start)

        days: Counter = Counter()
        hours: Counter = Counter()
        rules: Counter = Counter()

        for (hour, kind, name), count in lookups.items():
            local = self._local(hour)
            days[(local.date(), kind)] += count
            hours[(local.hour, kind)] += count
            if kind == traffic_counts.OWN_RULE:
                rules[(RULE_CATEGORY, name) if name else (RULE_SITE, "")] += count

        for (hour, reason), count in proxy_blocks.items():
            days[(self._local(hour).date(), traffic_counts.OWN_RULE)] += count
            rules[(PROXY_RULE_REASONS[reason], "")] += count

        return self._json(counted_from, days, hours, rules, self._top_unwanted(start))

    def _json(self, counted_from: str | None, days: Counter, hours: Counter, rules: Counter,
              top_unwanted: list[dict]) -> dict:
        daily = [
            {
                "date": day.isoformat(),
                "unwanted": days[(day, traffic_counts.UNWANTED)],
                "regular": days[(day, traffic_counts.UNWANTED)] + days[(day, traffic_counts.ALLOWED)],
                "own_rules": days[(day, traffic_counts.OWN_RULE)],
            }
            for day in self._days
        ]
        unwanted = sum(d["unwanted"] for d in daily)
        regular = sum(d["regular"] for d in daily)

        return {
            "counted_from": f"{counted_from}:00:00Z" if counted_from else None,
            "unwanted": {
                "count": unwanted, "regular": regular,
                "pct": round(unwanted / regular * 100, 1) if regular else None,
            },
            "own_rules": {"count": sum(d["own_rules"] for d in daily)},
            "daily": daily,
            "by_rule": [
                {"rule": rule, "name": name or None, "count": count}
                for (rule, name), count in rules.most_common(RULE_LIMIT)
            ],
            "top_unwanted": top_unwanted,
            "hours": [
                {
                    "hour": hour,
                    "allowed": hours[(hour, traffic_counts.ALLOWED)],
                    "blocked": sum(
                        hours[(hour, kind)]
                        for kind in (traffic_counts.UNWANTED, traffic_counts.OWN_RULE, traffic_counts.SYSTEM)
                    ),
                }
                for hour in range(24)
            ],
        }

    def _counted_from(self) -> str | None:
        """The first hour with any count: nothing before it is known, so
        nothing before it is shown."""
        return self._conn.execute("SELECT MIN(hour) FROM traffic_counts").fetchone()[0]

    def _hour(self, local_day: date) -> str:
        """The UTC hour bucket a local day starts in."""
        midnight = datetime.combine(local_day, time.min, tzinfo=self._tz)
        return midnight.astimezone(timezone.utc).strftime(HOUR_FORMAT)

    def _local(self, hour: str) -> datetime:
        if hour not in self._local_hours:
            utc = datetime.strptime(hour, HOUR_FORMAT).replace(tzinfo=timezone.utc)
            self._local_hours[hour] = utc.astimezone(self._tz)

        return self._local_hours[hour]

    def _lookups(self, start: str) -> dict:
        who_sql, who_params = self._devices()
        return {
            (r["hour"], r["kind"], r["name"]): r["c"]
            for r in self._conn.execute(
                f"SELECT hour, kind, name, SUM(count) c FROM traffic_counts WHERE hour >= ?{who_sql} "
                "GROUP BY hour, kind, name",
                (start, *who_params),
            )
        }

    def _devices(self) -> tuple[str, list]:
        """traffic_counts knows the device only, so a person is the devices
        that are theirs today."""
        target = self._f.target
        if target is None:
            return "", []
        if target.kind == "user":
            return " AND device_id IN (SELECT id FROM devices WHERE user_id = ?)", [target.row["id"]]
        if target.kind == "group":
            return " AND device_id IN (SELECT id FROM devices WHERE group_id = ?)", [target.row["id"]]
        return " AND device_id = ?", [target.row["id"]]

    def _proxy_blocks(self, start: str) -> dict:
        who_sql, who_params = self._f.who()
        reasons = tuple(PROXY_RULE_REASONS)
        return {
            (r["hour"], r["reason"]): r["c"]
            for r in self._conn.execute(
                f"SELECT substr(ts, 1, {traffic_counts.HOUR_LENGTH}) hour, reason, COUNT(*) c FROM access_log "
                f"WHERE ts >= ?{who_sql} AND allowed = 0 AND asked_from_kids = 0 AND reason IN ({','.join('?' * len(reasons))}) "
                "GROUP BY hour, reason",
                (start, *who_params, *reasons),
            )
        }

    def _top_unwanted(self, start: str) -> list[dict]:
        """The hosts AdGuard's lists blocked most. From access_log (the
        counts keep no host names), so a host asked for over and over
        counts once per 5 minutes."""
        who_sql, who_params = self._f.who()
        return [
            {"domain": r["domain"], "count": r["c"]}
            for r in self._conn.execute(
                f"SELECT domain, COUNT(*) c FROM access_log WHERE ts >= ?{who_sql} AND reason = ? "
                f"GROUP BY domain ORDER BY c DESC, domain LIMIT {TOP_UNWANTED_LIMIT}",
                (start, *who_params, UNWANTED_REASON),
            )
        ]

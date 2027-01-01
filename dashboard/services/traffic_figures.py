"""The Report's traffic figures (internal #145): how much ordinary traffic was
unwanted (ads, trackers and malware the filter lists block), and how
much the household's own rules stopped.

DNS lookups come from traffic_counts, where every lookup is counted. A
block the proxy made (a site or page not given to the person, a
Crunchyroll show, a YouTube video) is no DNS lookup, so it comes from
access_log, which keeps one row per 5 minutes for a repeat.

The figures follow the Report's person and period. Its Result filter and
its two switches only choose which rows are listed, so they change
nothing here. The lookups are counted per UTC hour, so the period is
widened to the whole hours it touches (internal #254), and the bars are never
shorter than an hour.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

import traffic_counts
from services import time_range
from services.timefmt import iso_utc_dt

RULE_CATEGORY = "category"
RULE_SITE = "site"
RULE_CRUNCHYROLL = "crunchyroll"
RULE_YOUTUBE = "youtube"

# Blocks by the proxy that a household rule caused. Left out: what the
# system refuses whatever the rules say (outside_lan, blocked_shape,
# path_hidden, a failed lookup), and the DNS reasons, which traffic_counts already holds.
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

BLOCKED_KINDS = (traffic_counts.UNWANTED, traffic_counts.OWN_RULE, traffic_counts.SYSTEM)
LOOKUP_KINDS = (traffic_counts.ALLOWED, *BLOCKED_KINDS)

# A bar's blocks by the proxy, kept apart from the DNS lookups.
PROXY_BLOCKS = "proxy"

RULE_LIMIT = 8
TOP_UNWANTED_LIMIT = 8
DEVICE_LIMIT = 10

HOUR_FORMAT = "%Y-%m-%dT%H"


class TrafficFigures:
    """The figures for one Report view: `f` is its ReportFilters."""

    def __init__(self, conn, f) -> None:
        self._conn = conn
        self._f = f
        self._tz = f.period.tz
        self._local_hours: dict[str, datetime] = {}

        self._window = f.period.widened_to_hours()
        unit = time_range.HOUR if f.period.unit == time_range.FIVE_MINUTES else f.period.unit
        self._bars = self._window.bars(unit)
        self._end = self._window.end.strftime(HOUR_FORMAT) if self._window.is_custom else None

    def to_json(self) -> dict:
        counted_from = self._counted_from()
        if counted_from is None:
            return self._json(None, Counter(), Counter(), Counter(), [], [])

        start = max(self._window.start.strftime(HOUR_FORMAT), counted_from)
        lookups = self._lookups(start)
        proxy_blocks = self._proxy_blocks(start)

        bars: Counter = Counter()
        hours: Counter = Counter()
        rules: Counter = Counter()

        for (hour, kind, name), count in lookups.items():
            bars[(self._bars.index_of(hour), kind)] += count
            hours[(self._local(hour).hour, kind)] += count
            if kind == traffic_counts.OWN_RULE:
                rules[(RULE_CATEGORY, name) if name else (RULE_SITE, "")] += count

        for (hour, reason), count in proxy_blocks.items():
            bars[(self._bars.index_of(hour), PROXY_BLOCKS)] += count
            rules[(PROXY_RULE_REASONS[reason], "")] += count

        return self._json(counted_from, bars, hours, rules, self._top_unwanted(start), self._busiest_devices(start))

    def _json(self, counted_from: str | None, bars: Counter, hours: Counter, rules: Counter,
              top_unwanted: list[dict], devices: list[dict]) -> dict:
        per_bar = [
            {
                **bar.to_json(),
                "unwanted": bars[(i, traffic_counts.UNWANTED)],
                "regular": bars[(i, traffic_counts.UNWANTED)] + bars[(i, traffic_counts.ALLOWED)],
                "own_rules": bars[(i, traffic_counts.OWN_RULE)] + bars[(i, PROXY_BLOCKS)],
                "lookups": sum(bars[(i, kind)] for kind in LOOKUP_KINDS),
                "blocked": sum(bars[(i, kind)] for kind in BLOCKED_KINDS),
            }
            for i, bar in enumerate(self._bars.items)
        ]
        unwanted = sum(b["unwanted"] for b in per_bar)
        regular = sum(b["regular"] for b in per_bar)
        lookups = {
            kind: sum(bars[(i, kind)] for i in range(len(self._bars.items)))
            for kind in LOOKUP_KINDS
        }

        return {
            "counted_from": f"{counted_from}:00:00Z" if counted_from else None,
            # The whole hours counted, which can start before the period.
            "from": iso_utc_dt(self._window.start),
            "unit": self._bars.unit,
            "unwanted": {
                "count": unwanted, "regular": regular,
                "pct": round(unwanted / regular * 100, 1) if regular else None,
            },
            "own_rules": {"count": sum(b["own_rules"] for b in per_bar)},
            # DNS lookups only: a block by the proxy is no lookup.
            "lookups": {
                "count": sum(lookups.values()),
                "allowed": lookups[traffic_counts.ALLOWED],
                "unwanted": lookups[traffic_counts.UNWANTED],
                "own_rules": lookups[traffic_counts.OWN_RULE],
                "system": lookups[traffic_counts.SYSTEM],
            },
            "devices": devices,
            "bars": per_bar,
            "by_rule": [
                {"rule": rule, "name": name or None, "count": count}
                for (rule, name), count in rules.most_common(RULE_LIMIT)
            ],
            "top_unwanted": top_unwanted,
            "hours": [
                {
                    "hour": hour,
                    "allowed": hours[(hour, traffic_counts.ALLOWED)],
                    "blocked": sum(hours[(hour, kind)] for kind in BLOCKED_KINDS),
                }
                for hour in range(24)
            ],
        }

    def _counted_from(self) -> str | None:
        """The first hour with any count: nothing before it is known, so
        nothing before it is shown."""
        return self._conn.execute("SELECT MIN(hour) FROM traffic_counts").fetchone()[0]

    def _until(self, column: str) -> tuple[str, list]:
        """A custom period's end, as a condition on an hour or a timestamp
        column; a preset ends now. A timestamp in the end hour sorts after
        the bare hour, so it is left out too."""
        if self._end is None:
            return "", []
        return f" AND {column} < ?", [self._end]

    def _local(self, hour: str) -> datetime:
        if hour not in self._local_hours:
            utc = datetime.strptime(hour, HOUR_FORMAT).replace(tzinfo=timezone.utc)
            self._local_hours[hour] = utc.astimezone(self._tz)

        return self._local_hours[hour]

    def _lookups(self, start: str) -> dict:
        who_sql, who_params = self._devices()
        until_sql, until_params = self._until("hour")
        return {
            (r["hour"], r["kind"], r["name"]): r["c"]
            for r in self._conn.execute(
                f"SELECT hour, kind, name, SUM(count) c FROM traffic_counts WHERE hour >= ?{until_sql}{who_sql} "
                "GROUP BY hour, kind, name",
                (start, *until_params, *who_params),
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
        until_sql, until_params = self._until("ts")
        reasons = tuple(PROXY_RULE_REASONS)
        return {
            (r["hour"], r["reason"]): r["c"]
            for r in self._conn.execute(
                f"SELECT substr(ts, 1, {traffic_counts.HOUR_LENGTH}) hour, reason, COUNT(*) c FROM access_log "
                f"WHERE ts >= ?{until_sql}{who_sql} AND allowed = 0 AND asked_from_kids = 0 "
                f"AND reason IN ({','.join('?' * len(reasons))}) "
                "GROUP BY hour, reason",
                (start, *until_params, *who_params, *reasons),
            )
        }

    def _top_unwanted(self, start: str) -> list[dict]:
        """The hosts the filter lists blocked most. From access_log (the
        counts keep no host names), so a host asked for over and over
        counts once per 5 minutes."""
        who_sql, who_params = self._f.who()
        until_sql, until_params = self._until("ts")
        return [
            {"domain": r["domain"], "count": r["c"]}
            for r in self._conn.execute(
                f"SELECT domain, COUNT(*) c FROM access_log WHERE ts >= ?{until_sql}{who_sql} AND reason = ? "
                f"GROUP BY domain ORDER BY c DESC, domain LIMIT {TOP_UNWANTED_LIMIT}",
                (start, *until_params, *who_params, UNWANTED_REASON),
            )
        ]

    def _busiest_devices(self, start: str) -> list[dict]:
        """The devices that looked up the most, with how many of their
        lookups were blocked. Lookups from an address no device held, and
        from devices removed since, are one row without a device."""
        who_sql, who_params = self._devices()
        until_sql, until_params = self._until("hour")
        rows = self._conn.execute(
            "SELECT d.id device_id, COALESCE(NULLIF(d.label, ''), d.mac_address) name, SUM(t.count) lookups, "
            "SUM(CASE WHEN t.kind = ? THEN 0 ELSE t.count END) blocked "
            "FROM traffic_counts t LEFT JOIN devices d ON d.id = t.device_id "
            f"WHERE hour >= ?{until_sql}{who_sql} "
            f"GROUP BY d.id ORDER BY lookups DESC, d.id LIMIT {DEVICE_LIMIT}",
            (traffic_counts.ALLOWED, start, *until_params, *who_params),
        )

        return [
            {
                "device_id": r["device_id"],
                "name": r["name"],
                "lookups": r["lookups"],
                "blocked": r["blocked"],
            }
            for r in rows
        ]

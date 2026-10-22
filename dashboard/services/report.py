"""The Report: filters, the activity query, and approving or dismissing a
row (spa/steps/18-page-report.md section 2). Moved from dashboard.py's
report(), approve_from_report() and dismiss_request() with the same order
of checks and the same wording; the classic routes map the outcomes back to
their old redirects."""
from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Literal

import cr_api
import db
import integration_registry
import integration_switch
import matching
from services import adguard_apply, filters, traffic_figures
from services import patterns as patterns_service
from services.result import Notice, ServiceError, chain
from services.timefmt import household_tz, iso_utc
from services.users import grant_show

REPORT_DAY_OPTIONS = (1, 7, 14, 30)
REPORT_DEFAULT_DAYS = 7
ACTIVITY_ROW_LIMIT = 200
TOP_DOMAIN_LIMIT = 8


def parse_report_days(value) -> int:
    try:
        days = int(value)
    except (TypeError, ValueError):
        return REPORT_DEFAULT_DAYS
    return days if days in REPORT_DAY_OPTIONS else REPORT_DEFAULT_DAYS


# access_log.reason is populated with a specific, real value for
# essentially every ALLOW and DENY decision this project makes
# (authz_helper.py's decide() and _decide_crunchyroll(),
# block_page_server.py's DNS-tier denial log,
# common/matching.py's device_domain_reason()). This is every reason
# code that actually gets logged anywhere in the codebase (grepped for
# `reason="` and
# `reason=reason`/ternaries across proxy/, dashboard/, common/) --
# keep this in sync if a new one is ever added (and the SPA's
# report.json `reasons.<code>`, which tests/test_i18n_server_codes.py
# checks); an unrecognized code falls back to showing the raw value
# verbatim rather than silently hiding it.
# Blocks no grant can change (internal #115) -- Approve is not offered for them,
# and approve() refuses them instead of reporting a misleading "Approved".
UNAPPROVABLE_REASONS = {
    "blocked_shape": "Crunchyroll blocks this kind of request by design -- there's nothing to approve.",
    "resolution_failed": "The show couldn't be looked up at the time (a temporary Crunchyroll error) -- "
                         "try the page again; there's nothing to approve.",
    "show_requires_user": "Shows are approved per person, and this device isn't assigned to anyone -- "
                          "assign it to a person on the Devices page first.",
    "outside_lan": "This request came from outside the local network, which is never allowed.",
    "address_mismatch": "The device connected to an address that isn't this site's -- e.g. a hosts-file "
                        "entry or a hand-made request -- so there's nothing to approve.",
    "address_unverified": "The site's address couldn't be checked at the time (DNS didn't answer) -- "
                          "try again; there's nothing to approve.",
    "yt_not_approved": "YouTube videos and channels are approved on Integrations > YouTube.",
    "yt_short_not_included": "Turn on Include Shorts for this person, or approve this video, on Integrations > YouTube.",
    "yt_video_not_included": "This channel is approved for its Shorts only. Change what the channel includes, or "
                             "approve this video, on Integrations > YouTube.",
    "yt_live_not_included": "Turn on Live streams for this channel, or approve this video, on Integrations > YouTube.",
    "yt_bad_referer": "Only the Watch page may open YouTube's player; there's nothing to approve.",
    "yt_resolution_failed": "YouTube couldn't be reached at the time; try again. There's nothing to approve.",
    "yt_blocked_shape": "This kind of YouTube player request is never allowed; there's nothing to approve.",
    "yt_blocked_by_parent": "This video or its channel is on the YouTube block list. Unblock it on Integrations > "
                            "YouTube before approving it.",
}

ACCESS_LOG_REASON_LABELS = {
    # Allowed
    "global_domain": "globally allowed domain",
    "user_domain": "assigned directly to this user",
    "group_domain": "assigned to this device's group",
    "device_domain": "assigned directly to this device",
    "show_approved": "this show is approved",
    # A domain with no `domains` row at all is allowed by default, same
    # as the DNS tier already does for every other device (see
    # proxy/authz_helper.py, proxy/sni_helper.py) -- not something a
    # user/group explicitly granted, so it gets its own label rather
    # than reusing one of the assignment-based ones above.
    "unconfigured_domain": "not configured anywhere -- allowed by default (not on any blocklist)",
    # Blocked
    "outside_lan": "request didn't come from the configured LAN range",
    "address_mismatch": "plain HTTP sent to an address that isn't this site's (hosts-file entry or forged Host)",
    "address_unverified": "plain HTTP whose destination couldn't be checked (DNS didn't answer)",
    # unknown_domain/not_bump_mode: kept for OLD rows only -- neither is
    # written anymore (an unconfigured or splice-mode domain is now
    # allowed by default instead, see "unconfigured_domain"/
    # "global_domain"/etc.), but historical entries still carry these
    # values.
    "unknown_domain": "not a domain configured anywhere in this system (pre-2026-09-08 entry)",
    "not_bump_mode": "domain wasn't in bump mode (pre-2026-09-08 entry)",
    "domain_not_assigned": "domain exists, but isn't assigned to this user/group/device",
    "show_requires_user": "Crunchyroll show rules need a real user, this device has none assigned",
    "path_not_allowed": "this specific path isn't in the allowed list for this domain",
    "blocked_shape": "Crunchyroll URL shape this project deliberately never allows",
    "resolution_failed": "couldn't resolve show/episode metadata to check it",
    "show_not_approved": "this specific show hasn't been approved for this user",
    # YouTube Curated stage (proxy/authz_helper.py _decide_youtube,
    # dashboard/services/youtube_watch.py). The video id and title are in
    # series_id/series_name.
    "yt_video_approved": "this YouTube video is approved",
    "yt_channel_approved": "this YouTube video's channel is approved",
    "yt_not_approved": "this YouTube video isn't approved",
    "yt_short_not_included": "a YouTube Short from an approved channel, and this person's Shorts aren't included",
    "yt_video_not_included": "a regular YouTube video from a channel approved for its Shorts only",
    "yt_live_not_included": "a YouTube live stream from an approved channel whose live streams aren't on",
    "yt_bad_referer": "a YouTube player that wasn't opened from OptiGate's Watch page",
    "yt_resolution_failed": "couldn't look this YouTube video up at the time (quota or network)",
    "yt_blocked_shape": "a YouTube player request that could play other videos -- never allowed",
    "yt_blocked_by_parent": "this YouTube video, or its channel, is on the block list",
    "yt_unapproved_play": "an unapproved YouTube video was playing (seen in YouTube's own playback stats)",
    "yt_search": "searched YouTube from the Watch page",
    "dns_tier_denied": "blocked at the DNS/category layer (AdGuard) before reaching the proxy",
    "dns_hard_deny": "blocked at the DNS/category layer (AdGuard) -- HTTPS, so the block page itself never loaded",
    "dns_tier_allowed": "routine DNS-tier activity, sampled -- not reviewed or assigned, just visibility",
    "dns_category_deny": "blocked by one of this household's own categories, via AdGuard's own filter list",
    "dns_native_filter_deny": "blocked by AdGuard's own built-in filter, not something this household configured",
}

DNS_REASONS = ("dns_category_deny", "dns_native_filter_deny", "dns_hard_deny", "dns_tier_denied")


# ---- outcomes ----

ROUTINE_REASON = "dns_tier_allowed"
NATIVE_BLOCK_REASON = "dns_native_filter_deny"

BLOCKED_CATEGORY = "blocked_category"
BLOCKED_ADGUARD = "blocked_adguard"
BLOCKED_NOT_ASSIGNED = "blocked_not_assigned"
BLOCKED_CRUNCHYROLL = "blocked_crunchyroll"
BLOCKED_YOUTUBE = "blocked_youtube"
BLOCKED_OUTSIDE_HOME = "blocked_outside_home"
BLOCKED_ADDRESS = "blocked_address"
BLOCKED_OLD = "blocked_old"
ALLOWED_RULE = "allowed_rule"
ALLOWED_DEFAULT = "allowed_default"
ALLOWED_CRUNCHYROLL = "allowed_crunchyroll"
ALLOWED_YOUTUBE = "allowed_youtube"
YOUTUBE_SEARCH = "youtube_search"

# What a parent reads under Result (internal #144): the reasons above say how a
# request was decided, an outcome says who decided it. The SPA words each
# outcome (report.json `outcomes`) and keeps the reason's own text as the
# detail behind it.
REASON_OUTCOMES = {
    "global_domain": ALLOWED_RULE,
    "user_domain": ALLOWED_RULE,
    "group_domain": ALLOWED_RULE,
    "device_domain": ALLOWED_RULE,
    "show_approved": ALLOWED_CRUNCHYROLL,
    "unconfigured_domain": ALLOWED_DEFAULT,
    "outside_lan": BLOCKED_OUTSIDE_HOME,
    "address_mismatch": BLOCKED_ADDRESS,
    "address_unverified": BLOCKED_ADDRESS,
    "unknown_domain": BLOCKED_OLD,
    "not_bump_mode": BLOCKED_OLD,
    "domain_not_assigned": BLOCKED_NOT_ASSIGNED,
    "show_requires_user": BLOCKED_CRUNCHYROLL,
    "path_not_allowed": BLOCKED_NOT_ASSIGNED,
    "blocked_shape": BLOCKED_CRUNCHYROLL,
    "resolution_failed": BLOCKED_CRUNCHYROLL,
    "show_not_approved": BLOCKED_CRUNCHYROLL,
    "yt_video_approved": ALLOWED_YOUTUBE,
    "yt_channel_approved": ALLOWED_YOUTUBE,
    "yt_not_approved": BLOCKED_YOUTUBE,
    "yt_short_not_included": BLOCKED_YOUTUBE,
    "yt_video_not_included": BLOCKED_YOUTUBE,
    "yt_live_not_included": BLOCKED_YOUTUBE,
    "yt_bad_referer": BLOCKED_YOUTUBE,
    "yt_resolution_failed": BLOCKED_YOUTUBE,
    "yt_blocked_shape": BLOCKED_YOUTUBE,
    "yt_blocked_by_parent": BLOCKED_YOUTUBE,
    "yt_unapproved_play": BLOCKED_YOUTUBE,
    "yt_search": YOUTUBE_SEARCH,
    # The household's own DNS denies: a category when one lists the site
    # (RowOutcomes), otherwise a site on the Domains page this person or
    # device was never given.
    "dns_tier_denied": BLOCKED_NOT_ASSIGNED,
    "dns_hard_deny": BLOCKED_NOT_ASSIGNED,
    ROUTINE_REASON: ALLOWED_DEFAULT,
    "dns_category_deny": BLOCKED_CATEGORY,
    NATIVE_BLOCK_REASON: BLOCKED_ADGUARD,
}

HOUSEHOLD_DNS_DENIES = ("dns_tier_denied", "dns_hard_deny")


class RowOutcomes:
    """The outcome of each Report row, and the category or AdGuard list
    that goes with it (internal #144).

    A household DNS deny is stored without what caused it, so the category
    is looked up from today's lists, once per site."""

    def __init__(self, conn) -> None:
        self._conn = conn
        self._categories: dict[str, str | None] = {}

    def of(self, row) -> dict:
        reason = row["reason"]
        outcome = REASON_OUTCOMES.get(reason)
        name = row["block_source"]

        if reason in HOUSEHOLD_DNS_DENIES:
            name = name or self._category_of(row["domain"])
            outcome = BLOCKED_CATEGORY if name else outcome

        if outcome not in (BLOCKED_CATEGORY, BLOCKED_ADGUARD):
            name = None

        return {"outcome": outcome, "outcome_name": name}

    def _category_of(self, host: str) -> str | None:
        if host not in self._categories:
            self._categories[host] = matching.category_blocking(self._conn, host)

        return self._categories[host]


# ---- filters ----

@dataclass(frozen=True)
class ReportFilters:
    target: filters.TargetFilter | None
    status: Literal["", "blocked", "allowed"]
    days: int
    show_routine: bool
    show_native_blocks: bool

    @classmethod
    def from_args(cls, conn, args) -> "ReportFilters":
        status = args.get("status", "")
        return cls(
            target=_target_filter(conn, args),
            status=status if status in ("blocked", "allowed") else "",
            days=parse_report_days(args.get("days")),
            # Routine DNS-tier "allowed" rows (adguard_report_sync.py) are
            # expected to vastly outnumber every other reason code -- hidden
            # by default so the Report stays focused on blocks and
            # proxy-tier traffic.
            show_routine=_truthy(args.get("show_routine")),
            # A block from AdGuard's own built-in filter or the uBlockOrigin
            # extras isn't tied to anything this household configured --
            # hidden by default too, a separate toggle since it governs
            # blocked rows, not allowed ones (a block from one of the
            # household's own categories, dns_category_deny, always shows).
            show_native_blocks=_truthy(args.get("show_native_blocks")),
        )

    def where(self) -> tuple[str, list]:
        """One WHERE clause reused by every query (stat strip, both charts,
        the activity table), so they can't disagree about what the Report
        is showing."""
        who_sql, who_params = self.who()
        where_sql = "WHERE ts >= ?" + who_sql
        params: list = [db.iso_secs_ago(self.days * 86400), *who_params]
        if self.status == "blocked":
            where_sql += " AND allowed = 0"
        elif self.status == "allowed":
            where_sql += " AND allowed = 1"
        if not self.show_routine:
            where_sql += f" AND reason IS NOT '{ROUTINE_REASON}'"
        if not self.show_native_blocks:
            where_sql += f" AND reason IS NOT '{NATIVE_BLOCK_REASON}'"
        return where_sql, params

    def who(self) -> tuple[str, list]:
        """The access_log condition for the chosen person, group or
        device; empty for everyone."""
        if self.target is None:
            return "", []
        if self.target.kind == "user":
            return " AND username = ?", [self.target.row["username"]]
        if self.target.kind == "group":
            # access_log has no group_id of its own -- resolve through the
            # device that made the request.
            return " AND device_id IN (SELECT id FROM devices WHERE group_id = ?)", [self.target.row["id"]]
        return " AND device_id = ?", [self.target.row["id"]]

    def is_default(self) -> bool:
        return not (self.target or self.status or self.days != REPORT_DEFAULT_DAYS
                    or self.show_routine or self.show_native_blocks)

    def to_json(self) -> dict:
        return {
            "target": self.target.to_json() if self.target else None, "status": self.status, "days": self.days,
            "show_routine": self.show_routine, "show_native_blocks": self.show_native_blocks,
            "is_default": self.is_default(), "day_options": list(REPORT_DAY_OPTIONS),
        }


def _truthy(value) -> bool:
    return bool(value) and str(value).lower() not in ("0", "false")


def _target_filter(conn, args) -> filters.TargetFilter | None:
    """?target= (kind:id) wins over the legacy ?user=<username>, kept for
    old bookmarks. A target that no longer exists shows everything, as the
    classic page always did (unlike the Domains filter, which says so)."""
    target = args.get("target", "")
    if target:
        decoded = filters.parse_filter_target(target)
        for kind, table in (("user", "users"), ("group", "groups"), ("device", "devices")):
            value = decoded.get(f"{kind}_id")
            if value:
                row = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (value,)).fetchone()
                return filters.TargetFilter(kind, row) if row is not None else None
        return None
    username = args.get("user", "")
    if username:
        row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        return filters.TargetFilter("user", row) if row is not None else None
    return None


# ---- series names ----

# How many series titles one Report load will try to resolve from the
# Crunchyroll API (each is one network round-trip on a cold cache). The
# far-more-common `user_shows` lookup below is free and uncapped; this
# only bounds the fallback for a series nobody has ever approved.
SERIES_TITLE_LOOKUP_CAP = 12

# YouTube rows keep a video id in `series_id`; Crunchyroll can't name it.
_YOUTUBE_REASON_PREFIX = "yt_"


class MissedTitles:
    """Cache: series ids Crunchyroll gave no title for, so the Report's
    30 s poll doesn't ask again on every load (internal #166)."""

    RETRY_AFTER_SECONDS = 600

    def __init__(self) -> None:
        self._missed_at: dict[str, float] = {}

    def add(self, series_id: str) -> None:
        self._missed_at[series_id] = time.monotonic()

    def __contains__(self, series_id: str) -> bool:
        missed_at = self._missed_at.get(series_id)
        if missed_at is None:
            return False

        if time.monotonic() - missed_at >= self.RETRY_AFTER_SECONDS:
            self._missed_at.pop(series_id, None)
            return False

        return True

    def clear(self) -> None:
        self._missed_at.clear()


missed_titles = MissedTitles()


def resolve_series_names(conn, rows) -> dict:
    """series_id -> display title, for the "Show / Path" column. A blocked
    row only carries the raw series id (`GRE50KV36`); the owner asked to see
    the name next to it. Resolution order, cheap first: (1) the
    `series_name` already stored on the row, (2) any `user_shows` row for
    that id -- if ANY user has the show approved, its title is on file,
    (3) a best-effort `cr_api.series_title()` call (bounded by
    SERIES_TITLE_LOOKUP_CAP per load), for a show nobody approved. A title
    found via (2)/(3) is written back onto every matching `access_log` row
    so it's a one-time cost and older rows get the name too. YouTube rows
    are skipped, and an id (3) found nothing for waits in `missed_titles`."""
    wanted = {
        r["series_id"] for r in rows
        if r["series_id"] and not (r["series_name"] or "").strip()
        and not (r["reason"] or "").startswith(_YOUTUBE_REASON_PREFIX)
    }
    if not wanted:
        return {}

    names: dict[str, str] = {}
    placeholders = ",".join("?" * len(wanted))
    for r in conn.execute(
        f"SELECT DISTINCT series_id, series_name FROM user_shows WHERE series_id IN ({placeholders})",
        tuple(wanted),
    ):
        if r["series_name"]:
            names[r["series_id"]] = r["series_name"]

    unresolved = [sid for sid in wanted if sid not in names and sid not in missed_titles]
    for sid in unresolved[:SERIES_TITLE_LOOKUP_CAP]:
        try:
            title = cr_api.series_title(sid)
        except Exception:  # display-only enrichment -- never break the page
            title = None
        if title:
            names[sid] = title
        else:
            missed_titles.add(sid)

    if names:
        try:
            for sid, title in names.items():
                conn.execute(
                    "UPDATE access_log SET series_name = ? "
                    "WHERE series_id = ? AND (series_name IS NULL OR series_name = '')",
                    (title, sid),
                )
            conn.commit()
        except sqlite3.Error:
            conn.rollback()

    return names


# ---- the page ----

# A blocked row for an unauthenticated device shows "(unauthenticated)" as
# its user; the device columns say WHICH device. LEFT JOIN: a device later
# deleted still shows its historical rows, just without the MAC/label.
_ROW_SELECT = (
    "SELECT access_log.*, devices.mac_address AS device_mac, devices.label AS device_label "
    "FROM access_log LEFT JOIN devices ON devices.id = access_log.device_id "
)


def activity_rows(conn, f: ReportFilters) -> list:
    where_sql, params = f.where()
    return conn.execute(
        f"{_ROW_SELECT}{where_sql} ORDER BY access_log.id DESC LIMIT {ACTIVITY_ROW_LIMIT}", params
    ).fetchall()


def pending_requests(conn) -> list:
    """Independent of the filters: a persistent "needs attention" list."""
    return conn.execute(
        f"{_ROW_SELECT}WHERE approval_requested_at IS NOT NULL ORDER BY approval_requested_at DESC"
    ).fetchall()


def totals(conn, f: ReportFilters) -> dict:
    """Every matching row, not just the 200 shown in the table."""
    where_sql, params = f.where()
    counts = conn.execute(f"SELECT allowed, COUNT(*) c FROM access_log {where_sql} GROUP BY allowed", params).fetchall()
    allowed_total = next((r["c"] for r in counts if r["allowed"]), 0)
    blocked_total = next((r["c"] for r in counts if not r["allowed"]), 0)
    total = allowed_total + blocked_total
    return {"total": total, "allowed": allowed_total, "blocked": blocked_total,
            "blocked_pct": round(blocked_total / total * 100) if total else 0}


def hidden_counts(conn, f: ReportFilters) -> dict:
    """How many rows each switch is hiding from this view (internal #144), so the
    page can say what turning it on would add. A switch already on hides
    nothing."""
    where_sql, params = replace(f, show_routine=True, show_native_blocks=True).where()
    counts = {
        r["reason"]: r["c"]
        for r in conn.execute(
            f"SELECT reason, COUNT(*) c FROM access_log {where_sql} AND reason IN (?, ?) GROUP BY reason",
            (*params, ROUTINE_REASON, NATIVE_BLOCK_REASON),
        )
    }
    return {
        "routine": 0 if f.show_routine else counts.get(ROUTINE_REASON, 0),
        "native_blocks": 0 if f.show_native_blocks else counts.get(NATIVE_BLOCK_REASON, 0),
    }


def top_domains(conn, f: ReportFilters) -> list[dict]:
    where_sql, params = f.where()
    return [
        {"domain": r["domain"], "count": r["c"]}
        for r in conn.execute(
            f"SELECT domain, COUNT(*) c FROM access_log {where_sql} GROUP BY domain ORDER BY c DESC "
            f"LIMIT {TOP_DOMAIN_LIMIT}", params,
        )
    ]


def daily(conn, f: ReportFilters, tz) -> list[dict]:
    """Allowed/blocked per LOCAL calendar day, oldest first -- otherwise a
    9pm-Eastern event lands on tomorrow's bar and disagrees with the table.
    One indexed count per day, bounded by that day's local midnights in UTC:
    pulling every row into Python took seconds on a 30-day window, since
    blocked rows are never pruned (internal #78)."""
    where_sql, params = f.where()
    today = datetime.now(tz).date()
    days = [today - timedelta(days=i) for i in range(f.days - 1, -1, -1)]

    def utc_midnight(local_day):
        midnight = datetime.combine(local_day, datetime.min.time(), tzinfo=tz)
        return midnight.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    out = []
    for day in days:
        counts = {"allowed": 0, "blocked": 0}
        bounds = (utc_midnight(day), utc_midnight(day + timedelta(days=1)))
        for r in conn.execute(
            f"SELECT allowed, COUNT(*) c FROM access_log {where_sql} AND ts >= ? AND ts < ? GROUP BY allowed",
            (*params, *bounds),
        ):
            counts["allowed" if r["allowed"] else "blocked"] = r["c"]
        out.append({"date": day.isoformat(), **counts})
    return out


def item_of(r) -> dict | None:
    """The integration item a row names, for the admin's link to it on the
    service (internal #228): a YouTube video or a Crunchyroll show."""
    if not r["series_id"]:
        return None
    if (r["reason"] or "").startswith(_YOUTUBE_REASON_PREFIX):
        return {"integration": integration_registry.YOUTUBE, "kind": "video"}
    return {"integration": integration_registry.CRUNCHYROLL, "kind": "show"}


def row_json(r, series_names: dict, outcomes: RowOutcomes) -> dict:
    return {
        **outcomes.of(r),
        "id": r["id"], "ts": iso_utc(r["ts"]), "approval_requested_at": iso_utc(r["approval_requested_at"]),
        "username": r["username"], "user_id": r["user_id"],
        "device_id": r["device_id"], "device_label": r["device_label"], "device_mac": r["device_mac"],
        "ip_address": r["ip_address"], "domain": r["domain"], "path": r["path"],
        "series_id": r["series_id"],
        "series_name": r["series_name"] or series_names.get(r["series_id"]),
        "item": item_of(r),
        "allowed": bool(r["allowed"]), "reason": r["reason"],
        "asked_from_kids": bool(r["asked_from_kids"]),
        "approvable": (not r["allowed"]) and r["reason"] not in UNAPPROVABLE_REASONS,
    }


def report_view(conn, f: ReportFilters) -> dict:
    rows = activity_rows(conn, f)
    pending = pending_requests(conn)
    series_names = resolve_series_names(conn, list(rows) + list(pending))
    outcomes = RowOutcomes(conn)
    tz = household_tz(conn)
    return {
        "filters": f.to_json(),
        "resolver_error": db.get_setting(conn, "cr_resolver_last_error") or None,
        "totals": totals(conn, f),
        "hidden": hidden_counts(conn, f),
        "daily": daily(conn, f, tz),
        "traffic": traffic_figures.TrafficFigures(conn, f, tz).to_json(),
        "top_domains": top_domains(conn, f),
        "rows": [row_json(r, series_names, outcomes) for r in rows],
        "row_limit": ACTIVITY_ROW_LIMIT,
        "pending": [row_json(r, series_names, outcomes) for r in pending],
    }


# ---- approve / dismiss ----

@dataclass(frozen=True)
class Approved:
    notice: Notice


@dataclass(frozen=True)
class ReviewPath:
    domain_id: int
    prefill_path: str


@dataclass(frozen=True)
class ConfirmWiden:
    host: str
    parent: str
    categories: list[str]
    label: str
    label_kind: Literal["everyone", "group", "name"]


@dataclass(frozen=True)
class InAllowlistGroup:
    group_id: int
    notice: Notice


ApproveOutcome = Approved | ReviewPath | ConfirmWiden | InAllowlistGroup

APPROVE_SCOPES = ("user", "device", "group", "global")


def covering_category_parents(conn, host: str) -> list[tuple[str, list[str]]]:
    """Parent domains of `host` (not `host` itself) that a small category
    blocks as a literal pattern, with the categories that list each,
    nearest parent first. Such a rule is a `$dnsrewrite` deny covering the
    whole subtree, and an Always Allow entry for just `host` can't lift
    it: adguard_sync only excepts a device when the allow's pattern equals
    the deny's (internal #44)."""
    labels = host.strip().rstrip(".").lower().split(".")
    parents = [".".join(labels[i:]) for i in range(1, len(labels) - 1)]
    found = []
    for parent in parents:
        names = [
            r["name"] for r in conn.execute(
                "SELECT DISTINCT c.name FROM category_domains cd JOIN categories c ON c.id = cd.category_id "
                "WHERE replace(cd.pattern, '\\', '') = ? "
                # Over the threshold a category is an AdGuard filter list,
                # a plain block an exact-host allow does beat.
                "AND (SELECT COUNT(*) FROM category_domains x WHERE x.category_id = c.id) <= ? ORDER BY c.name",
                (parent, matching.MAX_SCOPED_CATEGORY_DOMAINS),
            )
        ]
        if names:
            found.append((parent, names))
    return found


ANSWER_APPROVED = "approved"
ANSWER_DISMISSED = "dismissed"


def _keep_pending(conn, row) -> None:
    conn.execute(
        "UPDATE access_log SET approval_requested_at = ?, approval_answer = NULL, approval_answered_at = NULL "
        "WHERE id = ?",
        (row["approval_requested_at"], row["id"]),
    )
    conn.commit()


def _dismiss(conn, log_id) -> None:
    """Clears a pending request and keeps that it was turned down, so the
    child's Requests screen can say so (internal #174). A row nobody asked
    about gets no answer."""
    conn.execute(
        "UPDATE access_log SET approval_answer = ?, approval_answered_at = ? "
        "WHERE id = ? AND approval_requested_at IS NOT NULL",
        (ANSWER_DISMISSED, db.now_iso(), log_id),
    )
    conn.execute("UPDATE access_log SET approval_requested_at = NULL WHERE id = ?", (log_id,))


def approve(conn, log_id, scope: str, widen_to: str = "") -> ApproveOutcome:
    """`scope`: "user" = the person who hit this (the default); "device" /
    "group": for a device- or group-only row (no user_id at all, see
    common/matching.py's device_domain_reason()); "global" = everyone
    (offered from the pending-requests card).

    A child's request counts as approved only once something was really
    granted: a refusal or a further question leaves it without an answer."""
    asked = conn.execute(
        "SELECT 1 FROM access_log WHERE id = ? AND approval_requested_at IS NOT NULL", (log_id,)
    ).fetchone()
    outcome = _approve(conn, log_id, scope, widen_to)

    if asked is not None and isinstance(outcome, Approved):
        conn.execute(
            "UPDATE access_log SET approval_answer = ?, approval_answered_at = ? WHERE id = ?",
            (ANSWER_APPROVED, db.now_iso(), log_id),
        )
        conn.commit()

    return outcome


def _approve(conn, log_id, scope: str, widen_to: str) -> ApproveOutcome:
    row = conn.execute("SELECT * FROM access_log WHERE id = ?", (log_id,)).fetchone()
    if row is None:
        raise ServiceError("report.approve.not_found", "Couldn't find that log entry.", status=404)

    device = (
        conn.execute("SELECT * FROM devices WHERE id = ?", (row["device_id"],)).fetchone()
        if row["device_id"] else None
    )
    if scope not in APPROVE_SCOPES:
        raise ServiceError("report.approve.bad_scope", "Unknown approval scope.", field="scope")
    if row["reason"] in UNAPPROVABLE_REASONS:
        # Checked before the pending request is cleared, so the kid's
        # request isn't silently dropped for something no grant fixes (internal #115).
        raise ServiceError("report.approve.unapprovable", UNAPPROVABLE_REASONS[row["reason"]],
                           params={"reason": row["reason"]})
    if scope == "user" and row["user_id"] is None:
        raise ServiceError("report.approve.no_user", "This entry has no associated user.")
    if scope in ("device", "group") and device is None:
        raise ServiceError("report.approve.no_device", "This entry has no associated device.")
    if scope == "group" and device is not None and device["group_id"] is None:
        raise ServiceError("report.approve.no_group", "This device isn't in a group.")

    # Whatever happens below, the admin has now acted on this row -- clear
    # any outstanding "Request approval" flag so it drops off the pending
    # list. Harmless no-op if it was never set. Committed on its own: the
    # refusals below keep it cleared, as the classic page always did.
    conn.execute("UPDATE access_log SET approval_requested_at = NULL WHERE id = ?", (row["id"],))
    conn.commit()

    if row["series_id"]:
        return Approved(_approve_show(conn, row, scope))

    if row["reason"] == "path_not_allowed":
        # The domain is already assigned to this user -- that's *why* the
        # request reached the path check at all -- so a domain grant would
        # be a silent no-op and the identical request denied again. A path
        # pattern governs future access, so send the admin to review a
        # derived starting pattern rather than auto-saving one. Path rules
        # are domain-wide, so there's no "for everyone" version of this.
        domain = matching.find_domain(conn, row["domain"])
        if domain is None:
            raise ServiceError("report.approve.domain_gone", "Couldn't find that domain anymore.", status=404)
        # The plain path, query stripped: add_path() converts it with
        # path_to_pattern(). Prefilling an already-converted pattern made
        # add_path() escape it a second time, storing a rule that never
        # matches (e.g. `/one-piece` stored as `^/one\\\-piece`) (internal #70).
        return ReviewPath(domain["id"], (row["path"] or "/").split("?", 1)[0])

    curated = matching.find_domain(conn, row["domain"]) if row["reason"] in DNS_REASONS else None
    if row["reason"] in DNS_REASONS and curated is not None and curated["mode"] == "bump":
        # A bump (decrypted) domain is DNS-blocked for devices without bump
        # on purpose: only Squid can enforce its per-show/per-page rules.
        # An Always Allow entry here would lift that block and hand the
        # device the whole site unfiltered (internal #41), so refuse and point at
        # the real control instead.
        raise ServiceError(
            "report.approve.bump_site",
            f"{row['domain']} is a bump (decrypted) site, so it can't be allowed from here: that would "
            "skip its show and page approvals. To let this device use it, turn on SSL-Bump for the "
            "device on its Devices page, then approve individual shows or pages as they come up.",
            params={"domain": row["domain"]},
        )
    # A site with its own Domains-page row (splice/trusted) falls through
    # to the domain-grant path below: Squid only honors those grants, and
    # the DNS deny for it now follows them too, so both tiers agree
    # (internal #45). Everything else gets an Always Allow entry.
    if row["reason"] in DNS_REASONS and curated is None:
        return _approve_always_allow(conn, row, device, scope, widen_to)
    return Approved(_approve_domain(conn, row, device, scope))


def _approve_show(conn, row, scope: str) -> Notice:
    if scope in ("device", "group"):
        # user_shows is keyed by user_id only -- there's no group/device
        # show list (see authz_helper.decide()'s "show_requires_user").
        raise ServiceError(
            "report.approve.show_needs_person",
            "Shows can only be approved for a specific kid or everyone, not a device or group.",
        )
    name = cr_api.series_title(row["series_id"]) or row["series_id"]
    if scope == "global":
        # user_shows has no is_global concept (unlike domains) -- "for
        # everyone" means literally granting every existing user. Only
        # the people switched on now are told (internal #224).
        with db.transaction(conn):
            everyone = [user_row["id"] for user_row in conn.execute("SELECT id FROM users").fetchall()]
            switched_on = integration_registry.people_switched_on(conn, integration_registry.CRUNCHYROLL)
            grant_show(conn, everyone, row["series_id"], name, tell=switched_on)
        return Notice("report.approve.show_done_everyone", f"Approved {name} for everyone.", {"name": name})
    grant_show(conn, [row["user_id"]], row["series_id"], name)
    # A show blocked for this person means they are switched on already;
    # kept in step with the other approve paths (internal #172). "For everyone"
    # above adds the show only: it must not start managing every account.
    integration_switch.set_person(conn, integration_registry.CRUNCHYROLL, row["user_id"], True)
    return Notice("report.approve.show_done", f"Approved {name} for {row['username']}.",
                  {"name": name, "who": row["username"]})


def _approve_always_allow(conn, row, device, scope: str, widen_to: str) -> ApproveOutcome:
    """ALL FOUR DNS reasons can mean "AdGuard answered with a $dnsrewrite
    block-page redirect or a native-list refusal", whichever of this
    project's rule sources produced it (a `domains` row or a small
    category's own list, which has no `domains` row). A `domains` grant
    does nothing against a category deny -- what silently failed to fix
    Roblox's app-measurement.com the first time -- so adguard_allowlist is
    the single target: controller/adguard_sync.py's
    `_excepted_ips_for_pattern()` makes every deny builder consult it, and
    the `@@` rule covers AdGuard's own native lists."""
    target_host = row["domain"]
    covering = covering_category_parents(conn, row["domain"])
    widen_to = (widen_to or "").strip().lower()
    if covering and widen_to not in {parent for parent, _ in covering}:
        # The exact-host allow would be reported as done while the
        # category's rule for a parent domain keeps blocking it (internal #44).
        # Say what's really blocking it, offer the explicit wider allow,
        # and keep the request pending meanwhile.
        _keep_pending(conn, row)
        parent, categories = covering[0]
        if scope == "global":
            return ConfirmWiden(row["domain"], parent, categories, "everyone", "everyone")
        if scope == "group":
            return ConfirmWiden(row["domain"], parent, categories, "this group", "group")
        label = row["username"] or (device["label"] if device is not None else None) or "this device"
        return ConfirmWiden(row["domain"], parent, categories, label, "name")
    if covering:
        target_host = widen_to
    # Reuse the entry that already covers this exact domain, however it was
    # escaped when typed -- an exact-string lookup would add a second,
    # ungrouped row for e.g. edge-mqtt.facebook.com.
    pattern = patterns_service.find_duplicate_pattern(
        [r["pattern"] for r in conn.execute("SELECT pattern FROM adguard_allowlist")], target_host
    ) or patterns_service.pattern_for_host(target_host)
    grouped = conn.execute(
        "SELECT g.id, g.name FROM adguard_allowlist a JOIN allowlist_groups g ON g.id = a.allowlist_group_id "
        "WHERE a.pattern = ?", (pattern,),
    ).fetchone()
    if grouped is not None:
        # The group decides who every one of its domains applies to
        # (internal #27); a grant on this one entry would diverge from it and
        # be wiped by the group's next "Applies to" save. Keep the request
        # pending and send the admin to the group instead.
        _keep_pending(conn, row)
        return InAllowlistGroup(grouped["id"], Notice(
            "report.approve.in_group",
            f"{row['domain']} is in the group “{grouped['name']}”, which decides who all of its "
            "domains apply to. To allow it, add them under Applies to below -- that allows the whole group.",
            {"domain": row["domain"], "group": grouped["name"]}, level="error",
        ))
    with db.transaction(conn):
        conn.execute(
            "INSERT OR IGNORE INTO adguard_allowlist (pattern, is_global, note, created_at) "
            "VALUES (?, ?, 'Auto-added from report approval', ?)",
            (pattern, 1 if scope == "global" else 0, db.now_iso()),
        )
        entry = conn.execute("SELECT id FROM adguard_allowlist WHERE pattern = ?", (pattern,)).fetchone()
        if scope == "global":
            conn.execute("UPDATE adguard_allowlist SET is_global = 1 WHERE id = ?", (entry["id"],))
        elif scope == "device":
            conn.execute("INSERT OR IGNORE INTO device_adguard_allowlist (device_id, allowlist_id) VALUES (?,?)",
                         (device["id"], entry["id"]))
        elif scope == "group":
            conn.execute("INSERT OR IGNORE INTO group_adguard_allowlist (group_id, allowlist_id) VALUES (?,?)",
                         (device["group_id"], entry["id"]))
        else:
            conn.execute("INSERT OR IGNORE INTO user_adguard_allowlist (user_id, allowlist_id) VALUES (?,?)",
                         (row["user_id"], entry["id"]))
    note = adguard_apply.apply_note(conn)
    domain = row["domain"]
    widened = target_host != domain
    if scope == "global":
        main = (Notice("report.approve.allowed_parent_everyone", f"Allowed all of {target_host} for everyone.",
                       {"parent": target_host}) if widened else
                Notice("report.approve.allowed_everyone", f"Allowed {domain} for everyone.", {"domain": domain}))
    elif scope == "group":
        main = (Notice("report.approve.allowed_parent_group", f"Allowed all of {target_host} for this group.",
                       {"parent": target_host}) if widened else
                Notice("report.approve.allowed_group", f"Allowed {domain} for this group.", {"domain": domain}))
    else:
        who = row["username"]
        main = (Notice("report.approve.allowed_parent", f"Allowed all of {target_host} for {who}.",
                       {"parent": target_host, "who": who}) if widened else
                Notice("report.approve.allowed", f"Allowed {domain} for {who}.", {"domain": domain, "who": who}))
    return Approved(chain(main, [note]))


def _approve_domain(conn, row, device, scope: str) -> Notice:
    domain = matching.find_domain(conn, row["domain"])
    with db.transaction(conn):
        if domain is None:
            # Never seen this domain before (it wasn't blocked by an
            # existing rule -- it just wasn't configured at all). Create it
            # rather than dead-ending: splice mode, scoped per `scope` --
            # global if approved for everyone, otherwise just this one, the
            # safest default for something approved reactively from a block.
            pattern = patterns_service.pattern_for_host(row["domain"])
            conn.execute(
                "INSERT OR IGNORE INTO domains (pattern, mode, kind, is_global, note, created_at) "
                "VALUES (?, 'splice', 'generic', ?, 'Auto-added from report approval', ?)",
                (pattern, 1 if scope == "global" else 0, db.now_iso()),
            )
            domain = conn.execute("SELECT * FROM domains WHERE pattern = ?", (pattern,)).fetchone()
        if scope == "global":
            if not domain["is_global"]:
                conn.execute("UPDATE domains SET is_global = 1 WHERE id = ?", (domain["id"],))
        elif scope == "device":
            conn.execute("INSERT OR IGNORE INTO device_domains (device_id, domain_id) VALUES (?,?)",
                         (device["id"], domain["id"]))
        elif scope == "group":
            conn.execute("INSERT OR IGNORE INTO group_domains (group_id, domain_id) VALUES (?,?)",
                         (device["group_id"], domain["id"]))
        else:
            conn.execute("INSERT OR IGNORE INTO user_domains (user_id, domain_id) VALUES (?,?)",
                         (row["user_id"], domain["id"]))
    name = row["domain"]
    if scope == "global":
        return Notice("report.approve.domain_done_everyone", f"Approved {name} for everyone.", {"domain": name})
    if scope == "group":
        return Notice("report.approve.domain_done_group", f"Approved {name} for this group.", {"domain": name})
    # For a device row the username is already the device's own label/MAC
    # (see log_identity_fields()).
    return Notice("report.approve.domain_done", f"Approved {name} for {row['username']}.",
                  {"domain": name, "who": row["username"]})


def dismiss_request(conn, log_id) -> Notice:
    """Clears a pending 'Request approval' flag without granting anything --
    the site/show stays exactly as denied as it was. The admin's "no",
    distinct from Approve and from doing nothing."""
    with db.transaction(conn):
        _dismiss(conn, log_id)
    return Notice("report.dismiss.done", "Dismissed.")

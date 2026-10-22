"""What one device may know about itself (internal #174,
the internal design notes): who it belongs to, what applies to it now
and what changes next, and the services switched on for its person.

Used by the Troubleshooting Page (landing_page.py) and the Kids
Dashboard's API (kids_page.py), so the two cannot disagree. Every answer
is computed for the device at the caller's own address; nothing here
takes a person or device as input from a request.
"""
from __future__ import annotations

import ipaddress
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import adguard_report_sync
import db
import device_identity
from household_origins import HouseholdOrigins
from integration_news import IntegrationNews
import integration_registry
import matching
import schedule_eval
import site_policy
import yt_block
import yt_policy
from policy_class import PolicyClass, bump_eligible, classify_device
from services import filter_lists, health, schedule_reach, timefmt
from services.filter_lists import FilterLists, FilterListsUnavailable
from services.report import ANSWER_APPROVED, ANSWER_DISMISSED, UNAPPROVABLE_REASONS, resolve_series_names
from services.result import ServiceError
from site_policy import SitePolicy

STATUS_FILTERED = "filtered"
STATUS_NOT_FILTERED = "not_filtered"
STATUS_PAUSED = "paused"
STATUS_SIGNING_IN = "signing_in"


class KidDevice:
    """The device at one address, and how OptiGate treats it."""

    def __init__(self, conn: sqlite3.Connection, device: sqlite3.Row) -> None:
        if device is None:
            raise ValueError("a KidDevice is a known device")

        self._conn = conn
        self._device = device
        self._user = device_identity.resolve_user_for_device(conn, device)
        self._group = self._group_of(conn, device)

    @classmethod
    def at(cls, conn: sqlite3.Connection, client_ip: str | None) -> "KidDevice | None":
        if not client_ip:
            return None

        device = device_identity.resolve_device(conn, client_ip)

        return cls(conn, device) if device is not None else None

    @staticmethod
    def _group_of(conn: sqlite3.Connection, device: sqlite3.Row) -> sqlite3.Row | None:
        if device["group_id"] is None:
            return None

        return conn.execute("SELECT * FROM groups WHERE id = ?", (device["group_id"],)).fetchone()

    @property
    def row(self) -> sqlite3.Row:
        return self._device

    @property
    def name(self) -> str:
        return self._device["label"] or "Unnamed device"

    @property
    def mac_address(self) -> str:
        return self._device["mac_address"]

    @property
    def person(self) -> str | None:
        return self._user["display_name"] if self._user is not None else None

    @property
    def user_id(self) -> int | None:
        return self._user["id"] if self._user is not None else None

    @property
    def group(self) -> str | None:
        return self._group["name"] if self._group is not None else None

    @property
    def targets(self) -> dict:
        """The ids schedules and overrides are matched on, as enforcement
        matches them."""
        return {
            "user_id": self._device["user_id"],
            "group_id": self._device["group_id"],
            "device_id": self._device["id"],
        }

    @property
    def _group_ignored(self) -> bool:
        return bool(self._group is not None and self._group["ignored"])

    @property
    def decrypts(self) -> bool:
        """Whether the device's web traffic goes through the proxy, which
        a domain with show or path rules requires."""
        return bump_eligible(self._device, self._group_ignored)

    @property
    def status(self) -> str:
        policy = classify_device(self._device, self._group_ignored)

        if policy == PolicyClass.BYPASS:
            return STATUS_NOT_FILTERED

        if policy == PolicyClass.QUARANTINE or self._paused_with_its_person_or_the_house():
            return STATUS_PAUSED

        if policy == PolicyClass.PREAUTH:
            return STATUS_SIGNING_IN

        return STATUS_FILTERED

    def _paused_with_its_person_or_the_house(self) -> bool:
        # The overlays controller/policy_state.py applies on top of the
        # device's own pause.
        if self._user is not None and self._user["paused_at"]:
            return True

        exempt = db.get_setting(self._conn, db.HOUSEHOLD_PAUSE_EXEMPT_SETTING, "")

        return db.household_paused(self._conn) and str(self._device["id"]) != exempt


@dataclass(frozen=True)
class RulesInEffect:
    """What applies to a device at one moment."""

    kind: str
    schedules: tuple[dict, ...] = ()

    @property
    def internet_off(self) -> bool:
        """The device is held by the firewall: it reaches the kids' pages
        and nothing else."""
        return self.kind in (self.KIND_PAUSED, self.KIND_LOCKOUT)

    KIND_PAUSED = "paused"
    KIND_NOT_FILTERED = "not_filtered"
    KIND_LOCKOUT = "lockout"
    KIND_SCHEDULES = "schedules"
    KIND_NONE = "none"

    def to_json(self) -> dict:
        return {"kind": self.kind, "schedules": list(self.schedules)}


class NowAndNext:
    """What applies to a device now, and the next change within a day.

    Asks schedule_eval the same question enforcement asks, at now and at
    every moment a window or an override could change the answer; the
    first moment the answer differs is the next change."""

    HORIZON = timedelta(hours=24)

    def __init__(self, conn: sqlite3.Connection, device: KidDevice, now: datetime | None = None) -> None:
        self._conn = conn
        self._device = device
        self._now = now or datetime.now(timezone.utc)
        self._schedules = [
            row for row in conn.execute("SELECT * FROM schedules ORDER BY id")
            if matching.schedule_applies_to_target(conn, row, **device.targets)
        ]

    def now(self) -> RulesInEffect:
        return self._rules_at(self._now)

    def to_json(self) -> dict:
        current = self.now()
        body = {
            "now": current.to_json(),
            "shifted": self._override() is not None,
            "until": None,
            "next": None,
        }

        if current.kind in (RulesInEffect.KIND_PAUSED, RulesInEffect.KIND_NOT_FILTERED):
            return body

        for moment in self._moments():
            later = self._rules_at(moment)

            if later != current:
                body["until"] = timefmt.iso_utc_dt(moment)
                body["next"] = later.to_json()
                break

        return body

    def _override(self) -> sqlite3.Row | None:
        return schedule_eval.active_override_for_target(self._conn, self._now, **self._device.targets)

    def _moments(self) -> list[datetime]:
        moments = set()

        for schedule in self._schedules:
            windows = schedule_eval.windows_for(self._conn, schedule["id"])
            moments.update(schedule_eval.change_points(windows, schedule["time_zone"], self._now, self.HORIZON))

        override = self._override()
        expires = timefmt.parse_utc_ts(override["expires_at"]) if override is not None else None

        if expires is not None and self._now < expires <= self._now + self.HORIZON:
            moments.add(expires)

        return sorted(moments)

    def _rules_at(self, moment: datetime) -> RulesInEffect:
        status = self._device.status

        if status == STATUS_NOT_FILTERED:
            return RulesInEffect(RulesInEffect.KIND_NOT_FILTERED)

        if status == STATUS_PAUSED:
            return RulesInEffect(RulesInEffect.KIND_PAUSED)

        active = schedule_eval.active_schedules_for_target(self._conn, moment, **self._device.targets)

        if not active:
            return RulesInEffect(RulesInEffect.KIND_NONE)

        lockouts = [row for row in active if row["lockout_all"]]

        if lockouts:
            return RulesInEffect(RulesInEffect.KIND_LOCKOUT, tuple(self._schedule_json(row) for row in lockouts))

        return RulesInEffect(RulesInEffect.KIND_SCHEDULES, tuple(self._schedule_json(row) for row in active))

    def _schedule_json(self, schedule: sqlite3.Row) -> dict:
        blocks = [
            row["name"] for row in self._conn.execute(
                "SELECT c.name FROM schedule_categories sc JOIN categories c ON c.id = sc.category_id "
                "WHERE sc.schedule_id = ? ORDER BY c.name COLLATE NOCASE",
                (schedule["id"],),
            )
        ]

        return {"name": schedule["name"], "blocks": blocks}


class ServiceTiles:
    """The services switched on for a device's person, from the
    integration registry (internal #172)."""

    WATCH_PATH = "/watch"
    # A tile's `blocked` kind while the whole internet is off for the
    # device: the service is still the person's, it just leads nowhere.
    BLOCKED_OFF = "off"

    def __init__(self, conn: sqlite3.Connection, device: KidDevice, rules: RulesInEffect | None = None) -> None:
        self._conn = conn
        self._device = device
        self._internet_off = rules is not None and rules.internet_off

    def to_json(self) -> list[dict]:
        if self._device.status != STATUS_FILTERED and not self._internet_off:
            return []

        tiles = integration_registry.tiles_for_user(self._conn, self._device.user_id)
        unseen = IntegrationNews(self._conn, self._device.user_id).unseen_counts()

        return [self._tile_json(tile, unseen.get(tile["key"], 0)) for tile in tiles]

    def _tile_json(self, tile: dict, new: int) -> dict:
        on_the_watch_page = tile["tile_kind"] == integration_registry.TILE_WATCH_PAGE

        return {
            "key": tile["key"],
            "name": tile["name"],
            "content_type": tile["content_type"],
            "url": self.WATCH_PATH if on_the_watch_page else tile["site_url"],
            "external": not on_the_watch_page,
            "blocked": self._blocked_now(tile["key"]),
            # Unseen "New for you" entries (internal #224).
            "new": new,
        }

    def _blocked_now(self, key: str) -> dict | None:
        if self._internet_off:
            return {"kind": self.BLOCKED_OFF, "name": ""}

        # Only YouTube can be asked until the site check exists (step 4).
        if key != integration_registry.YOUTUBE:
            return None

        reason = yt_block.block_reason(self._conn, self._device.row)

        return {"kind": reason[0], "name": reason[1]} if reason is not None else None


class SiteAddress:
    """The host name in what a child typed or pasted. Only the name is
    kept: it is looked up in OptiGate's own rules, never fetched."""

    MAX_INPUT = 2048
    _SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*://", re.IGNORECASE)
    _PORT = re.compile(r":\d{1,5}$")
    _LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")

    def __init__(self, text: str) -> None:
        self._host = self._parse(text or "")

    @property
    def host(self) -> str:
        return self._host

    @classmethod
    def _parse(cls, text: str) -> str:
        text = text.strip()

        if not text or len(text) > cls.MAX_INPUT or any(ch.isspace() for ch in text):
            raise cls._refusal()

        authority = re.split(r"[/?#]", cls._SCHEME.sub("", text), maxsplit=1)[0]

        if "@" in authority:
            raise cls._refusal()

        host = cls._PORT.sub("", authority).rstrip(".").lower()

        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            raise cls._refusal() from None

        labels = host.split(".")

        if len(host) > 253 or len(labels) < 2 or not all(cls._LABEL.match(label) for label in labels):
            raise cls._refusal()

        if cls._is_an_address(host):
            raise cls._refusal()

        return host

    @staticmethod
    def _is_an_address(host: str) -> bool:
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return False

        return True

    @staticmethod
    def _refusal() -> ServiceError:
        return ServiceError("kids.check.not_a_site", "That doesn't look like a site address.", field="site")


class KidsDashboardLink:
    """Where a block page sends a recognized device (internal #210): the Kids
    Dashboard's Check screen, where a child sees why something is blocked
    and can ask for it. A blocked site's name is filled in when it is one
    a child could have typed. It travels after the #, which a browser
    keeps to itself."""

    PAGE = "/kids"
    CHECK = "check"

    def __init__(self, kids_origin: str, site: str | None = None) -> None:
        self._origin = kids_origin
        self._site = self._host_of(site)

    @classmethod
    def for_client(cls, conn: sqlite3.Connection, client_ip: str | None,
                   site: str | None = None) -> "KidsDashboardLink | None":
        """None for a device the household doesn't know: the Kids
        Dashboard has nothing to show it."""
        if KidDevice.at(conn, client_ip) is None:
            return None

        return cls(HouseholdOrigins.for_household(conn).kids, site)

    @property
    def url(self) -> str:
        page = f"{self._origin}{self.PAGE}#{self.CHECK}"

        return f"{page}={self._site}" if self._site else page

    @staticmethod
    def _host_of(site: str | None) -> str | None:
        try:
            return SiteAddress(site or "").host
        except ServiceError:
            return None


class SiteCheck:
    """Whether a site is blocked for a device right now, in a child's
    terms (the internal design notes, "The site check"). The rules
    are site_policy.SitePolicy's, the ones the DNS rules are built from;
    what those allow is then put to AdGuard's own lists (internal #208)."""

    ALLOWED = "allowed"
    BLOCKED = "blocked"
    BLOCKED_NOW = "blocked_now"
    WATCH_PAGE = "watch_page"
    NOT_FILTERED = "not_filtered"
    # AdGuard did not answer, so nothing can be said about its lists.
    UNKNOWN = "unknown"

    CAUSE_PAUSED = "paused"
    CAUSE_LOCKOUT = "lockout"
    CAUSE_NEEDS_CERTIFICATE = "needs_certificate"

    HORIZON = timedelta(hours=24)

    def __init__(self, conn: sqlite3.Connection, device: KidDevice, now: datetime | None = None,
                 lists: FilterLists | None = None) -> None:
        self._conn = conn
        self._device = device
        self._now = now or datetime.now(timezone.utc)
        self._lists = lists

    def check(self, text: str) -> dict:
        host = SiteAddress(text).host

        return {
            "host": host,
            # The DNS rules are only written while interception runs.
            "enforced": health.interception_controller_is_up(self._conn),
            "lists_checked": self._lists is not None and self._lists.consulted,
            **self._answer(host),
        }

    def _answer(self, host: str) -> dict:
        status = self._device.status

        if status == STATUS_NOT_FILTERED:
            return self._verdict(self.NOT_FILTERED)

        if status == STATUS_PAUSED:
            return self._verdict(self.BLOCKED, kind=self.CAUSE_PAUSED)

        rules = NowAndNext(self._conn, self._device, self._now).to_json()

        if rules["now"]["kind"] == RulesInEffect.KIND_LOCKOUT:
            name = rules["now"]["schedules"][0]["name"]
            return self._verdict(self.BLOCKED_NOW, kind=self.CAUSE_LOCKOUT, name=name, until=rules["until"])

        block = SitePolicy(self._conn).block(self._device.row, host, self._now)

        if block is not None and block.kind == site_policy.KIND_SCHEDULE:
            return self._verdict(
                self.BLOCKED_NOW, kind=block.kind, name=block.name, category=block.category,
                until=self._schedule_ends(block.schedule_id),
            )

        if block is not None:
            return self._verdict(self.BLOCKED, kind=block.kind, name=block.name, category=block.category)

        if self._watched_on_the_watch_page(host):
            return {**self._verdict(self.WATCH_PAGE), "service": "YouTube", "url": ServiceTiles.WATCH_PATH}

        if self._needs_the_certificate(host):
            return self._verdict(self.BLOCKED, kind=self.CAUSE_NEEDS_CERTIFICATE)

        return self._by_the_lists(host)

    def _by_the_lists(self, host: str) -> dict:
        if self._lists is None:
            return self._verdict(self.ALLOWED)

        try:
            listed = self._lists.block(host)
        except FilterListsUnavailable:
            return self._verdict(self.UNKNOWN)

        if listed is None:
            return self._verdict(self.ALLOWED)

        return self._verdict(self.BLOCKED, kind=listed.kind, name=listed.name, category=listed.name)

    @staticmethod
    def _verdict(verdict: str, *, kind: str | None = None, name: str = "", category: str = "",
                 until: str | None = None) -> dict:
        cause = {"kind": kind, "name": name, "category": category} if kind is not None else None

        return {"verdict": verdict, "cause": cause, "until": until}

    def _watched_on_the_watch_page(self, host: str) -> bool:
        on = integration_registry.enabled_for_user(self._conn, integration_registry.YOUTUBE, self._device.user_id)

        return on and host in yt_policy.SITE_HOSTS

    def _needs_the_certificate(self, host: str) -> bool:
        # A domain with show or path rules resolves only on a device
        # whose traffic the proxy can check (adguard_sync.build_rules()).
        domain = matching.find_domain(self._conn, host)

        return domain is not None and domain["mode"] == "bump" and not self._device.decrypts

    def _schedule_ends(self, schedule_id: int) -> str | None:
        """The first moment within a day at which the schedule no longer
        applies to the device: its window closes, or a shift ends it. The
        admin pages' "until" (schedule_reach.ends()), so the two agree."""
        schedule = self._conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
        moment = schedule_reach.ends(self._conn, schedule, [self._device.targets], self._now, self.HORIZON)
        return timefmt.iso_utc_dt(moment) if moment is not None else None


class FrontDoor:
    """Whether a host name is one a person opens: a site's own name
    (`roblox.com`, `bbc.co.uk`) or its `www.` or `m.` form.

    A device looks up far more names than its owner ever sees: every app
    and page calls API, logging and asset hosts in the background
    (`geller-pa.googleapis.com`, `static.rbxcdn.com`). Those are blocked
    like anything else, but a child did not try to open them and cannot
    judge a request for one. Not the Public Suffix List: the same common
    registry endings `matching` uses for wildcards."""

    ENTRANCES = frozenset({"www", "m"})

    def __init__(self, host: str) -> None:
        self._labels = host.lower().rstrip(".").split(".")

    def _site_labels(self) -> int:
        """How many labels the site's own name has: 2, or 3 under a
        country registry's second level (`example.co.uk`)."""
        under_registry = (
            len(self._labels) >= 3
            and len(self._labels[-1]) == 2
            and self._labels[-2] in matching.SECOND_LEVEL_SUFFIX_LABELS
        )

        return 3 if under_registry else 2

    def is_one(self) -> bool:
        extra = len(self._labels) - self._site_labels()

        return extra == 0 or (extra == 1 and self._labels[0] in self.ENTRANCES)


class KidRequests:
    """What a child may ask a parent for, and what became of it (internal #174,
    the internal design notes "Ask a parent").

    A request is the Report's own request mark on a denied access_log
    row, so a parent answers it where every other request is answered.
    A site the child only typed gets a row written here, marked
    asked_from_kids, with the rule that blocks it as its reason.

    Everything is scoped to the device's person, or to the device itself
    when it has none. Asking grants nothing."""

    RECENT = timedelta(hours=24)
    RECENT_LIMIT = 20
    ANSWERED_FOR = timedelta(days=30)
    RETRY_AFTER = timedelta(days=7)
    MAX_WAITING = 10

    ASK_CAN = "can"
    ASK_WAITING = "waiting"
    ASK_DECLINED = "declined"

    # AdGuard's own lists are not the household's choice to ask around.
    _NEVER_ASKED = frozenset(UNAPPROVABLE_REASONS) | {"dns_native_filter_deny"}

    def __init__(self, conn: sqlite3.Connection, device: KidDevice, client_ip: str,
                 now: datetime | None = None) -> None:
        self._conn = conn
        self._device = device
        self._client_ip = client_ip
        self._now = now or datetime.now(timezone.utc)
        self._lists = FilterLists(conn, client_ip)

    # ---- reading ----

    def to_json(self) -> dict:
        return {
            "recent": self._recent(),
            "requests": self._requests(),
            "youtube_waiting": self._youtube_waiting(),
        }

    def ask_state(self, answer: dict) -> str | None:
        """Whether the site of a check answer can be asked for."""
        if not self._askable(answer):
            return None

        return self._state(answer["host"], None)

    @staticmethod
    def _askable(answer: dict) -> bool:
        cause = answer.get("cause") or {}
        kinds = (site_policy.KIND_DOMAIN, site_policy.KIND_CATEGORY)

        return answer.get("verdict") == SiteCheck.BLOCKED and cause.get("kind") in kinds

    def _owner(self) -> tuple[str, tuple]:
        if self._device.user_id is not None:
            return "user_id = ?", (self._device.user_id,)

        return "user_id IS NULL AND device_id = ?", (self._device.row["id"],)

    def _since(self, span: timedelta) -> str:
        return timefmt.iso_utc_dt(self._now - span)

    def _state(self, site: str, series_id: str | None) -> str:
        owner, params = self._owner()
        same = f"{owner} AND lower(domain) = ? AND series_id IS ?"
        key = (*params, site.lower(), series_id)

        if self._conn.execute(
            f"SELECT 1 FROM access_log WHERE {same} AND approval_requested_at IS NOT NULL LIMIT 1", key
        ).fetchone():
            return self.ASK_WAITING

        if self._conn.execute(
            f"SELECT 1 FROM access_log WHERE {same} AND approval_answer = ? AND approval_answered_at >= ? LIMIT 1",
            (*key, ANSWER_DISMISSED, self._since(self.RETRY_AFTER)),
        ).fetchone():
            return self.ASK_DECLINED

        return self.ASK_CAN

    def _recent(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM access_log WHERE device_id = ? AND allowed = 0 AND asked_from_kids = 0 AND ts >= ? "
            "ORDER BY ts DESC, id DESC LIMIT 200",
            (self._device.row["id"], self._since(self.RECENT)),
        ).fetchall()
        shown, seen = [], set()

        for row in rows:
            key = (row["domain"].lower(), row["series_id"])

            if key in seen or row["reason"] in self._NEVER_ASKED:
                continue

            seen.add(key)

            if not self._was_opened_by_a_person(row):
                continue

            cause = self._still_blocked(row)

            if cause is None:
                continue

            ask = None if cause["kind"] == site_policy.KIND_SCHEDULE else self._state(row["domain"], row["series_id"])
            shown.append((row, cause, ask))

            if len(shown) == self.RECENT_LIMIT:
                break

        titles = self._titles([row for row, _, _ in shown])
        items = []

        for row, cause, ask in shown:
            show = self._show(row, titles)

            if cause["kind"] == "show":
                cause["name"] = show or ""

            items.append({"id": row["id"], "site": row["domain"], "show": show, "cause": cause, "ask": ask})

        return items

    def _titles(self, rows: list[sqlite3.Row]) -> dict:
        """Titles of shows whose rows carry none. The proxy only knows
        the title of a show somebody has approved; the rest are looked
        up the way the Report does, and kept on the rows."""
        return resolve_series_names(self._conn, rows)

    @staticmethod
    def _show(row: sqlite3.Row, titles: dict) -> str | None:
        return row["series_name"] or titles.get(row["series_id"])

    @staticmethod
    def _was_opened_by_a_person(row: sqlite3.Row) -> bool:
        """A show or a page the proxy refused was asked for in a browser
        or an app's own screen. A bare name lookup counts only for a
        site's front door: the rest is what apps fetch in the background."""
        if row["series_id"] or row["reason"] == "path_not_allowed":
            return True

        return FrontDoor(row["domain"]).is_one()

    def _still_blocked(self, row: sqlite3.Row) -> dict | None:
        """Why what the row was denied is still blocked now, or None when
        it no longer is (approved since, or its schedule ended)."""
        if row["series_id"]:
            user_id = self._device.user_id
            approved = user_id is not None and matching.user_has_show(self._conn, user_id, row["series_id"])

            return None if approved else {"kind": "show", "name": row["series_name"] or ""}

        if row["reason"] == "path_not_allowed":
            return {"kind": "page", "name": ""}

        block = SitePolicy(self._conn).block(self._device.row, row["domain"], self._now)

        if block is not None:
            return {"kind": block.kind, "name": block.name}

        return self._blocked_by_a_category_list(row)

    def _blocked_by_a_category_list(self, row: sqlite3.Row) -> dict | None:
        """A category too large for rules is a list in AdGuard, which is
        asked whether it still blocks the site. No answer, no entry."""
        if row["reason"] != adguard_report_sync.CATEGORY_REASON:
            return None

        try:
            listed = self._lists.block(row["domain"])
        except FilterListsUnavailable:
            return None

        if listed is None or listed.kind != filter_lists.KIND_CATEGORY:
            return None

        return {"kind": site_policy.KIND_CATEGORY, "name": listed.name}

    def _requests(self) -> list[dict]:
        owner, params = self._owner()
        rows = self._conn.execute(
            f"SELECT * FROM access_log WHERE {owner} AND (approval_requested_at IS NOT NULL "
            "OR (approval_answer IS NOT NULL AND approval_answered_at >= ?)) "
            "ORDER BY COALESCE(approval_requested_at, approval_answered_at) DESC, id DESC LIMIT 50",
            (*params, self._since(self.ANSWERED_FOR)),
        ).fetchall()

        titles = self._titles(rows)

        return [self._request_json(row, self._show(row, titles)) for row in rows]

    @staticmethod
    def _request_json(row: sqlite3.Row, show: str | None) -> dict:
        if row["approval_requested_at"]:
            state = KidRequests.ASK_WAITING
        elif row["approval_answer"] == ANSWER_APPROVED:
            state = "approved"
        else:
            state = KidRequests.ASK_DECLINED

        return {
            "id": row["id"], "site": row["domain"], "show": show, "state": state,
            "asked_at": timefmt.iso_utc(row["approval_requested_at"]),
            "answered_at": timefmt.iso_utc(row["approval_answered_at"]),
        }

    def _youtube_waiting(self) -> int:
        owner, params = self._owner()

        return self._conn.execute(
            f"SELECT COUNT(*) FROM yt_requests WHERE {owner} AND status = 'pending'", params
        ).fetchone()[0]

    # ---- asking ----

    def ask_for_recent(self, log_id: int) -> dict:
        """Asks for something from "Recently blocked on this device"."""
        item = next((item for item in self._recent() if item["id"] == log_id), None)

        if item is None or item["ask"] is None:
            raise ServiceError("kids.ask.not_found", "That can't be asked for anymore.", status=404)

        row = self._conn.execute("SELECT * FROM access_log WHERE id = ?", (log_id,)).fetchone()

        return self._ask(row["domain"], row["series_id"], lambda: log_id)

    def ask_for_site(self, text: str) -> dict:
        """Asks for a site the child typed into the checker."""
        answer = SiteCheck(self._conn, self._device, self._now, self._lists).check(text)

        if not self._askable(answer):
            raise ServiceError("kids.ask.cannot", "That can't be asked for.", status=409)

        return self._ask(answer["host"], None, lambda: self._row_for_site(answer))

    def _ask(self, site: str, series_id: str | None, row_id) -> dict:
        state = self._state(site, series_id)

        if state == self.ASK_DECLINED:
            raise ServiceError("kids.ask.declined", "A parent already said no to this. You can ask again later.",
                               status=409)

        if state == self.ASK_CAN:
            self._refuse_over_the_limit()
            self._conn.execute(
                "UPDATE access_log SET approval_requested_at = ?, approval_answer = NULL, "
                "approval_answered_at = NULL WHERE id = ?",
                (db.now_iso(), row_id()),
            )
            self._conn.commit()

        return {"site": site, "ask": self.ASK_WAITING}

    def _refuse_over_the_limit(self) -> None:
        owner, params = self._owner()
        waiting = self._conn.execute(
            f"SELECT COUNT(*) FROM access_log WHERE {owner} AND approval_requested_at IS NOT NULL", params
        ).fetchone()[0]

        if waiting >= self.MAX_WAITING:
            raise ServiceError(
                "kids.ask.limit", "You have {count} requests waiting. Wait for a parent to answer some first.",
                params={"count": waiting}, status=409,
            )

    def _row_for_site(self, answer: dict) -> int:
        """The device's own recent denial of this site, or a new row
        saying the site was asked about and not visited."""
        row = self._conn.execute(
            "SELECT id FROM access_log WHERE device_id = ? AND lower(domain) = ? AND allowed = 0 "
            "AND series_id IS NULL AND ts >= ? ORDER BY id DESC LIMIT 1",
            (self._device.row["id"], answer["host"], self._since(self.RECENT)),
        ).fetchone()

        if row is not None:
            return row["id"]

        by_category = answer["cause"]["kind"] == site_policy.KIND_CATEGORY
        user = self._conn.execute("SELECT * FROM users WHERE id = ?", (self._device.user_id,)).fetchone()
        user_id, username, device_id = device_identity.log_identity_fields(self._device.row, user)

        return self._conn.execute(
            "INSERT INTO access_log (ts, user_id, device_id, username, domain, allowed, reason, ip_address, "
            "block_source, asked_from_kids) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, 1)",
            (
                db.now_iso(), user_id, device_id, username, answer["host"],
                "dns_category_deny" if by_category else "domain_not_assigned",
                self._client_ip, answer["cause"]["name"] if by_category else None,
            ),
        ).lastrowid


class KidHome:
    """The Kids Dashboard's Home screen for the device at one address."""

    def __init__(self, conn: sqlite3.Connection, client_ip: str | None, now: datetime | None = None) -> None:
        self._conn = conn
        self._device = KidDevice.at(conn, client_ip)
        self._now = now

    def to_json(self) -> dict:
        if self._device is None:
            return {"known": False}

        rules = NowAndNext(self._conn, self._device, self._now)

        return {
            "known": True,
            "person": self._device.person,
            "device": {"name": self._device.name, "status": self._device.status, "group": self._device.group},
            "time_zone": timefmt.household_tz_name(self._conn),
            "rules": rules.to_json(),
            "tiles": ServiceTiles(self._conn, self._device, rules.now()).to_json(),
            "news_unseen": sum(IntegrationNews(self._conn, self._device.user_id).unseen_counts().values()),
        }

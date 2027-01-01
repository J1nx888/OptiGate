"""The Home page (internal #771): each child right now, and everything in the
household that waits for a parent, in one place. Read-only: each answer goes
to the endpoint of the page the thing lives on."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import db
import tunnel
from services import report, youtube
from services.child_now import ChildCards
from services.devices import AwaitingLogin, WithoutOwner
from services.folder_requests import FolderRequests
from services.health import pending_approval_count
from services.safety_alerts import SafetyAlerts
from services.safety_findings import SafetyFindings
from services.screen_limits import WAITING, HouseholdDay
from services.stopped_checkins import StoppedCheckins
from services.timefmt import iso_utc


class WaitingApps:
    """Apps that wait for an install decision, across every managed phone."""

    # What a device page lists as waiting: apps a phone can pause with no
    # decision on its person's list, while their install approvals are on.
    _FROM = (
        "FROM managed_device_apps a JOIN managed_devices m ON m.id = a.managed_device_id "
        "JOIN devices d ON d.id = m.device_id JOIN users u ON u.id = d.user_id "
        "WHERE a.pausable AND u.app_approvals AND NOT EXISTS ("
        "SELECT 1 FROM app_approvals p WHERE p.user_id = u.id AND p.package = a.package) "
    )

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def all(self) -> list[dict]:
        """One entry per person and app: a decision covers every phone of
        theirs, so any phone that has the app (`device_id`) can take it."""
        rows = self._conn.execute(
            "SELECT MIN(d.id) AS device_id, u.id AS user_id, u.display_name AS person, a.package, "
            "MIN(a.label) AS label, MAX(a.preloaded) AS preloaded, MIN(a.first_seen_at) AS first_seen_at "
            + self._FROM +
            "GROUP BY u.id, a.package ORDER BY person COLLATE NOCASE, preloaded, label COLLATE NOCASE",
        )
        return [
            {"device_id": row["device_id"], "user_id": row["user_id"], "person": row["person"],
             "package": row["package"], "label": row["label"], "preloaded": bool(row["preloaded"]),
             "first_seen_at": iso_utc(row["first_seen_at"])}
            for row in rows
        ]

    def count(self) -> int:
        return self._conn.execute(
            "SELECT COUNT(*) FROM (SELECT DISTINCT u.id, a.package " + self._FROM + ")",
        ).fetchone()[0]


class WaitingTimeRequests:
    """Today's unanswered requests for more time. One from a phone that is
    no longer the child's is left out: its time was for them on that phone."""

    _FROM = (
        "FROM time_requests r JOIN managed_devices m ON m.device_id = r.device_id "
        "JOIN devices d ON d.id = r.device_id AND d.user_id = r.user_id JOIN users u ON u.id = r.user_id "
        "WHERE r.status = ? AND r.day = ? "
    )

    def __init__(self, conn: sqlite3.Connection, now: datetime | None = None) -> None:
        self._conn = conn
        self._waiting = (WAITING, HouseholdDay(conn, now).today().isoformat())

    def all(self) -> list[dict]:
        """`label` names the app asked for; None is the whole phone."""
        rows = self._conn.execute(
            "SELECT r.id, r.device_id, u.id AS user_id, u.display_name AS person, r.label, r.created_at "
            + self._FROM + "ORDER BY r.id",
            self._waiting,
        )
        return [{**dict(row), "created_at": iso_utc(row["created_at"])} for row in rows]

    def count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) " + self._FROM, self._waiting).fetchone()[0]


class NeedsParent:
    """How many things on Home wait for a parent, for the menu's mark."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def count(self) -> int:
        conn = self._conn
        return (
            sum(phone["new"] for phone in SafetyFindings(conn).banner())
            + len(SafetyAlerts(conn).open())
            + len(StoppedCheckins(conn).all())
            + len(tunnel.not_seen_devices(conn))
            + WaitingApps(conn).count()
            + WaitingTimeRequests(conn).count()
            + pending_approval_count(conn)
            + youtube.pending_request_count(conn)
            + sum(FolderRequests(conn).beyond_report().values())
            + AwaitingLogin(conn).count()
            + WithoutOwner(conn).count()
        )


class HomeView:
    """GET /home."""

    def __init__(self, conn: sqlite3.Connection, now: datetime | None = None) -> None:
        self._conn = conn
        self._now = now or datetime.now(timezone.utc)

    def to_json(self) -> dict:
        conn = self._conn
        return {
            "children": ChildCards(conn, self._now).all(),
            "apps": WaitingApps(conn).all(),
            "time_requests": WaitingTimeRequests(conn, self._now).all(),
            "site_requests": report.pending_view(conn),
            "youtube_requests": youtube.waiting_requests(conn),
            "folder_requests": FolderRequests(conn).beyond_report(),
            "new_devices": AwaitingLogin(conn).all(),
            "without_owner": WithoutOwner(conn).all(),
            "household_paused_at": iso_utc(db.get_setting(conn, db.HOUSEHOLD_PAUSED_SETTING, "")),
        }

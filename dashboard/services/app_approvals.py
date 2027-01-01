"""Install approvals on managed phones (internal #214 Phase 2 slice 3,
the internal design notes, "Install approvals").

Each person has one list of apps a parent approved or turned down
(ApprovalList); each managed phone reports the apps it has (PhoneApps).
An app on neither side of the list waits for a parent: the phone keeps it
paused, and the parents get one ntfy alert for it (AppRequestAlerts),
except for the apps of a phone's first report, which a parent reviews on
the device page instead.
"""
from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

import db
from ntfy_sender import NtfySender
from services.device_alerts import APPS_PART, DeviceAlerts
from services.phone_plan import PhonePerson, plan_version
from services.result import Notice, ServiceError

APPROVED = "approved"
NOT_APPROVED = "not_approved"
DECISIONS = (APPROVED, NOT_APPROVED)

EVENT_SOURCE = "app-approvals"

# The version a phone is told when approvals are off for it.
OFF_VERSION = "off"

# An Android package name: two or more dot-separated parts, each starting with a letter.
_PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+")
MAX_PACKAGE = 255
MAX_LABEL = 100

# Labels named in one alert; the rest are counted.
_ALERT_NAMES = 3


@dataclass(frozen=True)
class PhoneApp:
    """One launchable app as a phone reports it."""

    package: str
    label: str
    preloaded: bool
    pausable: bool

    def __post_init__(self) -> None:
        if len(self.package) > MAX_PACKAGE or not _PACKAGE.fullmatch(self.package):
            raise ServiceError("managed.apps.bad_package", "That isn't an app's package name.", field="apps")

        label = " ".join(self.label.split())[:MAX_LABEL] or self.package
        object.__setattr__(self, "label", label)


class ApprovalList:
    """One person's app_approvals rows and their install-approvals switch."""

    def __init__(self, conn: sqlite3.Connection, user_id: int) -> None:
        self._conn = conn
        self._user_id = user_id

    def on(self) -> bool:
        row = self._conn.execute("SELECT app_approvals FROM users WHERE id = ?", (self._user_id,)).fetchone()
        return bool(row and row["app_approvals"])

    def turn(self, on: bool) -> None:
        with db.transaction(self._conn):
            self._conn.execute("UPDATE users SET app_approvals = ? WHERE id = ?", (int(on), self._user_id))

    def decisions(self) -> dict[str, str]:
        rows = self._conn.execute(
            "SELECT package, decision FROM app_approvals WHERE user_id = ?", (self._user_id,)
        )
        return {row["package"]: row["decision"] for row in rows}

    def find(self, package: str) -> PhoneApp | None:
        """A decided app as the list remembers it, for one no longer on the phone."""
        row = self._conn.execute(
            "SELECT package, label FROM app_approvals WHERE user_id = ? AND package = ?", (self._user_id, package)
        ).fetchone()
        if row is None:
            return None

        return PhoneApp(row["package"], row["label"], preloaded=False, pausable=True)

    def labels(self) -> dict[str, str]:
        rows = self._conn.execute("SELECT package, label FROM app_approvals WHERE user_id = ?", (self._user_id,))
        return {row["package"]: row["label"] for row in rows}

    def decide(self, apps: list[tuple[PhoneApp, str]]) -> None:
        now = db.now_iso()

        with db.transaction(self._conn):
            self._conn.executemany(
                "INSERT INTO app_approvals (user_id, package, label, decision, decided_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(user_id, package) DO UPDATE SET label = excluded.label, "
                "decision = excluded.decision, decided_at = excluded.decided_at",
                [(self._user_id, app.package, app.label, decision, now) for app, decision in apps],
            )

    def version(self) -> str:
        """Changes whenever what a phone must apply changes."""
        if not self.on():
            return OFF_VERSION

        return plan_version(sorted(self.decisions().items()))


class PhoneApps:
    """One managed phone's managed_device_apps rows."""

    def __init__(self, conn: sqlite3.Connection, managed_device_id: int) -> None:
        self._conn = conn
        self._id = managed_device_id

    def replace(self, apps: list[PhoneApp]) -> None:
        """What the phone has now. Apps from its first report are its review.

        An empty report changes nothing: a phone always has apps, and
        clearing its list would make the next report count as the first,
        so apps installed since would join the review without an alert
        (internal #463)."""
        if not apps:
            return

        review = int(not self.reported())
        now = db.now_iso()
        packages = [app.package for app in apps]

        with db.transaction(self._conn):
            self._conn.execute(
                f"DELETE FROM managed_device_apps WHERE managed_device_id = ? "
                f"AND package NOT IN ({', '.join('?' for _ in packages)})",
                [self._id, *packages],
            )
            self._conn.executemany(
                "INSERT INTO managed_device_apps (managed_device_id, package, label, preloaded, pausable, "
                "first_seen_at, review) VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(managed_device_id, package) DO UPDATE SET label = excluded.label, "
                "preloaded = excluded.preloaded, pausable = excluded.pausable",
                [(self._id, app.package, app.label, int(app.preloaded), int(app.pausable), now, review)
                 for app in apps],
            )

    def reported(self) -> bool:
        return self._conn.execute(
            "SELECT 1 FROM managed_device_apps WHERE managed_device_id = ? LIMIT 1", (self._id,)
        ).fetchone() is not None

    def all(self) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT package, label, preloaded, pausable, first_seen_at, alerted_at, review "
            "FROM managed_device_apps WHERE managed_device_id = ? ORDER BY label COLLATE NOCASE",
            (self._id,),
        ).fetchall()

    def find(self, package: str) -> PhoneApp | None:
        row = self._conn.execute(
            "SELECT package, label, preloaded, pausable FROM managed_device_apps "
            "WHERE managed_device_id = ? AND package = ?",
            (self._id, package),
        ).fetchone()
        if row is None:
            return None

        return PhoneApp(row["package"], row["label"], bool(row["preloaded"]), bool(row["pausable"]))

    def to_alert(self, decisions: dict[str, str]) -> list[sqlite3.Row]:
        """New apps since the review that wait for a parent and haven't been told."""
        return [
            row for row in self.all()
            if row["pausable"] and not row["review"] and row["alerted_at"] is None and row["package"] not in decisions
        ]

    def alerted(self, packages: list[str]) -> None:
        now = db.now_iso()

        with db.transaction(self._conn):
            self._conn.executemany(
                "UPDATE managed_device_apps SET alerted_at = ? WHERE managed_device_id = ? AND package = ?",
                [(now, self._id, package) for package in packages],
            )


class AppRequestAlerts:
    """The parents' ntfy alert that a child's new app waits for them."""

    def __init__(self, sender_for: Callable[[sqlite3.Connection], NtfySender] | None = None,
                 dashboard_url: str | None = None) -> None:
        self._alerts = DeviceAlerts(EVENT_SOURCE, sender_for, dashboard_url)

    def send(self, conn: sqlite3.Connection, person: str, device_id: int, labels: list[str]) -> bool:
        """Whether the alert was delivered; a failure is a system event."""
        named = ", ".join(labels[:_ALERT_NAMES])
        more = len(labels) - _ALERT_NAMES
        apps = f"{named} and {more} more" if more > 0 else named
        message = f"OptiGate: {person} wants to use {apps}. Approve or turn it down on the device page."

        return self._alerts.send(conn, device_id, message, APPS_PART)


class AppApprovals:
    """Install approvals for one managed phone: what it must apply, what it
    reports, and a parent's decisions, all through the phone's person."""

    def __init__(self, conn: sqlite3.Connection, alerts: AppRequestAlerts | None = None) -> None:
        self._conn = conn
        self._alerts = alerts or AppRequestAlerts()

    def policy(self, device_id: int) -> dict:
        """What the phone applies: off for a phone without a person."""
        person = self._person(device_id)
        approvals = ApprovalList(self._conn, person["id"]) if person else None

        if approvals is None or not approvals.on():
            return {"on": False, "version": OFF_VERSION, "approved": [], "not_approved": []}

        decisions = approvals.decisions()
        return {
            "on": True,
            "version": approvals.version(),
            "approved": sorted(p for p, d in decisions.items() if d == APPROVED),
            "not_approved": sorted(p for p, d in decisions.items() if d == NOT_APPROVED),
        }

    def version(self, device_id: int) -> str:
        person = self._person(device_id)
        return ApprovalList(self._conn, person["id"]).version() if person else OFF_VERSION

    def report(self, managed_device_id: int, device_id: int, apps: list[PhoneApp]) -> None:
        """Keeps what the phone has, then tells the parents about new apps waiting for them."""
        phone_apps = PhoneApps(self._conn, managed_device_id)
        phone_apps.replace(apps)

        person = self._person(device_id)
        if person is None:
            return

        approvals = ApprovalList(self._conn, person["id"])
        if not approvals.on():
            return

        waiting = phone_apps.to_alert(approvals.decisions())
        if waiting and self._alerts.send(self._conn, person["display_name"], device_id, [r["label"] for r in waiting]):
            phone_apps.alerted([r["package"] for r in waiting])

    def view(self, device_id: int) -> dict | None:
        """The device page's list: this phone's apps against its person's list,
        then the person's decided apps this phone doesn't have (an uninstalled
        app a parent turned down must stay where it can be approved again)."""
        managed = self._managed_id(device_id)
        if managed is None:
            return None

        person = self._person(device_id)
        approvals = ApprovalList(self._conn, person["id"]) if person else None
        decisions = approvals.decisions() if approvals else {}

        apps = [
            {
                "package": row["package"],
                "label": row["label"],
                "preloaded": bool(row["preloaded"]),
                "pausable": bool(row["pausable"]),
                "decision": decisions.get(row["package"]),
                "review": bool(row["review"]),
                "first_seen_at": row["first_seen_at"],
                "on_phone": True,
            }
            for row in PhoneApps(self._conn, managed).all()
        ]

        on_phone = {app["package"] for app in apps}
        labels = approvals.labels() if approvals else {}
        apps += [
            {
                "package": package,
                "label": labels[package],
                "preloaded": False,
                "pausable": True,
                "decision": decision,
                "review": False,
                "first_seen_at": None,
                "on_phone": False,
            }
            for package, decision in sorted(decisions.items(), key=lambda item: labels[item[0]].casefold())
            if package not in on_phone
        ]

        return {
            "person": {"id": person["id"], "name": person["display_name"]} if person else None,
            "on": bool(approvals and approvals.on()),
            "apps": apps,
        }

    def decide(self, device_id: int, decisions: list[tuple[str, str]]) -> Notice:
        """`decisions`: (package, approved or not_approved) for apps this phone
        reported or the person's list already decides."""
        approvals = ApprovalList(self._conn, self._person_or_refuse(device_id)["id"])
        phone_apps = PhoneApps(self._conn, self._managed_or_refuse(device_id))

        chosen = []
        for package, decision in decisions:
            app = phone_apps.find(package) or approvals.find(package)
            if app is None:
                raise ServiceError("managed.apps.unknown_app", "That app isn't on this phone or the person's list.", field="decisions")
            if not app.pausable and decision == NOT_APPROVED:
                raise ServiceError("managed.apps.always_allowed",
                                   f"{app.label} is part of Android and is always allowed.",
                                   params={"app": app.label}, field="decisions")
            chosen.append((app, decision))

        approvals.decide(chosen)
        return Notice("managed.apps.decided", "Saved. The phone applies it within a few minutes while it is on.")

    def turn(self, device_id: int, on: bool) -> Notice:
        person = self._person_or_refuse(device_id)
        ApprovalList(self._conn, person["id"]).turn(on)

        if on:
            return Notice("managed.apps.on", "Install approvals are on. New apps wait for a parent.")

        return Notice("managed.apps.off", "Install approvals are off. Paused and hidden apps come back.")

    def _person(self, device_id: int) -> sqlite3.Row | None:
        return self._phone_person().of(device_id)

    def _person_or_refuse(self, device_id: int) -> sqlite3.Row:
        return self._phone_person().required(device_id)

    def _phone_person(self) -> PhonePerson:
        return PhonePerson(self._conn, "managed.apps.no_person",
                           "Assign this phone to a person first: approvals belong to a person.")

    def _managed_id(self, device_id: int) -> int | None:
        row = self._conn.execute("SELECT id FROM managed_devices WHERE device_id = ?", (device_id,)).fetchone()
        return row["id"] if row else None

    def _managed_or_refuse(self, device_id: int) -> int:
        managed = self._managed_id(device_id)
        if managed is None:
            raise ServiceError("managed.not_managed", "The OptiGate app doesn't manage this phone.", status=404)

        return managed

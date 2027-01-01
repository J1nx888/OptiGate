"""Settings -> General -> Updates (internal #749, the internal design notes): the
newest release, the version this box runs, and Upgrade now.

The dashboard never upgrades anything. It reads what the host's upgrade
service writes (mounted read-only at /upgrade) and asks for an upgrade by
dropping one file into the only host folder it may write (/upgrade-request).
The host service decides for itself whether to act."""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import db
from atomic_file import AtomicFile
from release_version import Version
from services.release_check import GitHubReleases, GitHubRepository, LatestRelease, ReleaseCheckError
from services.result import Notice, ServiceError
from services.timefmt import iso_utc, iso_utc_dt, parse_utc_ts

UPGRADE_DIR = Path(os.environ.get("OG_UPGRADE_DIR", "/upgrade"))
REQUEST_DIR = Path(os.environ.get("OG_UPGRADE_REQUEST_DIR", "/upgrade-request"))

ENABLED_SETTING = "update_check_enabled"
STATUS_SETTING = "update_check_status"

INSTALLED_FILE = "installed.json"
STATUS_FILE = "status.json"
GO_BACK_FILE = "go_back.json"
REQUEST_FILE = "request.json"

UPGRADE = "upgrade"
GO_BACK = "go_back"
PHASES = ("checking", "fetching", "verifying", "backing_up", "restoring", "installing", "done", "failed", "refused")
FINAL_PHASES = ("done", "failed", "refused")
# Only the dashboard's: a request written, not yet taken by the host's service.
QUEUED = "queued"

CHECK_EVERY = timedelta(hours=24)
# The host service refuses an older copy (upgrade/optigate_upgrade.py GO_BACK_DAYS).
GO_BACK_FOR = timedelta(days=7)
# A step that hasn't moved in this long belongs to a service that stopped (a restart mid-upgrade).
STUCK_AFTER = timedelta(hours=4)
LOG_TAIL_LINES = 40
_CONFLICT = 409
_BAD_GATEWAY = 502


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class HostUpgrade:
    """The files the host's upgrade service shares with the dashboard."""

    def __init__(self, upgrade_dir: Path | None = None, request_dir: Path | None = None) -> None:
        self._upgrade_dir = upgrade_dir or UPGRADE_DIR
        self._request_dir = request_dir or REQUEST_DIR

    def installed(self) -> dict | None:
        """{"version": "2.0.0" or None for a development checkout, "commit", "repository"};
        None when the upgrade service was never installed."""
        value = self._read(INSTALLED_FILE)
        if value is None:
            return None
        version = Version.parse(value.get("version"))
        return {
            "version": str(version) if version else None,
            "commit": str(value.get("commit") or "")[:40] or None,
            "repository": str(value.get("repository") or ""),
        }

    def job(self, now: datetime) -> dict | None:
        """The upgrade in progress or the last one."""
        value = self._read(STATUS_FILE)
        if value is None or value.get("phase") not in PHASES:
            return None
        phase = value["phase"]
        updated = parse_utc_ts(value.get("updated_at"))
        stuck = phase not in FINAL_PHASES and (updated is None or now - updated > STUCK_AFTER)
        tail = value.get("log_tail") if isinstance(value.get("log_tail"), list) else []
        return {
            "request_id": str(value.get("request_id") or ""),
            "action": value.get("action") if value.get("action") in (UPGRADE, GO_BACK) else UPGRADE,
            "from_version": self._version(value.get("from_version")),
            "to_version": self._version(value.get("to_version")),
            "phase": "failed" if stuck else phase,
            "detail": "The upgrade service stopped without finishing." if stuck else str(value.get("detail") or ""),
            "log_tail": [str(line) for line in tail[-LOG_TAIL_LINES:]],
            "started_at": iso_utc(value.get("started_at")),
            "updated_at": iso_utc(value.get("updated_at")),
        }

    def go_back(self, now: datetime | None = None) -> dict | None:
        """{"to_version", "from_version", "taken_at"} while going back is possible:
        the copy exists and is at most GO_BACK_FOR old."""
        value = self._read(GO_BACK_FILE)
        if value is None or Version.parse(value.get("to_version")) is None:
            return None
        taken = parse_utc_ts(value.get("taken_at"))
        if taken is None or (now or _utc_now()) - taken > GO_BACK_FOR:
            return None
        return {"to_version": value["to_version"], "from_version": self._version(value.get("from_version")),
                "taken_at": iso_utc_dt(taken)}

    def request_waiting(self) -> bool:
        return (self._request_dir / REQUEST_FILE).exists()

    def waiting_job(self) -> dict | None:
        """A request the host's service hasn't taken yet, shown as a job, so
        the card doesn't show the last upgrade's result meanwhile."""
        try:
            value = json.loads((self._request_dir / REQUEST_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(value, dict):
            return None
        return {
            "request_id": str(value.get("id") or ""),
            "action": value.get("action") if value.get("action") in (UPGRADE, GO_BACK) else UPGRADE,
            "from_version": None,
            "to_version": self._version(value.get("version")) or (self.go_back() or {}).get("to_version"),
            "phase": QUEUED,
            "detail": "",
            "log_tail": [],
            "started_at": value.get("requested_at"),
            "updated_at": value.get("requested_at"),
        }

    def can_ask(self) -> bool:
        return self._request_dir.is_dir() and os.access(self._request_dir, os.W_OK)

    def ask(self, action: str, version: str | None, by: str) -> str:
        request_id = secrets.token_hex(16)
        body = {"id": request_id, "action": action, "version": version, "by": by, "requested_at": db.now_iso()}
        AtomicFile(str(self._request_dir / REQUEST_FILE), 0o600).write_text(json.dumps(body))
        return request_id

    def _read(self, name: str) -> dict | None:
        try:
            value = json.loads((self._upgrade_dir / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return value if isinstance(value, dict) else None

    @staticmethod
    def _version(value: object) -> str | None:
        version = Version.parse(value)
        return str(version) if version else None


class CheckStatus:
    """The last check of GitHub, kept in a setting."""

    def __init__(self, checked_at: str | None, latest: LatestRelease | None, error: str) -> None:
        self.checked_at = checked_at
        self.latest = latest
        self.error = error

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> CheckStatus:
        try:
            value = json.loads(db.get_setting(conn, STATUS_SETTING) or "{}")
        except ValueError:
            value = {}
        if not isinstance(value, dict):
            value = {}
        return cls(value.get("checked_at"), LatestRelease.from_json(value.get("latest")), str(value.get("error") or ""))

    def save(self, conn: sqlite3.Connection) -> None:
        value = {
            "checked_at": self.checked_at,
            "latest": self.latest.to_json() if self.latest else None,
            "error": self.error,
        }
        db.set_setting(conn, STATUS_SETTING, json.dumps(value, sort_keys=True))


class UpdateCheck:
    """Policy: when to ask GitHub for the newest release, and recording the answer."""

    def __init__(self, host: HostUpgrade | None = None, releases: GitHubReleases | None = None,
                 clock: Callable[[], datetime] = _utc_now) -> None:
        self._host = host or HostUpgrade()
        self._releases = releases or GitHubReleases()
        self._clock = clock

    @staticmethod
    def enabled(conn: sqlite3.Connection) -> bool:
        return db.get_setting(conn, ENABLED_SETTING, "1") != "0"

    def run(self, conn: sqlite3.Connection, now_please: bool = False) -> None:
        """Checks when due, or at once; a failure is recorded on the card and raised."""
        installed = self._host.installed()
        if not self.enabled(conn) or installed is None or installed["version"] is None:
            return

        now = self._clock()
        status = CheckStatus.load(conn)
        if not now_please and not self._due(status, now):
            return

        status.checked_at = iso_utc_dt(now)
        repository = GitHubRepository.from_origin(installed["repository"])
        if repository is None:
            status.error = "this box's code doesn't come from GitHub, so it can't be checked"
            status.save(conn)
            raise ReleaseCheckError(status.error)

        try:
            status.latest = self._releases.latest(repository)
            status.error = ""
        except ReleaseCheckError as exc:
            status.error = str(exc)
            status.save(conn)
            raise
        status.save(conn)

    @staticmethod
    def _due(status: CheckStatus, now: datetime) -> bool:
        checked = parse_utc_ts(status.checked_at)
        return checked is None or now - checked >= CHECK_EVERY


class Updates:
    """The Updates card: what it shows, and what the admin asks for."""

    def __init__(self, conn: sqlite3.Connection, host: HostUpgrade | None = None,
                 check: UpdateCheck | None = None, clock: Callable[[], datetime] = _utc_now) -> None:
        self._conn = conn
        self._host = host or HostUpgrade()
        self._check = check or UpdateCheck(self._host, clock=clock)
        self._clock = clock

    def view(self) -> dict:
        installed = self._host.installed()
        status = CheckStatus.load(self._conn)
        job = self._host.waiting_job() or self._host.job(self._clock())
        latest = status.latest
        available = self._newer(installed, latest)
        busy = self._busy(job)
        return {
            "enabled": UpdateCheck.enabled(self._conn),
            "service_installed": installed is not None,
            "can_ask": self._host.can_ask(),
            "installed": installed,
            "latest": latest.to_json() if latest else None,
            "update_available": available,
            "checked_at": iso_utc(status.checked_at),
            "check_error": status.error or None,
            "job": job,
            "busy": busy,
            "go_back": None if busy else self._host.go_back(self._clock()),
        }

    def available_version(self) -> str | None:
        """For every page's banner: the newer release, while nothing runs."""
        installed = self._host.installed()
        latest = CheckStatus.load(self._conn).latest
        if not UpdateCheck.enabled(self._conn) or not self._newer(installed, latest):
            return None
        if self._busy(self._host.job(self._clock())):
            return None
        return latest.version

    def set_enabled(self, enabled: bool) -> Notice:
        db.set_setting(self._conn, ENABLED_SETTING, "1" if enabled else "0")
        if enabled:
            return Notice("updates.check_on", "OptiGate checks GitHub for a new version once a day.")
        return Notice("updates.check_off", "OptiGate no longer checks for new versions.")

    def check_now(self) -> Notice:
        self._require_release()
        if not UpdateCheck.enabled(self._conn):
            raise ServiceError("updates.check_is_off", "Checking for new versions is turned off.", status=_CONFLICT)
        try:
            self._check.run(self._conn, now_please=True)
        except ReleaseCheckError as exc:
            raise ServiceError("updates.check_failed", f"The check failed: {exc}", params={"error": str(exc)},
                               status=_BAD_GATEWAY) from None
        latest = CheckStatus.load(self._conn).latest
        if self._newer(self._host.installed(), latest):
            return Notice("updates.found", f"OptiGate {latest.version} is available.", {"version": latest.version})
        return Notice("updates.up_to_date", "This box runs the newest version.")

    def request_upgrade(self, by: str) -> Notice:
        installed = self._require_release()
        latest = CheckStatus.load(self._conn).latest
        if not self._newer(installed, latest):
            raise ServiceError("updates.none", "There is no newer version to install.", status=_CONFLICT)
        self._require_idle()
        self._host.ask(UPGRADE, latest.version, by)
        return Notice("updates.upgrade_requested", f"Upgrading to OptiGate {latest.version}.",
                      {"version": latest.version})

    def request_go_back(self, by: str) -> Notice:
        self._require_release()
        self._require_idle()
        back = self._host.go_back(self._clock())
        if back is None:
            raise ServiceError("updates.no_go_back", "There is no earlier version to go back to.", status=_CONFLICT)
        self._host.ask(GO_BACK, None, by)
        return Notice("updates.go_back_requested", f"Going back to OptiGate {back['to_version']}.",
                      {"version": back["to_version"]})

    def _require_release(self) -> dict:
        installed = self._host.installed()
        if installed is None:
            raise ServiceError("updates.not_installed",
                               "The upgrade service isn't installed on this box: run sudo ./setup.sh once.",
                               status=_CONFLICT)
        if installed["version"] is None:
            raise ServiceError("updates.development",
                               "This box runs a development checkout, not a release, so it's upgraded by hand.",
                               status=_CONFLICT)
        return installed

    def _require_idle(self) -> None:
        if self._busy(self._host.job(self._clock())):
            raise ServiceError("updates.busy", "An upgrade is already running.", status=_CONFLICT)
        if not self._host.can_ask():
            raise ServiceError("updates.cant_ask",
                               "The dashboard can't reach the upgrade service: run sudo ./setup.sh once.",
                               status=_CONFLICT)

    def _busy(self, job: dict | None) -> bool:
        return self._host.request_waiting() or (job is not None and job["phase"] not in FINAL_PHASES)

    @staticmethod
    def _newer(installed: dict | None, latest: LatestRelease | None) -> bool:
        if installed is None or latest is None:
            return False
        current = Version.parse(installed["version"])
        return current is not None and Version.parse(latest.version) > current

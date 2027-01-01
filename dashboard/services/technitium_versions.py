"""Settings -> Network -> DNS server version (docs/server/technitium.md,
"Technitium versions"): the Technitium releases OptiGate can run, what runs
now, and the switch the admin asks for. The controller does every step
(controller/technitium_versions.py) and mirrors its progress into settings
(common/dns_versions.py); the dashboard never mounts the versions volume."""
from __future__ import annotations

import sqlite3

import db
import dns_versions
from dns_versions import BUNDLED, Version, VersionRequest, VersionStatus
from services import health
from services.result import Notice, ServiceError
from services.timefmt import iso_utc

_TRUSTS = ("known", "recorded", "first_use", "tags")
_SOURCES = ("archive", "source")
_TAG_MOVED = "tag_moved"
_CONFLICT = 409


class VersionRow:
    """One catalog release as the card lists it, with its build when there is one."""

    def __init__(self, entry: dict, bundled: str | None, running: dict | None, build: dict) -> None:
        if Version.parse(entry.get("version")) is None:
            raise ValueError(f"not a release version: {entry.get('version')!r}")
        self._entry = entry
        self._bundled = bundled
        self._running = running
        self._build = build

    def is_running(self) -> bool:
        version = self._entry["version"]
        if self._running is None:
            return False
        if self._running["version"] == BUNDLED:
            return version == self._bundled
        return self._running["version"] == version

    def to_json(self) -> dict:
        version = self._entry["version"]
        build = self._build
        return {
            "version": version,
            "bundled": version == self._bundled,
            "running": self.is_running(),
            "known": self._entry.get("known") is True,
            "problem": _TAG_MOVED if self._entry.get("problem") == _TAG_MOVED else None,
            "built": bool(build),
            "trust": build.get("trust") if build.get("trust") in _TRUSTS else None,
            "source": build.get("source") if build.get("source") in _SOURCES else None,
            "built_at": iso_utc(build.get("built_at")),
        }


class TechnitiumVersions:
    """The DNS server version card: what it shows, and the switch and the check the admin asks for."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def view(self) -> dict:
        """GET /dns/versions, built from explicit keys (the API contract)."""
        status = VersionStatus.load(self._conn)
        request = VersionRequest.load(self._conn)
        catalog = dns_versions.CATALOG.load(self._conn)
        catalog = catalog if isinstance(catalog, dict) else {}
        running = status.running()
        if Version.parse(catalog.get("bundled")):
            bundled = catalog.get("bundled")
        else:
            bundled = (running or {}).get("bundled_version")
        builds = {build["version"]: build for build in status.builds()}
        rows = [
            VersionRow(entry, bundled, running, builds.get(entry["version"]) or {}).to_json()
            for entry in catalog.get("versions", [])
            if isinstance(entry, dict) and Version.parse(entry.get("version")) is not None
        ]
        return {
            "bundled_version": bundled,
            "running": running,
            "selected": status.selected(),
            "previous": status.previous(),
            "versions": rows,
            "checked_at": iso_utc(db.get_setting(self._conn, dns_versions.CHECKED_AT_SETTING)),
            "check_error": db.get_setting(self._conn, dns_versions.CHECK_ERROR_SETTING) or None,
            "check_requested_at": iso_utc(db.get_setting(self._conn, dns_versions.CHECK_REQUESTED_SETTING)),
            "job": self._job(status, request),
            "busy": status.busy(request),
            "last_switch": status.last_switch(),
            "controller_up": health.interception_controller_is_up(self._conn),
        }

    def request_switch(self, version: str, from_source: bool = False, by: str = "admin") -> Notice:
        """Asks the controller to run `version` (BUNDLED, or X.Y.Z from the list)
        instead of what runs now. Refused while another switch runs; a request the
        controller hasn't taken yet (it may be stopped) is replaced. `from_source`
        builds it from the GitHub release tags instead of the download; the bundled
        version is never built, so it ignores the flag."""
        version = (version or "").strip()
        if version != BUNDLED and Version.parse(version) is None:
            raise ServiceError("dns_versions.bad_version", "Choose a version from the list.", field="version")

        with db.transaction(self._conn):
            view = self.view()
            if VersionStatus.load(self._conn).running_job():
                raise ServiceError("dns_versions.busy", "A version switch is already running; wait for it to finish.",
                                   status=_CONFLICT)
            row = next((row for row in view["versions"] if row["version"] == version), None)
            if version != BUNDLED and row is None:
                raise ServiceError("dns_versions.unknown", f"Technitium {version} isn't in the list of releases.",
                                   params={"version": version}, field="version")
            if row is not None and row["problem"] == _TAG_MOVED:
                raise ServiceError("dns_versions.tag_moved",
                                   f"Technitium {version}'s release tags no longer point at the commits OptiGate "
                                   "knows, so it can't be used.", params={"version": version}, field="version")
            label = (view["bundled_version"] or "") if version == BUNDLED else version
            if version == (view["running"] or {}).get("version"):
                raise ServiceError("dns_versions.already_running", f"Technitium {label} is already running.",
                                   params={"version": label}, status=_CONFLICT)
            VersionRequest.new(version, by, from_source=from_source and version != BUNDLED).save(self._conn)

        if version == BUNDLED:
            return Notice("dns_versions.requested_bundled",
                          f"Switching to the Technitium version bundled with OptiGate ({label}).",
                          {"version": label}, followup=self._followup())
        return Notice("dns_versions.requested", f"Switching to Technitium {version}.", {"version": version},
                      followup=self._followup())

    def request_check(self) -> Notice:
        """Asks the controller to read Technitium's releases from GitHub now."""
        db.set_setting(self._conn, dns_versions.CHECK_REQUESTED_SETTING, db.now_iso())
        followup = None if health.interception_controller_is_up(self._conn) else self._followup()
        return Notice("dns_versions.check_requested", "Checking GitHub for Technitium releases.", followup=followup)

    def _followup(self) -> Notice:
        """Whether the controller, which does the work, is running."""
        if health.interception_controller_is_up(self._conn):
            return Notice("dns_versions.applies",
                          " The controller starts within a few seconds; DNS stops for a few seconds during the switch.")
        return Notice("dns_versions.controller_off",
                      " Nothing happens until interception is started (docker compose --profile interception up -d).",
                      level="warning")

    @staticmethod
    def _job(status: VersionStatus, request: VersionRequest | None) -> dict | None:
        """The job in progress or the last one; a request the controller hasn't
        taken yet shows as queued."""
        if request is not None and request.id != status.taken_request_id():
            return {"version": request.version, "target": request.version, "phase": "queued",
                    "detail": "Waiting for the controller.", "log_tail": [], "by": request.by, "reason": "request",
                    "started_at": iso_utc(request.requested_at), "updated_at": iso_utc(request.requested_at)}
        job = status.job()
        if job is None:
            return None
        return dict(job, started_at=iso_utc(job["started_at"]), updated_at=iso_utc(job["updated_at"]))

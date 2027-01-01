#!/usr/bin/env python3
"""Technitium versions (docs/server/technitium.md, "Technitium versions"):
the settings the dashboard and the controller share about which Technitium
release runs, the release number, the switch request the dashboard writes,
and a reader for what the controller mirrors from the versions volume, which
the dashboard never mounts. Stdlib only: common/ is also copied into the
proxy image (Python 3.11)."""
from __future__ import annotations

import json
import re
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import db
from release_version import Version

# The releases OptiGate offers (controller/technitium_versions.VersionCatalog).
CATALOG_SETTING = "technitium_versions"
CHECKED_AT_SETTING = "technitium_versions_checked_at"
CHECK_ERROR_SETTING = "technitium_versions_error"
# The dashboard's "Check for versions" (a timestamp).
CHECK_REQUESTED_SETTING = "technitium_versions_check_requested_at"
# The dashboard's switch request (VersionRequest).
REQUESTED_SETTING = "technitium_version_requested"
# What the controller sees on the versions volume, and its job's progress.
STATUS_SETTING = "technitium_version_status"
# Archive checksums recorded at a release's first download.
HASHES_SETTING = "technitium_version_hashes"

# The selection that runs the image's own Technitium.
BUNDLED = "bundled"
# A switch job's last phases.
FINAL_PHASES = ("done", "failed", "rolled_back")
# What technitium/entrypoint.sh writes into state/switch.json.
SWITCH_STATES = ("switching", "running", "rolled_back", "failed", "needs_build")

_REQUEST_ID = re.compile(r"[0-9a-f]{32}")
SHA256 = re.compile(r"[0-9a-f]{64}")
LOG_LINES = 40
# How long Health shows the last switch.
LAST_SWITCH_SHOWN = timedelta(hours=24)


class JsonSetting:
    """One setting that holds a JSON object or list, written only when it changes."""

    def __init__(self, key: str) -> None:
        if not key:
            raise ValueError("JsonSetting needs a key")
        self._key = key

    def load(self, conn: sqlite3.Connection) -> dict | list | None:
        """None when it is unset, isn't JSON, or isn't an object or a list."""
        try:
            value = json.loads(db.get_setting(conn, self._key) or "null")
        except ValueError:
            return None
        return value if isinstance(value, (dict, list)) else None

    def save(self, conn: sqlite3.Connection, value: dict | list) -> None:
        db.set_setting(conn, self._key, json.dumps(value, sort_keys=True))


CATALOG = JsonSetting(CATALOG_SETTING)
STATUS = JsonSetting(STATUS_SETTING)
HASHES = JsonSetting(HASHES_SETTING)
REQUESTED = JsonSetting(REQUESTED_SETTING)


@dataclass(frozen=True)
class VersionRequest:
    """The switch the dashboard asked for: `version` is BUNDLED or X.Y.Z, `by`
    who asked ("admin"). `from_source` asks for a build from the GitHub
    release tags instead of the download (never for BUNDLED)."""

    id: str
    version: str
    requested_at: str
    by: str
    from_source: bool = False

    def __post_init__(self) -> None:
        if not _REQUEST_ID.fullmatch(self.id):
            raise ValueError(f"{self.id!r} isn't a request id")
        if self.version != BUNDLED and Version.parse(self.version) is None:
            raise ValueError(f"{self.version!r} isn't a Technitium version")
        if not isinstance(self.from_source, bool):
            raise ValueError("from_source must be true or false")
        if self.from_source and self.version == BUNDLED:
            raise ValueError("the bundled version is never built")

    @staticmethod
    def new_id() -> str:
        return secrets.token_hex(16)

    @classmethod
    def new(cls, version: str, by: str, from_source: bool = False) -> VersionRequest:
        return cls(cls.new_id(), version, db.now_iso(), by, from_source)

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> VersionRequest | None:
        """None when there is none, or it is malformed."""
        value = REQUESTED.load(conn)
        if not isinstance(value, dict):
            return None
        try:
            return cls(str(value.get("id")), str(value.get("version")), str(value.get("requested_at") or ""),
                       str(value.get("by") or ""), value.get("from_source", False))
        except ValueError:
            return None

    def save(self, conn: sqlite3.Connection) -> None:
        REQUESTED.save(conn, {"id": self.id, "version": self.version, "from_source": self.from_source,
                              "requested_at": self.requested_at, "by": self.by})


class VersionStatus:
    """What the controller last mirrored (STATUS_SETTING). A part that isn't
    the shape it should be reads as absent."""

    def __init__(self, value: object) -> None:
        self._value = value if isinstance(value, dict) else {}

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> VersionStatus:
        return cls(STATUS.load(conn))

    def running(self) -> dict | None:
        """What Technitium's container runs: `version` is BUNDLED or X.Y.Z, and
        `number` the release that is."""
        running = self._value.get("running")
        if not isinstance(running, dict):
            return None
        token = running.get("version")
        bundled = running.get("bundled_version") if Version.parse(running.get("bundled_version")) else None
        if token == BUNDLED:
            number = bundled
        elif Version.parse(token) is not None:
            number = token
        else:
            return None
        return {"version": token, "number": number, "bundled_version": bundled,
                "started_at": self._text(running.get("started_at"))}

    def selected(self) -> str | None:
        return self._token(self._value.get("selected"))

    def previous(self) -> str | None:
        return self._token(self._value.get("previous"))

    def last_switch(self) -> dict | None:
        switch = self._value.get("last_switch")
        if not isinstance(switch, dict) or switch.get("state") not in SWITCH_STATES:
            return None
        return {"version": self._text(switch.get("version")), "state": switch["state"],
                "detail": self._text(switch.get("detail")) or "", "at": self._text(switch.get("updated_at"))}

    def job(self) -> dict | None:
        job = self._value.get("job")
        if not isinstance(job, dict) or not isinstance(job.get("phase"), str):
            return None
        tail = job.get("log_tail")
        return {
            "version": self._text(job.get("version")),
            "target": self._text(job.get("target")),
            "phase": job["phase"],
            "detail": self._text(job.get("detail")) or "",
            "log_tail": [line for line in tail if isinstance(line, str)][-LOG_LINES:] if isinstance(tail, list) else [],
            "by": self._text(job.get("by")),
            "reason": self._text(job.get("reason")),
            "started_at": self._text(job.get("started_at")),
            "updated_at": self._text(job.get("updated_at")),
        }

    def builds(self) -> list[dict]:
        builds = self._value.get("builds")
        if not isinstance(builds, list):
            return []
        return [build for build in builds if isinstance(build, dict) and Version.parse(build.get("version"))]

    def taken_request_id(self) -> str | None:
        return self._text(self._value.get("taken_request_id"))

    def busy(self, request: VersionRequest | None) -> bool:
        """A job that hasn't finished, or a request the controller hasn't taken yet."""
        return self.queued(request) or self.running_job()

    def queued(self, request: VersionRequest | None) -> bool:
        """A request the controller hasn't taken yet."""
        return request is not None and request.id != self.taken_request_id()

    def running_job(self) -> bool:
        """A job the controller took and hasn't finished."""
        job = self.job()
        return job is not None and job["phase"] not in FINAL_PHASES

    def health_json(self, now: datetime | None = None) -> dict | None:
        """Health -> DNS server's version line: the release that runs, and the
        last switch while it is less than LAST_SWITCH_SHOWN old."""
        running = self.running()
        if running is None:
            return None
        last = self.last_switch()
        if last is not None and not self._recent(last["at"], now or datetime.now(timezone.utc)):
            last = None
        return {"version": running["number"], "bundled": running["version"] == BUNDLED,
                "bundled_version": running["bundled_version"], "last_switch": last}

    @staticmethod
    def _recent(at: str | None, now: datetime) -> bool:
        try:
            when = datetime.strptime(at or "", "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except ValueError:
            return False
        return now - when <= LAST_SWITCH_SHOWN

    @staticmethod
    def _text(value: object) -> str | None:
        return value if isinstance(value, str) and value else None

    @staticmethod
    def _token(value: object) -> str | None:
        return value if value == BUNDLED or Version.parse(value) is not None else None

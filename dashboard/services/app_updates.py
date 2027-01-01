"""How the OptiGate app's updates go on managed phones (internal #599). A phone
used to refuse an update silently. Now its check-in says which and why,
and how large an update it can take; Events keeps each new refusal, each
version a phone changes to, and each upload. The updates themselves:
services/managed_app.py.
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import asdict, dataclass

import system_events
from services.device_label import DeviceLabel

EVENT_SOURCE = "managed-app"

# The app's words for why (android: UpdateRefused.Reason), as Events says them.
REASONS = {
    "too_large": "it is larger than the app on the phone accepts",
    "no_room": "it hasn't enough free storage",
    "changed": "what it downloaded isn't the file the box offered",
    "unreadable": "the file can't be read",
    "other_app": "the file is another app",
    "other_version": "the file isn't the version the box offered",
    "other_key": "it is signed with another key",
    "not_downloaded": "the download failed, and it tries again within a day",
    "not_installed": "Android refused to install it",
}

_VERSION = re.compile(r"[0-9A-Za-z.+-]{1,32}")
_REASON = re.compile(r"[a-z_]{1,32}")


@dataclass(frozen=True)
class RefusedUpdate:
    """The update a phone couldn't take, as it reports it. A reason this
    box doesn't know is kept: a newer app must still be able to check in."""

    version: str
    reason: str

    def __post_init__(self) -> None:
        if not _VERSION.fullmatch(self.version):
            raise ValueError("update_refused_version is a short version")
        if not _REASON.fullmatch(self.reason):
            raise ValueError("update_refused_reason is a short lowercase word")

    @classmethod
    def in_report(cls, heartbeat: str | None) -> RefusedUpdate | None:
        """The one in a phone's kept check-in (managed_devices.heartbeat), if any."""
        report = json.loads(heartbeat) if heartbeat else {}
        version, reason = report.get("update_refused_version"), report.get("update_refused_reason")

        return cls(version, reason) if version and reason else None

    def why(self) -> str:
        return REASONS.get(self.reason, self.reason)


class AppUpdateEvents:
    """Events entries about the app: who put which version on the box, and how it went on each phone."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def uploaded(self, viewer: str, version: str) -> None:
        self._log("info", f"{viewer} put version {version} of the OptiGate app on the box. Managed phones install it.")

    def removed(self, viewer: str, version: str) -> None:
        self._log("info", f"{viewer} removed version {version} of the OptiGate app from the box.")

    def now_runs(self, device_id: int, version: str, before: str) -> None:
        if version != before:
            self._log("info", f"{self._label(device_id)} now runs version {version} of the OptiGate app "
                              f"(it had {before}).")

    def refused(self, device_id: int, now: RefusedUpdate | None, before: RefusedUpdate | None) -> None:
        if now is not None and now != before:
            self._log("error", f"{self._label(device_id)} couldn't install version {now.version} of the OptiGate "
                               f"app: {now.why()}.")

    def _log(self, severity: str, message: str) -> None:
        system_events.log_event(self._conn, EVENT_SOURCE, severity, message)

    def _label(self, device_id: int) -> str:
        return DeviceLabel(self._conn).of(device_id)


class AppPhones:
    """Every managed phone, for the page that uploads the app."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def rows(self) -> list[dict]:
        """[{device_id, label, app_version, max_bytes, refused}]; max_bytes is
        the largest update it says it can take, None from an app before it."""
        phones = self._conn.execute("SELECT device_id, app_version, heartbeat FROM managed_devices").fetchall()

        return sorted((self._row(phone) for phone in phones), key=lambda row: row["label"].casefold())

    def _row(self, phone: sqlite3.Row) -> dict:
        report = json.loads(phone["heartbeat"]) if phone["heartbeat"] else {}
        refused = RefusedUpdate.in_report(phone["heartbeat"])

        return {
            "device_id": phone["device_id"],
            "label": DeviceLabel(self._conn).of(phone["device_id"]),
            "app_version": phone["app_version"],
            "max_bytes": report.get("update_max_bytes"),
            "refused": None if refused is None else asdict(refused),
        }

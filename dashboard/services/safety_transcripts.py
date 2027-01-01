"""Transcripts of the flagged videos the box holds (internal #534 step 4d,
the internal design notes 7.3). The safety-worker container does the
work with no network; this side decides when, hands it one video at a
time, and keeps what comes back.

- **When:** a job starts at quiet hours (midnight to 6 AM, household time)
  or while the box is idle, and waits, its processes stopped, while the box
  is hot, short of memory, or Technitium's trouble alert is up.
- **How:** the video's own key, unwrapped, goes in a job on a tmpfs the two
  share (JobFolder below); the worker decrypts the sealed parts in
  memory and answers with timestamped lines and what each was flagged
  for. The job, key included, is deleted as soon as it's answered. A job
  lost with the folder (the box restarted) is tried again, counted.
- **What's kept:** the lines sealed beside the video under its key, gone
  with it; on the alert, only the categories (services/safety_findings.py
  heard). A video is tried three times at most.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import db
import device_performance
import technitium_alert
from services.result import ServiceError
from services.safety_categories import OF_WORDS
from services.safety_media import PART_BYTES, SafetyMedia
from services.safety_vault import SafetyVault

JOBS = Path(os.environ.get("SAFETY_JOBS_DIR", "/safety-jobs"))

WAITING = "waiting"
WORKING = "working"
DONE = "done"
NONE = "none"
FAILED = "failed"
STATES = (WAITING, WORKING, DONE, NONE, FAILED)

MAX_TRIES = 3
MAX_SEGMENTS = 20_000
MAX_LINE = 512


class SharedFiles:
    """JSON files shared with the worker, each written whole under another name and then renamed."""

    _PARTIAL = ".partial"
    _OWNER_ONLY = 0o600

    def read(self, path: Path) -> dict | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def write(self, path: Path, data: dict) -> None:
        partial = path.with_name(path.name + self._PARTIAL)
        partial.unlink(missing_ok=True)
        handle = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), self._OWNER_ONLY)
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(data, out)
        os.replace(partial, path)


class JobFolder:
    """The dashboard's side of the folder it shares with the worker (safety-worker/safety_worker/jobs.py)."""

    JOB = "job.json"
    RESULT = "result.json"
    HEARTBEAT = "heartbeat"
    PAUSE = "pause"
    # The worker beats at least every few seconds while it runs.
    WORKER_GONE_AFTER_SECONDS = 120

    def __init__(self, folder: Path | None = None, files: SharedFiles | None = None) -> None:
        self._folder = folder or JOBS
        self._files = files or SharedFiles()

    def available(self) -> bool:
        return self._folder.is_dir()

    def worker_alive(self, now: float | None = None) -> bool:
        try:
            beat = int((self._folder / self.HEARTBEAT).read_text(encoding="ascii"))
        except (OSError, ValueError):
            return False
        return (time.time() if now is None else now) - beat <= self.WORKER_GONE_AFTER_SECONDS

    def current(self) -> dict | None:
        """The job left, without its key; None if there's none."""
        data = self._read(self.JOB)
        if data is None:
            return None
        return {"id": data.get("id"), "token": data.get("token")}

    def result(self) -> dict | None:
        return self._read(self.RESULT)

    def leave(self, alert_id: int, token: str, parts: int, size: int, key: str) -> None:
        self._write(self.JOB, {"id": alert_id, "token": token, "parts": parts, "part_bytes": PART_BYTES,
                               "size": size, "key": key})

    def drop_result(self) -> None:
        """An answer to a job that isn't the one waiting: the waiting job stays."""
        (self._folder / self.RESULT).unlink(missing_ok=True)

    def clear(self) -> None:
        """The job and its answer go, the key with them; the worker isn't paused for the next."""
        for name in (self.JOB, self.RESULT, self.PAUSE):
            (self._folder / name).unlink(missing_ok=True)

    def cancel(self, token: str) -> None:
        """The video was deleted: its job goes, and the worker stops."""
        current = self.current()
        if current is not None and current["token"] == token:
            self.clear()

    def pause(self, paused: bool) -> None:
        path = self._folder / self.PAUSE
        if paused:
            path.touch(exist_ok=True)
        else:
            path.unlink(missing_ok=True)

    def _read(self, name: str) -> dict | None:
        return self._files.read(self._folder / name)

    def _write(self, name: str, data: dict) -> None:
        self._files.write(self._folder / name, data)


class TranscriptGate:
    """Whether the worker may start a job now, and whether a running one must wait."""

    QUIET_FROM_HOUR = 0
    QUIET_UNTIL_HOUR = 6
    IDLE_BELOW_PERCENT = 25.0
    _UNREADABLE = ("stale", "not_installed")
    _ALARMS = ("temp:", "mem")

    def __init__(self, conn: sqlite3.Connection, device: Callable[[], dict] | None = None,
                 now: Callable[[], datetime] | None = None) -> None:
        self._conn = conn
        self._device = device or device_performance.status
        self._now = now or (lambda: datetime.now(timezone.utc))

    def alarm(self) -> bool:
        """Hot, short of memory, health unknown, or DNS in trouble: the box comes first."""
        device = self._device()
        if device["state"] in self._UNREADABLE:
            return True
        if any(warning["key"].startswith(self._ALARMS) for warning in device["warnings"]):
            return True
        return technitium_alert.Alert.stored(self._conn) is not None

    def may_start(self) -> bool:
        return not self.alarm() and (self._quiet() or self._idle())

    def _quiet(self) -> bool:
        return self.QUIET_FROM_HOUR <= self._now().astimezone(self._zone()).hour < self.QUIET_UNTIL_HOUR

    def _idle(self) -> bool:
        report = self._device()["report"]
        if report is None:
            return True
        busy = (report.get("cpu") or {}).get("busy")
        return busy is not None and busy < self.IDLE_BELOW_PERCENT

    def _zone(self) -> ZoneInfo:
        try:
            return ZoneInfo(db.get_setting(self._conn, "household_time_zone", "UTC") or "UTC")
        except (ZoneInfoNotFoundError, ValueError):
            return ZoneInfo("UTC")


class Transcripts:

    def __init__(self, conn: sqlite3.Connection, vault: SafetyVault | None = None, folder: JobFolder | None = None,
                 gate: TranscriptGate | None = None, heard: Callable[[int, set[str]], None] | None = None) -> None:
        self._conn = conn
        self._vault = vault or SafetyVault()
        self._folder = folder or JobFolder()
        self._gate = gate or TranscriptGate(conn)
        self._heard = heard or self._findings_heard

    def step(self) -> None:
        """One round (dashboard/safety_transcriber.py): take an answer, pause or go on, or leave the next job."""
        if not self._folder.available():
            return
        result = self._folder.result()
        if result is not None:
            self._collect(result)
        current = self._folder.current()
        if current is not None:
            if not self._folder.worker_alive():
                self._lost(current)
            else:
                self._folder.pause(self._gate.alarm())
            return
        self._recover_working()
        if self._folder.worker_alive() and self._gate.may_start():
            self._leave_next()

    def state(self, alert_id: int) -> str | None:
        """For the alert's page; None for anything but a stored video."""
        row = self._conn.execute(
            "SELECT s.transcript, a.record FROM managed_safety_media s JOIN managed_safety_alerts a "
            "ON a.id = s.alert_id WHERE s.alert_id = ? AND s.token IS NOT NULL AND s.stored_at IS NOT NULL",
            (alert_id,),
        ).fetchone()
        if row is None or not self._is_video(row["record"]):
            return None
        return row["transcript"] or WAITING

    def view(self, device_id: int, alert_id: int, viewer: str) -> dict:
        """The lines and what each was flagged for; Events says who looks, at most every 30 minutes."""
        media = SafetyMedia(self._conn)
        row = media.shown_video(device_id, alert_id)
        state = row["transcript"] or WAITING
        if state != DONE:
            return {"state": state, "segments": []}
        media.log_look(device_id, alert_id, viewer, "transcript")
        sealed = self._vault.open_named(row["token"], SafetyVault.TRANSCRIPT)
        if sealed is None:
            raise ServiceError("managed.safety.no_transcript", "The box has no transcript for that video.", status=404)
        return {"state": DONE, "segments": json.loads(sealed)["segments"]}

    def _leave_next(self) -> None:
        for row in self._conn.execute(
            "SELECT s.alert_id, s.token, s.size_bytes, s.transcript_tries, a.record FROM managed_safety_media s "
            "JOIN managed_safety_alerts a ON a.id = s.alert_id WHERE s.token IS NOT NULL AND s.stored_at IS NOT NULL "
            "AND s.transcript IS NULL ORDER BY s.stored_at, s.alert_id",
        ).fetchall():
            if not self._is_video(row["record"]):
                continue
            if row["transcript_tries"] >= MAX_TRIES:
                self._set(row["alert_id"], FAILED)
                continue
            try:
                key = self._vault.key(row["token"])
            except ServiceError:
                self._count_try(row["alert_id"], row["transcript_tries"])
                continue
            with db.transaction(self._conn):
                self._conn.execute(
                    "UPDATE managed_safety_media SET transcript = ?, transcript_tries = transcript_tries + 1 "
                    "WHERE alert_id = ?", (WORKING, row["alert_id"]),
                )
            self._folder.leave(row["alert_id"], row["token"], -(-row["size_bytes"] // PART_BYTES), row["size_bytes"], key)
            return

    def _collect(self, result: dict) -> None:
        """A refused job counts a try; an answer for an earlier job, taken away meanwhile, is dropped and the
        waiting job left alone."""
        current = self._folder.current()
        if current is not None and result.get("id") is not None and result.get("id") != current["id"]:
            self._folder.drop_result()
            return
        self._folder.clear()
        if current is None:
            return
        alert_id = current["id"]
        row = self._conn.execute(
            "SELECT token, transcript_tries FROM managed_safety_media WHERE alert_id = ?", (alert_id,),
        ).fetchone()
        if row is None or row["token"] != current["token"]:
            return
        if result.get("id") is None:
            self._retry_or_fail(alert_id, row["transcript_tries"])
            return
        error = result.get("error")
        if error == "no_sound":
            self._set(alert_id, NONE)
            return
        segments = self._segments(result.get("segments")) if error is None else None
        if segments is None:
            self._retry_or_fail(alert_id, row["transcript_tries"])
            return
        self._vault.seal_named(row["token"], SafetyVault.TRANSCRIPT, json.dumps({"segments": segments}).encode("utf-8"))
        self._set(alert_id, DONE)
        heard = {category for segment in segments for category in segment["categories"]}
        if heard:
            self._heard(alert_id, heard)

    def _lost(self, current: dict) -> None:
        """The worker stopped while it had the job: it's tried again later, counted."""
        self._folder.clear()
        row = self._conn.execute(
            "SELECT transcript_tries FROM managed_safety_media WHERE alert_id = ? AND token = ?",
            (current["id"], current["token"]),
        ).fetchone()
        if row is not None:
            self._retry_or_fail(current["id"], row["transcript_tries"])

    def _recover_working(self) -> None:
        """A stored video marked working with no job left: the folder was lost (the box restarted), or the job
        couldn't be written."""
        for row in self._conn.execute(
            "SELECT alert_id, transcript_tries FROM managed_safety_media "
            "WHERE transcript = ? AND token IS NOT NULL AND stored_at IS NOT NULL", (WORKING,),
        ).fetchall():
            self._retry_or_fail(row["alert_id"], row["transcript_tries"])

    def _count_try(self, alert_id: int, tries: int) -> None:
        """Its key wouldn't open: a try, so one broken video ends failed instead of holding up the rest."""
        with db.transaction(self._conn):
            self._conn.execute("UPDATE managed_safety_media SET transcript_tries = ? WHERE alert_id = ?",
                               (tries + 1, alert_id))
        self._retry_or_fail(alert_id, tries + 1)

    def _retry_or_fail(self, alert_id: int, tries: int) -> None:
        self._set(alert_id, FAILED if tries >= MAX_TRIES else None)

    def _set(self, alert_id: int, state: str | None) -> None:
        with db.transaction(self._conn):
            self._conn.execute("UPDATE managed_safety_media SET transcript = ? WHERE alert_id = ?", (state, alert_id))

    @staticmethod
    def _segments(value: object) -> list[dict] | None:
        """Only lines as the worker writes them: times, text and known categories."""
        if not isinstance(value, list) or len(value) > MAX_SEGMENTS:
            return None
        segments = []
        for item in value:
            if not isinstance(item, dict):
                return None
            start, end, text, categories = (item.get(name) for name in ("start_ms", "end_ms", "text", "categories"))
            if (not all(isinstance(number, int) and not isinstance(number, bool) and number >= 0 for number in (start, end))
                    or not isinstance(text, str) or len(text) > MAX_LINE or not isinstance(categories, list)
                    or not all(category in OF_WORDS for category in categories)):
                return None
            segments.append({"start_ms": start, "end_ms": end, "text": text, "categories": sorted(set(categories))})
        return segments

    @staticmethod
    def _is_video(record: str) -> bool:
        parsed = json.loads(record)
        return parsed.get("video") is True and parsed.get("frame_only") is not True

    def _findings_heard(self, alert_id: int, categories: set[str]) -> None:
        from services.safety_findings import SafetyFindings

        SafetyFindings(self._conn).heard(alert_id, categories)

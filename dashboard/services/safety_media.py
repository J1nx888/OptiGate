"""The photos a managed phone sends for safety scanning (internal #534 slice 2f,
the internal design notes 4.7, 7.1 and 7.2). Only for an alert this
phone sent, and once: one flagged for weapons or drugs by what it shows,
or, since slice 3d, one flagged only for its words, whatever for (owner,
2026-11-30). There is no way to send one for a sexual-path alert, for
anything named nudity, or for a category the box doesn't know.

A photo comes in signed parts, each small enough that the web server never
writes it to a temporary file, and each encrypted as it arrives. The whole
is kept only if it matches what the phone announced and is a plain photo
(services/plain_photo.py). Photos go with their alert after 14 days, oldest
first over the total, or when a parent deletes one. A parent's every look
is an Events entry, written before the photo is opened.

A flagged video (step 4) comes the same way, for an alert whose record says
it's a video, and is kept only if it's a plain video
(services/plain_video.py). One too large sends the frame that flagged it, a
photo; one that changed after its check sends nothing. A video is never
opened whole: its hash and structure are read part by part, and a parent's
player gets it a range at a time, a look in Events at most every 30 minutes
per parent.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import db
import system_events
from services.device_label import DeviceLabel
from services.phone_safety import EVENT_SOURCE, PhoneSafety
from services.plain_photo import NotPlain, PlainPhoto
from services.plain_video import PlainVideo
from services.result import Notice, ServiceError
from services.safety_categories import OF_WORDS
from services.safety_vault import SafetyVault, SealedReader

UPLOADED_CATEGORIES = ("weapons", "drugs")
UPLOADED_KIND = "other_flag"
FLAGGED_BY_WORDS = "words"
PART_BYTES = 256 * 1024
MAX_PHOTO_BYTES = 32 * 1024 * 1024
MAX_VIDEO_BYTES = 500 * 1024 * 1024
VIDEO_RANGE_BYTES = 4 * 1024 * 1024
VIDEO_LOOKS_LOGGED_EVERY = timedelta(minutes=30)
MAX_TOTAL_BYTES = 10 * 1024 * 1024 * 1024
ABANDONED_AFTER = timedelta(hours=72)
ROTATIONS = range(1, 9)
UPRIGHT = 1

_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Announced:
    """A photo as the phone announces it, before any of it is sent."""

    size_bytes: int
    sha256: str
    rotation: int
    video: bool = False

    def __post_init__(self) -> None:
        most = MAX_VIDEO_BYTES if self.video else MAX_PHOTO_BYTES
        if not 1 <= self.size_bytes <= most:
            raise ValueError(f"size_bytes must be 1 to {most}")
        if not _SHA256.fullmatch(self.sha256):
            raise ValueError("sha256 is the file's SHA-256 in hex")
        if self.rotation not in ROTATIONS or (self.video and self.rotation != UPRIGHT):
            raise ValueError("rotation is 1 to 8, and 1 for a video: it turns itself")

    @property
    def parts(self) -> int:
        return -(-self.size_bytes // PART_BYTES)

    def part_size(self, index: int) -> int:
        return min(PART_BYTES, self.size_bytes - index * PART_BYTES)


@dataclass(frozen=True)
class StoredPhoto:
    """A photo opened for a parent."""

    data: bytes
    content_type: str


@dataclass(frozen=True)
class VideoRange:
    """A span of a stored video, opened for a parent's player."""

    data: bytes
    start: int
    total: int
    content_type: str

    @property
    def end(self) -> int:
        """The last byte's position, as a Content-Range header gives it."""
        return self.start + len(self.data) - 1


class SafetyMedia:
    """Receives, keeps, shows and destroys the photos."""

    # One at a time: a photo is never swept, deleted or received twice at once.
    _lock = threading.RLock()

    def __init__(self, conn: sqlite3.Connection, vault: SafetyVault | None = None,
                 now: Callable[[], datetime] | None = None, max_total_bytes: int = MAX_TOTAL_BYTES) -> None:
        self._conn = conn
        self._vault = vault or SafetyVault()
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._max_total_bytes = max_total_bytes

    def begin(self, managed_id: int, device_id: int, phone_alert_id: str, announced: Announced) -> dict:
        """Which part to send next; the same announcement again resumes."""
        with self._lock:
            alert_id = self._alert(managed_id, phone_alert_id, announced.video)
            row = self._row(alert_id)

            if row is None:
                self._make_room(announced.size_bytes)
                self._start(alert_id, announced)
                return self._progress(announced, 0)
            if row["token"] is None or row["stored_at"] is not None:
                raise self._received_already()
            if self._announced(row, announced.video) != announced:
                raise ServiceError("managed.safety.media_differs", "Another file is being received for that alert.",
                                   status=409)
            if row["next_part"] == announced.parts:
                self._finish(device_id, alert_id, row["token"], announced)
            return self._progress(announced, row["next_part"])

    def receive(self, managed_id: int, device_id: int, phone_alert_id: str, index: int, data: bytes) -> dict:
        with self._lock:
            video = self._is_video(managed_id, phone_alert_id)
            alert_id = self._alert(managed_id, phone_alert_id, video)
            row = self._row(alert_id)

            if row is None:
                raise ServiceError("managed.safety.media_not_begun", "That file wasn't announced.", status=409)
            if row["token"] is None or row["stored_at"] is not None:
                raise self._received_already()

            announced = self._announced(row, video)
            if index != row["next_part"] or len(data) != announced.part_size(index):
                raise ServiceError("managed.safety.media_part", "Not the part the box expects.",
                                   params={"next": row["next_part"]}, status=409)

            self._vault.seal(row["token"], index, data)
            with db.transaction(self._conn):
                self._conn.execute("UPDATE managed_safety_media SET next_part = ? WHERE alert_id = ?",
                                   (index + 1, alert_id))

            if index + 1 == announced.parts:
                self._finish(device_id, alert_id, row["token"], announced)
            return self._progress(announced, index + 1)

    def status(self, alert_id: int) -> dict | None:
        """For the alert's page: whether its file is here, a photo or a video, and how to turn a photo;
        None when none was ever sent."""
        row = self._conn.execute(
            "SELECT s.*, a.record FROM managed_safety_media s JOIN managed_safety_alerts a ON a.id = s.alert_id "
            "WHERE s.alert_id = ?", (alert_id,),
        ).fetchone()
        if row is None:
            return None

        video = self._sends_video(row)
        shown = {"rotation": row["rotation"], "video": video}
        if row["token"] is None:
            return {"state": "deleted", **shown, "transcript": None}
        if row["stored_at"] is None:
            return {"state": "receiving", **shown, "transcript": None}
        return {"state": "stored", **shown, "transcript": (row["transcript"] or self._not_begun()) if video else None}

    def view(self, device_id: int, alert_id: int, viewer: str) -> StoredPhoto:
        """Events says who looks before anything is opened."""
        with self._lock:
            row = self._shown(device_id, alert_id, video=False)
            system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                    f"{viewer} looked at the photo of safety alert {alert_id} on "
                                    f"{DeviceLabel(self._conn).of(device_id)}.")
            return StoredPhoto(self._vault.open(row["token"], self._parts(row)), row["content_type"])

    def view_video(self, device_id: int, alert_id: int, start: int, viewer: str,
                   length: int = VIDEO_RANGE_BYTES) -> VideoRange:
        """At most 4 MB from `start`; Events says who looks, before anything is opened."""
        with self._lock:
            row = self._shown(device_id, alert_id, video=True)
            if not 0 <= start < row["size_bytes"]:
                raise ServiceError("managed.safety.video_range", "That part of the video isn't there.",
                                   params={"size": row["size_bytes"]}, status=416)

            self.log_look(device_id, alert_id, viewer, "video")
            reader = SealedReader(self._vault, row["token"], row["size_bytes"], PART_BYTES)
            data = reader.read(start, min(max(length, 1), VIDEO_RANGE_BYTES))
            return VideoRange(data, start, row["size_bytes"], row["content_type"])

    def delete(self, device_id: int, alert_id: int, viewer: str) -> Notice:
        """A parent's "Reviewed, delete now": the file goes at once, and a new alert counts as reviewed."""
        with self._lock:
            what = "video" if self._sends_video(self._shown(device_id, alert_id)) else "photo"
            self.destroy(alert_id)
            with db.transaction(self._conn):
                self._conn.execute(
                    "UPDATE managed_safety_alerts SET state = CASE state WHEN 'new' THEN 'reviewed' ELSE state END, "
                    "reviewed_by = ?, reviewed_at = ? WHERE id = ?", (viewer, self._iso(self._now()), alert_id),
                )
        system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                f"{viewer} deleted the {what} of safety alert {alert_id} on "
                                f"{DeviceLabel(self._conn).of(device_id)}.")
        if what == "video":
            return Notice("managed.safety.video_deleted", "The video and its transcript are deleted. "
                                                          "The alert's text stays.")
        return Notice("managed.safety.photo_deleted", "The photo is deleted. The alert's text stays.")

    def destroy(self, alert_id: int) -> None:
        """The photo's key, then the photo; the row stays, so it can't be sent again."""
        with self._lock:
            row = self._row(alert_id)
            if row is None or row["token"] is None:
                return
            self._stop_transcript(row["token"])
            self._vault.destroy(row["token"])
            with db.transaction(self._conn):
                self._conn.execute(
                    "UPDATE managed_safety_media SET token = NULL, sha256 = NULL, destroyed_at = ? WHERE alert_id = ?",
                    (self._iso(self._now()), alert_id),
                )

    @staticmethod
    def _not_begun() -> str:
        """A transcript waits for the checker; a box without one never makes it."""
        from services.safety_checker import SafetyChecker

        return "no_checker" if SafetyChecker().left_out() else "waiting"

    @staticmethod
    def _stop_transcript(token: str) -> None:
        """Its transcript job, if the worker has it, goes first (step 4d)."""
        from services.safety_transcripts import JobFolder

        try:
            JobFolder().cancel(token)
        except OSError:
            pass

    def sweep(self) -> None:
        """Uploads never finished, and anything in the vault whose row is gone (its alert expired, or its phone left)."""
        with self._lock:
            abandoned = self._conn.execute(
                "SELECT alert_id FROM managed_safety_media WHERE token IS NOT NULL AND stored_at IS NULL "
                "AND started_at < ?", (self._iso(self._now() - ABANDONED_AFTER),),
            ).fetchall()
            for row in abandoned:
                self.destroy(row["alert_id"])

            known = {row["token"] for row in self._conn.execute(
                "SELECT token FROM managed_safety_media WHERE token IS NOT NULL")}
            for token in self._vault.tokens() - known:
                self._vault.destroy(token)

    @staticmethod
    def _may_have_photo(alert: sqlite3.Row) -> bool:
        """Flagged for weapons or drugs by what it shows, its words adding any, or for nothing but its words;
        never a video that changed after its check."""
        record = json.loads(alert["record"])
        categories = {alert["category"], *record.get("categories", ())}
        if alert["kind"] != UPLOADED_KIND or not categories <= set(OF_WORDS) or record.get("file_changed") is True:
            return False
        if record.get("flagged_by") == FLAGGED_BY_WORDS:
            return bool(record.get("words"))
        return not categories.isdisjoint(UPLOADED_CATEGORIES)

    def _alert(self, managed_id: int, phone_alert_id: str, video: bool) -> int:
        """An alert that may have a file, of the kind its record says: a video's only for a video."""
        if not PhoneSafety(self._conn).policy(managed_id)["safety_scan"]:
            raise ServiceError("managed.safety.not_scanning", "Safety scanning is off for this phone.", status=403)
        row = self._alert_row(managed_id, phone_alert_id)
        if row is None or not self._may_have_photo(row) or self._sends_video(row) != video:
            raise ServiceError("managed.safety.no_media_wanted", "The box takes no file for that alert.", status=403)
        return row["id"]

    def _is_video(self, managed_id: int, phone_alert_id: str) -> bool:
        row = self._alert_row(managed_id, phone_alert_id)
        return row is not None and self._sends_video(row)

    def _alert_row(self, managed_id: int, phone_alert_id: str) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT id, kind, category, record FROM managed_safety_alerts "
            "WHERE managed_device_id = ? AND phone_alert_id = ?",
            (managed_id, phone_alert_id),
        ).fetchone()

    @staticmethod
    def _sends_video(alert: sqlite3.Row) -> bool:
        """A video's alert sends the video, or a photo of its frame when it was too large."""
        record = json.loads(alert["record"])
        return record.get("video") is True and record.get("frame_only") is not True

    def _shown(self, device_id: int, alert_id: int, video: bool | None = None) -> sqlite3.Row:
        """A complete file of this phone's, of an alert that may have one, and of the kind asked for if any."""
        row = self._conn.execute(
            "SELECT s.*, a.kind, a.category, a.record FROM managed_safety_media s "
            "JOIN managed_safety_alerts a ON a.id = s.alert_id JOIN managed_devices m ON m.id = a.managed_device_id "
            "WHERE s.alert_id = ? AND m.device_id = ? AND s.token IS NOT NULL AND s.stored_at IS NOT NULL",
            (alert_id, device_id),
        ).fetchone()
        if row is None or not self._may_have_photo(row) or video not in (None, self._sends_video(row)):
            raise ServiceError("managed.safety.no_photo", "The box has no such file for that alert.", status=404)
        return row

    def shown_video(self, device_id: int, alert_id: int) -> sqlite3.Row:
        """A complete video of this phone's, for its transcript (services/safety_transcripts.py)."""
        return self._shown(device_id, alert_id, video=True)

    def log_look(self, device_id: int, alert_id: int, viewer: str, what: str) -> None:
        """A player asks for many ranges: one look in Events per parent and video, or its transcript, every 30 minutes."""
        message = f"{viewer} looked at the {what} of safety alert {alert_id} on {DeviceLabel(self._conn).of(device_id)}."
        logged = self._conn.execute(
            "SELECT 1 FROM system_events WHERE source = ? AND message = ? AND ts >= ? LIMIT 1",
            (EVENT_SOURCE, message, db.iso_secs_ago(VIDEO_LOOKS_LOGGED_EVERY.total_seconds())),
        ).fetchone()
        if logged is None:
            system_events.log_event(self._conn, EVENT_SOURCE, "info", message)

    @staticmethod
    def _parts(row: sqlite3.Row) -> int:
        return -(-row["size_bytes"] // PART_BYTES)

    def _start(self, alert_id: int, announced: Announced) -> None:
        token = self._vault.create()
        with db.transaction(self._conn):
            self._conn.execute(
                "INSERT INTO managed_safety_media (alert_id, token, size_bytes, sha256, rotation, started_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (alert_id, token, announced.size_bytes, announced.sha256, announced.rotation, self._iso(self._now())),
            )

    def _finish(self, device_id: int, alert_id: int, token: str, announced: Announced) -> None:
        reader = SealedReader(self._vault, token, announced.size_bytes, PART_BYTES)
        what = "video" if announced.video else "photo"

        try:
            digest = hashlib.sha256()
            for part in reader.parts():
                digest.update(part)
            if digest.hexdigest() != announced.sha256:
                raise NotPlain(f"not the {what} announced")
            content_type = (PlainVideo(reader).content_type() if announced.video
                            else PlainPhoto(reader.read(0, announced.size_bytes)).content_type())
        except NotPlain as error:
            self.destroy(alert_id)
            raise ServiceError("managed.safety.media_refused", f"That file isn't a plain {what}.",
                               status=400) from error

        with db.transaction(self._conn):
            self._conn.execute(
                "UPDATE managed_safety_media SET stored_at = ?, content_type = ?, sha256 = NULL WHERE alert_id = ?",
                (self._iso(self._now()), content_type, alert_id),
            )
        system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                f"The {what} of safety alert {alert_id} on {DeviceLabel(self._conn).of(device_id)} "
                                "was received and encrypted.")

    def _make_room(self, size_bytes: int) -> None:
        """Destroys the oldest stored photos until the new one fits the total."""
        held = self._conn.execute(
            "SELECT alert_id, size_bytes, stored_at FROM managed_safety_media WHERE token IS NOT NULL "
            "ORDER BY started_at, alert_id",
        ).fetchall()
        excess = sum(row["size_bytes"] for row in held) + size_bytes - self._max_total_bytes

        for row in (row for row in held if row["stored_at"] is not None):
            if excess <= 0:
                break
            self.destroy(row["alert_id"])
            excess -= row["size_bytes"]
            system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                    f"The photo of safety alert {row['alert_id']} was deleted to make room.")

        if excess > 0:
            raise ServiceError("managed.safety.media_full", "The box has no room for that photo now.", status=507)

    def _row(self, alert_id: int) -> sqlite3.Row | None:
        return self._conn.execute("SELECT * FROM managed_safety_media WHERE alert_id = ?", (alert_id,)).fetchone()

    @staticmethod
    def _announced(row: sqlite3.Row, video: bool) -> Announced:
        return Announced(row["size_bytes"], row["sha256"], row["rotation"], video)

    @staticmethod
    def _progress(announced: Announced, next_part: int) -> dict:
        return {"part_bytes": PART_BYTES, "parts": announced.parts, "next": next_part,
                "stored": next_part == announced.parts}

    @staticmethod
    def _received_already() -> ServiceError:
        return ServiceError("managed.safety.media_received", "The box already had a photo for that alert.", status=409)

    @staticmethod
    def _iso(moment: datetime) -> str:
        return moment.strftime("%Y-%m-%dT%H:%M:%SZ")

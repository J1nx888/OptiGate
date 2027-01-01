"""What safety scanning found on a managed phone (internal #534, slice 2e;
the internal design notes 7.1, 7.2, 7.4 and 7.5).

The phone sends text records only: a possibly sexual item, an item
flagged for something else, or an item deleted before it could be
checked. The box keeps them 14 days, never in a backup. Each new finding
pushes at once with no content; deletions push at most once an hour per
phone (owner, 2026-11-28). A push ntfy refuses is owed, and tried again
with the next one or by safety_sweep.py, until it is delivered or the
alert opened (slice 3e). A banner on every page names the phones with
new, unopened alerts. Opening an alert, or changing it, is an Events
entry naming who did it. A record the phone sends again is kept once.

A finding from a picture's words carries them (step 3, owner 2026-11-30),
and every category it was flagged for. Which push, are only listed, or are
dropped is a parent's choice (services/safety_categories.py).

What a stored video's sound was heard to say (step 4d,
services/safety_transcripts.py) adds its categories to the alert, never its
words. One the alert didn't have makes it new again, and pushes if a parent
wants that category pushed.

The 60-day setup scan's findings (slice 3e) are like new ones; their
record says so (`setup`) and gives the file's own date (`dated_ms`).

A video's record (step 4) says so (`video`), and gives its length, how many
of its frames were checked, and the times of those that flagged it. One too
large to send says it sent only the frame that flagged it (`frame_only`); one
that changed after its check says so (`file_changed`) and sends nothing. A
video on the sexual path that only one nudity model called sexual says so
(`one_model`): its nudity is listed, not pushed; any other category it has
is handled as chosen.

A text message flagged for its words (internal #535, design note 11.1) is an
`other_flag` whose record says so (`message`): who it was with, whether
the child sent or received it, when, its text, and the texts before it
in that conversation. The phone sends it again with the texts after it
once they arrive (`after`), which adds them without a second push.

A conversation the box judged as grooming or bullying (internal #535 step 7,
design note 11.5; services/safety_conversations.py) is a text message
flagged for its conversation (`flagged_by: conversation`): its last text,
up to 19 before it, and none after. Only the box makes one; the phone
can't send it.

A search flagged for its words (internal #535, design note 11.2) is an
`other_flag` whose record says so (`search`): the query, when it was
read, the browser and the search engine, and the child's searches before
it; the searches after it come the same way. It is listed only unless a
parent wants the phone's search alerts pushed
(services/safety_search_push.py).
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import db
import system_events
from ntfy_sender import NtfySender
from services.alert_numbers import AlertNumbers
from services.device_alerts import SAFETY_ALERTS_PART, DeviceAlerts
from services.device_label import DeviceLabel
from services.phone_clock import LATEST_MS
from services.phone_safety import EVENT_SOURCE
from services.result import Notice, ServiceError
from services.safety_categories import LIST, OF_WORDS, OFF, PUSH, SafetyCategories
from services.safety_media import SafetyMedia
from services.safety_search_push import SafetySearchPush

log = logging.getLogger("dashboard.safety_findings")

FROM_PHONE = ("sexual_path", "other_flag", "deleted_unscanned", "queue_expired")
FINDINGS = ("sexual_path", "other_flag")
STATES = ("new", "reviewed", "dismissed", "talked")
CONFIDENCE = "possible"
RETENTION_DAYS = 14
DELETIONS_PUSHED_EVERY = timedelta(hours=1)
MAX_PER_REQUEST = 50

_ID = re.compile(r"[A-Za-z0-9-]{1,64}")
_HASH = re.compile(r"[0-9a-f]{64}")
_WORD = re.compile(r"[a-z_]{1,32}")
_MAX_TEXT = 512
_WORD_FIELDS = ("words", "flagged_lines", "categories", "flagged_by")
_MAX_WORDS = 2000
_MAX_LINES = 20
_MAX_CATEGORIES = 16
# Whether the picture was flagged for what it shows, or only for its words; a text, for its words or (judged by
# the box) for its conversation.
_FLAGGED_BY = ("picture", "words", "conversation")
_CONVERSATION = "conversation"
_MAX_NUMBER = 2**53
# A record holds these and nothing else: text and whole numbers, never a picture.
_TEXT_FIELDS = ("source", "name", "folder", "mime_type", "level")
# Where the item was and what it was, for a parent to find it: a path has no longest length, and cut it still says so.
_CUT_FIELDS = ("name", "folder", "mime_type")
_NUMBER_FIELDS = ("size_bytes", "width", "height", "vanished_ms", "dated_ms", "duration_ms", "frames_checked")
_VIDEO_FIELDS = ("duration_ms", "frames_checked", "flagged_at_ms", "frame_only", "file_changed", "one_model")
_NUDITY = "nudity"
_SELF_HARM = "self_harm"
# What a finding was found in, by the mark its record has; without one, a picture.
_FOUND_IN = (("message", "text"), ("search", "search"), ("video", "video"))
_PICTURE = "picture"
# A mark as Events says it, where the state's own name wouldn't read well.
_IN_WORDS = {"talked": "talked about"}
_MAX_FLAGGED_TIMES = 20
# A text message's and a search's words, and those around them; a text's conversation; a search's browser.
_SAID_FIELDS = ("text", "sent_ms", "before", "after")
_CONVERSATION_FIELDS = ("direction", "party")
_SEARCH_FIELDS = ("browser", "engine")
_DIRECTIONS = ("in", "out")
_BROWSERS = ("chrome", "google_app")
_MAX_BEFORE = 5
_MAX_CONVERSATION_BEFORE = 19
_MAX_AFTER = 2
_DAY_SECONDS = 24 * 60 * 60


@dataclass(frozen=True)
class Finding:
    """One record as the phone sent it, checked."""

    phone_id: str
    kind: str
    category: str | None
    found_ms: int
    record: dict

    def __post_init__(self) -> None:
        if not _ID.fullmatch(self.phone_id):
            raise ValueError("an alert's id is a short word")
        if self.kind not in FROM_PHONE:
            raise ValueError(f"kind must be one of: {', '.join(FROM_PHONE)}")
        if (self.category is None) == (self.kind in FINDINGS):
            raise ValueError("a finding names its category, and only a finding")
        if self.kind == "queue_expired" and self.record:
            raise ValueError("a photo that expired says nothing about itself")
        if self.category is not None and not _WORD.fullmatch(self.category):
            raise ValueError("a category is a short lowercase word")
        if not 0 <= self.found_ms <= LATEST_MS:
            raise ValueError("found_ms is the phone's time in milliseconds")
        for name, value in self.record.items():
            if name in _WORD_FIELDS and self.kind not in FINDINGS:
                raise ValueError("only a finding has words")
            if name in _TEXT_FIELDS:
                if not isinstance(value, str) or len(value) > _MAX_TEXT:
                    raise ValueError(f"record.{name} is text")
            elif name in _NUMBER_FIELDS:
                if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < _MAX_NUMBER:
                    raise ValueError(f"record.{name} is a whole number")
            elif name == "content_hash":
                if not isinstance(value, str) or not _HASH.fullmatch(value):
                    raise ValueError("record.content_hash is a SHA-256")
            elif name == "words":
                if not isinstance(value, str) or len(value) > _MAX_WORDS:
                    raise ValueError(f"record.words is text of at most {_MAX_WORDS} characters")
            elif name == "flagged_lines":
                if not self._texts(value, _MAX_LINES):
                    raise ValueError("record.flagged_lines is a few lines of text")
            elif name == "categories":
                if not self._texts(value, _MAX_CATEGORIES) or not all(_WORD.fullmatch(word) for word in value):
                    raise ValueError("record.categories is a few short lowercase words")
                if self.category not in value:
                    raise ValueError("record.categories has the alert's own category")
            elif name == "flagged_by":
                if value not in _FLAGGED_BY:
                    raise ValueError(f"record.flagged_by must be one of: {', '.join(_FLAGGED_BY)}")
            elif name in ("setup", "video", "frame_only", "file_changed", "one_model", "message", "search"):
                if value is not True:
                    raise ValueError(f"record.{name} is true, or left out")
            elif name == "direction":
                if value not in _DIRECTIONS:
                    raise ValueError(f"record.direction must be one of: {', '.join(_DIRECTIONS)}")
            elif name in ("party", "text"):
                if not isinstance(value, str) or len(value) > _MAX_TEXT:
                    raise ValueError(f"record.{name} is text")
            elif name == "browser":
                if value not in _BROWSERS:
                    raise ValueError(f"record.browser must be one of: {', '.join(_BROWSERS)}")
            elif name == "engine":
                if not isinstance(value, str) or not _WORD.fullmatch(value):
                    raise ValueError("record.engine is a short lowercase word")
            elif name == "sent_ms":
                if not self._time(value):
                    raise ValueError("record.sent_ms is the phone's time in milliseconds")
            elif name in ("before", "after"):
                if not self._lines(value, self._most(name), self.search):
                    raise ValueError(f"record.{name} is a few texts of the conversation, or a few searches")
            elif name == "flagged_at_ms":
                if not self._times(value):
                    raise ValueError(f"record.flagged_at_ms is at most {_MAX_FLAGGED_TIMES} times in milliseconds")
            else:
                raise ValueError(f"record.{name} isn't part of a record")
        if self.record.get("video") is not True and any(name in self.record for name in _VIDEO_FIELDS):
            raise ValueError("only a video's record has a length and frames")
        if self.one_model and self.kind != "sexual_path":
            raise ValueError("only a video on the sexual path is one model's word")
        if self.message and self.search:
            raise ValueError("a record is a text message or a search, not both")
        if not self.message and any(name in self.record for name in _CONVERSATION_FIELDS):
            raise ValueError("only a text message's record has a conversation")
        if not self.search and any(name in self.record for name in _SEARCH_FIELDS):
            raise ValueError("only a search's record names its browser")
        if not (self.message or self.search) and any(name in self.record for name in _SAID_FIELDS):
            raise ValueError("only a text message's or a search's record has words said")
        if self.message and (self.kind != "other_flag" or "text" not in self.record or "direction" not in self.record
                             or self.record.get("flagged_by") not in ("words", _CONVERSATION)):
            raise ValueError("a text message is flagged for its words or its conversation, and gives its text and "
                             "direction")
        if self.conversation and not self.message:
            raise ValueError("only a text message is flagged for its conversation")
        if self.conversation and (len(self.record.get("before", ())) + len(self.record.get("after", ()))
                                  > _MAX_CONVERSATION_BEFORE):
            raise ValueError(f"a conversation's alert has at most {_MAX_CONVERSATION_BEFORE} texts around its own")
        if self.search and (self.kind != "other_flag" or self.record.get("flagged_by") != "words"
                            or any(name not in self.record for name in ("text", "browser", "engine"))):
            raise ValueError("a search is flagged for its words, and gives its words, browser and search engine")

    @property
    def message(self) -> bool:
        """A text message (internal #535)."""
        return self.record.get("message") is True

    @property
    def conversation(self) -> bool:
        """A conversation the box judged (internal #535 step 7)."""
        return self.record.get("flagged_by") == _CONVERSATION

    @property
    def search(self) -> bool:
        """A search (internal #535)."""
        return self.record.get("search") is True

    @property
    def one_model(self) -> bool:
        """A video only one nudity model called sexual (step 4)."""
        return self.record.get("one_model") is True

    @property
    def categories(self) -> tuple[str, ...]:
        """Everything it was flagged for; none for what isn't a finding."""
        return () if self.category is None else tuple(self.record.get("categories", (self.category,)))

    def _most(self, name: str) -> int:
        if self.conversation:
            return _MAX_CONVERSATION_BEFORE
        return _MAX_AFTER if name == "after" else _MAX_BEFORE

    @staticmethod
    def _times(value: object) -> bool:
        return (isinstance(value, list) and len(value) <= _MAX_FLAGGED_TIMES
                and all(not isinstance(time, bool) and isinstance(time, int) and 0 <= time < _MAX_NUMBER
                        for time in value))

    @staticmethod
    def _time(value: object) -> bool:
        return not isinstance(value, bool) and isinstance(value, int) and 0 <= value < _MAX_NUMBER

    @classmethod
    def _lines(cls, value: object, most: int, searches: bool) -> bool:
        """Texts of a conversation, each its direction, text and time; or searches, each its words, time and
        browser. Nothing else."""
        return (isinstance(value, list) and len(value) <= most
                and all(isinstance(line, dict) and cls._line(line, searches) for line in value))

    @classmethod
    def _line(cls, line: dict, searches: bool) -> bool:
        if searches:
            shaped = set(line) == {"browser", "text", "sent_ms"} and line["browser"] in _BROWSERS
        else:
            shaped = set(line) == {"direction", "text", "sent_ms"} and line["direction"] in _DIRECTIONS
        return (shaped and isinstance(line["text"], str) and len(line["text"]) <= _MAX_TEXT
                and cls._time(line["sent_ms"]))

    @staticmethod
    def _texts(value: object, most: int) -> bool:
        return (isinstance(value, list) and len(value) <= most
                and all(isinstance(text, str) and len(text) <= _MAX_TEXT for text in value))

    @classmethod
    def from_json(cls, item: dict) -> Finding:
        if not isinstance(item, dict) or not isinstance(item.get("record", {}), dict):
            raise ValueError("an alert is an object with a record")
        found_ms = item.get("found_ms")
        if isinstance(found_ms, bool) or not isinstance(found_ms, int):
            raise ValueError("found_ms is the phone's time in milliseconds")
        if item.get("record", {}).get("flagged_by") == _CONVERSATION:
            raise ValueError("only the box flags a conversation")
        return cls(str(item.get("id", "")), str(item.get("kind", "")), item.get("category"), found_ms,
                   cls._cut(item.get("record", {})))

    @staticmethod
    def _cut(record: dict) -> dict:
        return {name: value[:_MAX_TEXT] if name in _CUT_FIELDS and isinstance(value, str) else value
                for name, value in record.items()}


@dataclass(frozen=True)
class FindingBatch:
    """The alerts of one request, each judged alone: the phone sends its oldest until the box says it has them, so
    one the box can't read must neither hold back the others nor stay in front of them (internal #819)."""

    findings: tuple[Finding, ...]
    unreadable: tuple[str, ...]

    @classmethod
    def from_json(cls, items: list) -> FindingBatch:
        findings, unreadable = [], []
        for item in items:
            try:
                findings.append(Finding.from_json(item))
            except (ValueError, TypeError) as error:
                phone_id = item.get("id") if isinstance(item, dict) else None
                log.warning("a safety alert can't be read: %s", error)
                if isinstance(phone_id, str) and _ID.fullmatch(phone_id):
                    unreadable.append(phone_id)
        return cls(tuple(findings), tuple(unreadable))


@dataclass(frozen=True)
class _Kept:
    """A new record as it was kept; a quiet one is only listed."""

    number: int
    finding: Finding
    quiet: bool


class FindingPush:
    """The push, with no content: it opens the phone's device page."""

    def __init__(self, sender_for: Callable[[sqlite3.Connection], NtfySender] | None = None,
                 dashboard_url: str | None = None) -> None:
        self._alerts = DeviceAlerts(EVENT_SOURCE, sender_for, dashboard_url)

    def ready(self, conn: sqlite3.Connection) -> bool:
        return self._alerts.ready(conn)

    def flagged(self, conn: sqlite3.Connection, device_id: int, label: str) -> bool:
        return self._send(conn, device_id, f"OptiGate: an item on {label} was flagged. Open OptiGate.")

    def unreadable(self, conn: sqlite3.Connection, device_id: int, label: str) -> bool:
        return self._send(conn, device_id, f"OptiGate: a safety alert from {label} couldn't be read. Look at the phone.")

    def expired(self, conn: sqlite3.Connection, device_id: int, label: str) -> bool:
        return self._send(conn, device_id, f"OptiGate: a flagged item on {label} never reached the box. Open OptiGate.")

    def deleted(self, conn: sqlite3.Connection, device_id: int, label: str, count: int) -> bool:
        items = "1 item was deleted before it" if count == 1 else f"{count} items were deleted before they"
        return self._send(conn, device_id, f"OptiGate: on {label}, {items} could be checked. Open OptiGate.")

    def _send(self, conn: sqlite3.Connection, device_id: int, message: str) -> bool:
        return self._alerts.send(conn, device_id, message, SAFETY_ALERTS_PART)


# One push at a time: a phone's new alerts and the sweep's retry would otherwise tell the same ones twice.
_PUSHING = threading.Lock()

# What may be owed a push: a finding listed only is never pushed, and one a parent opened needs none.
_OWED = "pushed = 0 AND quiet = 0 AND state = 'new' AND opened_at IS NULL"


class SafetyFindings:
    """Receives the managed phones' alerts, and lists, opens, marks and deletes them for a parent."""

    def __init__(self, conn: sqlite3.Connection, push: FindingPush | None = None,
                 now: Callable[[], datetime] | None = None) -> None:
        self._conn = conn
        self._push = push or FindingPush()
        self._now = now or (lambda: datetime.now(timezone.utc))

    def take(self, managed_id: int, device_id: int, batch: FindingBatch) -> list[str]:
        """Every id the phone can forget: those kept, and those the box can't read, which the parents hear of."""
        received = self.receive(managed_id, device_id, list(batch.findings))
        if batch.unreadable:
            self._tell_unreadable(device_id, len(batch.unreadable))

        return received + list(batch.unreadable)

    def _tell_unreadable(self, device_id: int, count: int) -> None:
        label = self._label(device_id)
        what = "A safety alert" if count == 1 else f"{count} safety alerts"
        system_events.log_event(
            self._conn, EVENT_SOURCE, "error",
            f"{what} from {label} couldn't be read, so what was found isn't known. Look at the phone itself.",
        )
        if self._push.ready(self._conn):
            self._push.unreadable(self._conn, device_id, label)

    def receive(self, managed_id: int, device_id: int, findings: list[Finding]) -> list[str]:
        """Keeps each new record and pushes; answers every id it now holds, new or sent before."""
        received = self._iso(self._now())
        fresh: list[_Kept] = []

        with db.transaction(self._conn):
            numbers = AlertNumbers(self._conn)

            for finding in findings:
                handling = self._handling(managed_id, finding)
                if handling == OFF:
                    continue

                number = numbers.next()
                cursor = self._conn.execute(
                    "INSERT OR IGNORE INTO managed_safety_alerts (id, managed_device_id, phone_alert_id, kind, "
                    "category, confidence, record, found_at, received_at, quiet) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (number, managed_id, finding.phone_id, finding.kind, finding.category,
                     CONFIDENCE if finding.kind in FINDINGS else None, json.dumps(finding.record, sort_keys=True),
                     self._iso(datetime.fromtimestamp(finding.found_ms / 1000, timezone.utc)), received,
                     int(handling == LIST)),
                )
                if cursor.rowcount:
                    numbers.used(number)
                    fresh.append(_Kept(number, finding, handling == LIST))
                elif (finding.message or finding.search) and finding.record.get("after"):
                    self._add_after(managed_id, finding)
            self.prune()

        if fresh:
            self._announce(managed_id, device_id, fresh)

        return [finding.phone_id for finding in findings]

    def _add_after(self, managed_id: int, finding: Finding) -> None:
        """The texts after a kept message, or the searches after a kept search, once: no push, nothing else of the
        record changes."""
        row = self._conn.execute(
            "SELECT id, record FROM managed_safety_alerts WHERE managed_device_id = ? AND phone_alert_id = ?",
            (managed_id, finding.phone_id),
        ).fetchone()
        if row is None:
            return
        record = json.loads(row["record"])
        if (record.get("message") is not True and record.get("search") is not True) or "after" in record:
            return
        record["after"] = finding.record["after"]
        self._conn.execute("UPDATE managed_safety_alerts SET record = ? WHERE id = ?",
                           (json.dumps(record, sort_keys=True), row["id"]))

    def heard(self, alert_id: int, categories: set[str]) -> None:
        """Its video's sound flagged these (step 4d): those turned off are left out; one the alert didn't
        have makes it new again, unopened, and pushed again if any such is pushed."""
        row = self._conn.execute(
            "SELECT a.*, m.device_id FROM managed_safety_alerts a JOIN managed_devices m ON m.id = a.managed_device_id "
            "WHERE a.id = ?", (alert_id,),
        ).fetchone()
        if row is None:
            return
        managed_id = row["managed_device_id"]
        choices = SafetyCategories(self._conn)
        kept = sorted(category for category in categories
                      if category in OF_WORDS and choices.handling(managed_id, (category,)) != OFF)
        record = json.loads(row["record"])
        known = {row["category"], *record.get("categories", ()), *json.loads(row["heard"] or "[]")}
        fresh = [category for category in kept if category not in known]
        louder = any(choices.handling(managed_id, (category,)) == PUSH for category in fresh)

        with db.transaction(self._conn):
            self._conn.execute("UPDATE managed_safety_alerts SET heard = ? WHERE id = ?", (json.dumps(kept), alert_id))
            if fresh:
                self._conn.execute(
                    "UPDATE managed_safety_alerts SET state = 'new', opened_at = NULL, "
                    "pushed = CASE WHEN ? THEN 0 ELSE pushed END, quiet = CASE WHEN ? THEN 0 ELSE quiet END "
                    "WHERE id = ?", (louder, louder, alert_id),
                )
        if not fresh:
            return
        system_events.log_event(self._conn, EVENT_SOURCE, "error" if louder else "info",
                                f"Safety scanning heard {', '.join(fresh)} in the video of alert {alert_id} "
                                f"on {self._label(row['device_id'])}.")
        self.push_owed(managed_id, row["device_id"])

    def _handling(self, managed_id: int, finding: Finding) -> str:
        """Possible sexual content in a picture is never dropped, whatever else it was flagged for; a video only
        one nudity model called sexual pushes only for another category that pushes; a search pushes only if the
        phone's search alerts push."""
        if not finding.categories:
            return PUSH
        choices = SafetyCategories(self._conn)
        if finding.one_model:
            others = [category for category in finding.categories if category != _NUDITY]
            return PUSH if others and choices.handling(managed_id, others) == PUSH else LIST
        handling = choices.handling(managed_id, finding.categories)
        if handling == PUSH and finding.search and not SafetySearchPush(self._conn).pushes(managed_id):
            return LIST
        return LIST if handling == OFF and finding.kind == "sexual_path" else handling

    def list(self) -> list[dict]:
        """Every phone's, newest first (internal #771). Never what was found: only what kind of alert it is, whose,
        and who a text was with; opening one shows the rest."""
        rows = self._conn.execute(
            "SELECT a.id, a.kind, a.category, a.confidence, a.found_at, a.received_at, a.state, a.false_alarm, "
            "a.opened_at, a.record, a.heard, s.token IS NOT NULL AS has_photo, m.device_id, u.id AS user_id, "
            "u.display_name AS person FROM managed_safety_alerts a "
            "JOIN managed_devices m ON m.id = a.managed_device_id JOIN devices d ON d.id = m.device_id "
            "LEFT JOIN users u ON u.id = d.user_id LEFT JOIN managed_safety_media s ON s.alert_id = a.id "
            "ORDER BY a.received_at DESC, a.id DESC",
        ).fetchall()
        labels = {device_id: self._label(device_id) for device_id in {row["device_id"] for row in rows}}
        return [self._listed(row, labels[row["device_id"]]) for row in rows]

    def _listed(self, row: sqlite3.Row, device: str) -> dict:
        record = json.loads(row["record"])
        flagged = {row["category"], *record.get("categories", ()), *json.loads(row["heard"] or "[]")}
        return {**self._summary(row), "device_id": row["device_id"], "device": device,
                "user_id": row["user_id"], "person": row["person"], "self_harm": _SELF_HARM in flagged,
                "found_in": self._found_in(row["kind"], record), "party": record.get("party"),
                "has_photo": bool(row["has_photo"])}

    @staticmethod
    def _found_in(kind: str, record: dict) -> str | None:
        """What a finding was found in; nothing is known of anything else."""
        if kind not in FINDINGS:
            return None
        return next((medium for name, medium in _FOUND_IN if record.get(name) is True), _PICTURE)

    def open(self, device_id: int, alert_id: int, viewer: str) -> dict:
        """One alert in full, with its text record and whether the box has its photo; Events says who opened it."""
        row = self._row(device_id, alert_id)
        with db.transaction(self._conn):
            self._conn.execute(
                "UPDATE managed_safety_alerts SET opened_at = COALESCE(opened_at, ?) WHERE id = ?",
                (self._iso(self._now()), alert_id),
            )
        system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                f"{viewer} opened a safety alert for {self._label(device_id)}.")
        return {**self._summary(self._row(device_id, alert_id)), "record": json.loads(row["record"]),
                "photo": self._photo(row), "heard": json.loads(row["heard"] or "[]")}

    def mark(self, alert_ids: set[int], viewer: str, state: str | None, false_alarm: bool | None) -> Notice:
        """A parent marks one alert, or related ones together, as reviewed, dismissed or talked about, or a false
        alarm (which never loosens the floor). All of them, or none if one is gone. Marking stops the banner and
        the pushes as opening does, so Events says which were never opened."""
        if state is not None and state not in STATES:
            raise ServiceError("managed.safety.bad_state", f"state must be one of: {', '.join(STATES)}.",
                               params={"states": ", ".join(STATES)}, status=400)
        now = self._iso(self._now())
        places = ", ".join("?" for _ in alert_ids)
        with db.transaction(self._conn):
            rows = self._conn.execute(
                "SELECT a.id, a.opened_at, a.false_alarm, m.device_id FROM managed_safety_alerts a "
                f"JOIN managed_devices m ON m.id = a.managed_device_id WHERE a.id IN ({places}) ORDER BY a.id",
                tuple(alert_ids),
            ).fetchall()
            if len(rows) != len(alert_ids):
                raise self._gone()
            self._conn.execute(
                "UPDATE managed_safety_alerts SET state = COALESCE(?, state), "
                "false_alarm = COALESCE(?, false_alarm), reviewed_by = ?, reviewed_at = ?, "
                f"opened_at = COALESCE(opened_at, ?) WHERE id IN ({places})",
                (state, None if false_alarm is None else int(false_alarm), viewer, now, now, *alert_ids),
            )
            for row in rows:
                changes = [f"marked it {_IN_WORDS.get(state, state)}"] if state else []
                if false_alarm is not None and false_alarm != bool(row["false_alarm"]):
                    changes.append("marked it a false alarm" if false_alarm else "took back its false-alarm mark")
                if not changes:
                    continue
                unopened = " without opening it" if row["opened_at"] is None else ""
                system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                        f"{viewer} {' and '.join(changes)}{unopened}: safety alert {row['id']} of "
                                        f"{self._label(row['device_id'])}.")
        return Notice("managed.safety.alert_updated", "Saved.")

    def delete(self, device_id: int, alert_id: int, viewer: str) -> Notice:
        """A parent deletes one alert: its photo first, if the box has it, then its text."""
        self._row(device_id, alert_id)
        SafetyMedia(self._conn).destroy(alert_id)
        with db.transaction(self._conn):
            self._conn.execute("DELETE FROM managed_safety_alerts WHERE id = ?", (alert_id,))
        system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                f"{viewer} deleted safety alert {alert_id} of {self._label(device_id)}.")
        return Notice("managed.safety.alert_deleted", "The alert is deleted.")

    def clear(self, device_id: int, alert_ids: set[int], viewer: str) -> Notice:
        """Deletes those of the listed alerts that a parent has marked; never a new one, or one whose photo is here."""
        marks = ", ".join("?" for _ in alert_ids)
        with db.transaction(self._conn):
            cleared = self._conn.execute(
                f"DELETE FROM managed_safety_alerts WHERE id IN ({marks}) AND state != 'new' "
                "AND managed_device_id IN (SELECT id FROM managed_devices WHERE device_id = ?) "
                "AND id NOT IN (SELECT alert_id FROM managed_safety_media WHERE token IS NOT NULL)",
                (*alert_ids, device_id),
            ).rowcount
        if cleared:
            system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                    f"{viewer} cleared {cleared} handled safety alert(s) of {self._label(device_id)}.")
        return Notice("managed.safety.alerts_cleared", f"{cleared} alert(s) deleted.", params={"cleared": cleared})

    def banner(self) -> list[dict]:
        """For every page: [{device_id, user_id, label, new}], the phones with new alerts nobody opened yet."""
        rows = self._conn.execute(
            "SELECT m.device_id, d.user_id, COUNT(*) AS new FROM managed_safety_alerts a "
            "JOIN managed_devices m ON m.id = a.managed_device_id JOIN devices d ON d.id = m.device_id "
            "WHERE a.state = 'new' AND a.opened_at IS NULL AND a.quiet = 0 GROUP BY m.device_id",
        ).fetchall()
        alerts = [{"device_id": row["device_id"], "user_id": row["user_id"],
                   "label": self._label(row["device_id"]), "new": row["new"]} for row in rows]
        return sorted(alerts, key=lambda alert: alert["label"].casefold())

    def _announce(self, managed_id: int, device_id: int, fresh: list[_Kept]) -> None:
        """Each entry names its alerts: Events drops an error identical to a recent one (internal #97)."""
        label = self._label(device_id)
        findings = [kept.number for kept in fresh if kept.finding.kind in FINDINGS and not kept.quiet]
        listed = [kept.number for kept in fresh if kept.quiet]

        if findings:
            system_events.log_event(self._conn, EVENT_SOURCE, "error",
                                    f"Safety scanning flagged {self._items(findings)} on {label} "
                                    f"(alert {self._numbers(findings)}).")

        if listed:
            system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                    f"Safety scanning listed {self._items(listed)} on {label} "
                                    f"(alert {self._numbers(listed)}).")

        expired = [kept.number for kept in fresh if kept.finding.kind == "queue_expired"]

        if expired:
            system_events.log_event(self._conn, EVENT_SOURCE, "error",
                                    f"{len(expired)} flagged photo(s) on {label} never reached the box "
                                    f"(alert {self._numbers(expired)}).")

        self.push_owed(managed_id, device_id)

    def push_owed(self, managed_id: int, device_id: int) -> None:
        """One push for each kind not told yet, new ones and refused ones alike; each is told once delivered."""
        label = self._label(device_id)

        with _PUSHING:
            findings = self._owed(managed_id, FINDINGS)
            if findings and self._push.flagged(self._conn, device_id, label):
                self._pushed(findings)

            expired = self._owed(managed_id, ("queue_expired",))
            if expired and self._push.expired(self._conn, device_id, label):
                self._pushed(expired)

            deleted = self._owed(managed_id, ("deleted_unscanned",))
            if deleted:
                self._push_deletions(managed_id, device_id, label, deleted)

    def retry_pushes(self) -> None:
        """The refused pushes, tried again for every phone (safety_sweep.py); none while pushes aren't set up."""
        if not self._push.ready(self._conn):
            return

        phones = self._conn.execute(
            "SELECT id, device_id FROM managed_devices WHERE id IN "
            f"(SELECT managed_device_id FROM managed_safety_alerts WHERE {_OWED})",
        ).fetchall()
        for managed_id, device_id in phones:
            self.push_owed(managed_id, device_id)

    def _owed(self, managed_id: int, kinds: tuple[str, ...]) -> list[int]:
        marks = ", ".join("?" for _ in kinds)
        return [row["id"] for row in self._conn.execute(
            f"SELECT id FROM managed_safety_alerts WHERE managed_device_id = ? AND kind IN ({marks}) AND {_OWED}",
            (managed_id, *kinds),
        )]

    def _pushed(self, numbers: list[int]) -> None:
        marks = ", ".join("?" for _ in numbers)
        with db.transaction(self._conn):
            self._conn.execute(f"UPDATE managed_safety_alerts SET pushed = 1 WHERE id IN ({marks})", numbers)

    def _push_deletions(self, managed_id: int, device_id: int, label: str, deleted: list[int]) -> None:
        """Every deletion not told yet, at most once an hour."""
        row = self._conn.execute(
            "SELECT safety_deletions_pushed_at FROM managed_devices WHERE id = ?", (managed_id,),
        ).fetchone()
        last = row["safety_deletions_pushed_at"]
        now = self._now()

        if last is not None and self._iso(now - DELETIONS_PUSHED_EVERY) < last:
            return

        if not self._push.deleted(self._conn, device_id, label, len(deleted)):
            return

        self._pushed(deleted)
        with db.transaction(self._conn):
            self._conn.execute("UPDATE managed_devices SET safety_deletions_pushed_at = ? WHERE id = ?",
                               (self._iso(now), managed_id))
        system_events.log_event(self._conn, EVENT_SOURCE, "info",
                                f"{len(deleted)} item(s) on {label} were deleted before they could be checked.")

    def _row(self, device_id: int, alert_id: int) -> sqlite3.Row:
        row = self._conn.execute(
            "SELECT a.* FROM managed_safety_alerts a JOIN managed_devices m ON m.id = a.managed_device_id "
            "WHERE a.id = ? AND m.device_id = ?", (alert_id, device_id),
        ).fetchone()
        if row is None:
            raise self._gone()
        return row

    @staticmethod
    def _gone() -> ServiceError:
        return ServiceError("managed.safety.no_such_alert", "That safety alert isn't here any more.", status=404)

    def prune(self) -> None:
        """Alerts past their 14 days; a photo goes with its alert (safety_sweep.py)."""
        self._conn.execute("DELETE FROM managed_safety_alerts WHERE received_at < ?",
                           (db.iso_secs_ago(RETENTION_DAYS * _DAY_SECONDS),))

    @staticmethod
    def _summary(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"], "kind": row["kind"], "category": row["category"], "confidence": row["confidence"],
            "found_at": row["found_at"], "received_at": row["received_at"], "state": row["state"],
            "false_alarm": bool(row["false_alarm"]), "opened": row["opened_at"] is not None,
        }

    def _photo(self, row: sqlite3.Row) -> dict | None:
        photo = SafetyMedia(self._conn).status(row["id"])
        received = datetime.fromisoformat(row["received_at"])
        return None if photo is None else {**photo, "kept_until": self._iso(received + timedelta(days=RETENTION_DAYS))}

    @staticmethod
    def _items(numbers: list[int]) -> str:
        return "an item" if len(numbers) == 1 else f"{len(numbers)} items"

    @staticmethod
    def _numbers(numbers: list[int]) -> str:
        return ", ".join(str(number) for number in numbers)

    def _label(self, device_id: int) -> str:
        return DeviceLabel(self._conn).of(device_id)

    @staticmethod
    def _iso(moment: datetime) -> str:
        return moment.strftime("%Y-%m-%dT%H:%M:%SZ")

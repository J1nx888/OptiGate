"""Conversations a phone's filter let through (internal #535 step 7,
the internal design notes 11.5): the last texts of one conversation,
judged by the safety worker for the risks whose signs tripped the filter
(grooming, bullying, or both): asked about the other, the model raises
false alarms (measured 2026-12-05).

- **Kept only in memory:** the window goes on the tmpfs the box shares with
  the worker (`conversations/`), never in the database or a log. A window
  not flagged is deleted with its verdict, and nothing of it is kept.
- **Flagged:** an alert like a flagged text (`other_flag`, `message`,
  `flagged_by: conversation`), the text that tripped the phone's filter
  marked, the texts before it and those that came after it while the window
  waited on the phone, handled as a parent chose for its categories.
- **Sealed:** each window file carries an HMAC under a key only the
  dashboard's process holds, so the worker, which can write the folder,
  can't make one that raises an alert. A dashboard restart drops the few
  windows waiting.
- **Bounded:** a few windows wait per phone and on the box; more are refused
  until those are judged, so the phone sends them again later. A window
  waits at most six hours; one lost with the folder (the box restarted) is
  gone.
- **No checker on this box** (it's optional): a window is dropped unread, so
  the phone doesn't keep sending it for nothing.
- **The box first:** while the box is hot, short of memory, or DNS is in
  trouble, the worker waits (`pause`, as for transcripts).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from services.phone_clock import LATEST_MS
from services.result import ServiceError
from services.safety_categories import CATEGORIES, OFF, SafetyCategories
from services.safety_checker import SafetyChecker
from services.safety_findings import Finding, SafetyFindings
from services.safety_transcripts import JOBS, JobFolder, SharedFiles, TranscriptGate

GROOMING = "grooming"
BULLYING = "bullying"
JUDGED = (GROOMING, BULLYING)
DIRECTIONS = ("in", "out")
MAX_LINES = 20
MAX_TEXT = 512
_ID = re.compile(r"[A-Za-z0-9-]{1,48}")
# The box's alert id for a window: the phone's id with this before it, so it never meets one the phone made.
_ALERT_PREFIX = "conv-"


@dataclass(frozen=True)
class SaidLine:
    direction: str
    text: str
    sent_ms: int

    def __post_init__(self) -> None:
        if self.direction not in DIRECTIONS:
            raise ValueError(f"a text's direction is one of: {', '.join(DIRECTIONS)}")
        if not isinstance(self.text, str) or len(self.text) > MAX_TEXT:
            raise ValueError(f"a text is at most {MAX_TEXT} characters")
        if isinstance(self.sent_ms, bool) or not isinstance(self.sent_ms, int) or not 0 <= self.sent_ms <= LATEST_MS:
            raise ValueError("sent_ms is the phone's time in milliseconds")

    def to_json(self) -> dict:
        return {"direction": self.direction, "text": self.text, "sent_ms": self.sent_ms}


@dataclass(frozen=True)
class ConversationWindow:
    """One conversation's last texts, oldest first, and the risks its filter tripped on, as the phone sent them.
    `tripped` is where the text that tripped the filter is; a phone that doesn't say means its last."""

    phone_id: str
    party: str | None
    lines: tuple[SaidLine, ...]
    risks: tuple[str, ...]
    tripped: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.phone_id, str) or not _ID.fullmatch(self.phone_id):
            raise ValueError("a window's id is a short word")
        if self.party is not None and (not isinstance(self.party, str) or len(self.party) > MAX_TEXT):
            raise ValueError("party is the other person's name or number")
        if not 1 <= len(self.lines) <= MAX_LINES:
            raise ValueError(f"a window is 1 to {MAX_LINES} texts")
        if not self.risks or len(set(self.risks)) != len(self.risks) or not set(self.risks) <= set(JUDGED):
            raise ValueError(f"risks are some of: {', '.join(JUDGED)}")
        if self.tripped is not None and (isinstance(self.tripped, bool) or not isinstance(self.tripped, int)
                                         or not 0 <= self.tripped < len(self.lines)):
            raise ValueError("tripped is where one of its texts is")

    @classmethod
    def from_json(cls, item: object) -> ConversationWindow:
        if not isinstance(item, dict) or not isinstance(item.get("lines"), list):
            raise ValueError("a window is an object with its texts")
        if not isinstance(item.get("risks"), list):
            raise ValueError(f"risks are some of: {', '.join(JUDGED)}")
        try:
            lines = tuple(SaidLine(line["direction"], line["text"], line["sent_ms"]) for line in item["lines"])
        except (KeyError, TypeError) as error:
            raise ValueError("each text gives its direction, text and sent_ms") from error
        return cls(item.get("id"), item.get("party"), lines, tuple(item["risks"]), item.get("tripped"))

    def to_json(self) -> dict:
        data = {"id": self.phone_id, "party": self.party, "lines": [line.to_json() for line in self.lines],
                "risks": list(self.risks)}
        if self.tripped is not None:
            data["tripped"] = self.tripped
        return data

    def only(self, risks: list[str]) -> ConversationWindow:
        """The same window, judged only for these of its risks."""
        return ConversationWindow(self.phone_id, self.party, self.lines,
                                  tuple(risk for risk in risks if risk in self.risks), self.tripped)

    def finding(self, categories: list[str]) -> Finding:
        """The alert: the text that tripped the filter flagged, the texts before and after it, none to wait for."""
        at = len(self.lines) - 1 if self.tripped is None else self.tripped
        marked = self.lines[at]
        record = {"message": True, "flagged_by": "conversation", "categories": categories,
                  "direction": marked.direction, "text": marked.text, "sent_ms": marked.sent_ms,
                  "before": [line.to_json() for line in self.lines[:at]],
                  "after": [line.to_json() for line in self.lines[at + 1:]]}
        if self.party is not None:
            record["party"] = self.party
        return Finding(_ALERT_PREFIX + self.phone_id, "other_flag", categories[0], marked.sent_ms, record)


class WindowSeal:
    """An HMAC over a window's file under a key made when the dashboard starts, held only in its memory."""

    FIELD = "seal"
    _KEY = secrets.token_bytes(32)

    def __init__(self, key: bytes | None = None) -> None:
        self._key = key or self._KEY

    def sealed(self, data: dict) -> dict:
        return {**data, self.FIELD: self._mac(data)}

    def opened(self, data: dict) -> dict | None:
        """The window without its seal, or None if the dashboard didn't write it."""
        seal = data.get(self.FIELD)
        unsealed = {name: value for name, value in data.items() if name != self.FIELD}
        if not isinstance(seal, str) or not seal.isascii() or not hmac.compare_digest(seal, self._mac(unsealed)):
            return None
        return unsealed

    def _mac(self, data: dict) -> str:
        return hmac.new(self._key, json.dumps(data, sort_keys=True).encode("utf-8"), hashlib.sha256).hexdigest()


class ConversationFolder:
    """The dashboard's side of `conversations/` (safety-worker/safety_worker/jobs.py ConversationFolder)."""

    FOLDER = "conversations"
    WINDOW = ".window"
    VERDICT = ".verdict"
    _TOKEN = re.compile(r"[0-9a-f]{32}")
    _OWNER_ONLY_FOLDER = 0o700

    def __init__(self, folder: Path | None = None, jobs: JobFolder | None = None,
                 files: SharedFiles | None = None, seal: WindowSeal | None = None) -> None:
        root = folder or JOBS
        self._folder = root / self.FOLDER
        self._jobs = jobs or JobFolder(root)
        self._files = files or SharedFiles()
        self._seal = seal or WindowSeal()

    def available(self) -> bool:
        return self._jobs.available()

    def worker_alive(self) -> bool:
        return self._jobs.worker_alive()

    def pause(self, paused: bool) -> None:
        self._jobs.pause(paused)

    def checker_left_out(self) -> bool:
        return SafetyChecker(self._jobs).left_out()

    def video_waiting(self) -> bool:
        """A transcript job is left: its round minds the pause."""
        return self._jobs.current() is not None

    def leave(self, token: str, data: dict) -> None:
        self._folder.mkdir(mode=self._OWNER_ONLY_FOLDER, exist_ok=True)
        self._files.write(self._folder / (token + self.WINDOW), self._seal.sealed({"token": token, **data}))

    def windows(self) -> list[tuple[str, dict]]:
        """Every window waiting or judged that the dashboard wrote, unsealed; one that isn't JSON or whose seal
        doesn't hold is deleted, and one that can't be read now is left for the next round."""
        found = []
        for token in self._tokens(self.WINDOW):
            path = self._folder / (token + self.WINDOW)
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            try:
                data = json.loads(text)
            except ValueError:
                data = None
            opened = self._seal.opened(data) if isinstance(data, dict) else None
            if opened is None or opened.get("token") != token:
                self.drop(token)
            else:
                found.append((token, opened))
        return found

    def verdict(self, token: str) -> dict | None:
        return self._files.read(self._folder / (token + self.VERDICT))

    def drop(self, token: str) -> None:
        for suffix in (self.WINDOW, self.VERDICT):
            (self._folder / (token + suffix)).unlink(missing_ok=True)

    def orphans(self) -> list[str]:
        """Verdicts whose window was taken away."""
        return [token for token in self._tokens(self.VERDICT) if not (self._folder / (token + self.WINDOW)).exists()]

    def _tokens(self, suffix: str) -> list[str]:
        try:
            names = [path.name for path in self._folder.iterdir()]
        except OSError:
            return []
        return sorted(token for name in names if name.endswith(suffix)
                      and self._TOKEN.fullmatch(token := name.removesuffix(suffix)))


class SafetyConversations:

    # P(yes) at or above which a risk is flagged (11.5, Guardian 3.3 8B measured 2026-12-06).
    BARS = {GROOMING: 0.95, BULLYING: 0.95}
    MAX_WAITING = 32
    MAX_WAITING_PER_PHONE = 4
    MAX_WAIT_SECONDS = 6 * 60 * 60

    def __init__(self, conn: sqlite3.Connection, folder: ConversationFolder | None = None,
                 gate: TranscriptGate | None = None, findings: SafetyFindings | None = None,
                 now: Callable[[], float] | None = None, token: Callable[[], str] | None = None) -> None:
        self._conn = conn
        self._folder = folder or ConversationFolder()
        self._gate = gate or TranscriptGate(conn)
        self._findings = findings or SafetyFindings(conn)
        self._now = now or time.time
        self._token = token or (lambda: secrets.token_hex(16))

    def receive(self, managed_id: int, device_id: int, window: ConversationWindow) -> None:
        """Leaves the window for the worker; one whose risks a parent turned off, or that this box has no
        checker for, is dropped unread."""
        wanted = [risk for risk in self._wanted(managed_id) if risk in window.risks]
        if not wanted or self._folder.checker_left_out():
            return
        if not self._folder.available():
            raise ServiceError("managed.safety.no_judge", "The box can't judge conversations now.", status=503)

        waiting = [data for _, data in self._folder.windows()]
        if (len(waiting) >= self.MAX_WAITING
                or sum(data.get("managed_id") == managed_id for data in waiting) >= self.MAX_WAITING_PER_PHONE):
            raise ServiceError("managed.safety.judge_busy", "The box is busy. Try again later.", status=503)

        self._folder.leave(self._token(), {**window.only(wanted).to_json(), "managed_id": managed_id,
                                           "device_id": device_id, "left_at": self._now()})

    def step(self) -> None:
        """One round (dashboard/safety_transcriber.py): verdicts into alerts, and old windows out. One that can't
        be settled doesn't hold up the others: its error is raised once they are."""
        if not self._folder.available():
            return

        failure = None
        windows = self._folder.windows()
        for token, data in windows:
            verdict = self._folder.verdict(token)
            too_old = self._now() - self._left_at(data) > self.MAX_WAIT_SECONDS

            try:
                if verdict is not None:
                    self._settle(token, data, verdict)
                elif too_old:
                    self._folder.drop(token)
            except Exception as error:
                failure = failure or error
                if too_old:
                    self._folder.drop(token)

        for token in self._folder.orphans():
            self._folder.drop(token)

        if windows:
            self._folder.pause(self._gate.alarm())
        elif not self._folder.video_waiting():
            self._folder.pause(False)

        if failure is not None:
            raise failure

    def _settle(self, token: str, data: dict, verdict: dict) -> None:
        """A flagged window becomes an alert, then the window and its verdict are deleted; if the alert can't be
        kept, both stay for the next round. One from a phone that isn't managed any more raises nothing."""
        risks = verdict.get("risks")
        try:
            window = ConversationWindow.from_json(data)
            managed_id, device_id = int(data["managed_id"]), int(data["device_id"])
        except (KeyError, TypeError, ValueError):
            window = None
        if (window is not None and verdict.get("token") == token and isinstance(risks, dict)
                and self._managed(managed_id)):
            flagged = [category for category in self._wanted(managed_id)
                       if category in window.risks and self._over(risks.get(category), category)]
            if flagged:
                self._findings.receive(managed_id, device_id, [window.finding(flagged)])
        self._folder.drop(token)

    def _managed(self, managed_id: int) -> bool:
        return self._conn.execute("SELECT 1 FROM managed_devices WHERE id = ?", (managed_id,)).fetchone() is not None

    def _wanted(self, managed_id: int) -> list[str]:
        """The judged categories a parent didn't turn off, the most serious first."""
        choices = SafetyCategories(self._conn)
        return [category for category in CATEGORIES
                if category in JUDGED and choices.handling(managed_id, (category,)) != OFF]

    def _over(self, p_yes: object, category: str) -> bool:
        return (isinstance(p_yes, (int, float)) and not isinstance(p_yes, bool) and p_yes >= self.BARS[category])

    @staticmethod
    def _left_at(data: dict) -> float:
        left_at = data.get("left_at")
        return left_at if isinstance(left_at, (int, float)) and not isinstance(left_at, bool) else 0.0

"""The folder the dashboard and the worker share (internal #534 step 4d, design
note 7.3): a tmpfs, so the job's key and the transcript are only ever in
memory. The dashboard leaves one job and may leave `pause`; the worker
answers with one result and keeps a heartbeat. Each file is written whole
under another name and then renamed, so neither side reads half of one.

    job.json     {"id", "token", "parts", "part_bytes", "size", "key"}
    result.json  {"id", "segments": [{"start_ms", "end_ms", "text", "categories"}], "abuse_model"}
                 or {"id", "error"}
    heartbeat    the worker's time, while it runs
    pause        present: the job waits, its processes stopped

Conversations (internal #535 step 7, design note 11.5) have a folder of their own,
`conversations/`: the dashboard leaves `<token>.window` and the worker
answers with `<token>.verdict`; the dashboard takes both away. `pause`
holds them too.

    <token>.window   {"token", "lines": [{"direction", "text"}], "risks": [category]}, lines oldest first
    <token>.verdict  {"token", "risks": {category: P(Yes)}} or {"token", "error"}
"""
from __future__ import annotations

import base64
import binascii
import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

from safety_worker.conversation import Window

JOB = "job.json"
RESULT = "result.json"
HEARTBEAT = "heartbeat"
PAUSE = "pause"
PARTIAL = ".partial"
OWNER_ONLY = 0o600
KEY_BYTES = 32
_TOKEN = re.compile(r"[0-9a-f]{32}")
# The dashboard's 256 KB parts (dashboard/services/safety_media.py PART_BYTES).
PART_BYTES = 256 * 1024
MAX_PARTS = 2048


@dataclass(frozen=True)
class Job:
    id: int
    token: str
    parts: int
    size: int
    key: bytes

    @classmethod
    def from_json(cls, data: dict) -> "Job":
        """Refuses anything but a job the dashboard could have written."""
        try:
            key = base64.b64decode(data["key"], validate=True)
            job = cls(data["id"], data["token"], data["parts"], data["size"], key)
        except (KeyError, TypeError, binascii.Error) as error:
            raise ValueError("not a job") from error
        if (not isinstance(job.id, int) or isinstance(job.id, bool) or not isinstance(job.token, str)
                or not _TOKEN.fullmatch(job.token) or not isinstance(job.parts, int) or not 0 < job.parts <= MAX_PARTS
                or not isinstance(job.size, int) or job.size != data.get("size")
                or not (job.parts - 1) * PART_BYTES < job.size <= job.parts * PART_BYTES
                or data.get("part_bytes") != PART_BYTES or len(key) != KEY_BYTES):
            raise ValueError("not a job")
        return job


class WholeFiles:
    """Writes each file whole under another name, then renames it, so the other side never reads half of one."""

    def write(self, path: Path, data: bytes) -> None:
        partial = path.with_name(path.name + PARTIAL)
        partial.unlink(missing_ok=True)
        handle = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), OWNER_ONLY)
        with os.fdopen(handle, "wb") as out:
            out.write(data)
        os.replace(partial, path)


class JobFolder:

    def __init__(self, folder: Path, files: WholeFiles | None = None) -> None:
        self._folder = folder
        self._files = files or WholeFiles()

    def job(self) -> Job | None:
        """The job waiting for a result, if any. Raises ValueError for one that isn't a job."""
        if (self._folder / RESULT).exists():
            return None
        try:
            data = json.loads((self._folder / JOB).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as error:
            raise ValueError("not a job") from error
        if not isinstance(data, dict):
            raise ValueError("not a job")
        return Job.from_json(data)

    def still_wanted(self, job: Job) -> bool:
        """False once the dashboard took the job away (its video deleted, say)."""
        try:
            data = json.loads((self._folder / JOB).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return isinstance(data, dict) and data.get("id") == job.id and data.get("token") == job.token

    def paused(self) -> bool:
        return (self._folder / PAUSE).exists()

    def answer(self, job: Job, result: dict) -> None:
        self._write(RESULT, json.dumps({"id": job.id, **result}).encode("utf-8"))

    def refuse(self) -> None:
        """The answer to a job that isn't one: the dashboard drops it."""
        self._write(RESULT, json.dumps({"id": None, "error": "bad_job"}).encode("utf-8"))

    def beat(self, now: float | None = None) -> None:
        self._write(HEARTBEAT, str(int(time.time() if now is None else now)).encode("ascii"))

    def _write(self, name: str, data: bytes) -> None:
        self._files.write(self._folder / name, data)


class ConversationFolder:
    """The worker's side of `conversations/`: the oldest window not yet answered, and its verdict."""

    FOLDER = "conversations"
    WINDOW = ".window"
    VERDICT = ".verdict"
    # 20 texts of 512 characters, each escaped to as much as 12 bytes, and their JSON.
    _MAX_BYTES = 256 * 1024

    def __init__(self, folder: Path, files: WholeFiles | None = None) -> None:
        self._root = folder
        self._folder = folder / self.FOLDER
        self._files = files or WholeFiles()

    def paused(self) -> bool:
        return (self._root / PAUSE).exists()

    def next(self) -> str | None:
        """The token of the oldest window waiting for a verdict, if any."""
        waiting = []
        for path in self._paths(self.WINDOW):
            token = path.name.removesuffix(self.WINDOW)
            if _TOKEN.fullmatch(token) and not (self._folder / (token + self.VERDICT)).exists():
                try:
                    waiting.append((path.stat().st_mtime, token))
                except OSError:
                    continue
        return min(waiting)[1] if waiting else None

    def window(self, token: str) -> Window:
        """Raises ValueError for one that isn't a window, or is gone."""
        path = self._folder / (token + self.WINDOW)
        try:
            if path.stat().st_size > self._MAX_BYTES:
                raise ValueError("not a window")
            window = Window.from_json(json.loads(path.read_text(encoding="utf-8")))
        except OSError as error:
            raise ValueError("not a window") from error
        if window.token != token:
            raise ValueError("not a window")
        return window

    def answer(self, token: str, result: dict) -> None:
        if not _TOKEN.fullmatch(token):
            raise ValueError("not a token")
        if self._folder.is_dir():
            self._files.write(self._folder / (token + self.VERDICT),
                              json.dumps({"token": token, **result}).encode("utf-8"))

    def _paths(self, suffix: str) -> list[Path]:
        try:
            return [path for path in self._folder.iterdir() if path.name.endswith(suffix)]
        except OSError:
            return []

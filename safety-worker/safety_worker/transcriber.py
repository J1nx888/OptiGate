"""A video's sound as timestamped lines (internal #534 step 4d, design note 7.3):
its decrypted parts are written into ffmpeg, which hands whisper.cpp the
sound, and whisper writes its lines to its output as CSV, in milliseconds
(read from standard input, whisper.cpp prints them only as a chosen
format). Nothing is written to a file: the video, its sound and its words go from process to process in
memory. Both run at the lowest CPU and disk priority, can be stopped and
started again while the box needs its cores, and are killed when the job
is taken away."""
from __future__ import annotations

import csv
import io
import os
import re
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from safety_worker.heard import Segment

LOW_PRIORITY = ("nice", "-n", "19", "ionice", "-c", "3")


class NoSound(Exception):
    """The video has no sound track."""


class Stopped(Exception):
    """The job was taken away while it ran."""


class Failed(Exception):
    """ffmpeg or whisper failed; the reason is in the message, never any of the video's words."""


@dataclass(frozen=True)
class Watch:
    """What the transcriber asks once a second while it runs."""
    wanted: Callable[[], bool]
    paused: Callable[[], bool]
    beat: Callable[[], None]


class Transcriber:

    THREADS = 2
    _POLL_SECONDS = 1.0
    _NO_SOUND = "matches no streams"
    _MAX_ERROR = 200
    # Each row is "start,end,text", the times in milliseconds, after a header row.
    _ROW_FIELDS = 3
    # Whisper's marks for what isn't speech: [BLANK_AUDIO], (music) and the like.
    _NOT_SPEECH = re.compile(r"^[\[(][^\])]*[\])]$")
    _MAX_LINE = 512

    def __init__(self, model: str, ffmpeg: tuple[str, ...] = ("ffmpeg",), whisper: tuple[str, ...] = ("whisper-cli",),
                 priority: tuple[str, ...] = LOW_PRIORITY) -> None:
        self._model = model
        self._ffmpeg = ffmpeg
        self._whisper = whisper
        self._priority = priority

    def segments(self, parts: Iterable[bytes], watch: Watch) -> list[Segment]:
        sound = subprocess.Popen(
            [*self._priority, *self._ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
             "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", "-f", "wav", "pipe:1"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        words = subprocess.Popen(
            [*self._priority, *self._whisper, "-m", self._model, "-t", str(self.THREADS), "-np", "-ocsv", "-of", "-", "-f", "-"],
            stdin=sound.stdout, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        sound.stdout.close()
        running = [sound, words]
        feeding = _Feeder(parts, sound.stdin)
        lines = _Collector(words.stdout)
        errors = [_Collector(process.stderr) for process in running]
        try:
            self._watch(running, watch)
        finally:
            for process in running:
                self._end(process)
        feeding.join()
        lines.join()
        for collector in errors:
            collector.join()

        if sound.returncode != 0:
            message = errors[0].text()
            if self._NO_SOUND in message:
                raise NoSound()
            if feeding.error is not None:
                raise Failed(str(feeding.error)[:self._MAX_ERROR])
            raise Failed(f"ffmpeg exit {sound.returncode}")
        if feeding.error is not None:
            raise Failed(str(feeding.error)[:self._MAX_ERROR])
        if words.returncode != 0:
            raise Failed(f"whisper exit {words.returncode}")
        return [segment for row in csv.reader(io.StringIO(lines.text())) if (segment := self._segment(row)) is not None]

    def _watch(self, running: list[subprocess.Popen], watch: Watch) -> None:
        stopped = False
        while any(process.poll() is None for process in running):
            if not watch.wanted():
                raise Stopped()
            paused = watch.paused()
            if paused != stopped:
                for process in running:
                    self._signal(process, signal.SIGSTOP if paused else signal.SIGCONT)
                stopped = paused
            watch.beat()
            time.sleep(self._POLL_SECONDS)

    def _segment(self, row: list[str]) -> Segment | None:
        """None for the header, a row that isn't one, or one that isn't speech."""
        if len(row) != self._ROW_FIELDS or not (row[0].isdigit() and row[1].isdigit()):
            return None
        text = row[2].strip()
        if not text or self._NOT_SPEECH.fullmatch(text):
            return None
        return Segment(int(row[0]), int(row[1]), text[:self._MAX_LINE])

    @staticmethod
    def _signal(process: subprocess.Popen, which: int) -> None:
        if process.poll() is None:
            os.kill(process.pid, which)

    @staticmethod
    def _end(process: subprocess.Popen) -> None:
        if process.poll() is None:
            process.kill()
        process.wait()


class _Feeder(threading.Thread):
    """Writes the decrypted parts into ffmpeg, then closes its input."""

    def __init__(self, parts: Iterable[bytes], into) -> None:
        super().__init__(daemon=True)
        self._parts = parts
        self._into = into
        self.error: Exception | None = None
        self.start()

    def run(self) -> None:
        try:
            for part in self._parts:
                self._into.write(part)
        except BrokenPipeError:
            pass
        except (OSError, ValueError) as error:
            self.error = error
        finally:
            try:
                self._into.close()
            except OSError:
                pass


class _Collector(threading.Thread):
    """Reads a process's output as it comes, so neither side waits on a full pipe."""

    _READ_BYTES = 64 * 1024

    def __init__(self, source) -> None:
        super().__init__(daemon=True)
        self._source = source
        self._chunks: list[bytes] = []
        self.start()

    def run(self) -> None:
        for chunk in iter(lambda: self._source.read1(self._READ_BYTES), b""):
            self._chunks.append(chunk)
        self._source.close()

    def text(self) -> str:
        return b"".join(self._chunks).decode("utf-8", errors="replace")

    def lines(self) -> list[str]:
        return self.text().splitlines()

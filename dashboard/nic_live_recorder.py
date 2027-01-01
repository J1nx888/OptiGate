"""Live network-card loss monitoring (internal #148): while an admin has it on,
turns the host's diagnostic poller log into one row per second of packets
received and lost, in nic_live_samples.

Nothing new samples the card. The poller (diagnostic-poller/) already reads
its counters five times a second and logs a line whenever one changed; the
dashboard reads that log (mounted read-only at /diagnostics-log) only while
monitoring is on, starting from its end. The rest of the time this loop
only checks the setting and prunes old rows.

Monitoring switches itself off at nic_live_until, an hour after it was
turned on (services/nic_live.py). Rows are kept 24 hours after their
second, whether monitoring is on or off, then deleted.
"""
from __future__ import annotations

import calendar
import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Iterable

import db
from periodic import PeriodicTask

log = logging.getLogger(__name__)

LOG_PATH = Path(os.environ.get("OG_DIAGNOSTICS_LOG_DIR", "/diagnostics-log")) / "diagnostic-poller.log"
UNTIL_SETTING = "nic_live_until"
STARTED_SETTING = "nic_live_started_at"
READ_EVERY_SECONDS = 2.0
# A second is closed by the clock only this long after it, so a line the
# poller wrote late in it is still counted in it.
SETTLE_SECONDS = 2
KEEP_SECONDS = 24 * 3600

# "2026-11-03T14:05:03.412Z iface=enp1s0 soft=... rxm=12 rxd=0 ... rxp=91234 rxb=..."
# The soft= value has spaces in it, so each field is found by its own name.
_STAMP = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)\.\d+Z ")
_FIELD = {name: re.compile(rf" {name}=(\S+)") for name in ("iface", "rxm", "rxd", "rxp")}


@dataclass(frozen=True)
class Sample:
    """The card's lifetime counters at one moment (the poller's line)."""

    second: str  # UTC, db.now_iso()'s format
    iface: str
    rx_packets: int
    rx_missed: int
    rx_dropped: int

    @classmethod
    def parse(cls, line: str) -> Sample | None:
        """None for anything but a counters line with every value known
        (a GAP or flows line, a "?" counter, a cut-off line)."""
        stamp = _STAMP.match(line)
        if stamp is None:
            return None
        values = {}
        for name, pattern in _FIELD.items():
            found = pattern.search(line)
            if found is None:
                return None
            values[name] = found.group(1)
        try:
            return cls(stamp.group(1) + "Z", values["iface"], int(values["rxp"]), int(values["rxm"]),
                       int(values["rxd"]))
        except ValueError:
            return None


@dataclass(frozen=True)
class Interval:
    """One second's packets received and lost (missed + dropped)."""

    second: str
    rx_packets: int
    rx_missed: int
    rx_dropped: int


class IntervalCounter:
    """Per-second differences of the poller's lifetime counters. A second is
    finished once a sample from a later second arrives, or once the clock
    has passed it: the poller writes a line only when something changed, so
    no line means no packets. A counter that went down (a driver reset) or
    a new interface starts again from the next sample."""

    def __init__(self) -> None:
        self._base: Sample | None = None  # the counters when the open second started
        self._latest: Sample | None = None

    def add(self, sample: Sample) -> list[Interval]:
        done = []
        latest = self._latest
        if latest is not None and (sample.iface != latest.iface or sample.rx_packets < latest.rx_packets
                                   or sample.rx_missed < latest.rx_missed or sample.rx_dropped < latest.rx_dropped):
            self._base = self._latest = None
            latest = None
        if latest is not None and sample.second > latest.second:
            done = self._close()
            self._base = latest
        self._latest = sample
        return done

    def due(self, settled_second: str) -> list[Interval]:
        """The open second, once `settled_second` is past it."""
        if self._latest is None or self._latest.second >= settled_second:
            return []
        done = self._close()
        self._base, self._latest = self._latest, None
        return done

    def _close(self) -> list[Interval]:
        base, latest = self._base, self._latest
        if base is None or latest is None:
            return []
        return [Interval(latest.second, latest.rx_packets - base.rx_packets, latest.rx_missed - base.rx_missed,
                         latest.rx_dropped - base.rx_dropped)]


class LogTail:
    """The poller's log lines written since this was opened. It starts at
    the end of the file, so only new samples are read, and follows the
    poller's rotation (the file renamed to .1 and a new one started): the
    old file is read to its end, then the new one from its start."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._file: IO[str] | None = None
        self._inode: int | None = None
        self._partial = ""

    def open_at_end(self) -> bool:
        """False when the log isn't there (the poller isn't installed)."""
        try:
            self._file = self._path.open(encoding="utf-8", errors="replace")
        except OSError:
            return False
        self._file.seek(0, os.SEEK_END)
        self._inode = os.fstat(self._file.fileno()).st_ino
        return True

    def lines(self) -> list[str]:
        if self._file is None and not self._reopen():
            return []
        out = self._drain()
        try:
            rotated = os.stat(self._path).st_ino != self._inode
        except OSError:
            rotated = False
        if rotated and self._reopen():
            out += self._drain()
        return out

    def close(self) -> None:
        if self._file is not None:
            self._file.close()
        self._file = None

    def _reopen(self) -> bool:
        self.close()
        self._partial = ""
        try:
            self._file = self._path.open(encoding="utf-8", errors="replace")
        except OSError:
            return False
        self._inode = os.fstat(self._file.fileno()).st_ino
        return True

    def _drain(self) -> list[str]:
        assert self._file is not None
        text = self._partial + self._file.read()
        lines = text.split("\n")
        self._partial = lines.pop()  # "" after a complete line; else a line still being written
        return lines


def monitoring_on(conn, now_iso: str | None = None) -> bool:
    until = db.get_setting(conn, UNTIL_SETTING, "") or ""
    return bool(until) and until > (now_iso or db.now_iso())


def store(conn, intervals: Iterable[Interval]) -> int:
    rows = [(i.second, i.rx_packets, i.rx_missed, i.rx_dropped) for i in intervals]
    if rows:
        with conn:
            conn.executemany(
                "INSERT OR REPLACE INTO nic_live_samples (second, rx_packets, rx_missed, rx_dropped) "
                "VALUES (?, ?, ?, ?)", rows)
    return len(rows)


def prune(conn, now_iso: str) -> int:
    with conn:
        return conn.execute("DELETE FROM nic_live_samples WHERE second < ?",
                            (shift(now_iso, -KEEP_SECONDS),)).rowcount


def shift(iso: str, seconds: float) -> str:
    """`iso` (db.now_iso()'s format) moved by `seconds`."""
    epoch = calendar.timegm(time.strptime(iso, "%Y-%m-%dT%H:%M:%SZ")) + seconds
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(epoch)) + "Z"


class NicLiveRecorder:
    """One tick every READ_EVERY_SECONDS: read the log while monitoring is
    on, store finished seconds, prune old rows."""

    def __init__(self, path: Path = LOG_PATH) -> None:
        self._path = path
        self._tail: LogTail | None = None
        self._counter = IntervalCounter()

    def tick(self, conn, now_iso: str | None = None) -> int:
        now_iso = now_iso or db.now_iso()
        stored = 0
        if monitoring_on(conn, now_iso):
            if self._tail is None:
                tail = LogTail(self._path)
                if not tail.open_at_end():
                    return 0
                self._tail, self._counter = tail, IntervalCounter()
            done: list[Interval] = []
            for line in self._tail.lines():
                sample = Sample.parse(line)
                if sample is not None:
                    done += self._counter.add(sample)
            done += self._counter.due(shift(now_iso, -SETTLE_SECONDS))
            stored = store(conn, done)
        elif self._tail is not None:
            self._tail.close()
            self._tail = None
        prune(conn, now_iso)
        return stored


def start(path: Path = LOG_PATH, interval: float = READ_EVERY_SECONDS,
          stop_event: threading.Event | None = None) -> threading.Thread:
    """Runs NicLiveRecorder.tick() on a daemon thread with its own DB
    connection; a failed tick is logged and retried."""
    return PeriodicTask.in_background(interval, NicLiveRecorder(path).tick, thread_name="nic-live-recorder",
                                      failure="tick failed -- retrying", stop_event=stop_event)

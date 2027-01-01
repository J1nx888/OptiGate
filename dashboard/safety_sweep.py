"""Deletes safety scanning's alerts and photos when their time is up (internal #534
slice 2f, the internal design notes 7.2), whether or not a phone
checks in: alerts after 14 days with their photos, uploads never finished,
and anything in the vault whose alert or phone is gone. More often, the
pushes ntfy refused are tried again (slice 3e)."""
from __future__ import annotations

import logging
import threading

from periodic import PeriodicTask
from services.safety_findings import SafetyFindings
from services.safety_media import SafetyMedia

log = logging.getLogger("safety_sweep")

INTERVAL_SECONDS = 5 * 60

# Of those rounds, the one that deletes: once an hour.
SWEEP_EVERY = 12


class _SafetyRound:
    """One round: retries refused pushes, and every SWEEP_EVERY rounds
    (the first included) sweeps first. A failed sweep or retry is logged,
    the other still runs, and both run again next time."""

    def __init__(self) -> None:
        self._rounds = 0

    def __call__(self, conn) -> None:
        if self._rounds % SWEEP_EVERY == 0:
            self._logged(lambda: self._sweep(conn), "safety sweep")
        self._logged(SafetyFindings(conn).retry_pushes, "retrying refused safety pushes")
        self._rounds += 1

    @staticmethod
    def _sweep(conn) -> None:
        SafetyFindings(conn).prune()
        SafetyMedia(conn).sweep()

    @staticmethod
    def _logged(work, what: str) -> None:
        try:
            work()
        except Exception:
            log.exception("%s failed -- trying again next round", what)


def start(interval: float = INTERVAL_SECONDS, stop_event: threading.Event | None = None) -> threading.Thread:
    """Runs a _SafetyRound at start and every `interval` seconds on a
    daemon thread with its own connection."""
    return PeriodicTask.in_background(interval, _SafetyRound(), thread_name="safety-sweep",
                                      failure="round failed -- trying again next round", stop_event=stop_event)

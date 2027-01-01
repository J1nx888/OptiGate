"""Hands the safety worker one stored video at a time to transcribe (internal #534
step 4d, services/safety_transcripts.py), and takes its answers; and turns
its verdicts on conversations into alerts (internal #535 step 7,
services/safety_conversations.py). Every few seconds, so a job pauses soon
after the box gets hot or DNS gets into trouble; a failed round is logged
and the next one runs."""
from __future__ import annotations

import logging
import threading

from periodic import PeriodicTask
from services.safety_conversations import SafetyConversations
from services.safety_transcripts import Transcripts

log = logging.getLogger("safety_transcriber")

INTERVAL_SECONDS = 10


def _round(conn) -> None:
    """Transcripts, then conversations: a failed one is logged and the
    other still runs."""
    for name, step in (("transcripts", Transcripts), ("conversations", SafetyConversations)):
        try:
            step(conn).step()
        except Exception:
            log.exception("safety transcriber round failed (%s) -- trying again next round", name)


def start(interval: float = INTERVAL_SECONDS, stop_event: threading.Event | None = None) -> threading.Thread:
    """One round now and every `interval` seconds, on a daemon thread with its own connection."""
    return PeriodicTask.in_background(interval, _round, thread_name="safety-transcriber",
                                      failure="round failed -- trying again next round", stop_event=stop_event)

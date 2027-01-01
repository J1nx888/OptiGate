"""Twitch's periodic work in the controller (common/integration_folders.py's
FolderTask): the live poll and its daily refreshes (live.py).

The loop wakes every TICK_SECONDS and runs a round once the poll interval
(tw_poll_seconds, read every tick so a change applies without a restart)
has passed. It does nothing while Twitch is off, on for nobody, or not
set up.
"""
from __future__ import annotations

import logging
import time

import db
from integration_folders import FolderTask
from periodic import PeriodicTask, Throttle

from og_integrations.twitch.config import TwitchConfig
from og_integrations.twitch.live import LivePoll

log = logging.getLogger("twitch.controller")

TICK_SECONDS = 10.0
PRUNE_INTERVAL_SECONDS = 3600.0


class PollLoop:
    """The tick, apart from its thread, so tests can drive it."""

    def __init__(self, conn, *, clock=time.monotonic, now=None) -> None:
        self.conn = conn
        self.clock = clock
        # Wall time for LivePoll; its own default unless a test sets one.
        self.now = now
        self.last_round: float | None = None
        self.prune_due = Throttle(PRUNE_INTERVAL_SECONDS, clock)

    def tick(self) -> None:
        poll = LivePoll(self.conn) if self.now is None else LivePoll(self.conn, now=self.now)
        if self.prune_due.due():
            poll.prune()
        now = self.clock()
        if self.last_round is not None and now - self.last_round < TwitchConfig(self.conn).poll_seconds():
            return
        self.last_round = now
        summary = poll.run_round()
        if summary is not None:
            log.debug("twitch poll: %s", summary)


def run_loop(on_error=None, on_success=None) -> PeriodicTask:
    """Start the loop on its own thread and connection until the returned
    task's stop()."""
    state: dict[str, PollLoop] = {}

    def task() -> None:
        loop = state.get("loop")
        if loop is None:
            conn = db.get_conn()
            db.init_db_once(conn)
            loop = state["loop"] = PollLoop(conn)
        loop.tick()

    def close() -> None:
        if "loop" in state:
            state["loop"].conn.close()

    task_ = PeriodicTask(TICK_SECONDS, task, on_error=on_error, on_success=on_success, on_stop=close,
                         thread_name="twitch-poll")
    task_.start()
    return task_


TASKS = (FolderTask("tw_poll", "Twitch live poll failed: %s", run_loop),)

"""Discord's periodic work in the controller (common/integration_folders.py's
FolderTask): reading each connected account's servers once a day
(accounts.py; design "Servers already joined (O3)").

The loop wakes every TICK_SECONDS and checks the accounts whose list is a
day old, a few at a time. It does nothing while Discord is off or not set
up, and skips people it is switched off for. Discord unreachable: the
account is tried again at a later tick.
"""
from __future__ import annotations

import logging

import db
import integration_registry as registry
from integration_folders import FolderTask
from periodic import PeriodicTask

from og_integrations.discord.accounts import Accounts
from og_integrations.discord.lookup import LookupFailed, UtcTime
from og_integrations.discord.registry import INTEGRATION

# Never from admin.py: it needs the dashboard's services package, which
# the controller image doesn't have (crashed production on 2026-11-27).
KEY = INTEGRATION.key

log = logging.getLogger("discord.controller")

TICK_SECONDS = 600.0
# Accounts checked in one tick, so one slow answer never holds the rest.
PER_TICK = 5


class AccountCheck:
    """One tick, apart from its thread, so tests can drive it."""

    def __init__(self, conn, api=None, now=UtcTime.now) -> None:
        self.conn = conn
        self.api = api
        self.now = now

    def tick(self) -> int:
        """How many accounts were checked."""
        if not registry.enabled(self.conn, KEY):
            return 0
        accounts = Accounts(self.conn, self.api)
        if not accounts.app.ready:
            return 0

        now = self.now()
        checked = 0
        for user_id in accounts.due(now, set(registry.people_switched_on(self.conn, KEY)))[:PER_TICK]:
            try:
                accounts.check(user_id, now)
            except LookupFailed as exc:
                log.info("Discord account check postponed (%s)", type(exc).__name__)
                break
            checked += 1
        return checked


def run_loop(on_error=None, on_success=None) -> PeriodicTask:
    """Start the loop on its own thread and connection until the returned
    task's stop()."""
    state: dict[str, AccountCheck] = {}

    def task() -> None:
        check = state.get("check")
        if check is None:
            conn = db.get_conn()
            db.init_db_once(conn)
            check = state["check"] = AccountCheck(conn)
        check.tick()

    def close() -> None:
        if "check" in state:
            state["check"].conn.close()

    task_ = PeriodicTask(TICK_SECONDS, task, on_error=on_error, on_success=on_success, on_stop=close,
                         thread_name="discord-accounts")
    task_.start()
    return task_


TASKS = (FolderTask("dc_accounts", "Discord account check failed: %s", run_loop),)

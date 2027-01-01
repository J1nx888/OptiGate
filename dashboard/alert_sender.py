"""Sends alerts to the children's devices (internal #265, the internal design notes).

Every 20 seconds, for each subscription: the device's person's "New for
you" entries that arrived after the subscription was last told, unseen,
are sent as one message, unless the device is quiet (its internet is off:
a full lockout or a pause) or a limit holds it. Whatever waits goes out
as one summary later. Nothing here is on a request path.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

from periodic import PeriodicTask
import system_events
from household_origins import HouseholdOrigins
from integration_news import IntegrationNews
from services import timefmt
from services.kid_home import KidDevice, NowAndNext
from services.kids_alerts import AlertKey, AlertSwitches
from services.web_push import PushAnswer, PushEndpoint, PushKeys, PushRefused, PushTransport, WebPush

log = logging.getLogger("alert_sender")


class AlertMessage:
    """What one alert says, padded so its length tells the push service
    nothing."""

    PADDED_BYTES = 1024
    MAX_TITLES = 2
    MAX_TITLE = 120
    TAG = "optigate-new"
    LINK = "/kids#news"
    ICON = "/static/icons/icon-192.png"

    def __init__(self, titles: list[str], generic: bool) -> None:
        if not titles:
            raise ValueError("an alert is about at least one thing")

        self._titles = [title[:self.MAX_TITLE] for title in titles]
        self._generic = generic

    def to_json(self) -> dict:
        title, body = self._wording()

        return {"title": title, "body": body, "tag": self.TAG, "url": self.LINK, "icon": self.ICON}

    def _wording(self) -> tuple[str, str]:
        if self._generic:
            return "Something new is ready for you", ""

        if len(self._titles) == 1:
            return "A parent said yes to:", self._titles[0]

        shown = ", ".join(self._titles[:self.MAX_TITLES])
        rest = len(self._titles) - self.MAX_TITLES

        return f"{len(self._titles)} new things for you", shown + (f" and {rest} more" if rest > 0 else "")

    def payload(self) -> bytes:
        text = json.dumps(self.to_json(), ensure_ascii=False).encode("utf-8")

        return text.ljust(self.PADDED_BYTES, b" ")


class SubscriptionLimits:
    """One message per device every 2 minutes, 10 an hour, and a growing
    wait while the push service is failing."""

    MIN_GAP = timedelta(minutes=2)
    HOUR = timedelta(hours=1)
    PER_HOUR = 10
    BACKOFF = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30))

    def __init__(self, row: sqlite3.Row, now: datetime) -> None:
        self._row = row
        self._now = now

    def _at(self, column: str) -> datetime | None:
        return timefmt.parse_utc_ts(self._row[column]) if self._row[column] else None

    def waiting(self) -> bool:
        retry = self._at("retry_after")

        return retry is not None and self._now < retry

    def holds(self) -> bool:
        last = self._at("last_sent_at")

        if last is not None and self._now - last < self.MIN_GAP:
            return True

        return not self._new_hour() and self._row["sent_this_hour"] >= self.PER_HOUR

    def _new_hour(self) -> bool:
        started = self._at("hour_started_at")

        return started is None or self._now - started >= self.HOUR

    def after_sending(self) -> tuple[int, str]:
        """sent_this_hour and hour_started_at once this message is sent."""
        if self._new_hour():
            return 1, timefmt.iso_utc_dt(self._now)

        return self._row["sent_this_hour"] + 1, self._row["hour_started_at"]

    def retry_at(self, answer: PushAnswer) -> str:
        wait = self.BACKOFF[min(self._row["failures"], len(self.BACKOFF) - 1)]

        if answer.retry_after is not None:
            wait = min(timedelta(seconds=answer.retry_after), self.BACKOFF[-1])

        return timefmt.iso_utc_dt(self._now + wait)


class AlertSender:
    """One pass over every subscription."""

    INTERVAL_SECONDS = 20.0
    SETTLE = timedelta(seconds=5)
    MAX_REFUSALS = 10
    EVENT_SOURCE = "kids_alerts"

    def __init__(self, conn: sqlite3.Connection, transport: PushTransport | None = None,
                 now: datetime | None = None) -> None:
        self._conn = conn
        self._transport = transport or PushTransport()
        self._now = now or datetime.now(timezone.utc)
        self._switches = AlertSwitches(conn)

    def run_once(self) -> None:
        if not self._switches.household_on:
            return

        key = AlertKey(self._conn).get()

        if key is None:
            return

        push = WebPush(key, HouseholdOrigins.for_household(self._conn).kids, transport=self._transport)

        for row in self._conn.execute("SELECT * FROM push_subscriptions ORDER BY id").fetchall():
            self._serve(push, row)

    def _serve(self, push: WebPush, row: sqlite3.Row) -> None:
        device_row = self._conn.execute("SELECT * FROM devices WHERE id = ?", (row["device_id"],)).fetchone()
        device = KidDevice(self._conn, device_row)
        person = device.user_id

        if not self._switches.on_for(person):
            return

        if person != row["user_id"]:
            self._update(row, user_id=person, told_through=self._stamp())
            return

        limits = SubscriptionLimits(row, self._now)

        if limits.waiting() or NowAndNext(self._conn, device, self._now).now().internet_off:
            return

        entries = self._untold(row, person)

        if not entries or limits.holds():
            return

        message = AlertMessage([entry["title"] for entry in entries], self._switches.generic_text)

        try:
            answer = push.send(PushEndpoint(row["endpoint"]), PushKeys(row["p256dh"], row["auth"]),
                               message.payload())
        except PushRefused as exc:
            self._refused(row, limits, PushAnswer(None), str(exc))
            return

        self._settle(row, limits, answer, newest=max(entry["created_at"] for entry in entries))

    def _untold(self, row: sqlite3.Row, person: int) -> list[dict]:
        settled = timefmt.iso_utc_dt(self._now - self.SETTLE)

        return [
            entry for entry in IntegrationNews(self._conn, person, self._now).items()
            if not entry["seen"] and row["told_through"] < entry["created_at"] <= settled
        ]

    def _settle(self, row: sqlite3.Row, limits: SubscriptionLimits, answer: PushAnswer, newest: str) -> None:
        if answer.delivered:
            sent, hour_started = limits.after_sending()
            self._update(row, told_through=newest, last_sent_at=self._stamp(), sent_this_hour=sent,
                         hour_started_at=hour_started, failures=0, retry_after=None)
        elif answer.gone:
            self._conn.execute("DELETE FROM push_subscriptions WHERE id = ?", (row["id"],))
        elif answer.busy or answer.status is None:
            self._update(row, failures=row["failures"] + 1, retry_after=limits.retry_at(answer))
        else:
            self._refused(row, limits, answer, f"the push service answered {answer.status}")

    def _refused(self, row: sqlite3.Row, limits: SubscriptionLimits, answer: PushAnswer, why: str) -> None:
        """A push service that keeps refusing loses the subscription; one
        that is busy or unreachable only makes it wait."""
        if row["failures"] + 1 < self.MAX_REFUSALS:
            self._update(row, failures=row["failures"] + 1, retry_after=limits.retry_at(answer))
            return

        self._conn.execute("DELETE FROM push_subscriptions WHERE id = ?", (row["id"],))
        label = self._conn.execute("SELECT COALESCE(label, mac_address) FROM devices WHERE id = ?",
                                   (row["device_id"],)).fetchone()[0]
        system_events.log_event(self._conn, self.EVENT_SOURCE, "error",
                                f"Alerts on {label} were removed: {why}, {self.MAX_REFUSALS} times in a row. "
                                "The device can turn alerts on again.")

    def _update(self, row: sqlite3.Row, **columns) -> None:
        assignments = ", ".join(f"{name} = ?" for name in columns)
        self._conn.execute(f"UPDATE push_subscriptions SET {assignments} WHERE id = ?", (*columns.values(), row["id"]))

    def _stamp(self) -> str:
        return timefmt.iso_utc_dt(self._now)


def start(interval: float = AlertSender.INTERVAL_SECONDS,
          stop_event: threading.Event | None = None) -> threading.Thread:
    """Runs AlertSender every `interval` seconds on a daemon thread with its
    own connection. A failed pass is logged and the next one runs as usual."""
    return PeriodicTask.in_background(interval, lambda conn: AlertSender(conn).run_once(), thread_name="alert-sender",
                                      failure="alert pass failed -- retrying next cycle", stop_event=stop_event)

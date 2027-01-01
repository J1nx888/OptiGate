"""What a parent did on a managed phone itself, behind the parent code
(POST /managed/api/v1/overrides): added time for today, ended a pause or
lock, or turned bedtime and downtime off for a while. The phone acts on
each at once, with or without signal, and sends them at its next report,
before the heartbeat; the box records each one once (by the id the phone
gave it), so a resend after a lost answer changes nothing.

- Added time becomes an extra_time row like the dashboard's, marked as
  added on the phone, so it counts on the person's other phones too and
  Today's answers lists it.
- An ended pause or lock clears the phone's hold only when it is the one
  the phone names (`hold_since`, as the policy sent it): a newer one set
  on the dashboard stays. An app before internal #819 names none, and the two
  clocks decide.
- Bedtime and downtime off lifts the phone's full lockouts and
  app-pausing schedules on the box too, until its end
  (ScreenTimeOff, schedule_eval.lifted_on_phone): its internet and the
  phone's plan agree. A parent can end it early on the dashboard. It
  lasts a week at most, the longest a schedule's period can be.

Each goes into Events.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import db
import system_events
from services.device_label import DeviceLabel
from services.managed_devices import ManagedPhone
from services.screen_limits import UNLIMITED, ExtraTime, HouseholdDay
from services.result import ServiceError
from services.screen_time_off import EVENT_SOURCE, ScreenTimeOff
from services.timefmt import clock_label

EXTRA_TIME = "extra_time"
HOLD_ENDED = "hold_ended"
SCREEN_TIME_OFF = "screen_time_off"
KINDS = (EXTRA_TIME, HOLD_ENDED, SCREEN_TIME_OFF)

_LONGEST_OFF = timedelta(days=7)

_HOLD_NAMES = {"pause": "pause", "lock": "lock"}


@dataclass(frozen=True)
class PhoneOverride:
    id: str
    kind: str
    at_ms: int
    day: str | None = None
    package: str | None = None
    minutes: int | None = None
    until_ms: int | None = None
    # The pause or lock that was ended, as the policy named it; None from an app before internal #819.
    hold_since: str | None = None


class PhoneOverrides:
    """Records a phone's overrides once each and acts on them."""

    def __init__(self, conn: sqlite3.Connection, now: datetime | None = None) -> None:
        self._conn = conn
        self._now = now
        self._day = HouseholdDay(conn, now)

    def receive(self, phone: ManagedPhone, overrides: list[PhoneOverride]) -> list[str]:
        """The ids the box now has: new ones acted on, repeats only confirmed."""
        label = self._label(phone.device_id)
        done = []
        for override in overrides:
            # Marked and acted on together: a failure in between leaves neither, and the phone sends it again
            # (internal #817).
            with db.transaction(self._conn):
                if self._mark(phone, override):
                    system_events.log_event(self._conn, EVENT_SOURCE, "info", self._act(phone, override, label))
            done.append(override.id)
        return done

    def _mark(self, phone: ManagedPhone, override: PhoneOverride) -> bool:
        """Records the override's id; False when the box already had it."""
        return self._conn.execute(
            "INSERT OR IGNORE INTO managed_overrides (managed_device_id, override_id, kind, received_at) "
            "VALUES (?, ?, ?, ?)",
            (phone.id, override.id, override.kind, db.now_iso()),
        ).rowcount == 1

    def _act(self, phone: ManagedPhone, override: PhoneOverride, label: str) -> str:
        """Does what the parent did, inside receive()'s transaction; the message for Events."""
        if override.kind == EXTRA_TIME:
            return self._extra_time(phone, override, label)
        if override.kind == HOLD_ENDED:
            return self._hold_ended(phone, override, label)
        return self._screen_time_off(phone, override, label)

    def _extra_time(self, phone: ManagedPhone, override: PhoneOverride, label: str) -> str:
        person = self._conn.execute(
            "SELECT u.id, u.display_name FROM devices d JOIN users u ON u.id = d.user_id WHERE d.id = ?",
            (phone.device_id,),
        ).fetchone()
        if person is None:
            return f"A parent added time on {label} itself, but the phone has no person: nothing to count it against."
        try:
            day = self._day.reported(override.day or "")
        except ServiceError:
            return f"A parent added time on {label} itself for {override.day}, too late to count."

        minutes = min(override.minutes or 0, UNLIMITED)
        ExtraTime(self._conn, person["id"]).insert(day, override.package, minutes, on_phone=True)
        what = override.package or "the whole phone"
        amount = "no limit for the rest of the day" if minutes >= UNLIMITED else f"{minutes} minutes"
        return f"A parent added {amount} on {label} itself, for {person['display_name']} ({what})."

    def _hold_ended(self, phone: ManagedPhone, override: PhoneOverride, label: str) -> str:
        row = self._conn.execute("SELECT hold, hold_at FROM managed_devices WHERE id = ?", (phone.id,)).fetchone()
        if row is None or row["hold"] is None:
            return f"A parent ended the pause or lock on {label} itself (it had already ended on the dashboard)."

        name = _HOLD_NAMES.get(row["hold"], row["hold"])
        if not self._ends(override, row["hold_at"]):
            return (f"A parent ended an earlier pause or lock on {label} itself; the {name} set on the dashboard "
                    "after it stays.")

        self._conn.execute("UPDATE managed_devices SET hold = NULL, hold_at = NULL WHERE id = ?", (phone.id,))
        return f"A parent ended the {name} on {label} itself."

    @staticmethod
    def _ends(override: PhoneOverride, hold_at: str | None) -> bool:
        """Whether the pause or lock on now, set at `hold_at`, is the one the parent ended."""
        if override.hold_since is not None:
            return override.hold_since == hold_at

        return hold_at is None or hold_at <= _iso(override.at_ms)

    def _screen_time_off(self, phone: ManagedPhone, override: PhoneOverride, label: str) -> str:
        asked = datetime.fromtimestamp((override.until_ms or 0) / 1000, tz=timezone.utc)
        until = min(asked, (self._now or datetime.now(timezone.utc)) + _LONGEST_OFF)
        local = until.astimezone(ZoneInfo(self._day.time_zone()))
        ScreenTimeOff(self._conn).set(phone.device_id, until)
        return f"A parent turned bedtime and downtime off on {label} itself until {clock_label(local)}."

    def _label(self, device_id: int) -> str:
        return DeviceLabel(self._conn).of(device_id)


def _iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

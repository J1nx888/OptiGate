"""Live network-card loss monitoring on System > Health (internal #148):
the on/off switch, and what the Network card shows of the per-second rows
dashboard/nic_live_recorder.py stores.

Turning it on sets nic_live_until an hour ahead; it is off again from then
on without anything having to run. The rows stay 24 hours either way.
"""
from __future__ import annotations

import calendar
import time
from dataclasses import dataclass

import db
import diagnostic_poller_status
import nic_live_recorder
from services.result import Notice, ServiceError
from services.timefmt import iso_utc

DURATION_SECONDS = 3600
# The chart covers the newest half hour of samples; the table every second
# with losses still stored, newest first, up to LOSSY_SHOWN.
CHART_SECONDS = 30 * 60
LOSSY_SHOWN = 500
# Worth a look: losses while the card was carrying less than half its
# busiest second in the chart, or losses RUN_SECONDS seconds in a row.
# Losses in a short burst at full speed are the normal case (the internal development log,
# 2026-10-02); losses at light traffic, or that go on, aren't.
MODERATE_SHARE = 0.5
RUN_SECONDS = 3


@dataclass(frozen=True)
class Second:
    at: str
    packets: int
    lost: int


class NicLiveMonitor:
    """The switch and the card's view, on one connection."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def on(self, now_iso: str | None = None) -> bool:
        return nic_live_recorder.monitoring_on(self._conn, now_iso)

    def until(self) -> str | None:
        return db.get_setting(self._conn, nic_live_recorder.UNTIL_SETTING, "") or None

    def turn_on(self) -> Notice:
        if diagnostic_poller_status.status()["state"] != "running":
            raise ServiceError(
                "health.nic_live.no_collector",
                "Live monitoring reads the diagnostics collector's samples, and it isn't running.",
                status=409,
            )
        now = db.now_iso()
        db.set_setting(self._conn, nic_live_recorder.STARTED_SETTING, now)
        db.set_setting(self._conn, nic_live_recorder.UNTIL_SETTING,
                       nic_live_recorder.shift(now, DURATION_SECONDS))
        return Notice("health.nic_live.on",
                      "Live monitoring is on. The first seconds appear within a few seconds; "
                      "it turns itself off in an hour.")

    def turn_off(self) -> Notice:
        if self.on():
            db.set_setting(self._conn, nic_live_recorder.UNTIL_SETTING, db.now_iso())
        return Notice("health.nic_live.off",
                      "Live monitoring is off. Its samples stay for 24 hours.")

    def minutes_left(self, now_iso: str | None = None) -> int:
        until = self.until()
        if not until or not self.on(now_iso):
            return 0
        now = now_iso or db.now_iso()
        seconds = _epoch(until) - _epoch(now)
        return max(1, -(-int(seconds) // 60))

    def summary(self) -> dict:
        """What System > Health (and so the sidebar) needs: no rows."""
        return {"on": self.on(), "minutes_left": self.minutes_left()}

    def view(self) -> dict:
        on = self.on()
        newest = self._conn.execute("SELECT MAX(second) FROM nic_live_samples").fetchone()[0]
        chart = []
        if newest:
            chart = self._seconds("WHERE second >= ? ORDER BY second",
                                  (nic_live_recorder.shift(newest, -CHART_SECONDS),))
        flagged = flagged_seconds(chart)
        lossy = self._seconds(f"WHERE rx_missed + rx_dropped > 0 ORDER BY second DESC LIMIT {LOSSY_SHOWN}", ())
        total, lossy_total = self._conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(rx_missed + rx_dropped > 0), 0) FROM nic_live_samples").fetchone()
        return {
            "on": on,
            "minutes_left": self.minutes_left(),
            "until": iso_utc(self.until()) if on else None,
            "started_at": iso_utc(db.get_setting(self._conn, nic_live_recorder.STARTED_SETTING, "") or None),
            "duration_seconds": DURATION_SECONDS,
            "total": total,
            "lossy_total": lossy_total,
            "chart": [{"at": iso_utc(s.at), "packets": s.packets, "lost": s.lost} for s in chart],
            "lossy": [{"at": iso_utc(s.at), "packets": s.packets, "lost": s.lost, "flagged": s.at in flagged}
                      for s in lossy],
        }

    def _seconds(self, where: str, params: tuple) -> list[Second]:
        return [Second(r["second"], r["rx_packets"], r["rx_missed"] + r["rx_dropped"]) for r in self._conn.execute(
            f"SELECT second, rx_packets, rx_missed, rx_dropped FROM nic_live_samples {where}", params)]


def flagged_seconds(seconds: list[Second]) -> set[str]:
    """The seconds with losses worth a look (MODERATE_SHARE, RUN_SECONDS),
    from `seconds` in time order."""
    peak = max((s.packets for s in seconds), default=0)
    flagged = {s.at for s in seconds if s.lost and s.packets < peak * MODERATE_SHARE}
    run: list[Second] = []
    for s in seconds:
        if s.lost and run and _epoch(s.at) - _epoch(run[-1].at) == 1:
            run.append(s)
        else:
            run = [s] if s.lost else []
        if len(run) >= RUN_SECONDS:
            flagged.update(r.at for r in run)
    return flagged


def _epoch(iso: str) -> float:
    return calendar.timegm(time.strptime(iso, "%Y-%m-%dT%H:%M:%SZ"))

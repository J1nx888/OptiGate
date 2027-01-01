"""Past broadcasts whose player didn't start on the Watch page (internal #332),
by who it happened to: one child's report never hides a broadcast from
another (internal #823)."""
from __future__ import annotations

import sqlite3

import db


class WontPlayMarks:
    """tw_broadcast_wont_play. `requester`: watch_viewer.Viewer.requester."""

    _THEIRS = "user_id IS ? AND device_id IS ?"

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def of(self, requester: tuple[int | None, int | None]) -> set[str]:
        """The broadcasts marked for them."""
        rows = self._conn.execute(f"SELECT video_id FROM tw_broadcast_wont_play WHERE {self._THEIRS}", requester)
        return {row["video_id"] for row in rows}

    def add(self, requester: tuple[int | None, int | None], video_id: str) -> None:
        self._conn.execute(
            "INSERT INTO tw_broadcast_wont_play (video_id, user_id, device_id, reported_at) VALUES (?, ?, ?, ?)",
            (video_id, *requester, db.now_iso()))

    def clear(self, video_ids: list[str]) -> None:
        """For everyone."""
        self._conn.executemany("DELETE FROM tw_broadcast_wont_play WHERE video_id = ?",
                               [(video_id,) for video_id in video_ids])

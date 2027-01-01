"""Kids' requests waiting for a parent on each integration folder's own page
(common/integration_folders.py's `pending_requests`)."""
from __future__ import annotations

import sqlite3

import integration_folders


class FolderRequests:
    """How many wait, by folder."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def counts(self) -> dict[str, int]:
        return {
            name: module.pending_requests(self._conn)
            for name, module in integration_folders.FOLDERS.modules("webapi")
            if hasattr(module, "pending_requests")
        }

    def beyond_report(self) -> dict[str, int]:
        """The folders with any waiting that the Report doesn't list too: a
        folder with its own Approve there (report_approve.py) keeps its
        requests as Report rows, so counting both would count them twice."""
        on_report = {name for name, _module in integration_folders.FOLDERS.modules("report_approve")}
        return {name: count for name, count in self.counts().items() if count and name not in on_report}

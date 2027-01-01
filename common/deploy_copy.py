#!/usr/bin/env python3
"""The database copy made before a deploy, without what safety scanning
found (internal #534, the internal design notes 7.2): those rows are about
a child and go after 14 days, and a copy has no such limit. The copy is
rebuilt, so no deleted row is left in its free pages, and only then gets
its name.

    docker exec optigate-dashboard python3 /app/deploy_copy.py <label>
"""
from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

import db


class DeployCopy:
    """One copy of a database, beside it, named by its label."""

    LEFT_OUT = ("managed_safety_media", "managed_safety_alerts")

    _LABEL = re.compile(r"[A-Za-z0-9-]{1,64}")
    _PARTIAL = ".partial"

    def __init__(self, database: Path, label: str) -> None:
        if not self._LABEL.fullmatch(label):
            raise ValueError("a label is letters, digits and dashes")
        self._database = database
        self.path = database.with_name(f"{database.name}.{label}")
        self._partial = self.path.with_name(self.path.name + self._PARTIAL)

    def make(self) -> Path:
        if self.path.exists() or self._partial.exists():
            raise FileExistsError(f"{self.path} or its partial copy is already there")

        try:
            self._copy()
            self._leave_out()
            self._partial.rename(self.path)
        except BaseException:
            self._partial.unlink(missing_ok=True)
            raise

        return self.path

    def _copy(self) -> None:
        source, target = sqlite3.connect(self._database), sqlite3.connect(self._partial)
        try:
            source.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")
        finally:
            target.close()
            source.close()

    def _leave_out(self) -> None:
        conn = sqlite3.connect(self._partial, isolation_level=None)
        try:
            conn.execute("PRAGMA secure_delete=ON")
            present = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            for table in self.LEFT_OUT:
                if table in present:
                    conn.execute(f"DELETE FROM {table}")
            conn.execute("VACUUM")
            result = conn.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            conn.close()

        if result != "ok":
            raise RuntimeError(f"the copy failed its integrity check: {result}")


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    print(DeployCopy(Path(db.DB_PATH), argv[1]).make())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

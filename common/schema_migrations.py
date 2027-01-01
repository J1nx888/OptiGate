#!/usr/bin/env python3
"""Numbered schema migrations (internal #185, the internal database review Phase 4).

Each Migration runs once, in its own BEGIN IMMEDIATE, and records its
number in the same transaction. The core schema's number is SQLite's
`PRAGMA user_version`; an integration folder's is its row in
`integration_schema_versions`, so a folder added to an up-to-date database
still gets its migrations. A database with nothing pending is only read:
no write lock at start.

A migration that rebuilds a parent table sets `rebuilds_parent`: it runs
with foreign keys off (they can't be switched inside a transaction), and
`PRAGMA foreign_key_check` must come back empty before it commits. Use
TableRebuild for the rebuild itself.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Callable, Iterable, Protocol


class MigrationError(RuntimeError):
    """A migration left the database in a state it must not commit."""


@dataclass(frozen=True)
class Migration:
    number: int
    name: str
    apply: Callable[[sqlite3.Connection], None]
    rebuilds_parent: bool = False

    def __post_init__(self) -> None:
        if self.number < 1:
            raise ValueError("a migration's number starts at 1")
        if not self.name.strip():
            raise ValueError("a migration needs a name")


class SchemaVersion(Protocol):
    def read(self, conn: sqlite3.Connection) -> int: ...

    def write(self, conn: sqlite3.Connection, number: int) -> None: ...


class CoreVersion:
    """The core schema's number: `PRAGMA user_version`, which commits and
    rolls back with the transaction that sets it."""

    def read(self, conn: sqlite3.Connection) -> int:
        return conn.execute("PRAGMA user_version").fetchone()[0]

    def write(self, conn: sqlite3.Connection, number: int) -> None:
        conn.execute(f"PRAGMA user_version = {int(number)}")


class FolderVersion:
    """An integration folder's number, in integration_schema_versions."""

    def __init__(self, folder: str) -> None:
        if not folder:
            raise ValueError("FolderVersion needs a folder name")
        self._folder = folder

    def read(self, conn: sqlite3.Connection) -> int:
        row = conn.execute(
            "SELECT version FROM integration_schema_versions WHERE folder = ?", (self._folder,)
        ).fetchone()
        return 0 if row is None else row[0]

    def write(self, conn: sqlite3.Connection, number: int) -> None:
        conn.execute(
            "INSERT INTO integration_schema_versions (folder, version) VALUES (?, ?) "
            "ON CONFLICT(folder) DO UPDATE SET version = excluded.version",
            (self._folder, number),
        )


class MigrationRunner:
    """Applies the migrations a database hasn't had yet, in number order."""

    def __init__(self, migrations: Iterable[Migration], version: SchemaVersion) -> None:
        self._migrations = tuple(sorted(migrations, key=lambda migration: migration.number))
        numbers = [migration.number for migration in self._migrations]

        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(f"migrations must be numbered 1, 2, 3 ... without gaps: {numbers}")

        self._version = version

    @property
    def latest(self) -> int:
        return len(self._migrations)

    def pending(self, conn: sqlite3.Connection) -> tuple[Migration, ...]:
        current = self._version.read(conn)
        return tuple(migration for migration in self._migrations if migration.number > current)

    def run(self, conn: sqlite3.Connection) -> list[int]:
        """The numbers applied by this call. Another process may have
        applied one while this one waited for the lock: it is then skipped."""
        applied = []

        for migration in self.pending(conn):
            if self._apply(conn, migration):
                applied.append(migration.number)

        return applied

    def _apply(self, conn: sqlite3.Connection, migration: Migration) -> bool:
        if migration.rebuilds_parent:
            conn.execute("PRAGMA foreign_keys=OFF")

        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                if self._version.read(conn) >= migration.number:
                    conn.rollback()
                    return False

                broken = self._broken_references(conn) if migration.rebuilds_parent else set()
                migration.apply(conn)

                if migration.rebuilds_parent:
                    self._check_foreign_keys(conn, migration, broken)

                self._version.write(conn, migration.number)
            except BaseException:
                conn.rollback()
                raise

            conn.commit()
            return True
        finally:
            if migration.rebuilds_parent:
                conn.execute("PRAGMA foreign_keys=ON")

    @staticmethod
    def _broken_references(conn: sqlite3.Connection) -> set[tuple]:
        return {tuple(row) for row in conn.execute("PRAGMA foreign_key_check")}

    @classmethod
    def _check_foreign_keys(cls, conn: sqlite3.Connection, migration: Migration, before: set[tuple]) -> None:
        """A reference broken `before` isn't the migration's doing, and must not keep OptiGate from starting."""
        broken = cls._broken_references(conn) - before
        if broken:
            tables = sorted({row[0] for row in broken})
            raise MigrationError(
                f"migration {migration.number} ({migration.name}) left {len(broken)} broken references in {tables}"
            )


class TableRebuild:
    """Rebuilds one table to a new definition, SQLite's documented way
    (https://www.sqlite.org/lang_altertable.html, "Making Other Kinds Of
    Table Schema Changes"): create the new table under a temporary name,
    copy the shared columns, drop the old table, rename the new one into
    place, then recreate the old table's indexes and triggers. Renaming
    the new table (never the old one) keeps every child's REFERENCES
    pointing at the right name: since SQLite 3.26 a rename rewrites them.

    A table another table references only inside a Migration with
    `rebuilds_parent`: with foreign keys on, dropping it would
    cascade-delete its children. One nothing references can be rebuilt
    with them on (db._widen_check())."""

    _TEMPORARY_SUFFIX = "__rebuild"

    def __init__(self, table: str, create_sql: str) -> None:
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", table):
            raise ValueError(f"not a table name: {table!r}")

        statement = re.compile(rf"\s*CREATE TABLE (IF NOT EXISTS )?{table}\s*\(", re.IGNORECASE)
        if statement.match(create_sql) is None:
            raise ValueError(f"create_sql must be a CREATE TABLE {table} statement")

        self._table = table
        self._create_sql = create_sql
        self._statement = statement

    def apply(self, conn: sqlite3.Connection) -> None:
        if conn.execute("PRAGMA foreign_keys").fetchone()[0] and self._referenced(conn):
            raise MigrationError(f"rebuilding {self._table} with foreign keys on would delete its children")

        temporary = self._table + self._TEMPORARY_SUFFIX
        dependents = [
            row[0] for row in conn.execute(
                "SELECT sql FROM sqlite_master WHERE tbl_name = ? AND type IN ('index', 'trigger') AND sql IS NOT NULL",
                (self._table,),
            )
        ]
        old_columns = self._columns(conn, self._table)

        conn.execute(self._statement.sub(f"CREATE TABLE {temporary} (", self._create_sql, count=1))
        shared = ", ".join(column for column in self._columns(conn, temporary) if column in old_columns)
        conn.execute(f"INSERT INTO {temporary} ({shared}) SELECT {shared} FROM {self._table}")
        conn.execute(f"DROP TABLE {self._table}")
        conn.execute(f"ALTER TABLE {temporary} RENAME TO {self._table}")

        for sql in dependents:
            conn.execute(sql)

    def _referenced(self, conn: sqlite3.Connection) -> bool:
        """Whether any table has a foreign key to this one."""
        return conn.execute(
            "SELECT 1 FROM sqlite_master m, pragma_foreign_key_list(m.name) f "
            "WHERE m.type = 'table' AND f.\"table\" = ? LIMIT 1", (self._table,),
        ).fetchone() is not None

    @staticmethod
    def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
        return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]

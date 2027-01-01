"""System -> Network -> Local DNS names: the admin's own names (a printer, a NAS) that OptiGate's DNS
server answers itself for every device, after OptiGate's own denies (docs/features/dns-filtering.md,
"Local names"). controller/dns_policy.py writes the rows into policy.json; changes reach devices only
while the interception profile runs, which each notice's follow-up says."""
from __future__ import annotations

import ipaddress
import os
import sqlite3

import db
import optigate_rewrite
from dns_local_names import LocalName
from services.dns_apply import apply_note
from services.result import Notice, ServiceError, not_found

_CONFLICT = 409
_IPV6 = 6


class LocalNameInput:
    """A name and its answer as typed, normalized and checked: lower case, without trailing dots."""

    def __init__(self, name: str, answer: str) -> None:
        self.entry = LocalName(self._name(name), self._answer(answer))

    @staticmethod
    def _name(raw: str) -> str:
        """A host name or *.<host name>."""
        name = (raw or "").strip().lower().rstrip(".")
        if not LocalName.is_name(name):
            raise ServiceError("local_names.bad_name",
                               "Enter a host name like printer.home, or *.lab.home for every name under lab.home.",
                               field="name")
        return name

    @staticmethod
    def _answer(raw: str) -> str:
        """An IPv4 address or a host name."""
        answer = (raw or "").strip().lower().rstrip(".")
        if LocalName.is_address(answer) or LocalName.is_host(answer):
            return answer

        try:
            is_ipv6 = ipaddress.ip_address(answer).version == _IPV6
        except ValueError:
            is_ipv6 = False
        if is_ipv6:
            raise ServiceError("local_names.ipv6", "OptiGate filters IPv4 only: enter an IPv4 address.",
                               field="answer")
        raise ServiceError("local_names.bad_answer", "Enter an IPv4 address or a host name.", field="answer")


class LocalNames:
    """The dns_local_names rows the admin sees and changes."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def view(self) -> dict:
        """Every row by name, plus OptiGate's own hostname and the address the policy answers it with
        (None when DASHBOARD_URL isn't a plain IPv4 address: then the hostname isn't answered)."""
        rows = self._conn.execute("SELECT id, name, answer, note FROM dns_local_names ORDER BY name").fetchall()
        return {
            "items": [{"id": r["id"], "name": r["name"], "answer": r["answer"], "note": r["note"] or ""} for r in rows],
            "optigate_hostname": db.optigate_hostname(self._conn),
            "optigate_address": optigate_rewrite.parse_block_page_ip(os.environ.get("DASHBOARD_URL")),
        }

    def add(self, name: str, answer: str, note: str = "") -> Notice:
        """One new local name. OptiGate's own hostname is refused: the policy always answers it with the
        dashboard's address."""
        entry = LocalNameInput(name, answer).entry
        if entry.name == db.optigate_hostname(self._conn):
            raise ServiceError("local_names.reserved",
                               f"{entry.name} is OptiGate's own address (System > Settings).",
                               params={"name": entry.name}, field="name")
        if entry.is_self_alias():
            raise ServiceError("local_names.self", "A name can't point at itself.", field="answer")

        with db.transaction(self._conn):
            if self._conn.execute("SELECT 1 FROM dns_local_names WHERE name = ?", (entry.name,)).fetchone():
                raise ServiceError("local_names.duplicate", f"{entry.name} is already listed.",
                                   params={"name": entry.name}, status=_CONFLICT, field="name")
            self._conn.execute(
                "INSERT INTO dns_local_names (name, answer, note, created_at) VALUES (?, ?, ?, ?)",
                (entry.name, entry.answer, (note or "").strip() or None, db.now_iso()),
            )
        return Notice("local_names.added", f"Added {entry.name}.", {"name": entry.name},
                      followup=apply_note(self._conn))

    def delete(self, name_id: int) -> Notice:
        row = self._conn.execute("SELECT name FROM dns_local_names WHERE id = ?", (name_id,)).fetchone()
        if row is None:
            raise not_found("local_names.not_found", "That name no longer exists.")

        self._conn.execute("DELETE FROM dns_local_names WHERE id = ?", (name_id,))
        return Notice("local_names.deleted", f"Removed {row['name']}.", {"name": row["name"]},
                      followup=apply_note(self._conn))

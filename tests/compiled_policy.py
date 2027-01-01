"""The DNS policy the controller compiles for a test's household, and the OptiGate DNS App's answer to
one lookup under it: tests/dns_contract/build_fixture.py's reference_decide(), the decision order in
plain Python, over category set files exported to a directory of the test's own."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import dns_policy
import dns_sets
from dns_contract import build_fixture as contract


class CompiledPolicy:
    def __init__(self, conn: sqlite3.Connection, directory: Path, now: datetime, block_page_ip: str | None = None) -> None:
        self._directory = directory
        sets = dns_sets.CategorySetExporter(str(directory))
        self._policy = dns_policy.PolicyCompiler(conn, block_page_ip, sets=sets).compile(now)

    @property
    def policy(self) -> dict:
        return self._policy

    def decide(self, client: str, name: str, qtype: str = "A") -> dict:
        return contract.reference_decide(self._policy, client, name, qtype, self._directory)

    def blocks(self, client: str, name: str, qtype: str = "A") -> bool:
        return self.decide(client, name, qtype)["kind"] == "block"

    def category_blocks(self, client: str, name: str) -> bool:
        """Whether a category blocks the name for the client, whatever the rules before it decide."""
        without_rules = {**self._policy, "rules": []}
        return "category" in contract.reference_decide(without_rules, client, name, "A", self._directory)

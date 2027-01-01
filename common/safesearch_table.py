#!/usr/bin/env python3
"""The search engines whose SafeSearch OptiGate forces over DNS: each engine's exact hosts and the
safe name they are answered with (a CNAME). The table is common/data/safesearch.json, written from
each engine's own documentation (its `sources`), never from another product's rule files; Google's hosts
come from a dated snapshot of https://www.google.com/supported_domains.

The controller turns the enabled engines into policy.json's SafeSearch rewrites
(controller/dns_policy.py); the dashboard lists them in Settings > Filtering.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from pathlib import Path

import db

ENGINES_SETTING = "safesearch_engines"

# common/data next to this module; the dashboard and controller images copy it to /app/data.
DATA_DIR = Path(__file__).resolve().parent / "data"

_ENGINE_ID = re.compile(r"[a-z]+")
_HOST = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+")


_shared: dict[Path, tuple[tuple, "SafeSearchTable"]] = {}
_shared_lock = threading.Lock()


def _signature(files: tuple[Path, ...]) -> tuple:
    stats = [path.stat() for path in files]
    return tuple((stat.st_mtime_ns, stat.st_size) for stat in stats)


def shared(data_dir: Path = DATA_DIR) -> SafeSearchTable:
    """The table for data_dir, read and checked once, and again only when one of its files changes
    (an image rebuild, a refreshed Google snapshot), so the controller's 10 s policy cycle and each
    Settings view don't re-read it. Raises as SafeSearchTable does; a failed read isn't kept."""
    key = data_dir.resolve()

    with _shared_lock:
        known = _shared.get(key)

        if known is not None:
            try:
                if _signature(known[1].files) == known[0]:
                    return known[1]
            except OSError:
                pass  # a file went away: read again, which raises the real reason

        table = SafeSearchTable(data_dir)
        _shared[key] = (_signature(table.files), table)
        return table


class SafeSearchTable:
    """The engines of safesearch.json in file order, checked when read: each has a label, one CNAME
    target, at least one host and at least one https source, and no host belongs to two engines."""

    def __init__(self, data_dir: Path = DATA_DIR) -> None:
        document = json.loads((data_dir / "safesearch.json").read_text(encoding="utf-8"))
        owners: dict[str, str] = {}
        engines: dict[str, dict] = {}
        # Every file this table was read from, so shared() can tell when one changed.
        self.files: tuple[Path, ...] = (data_dir / "safesearch.json",)

        if not isinstance(document, dict) or not isinstance(document.get("engines"), dict):
            raise ValueError("safesearch.json: needs an \"engines\" object")

        for engine_id, spec in document["engines"].items():
            if not isinstance(spec, dict) or not isinstance(spec.get("target", {}), dict):
                raise ValueError(f"safesearch.json: {engine_id} must be an object with a target object")
            if spec.get("hosts_file") is not None:
                self.files += (data_dir / spec["hosts_file"],)
            hosts = sorted(set(spec.get("hosts", [])) | self._listed_hosts(data_dir, spec.get("hosts_file")))
            self._check(engine_id, spec, hosts)

            for host in hosts:
                if host in owners:
                    raise ValueError(f"safesearch.json: {host} is listed by both {owners[host]} and {engine_id}")
                owners[host] = engine_id

            engines[engine_id] = {"label": spec["label"], "cname": spec["target"]["cname"], "hosts": tuple(hosts)}

        self._engines = engines

    def engines(self) -> dict[str, dict]:
        """{engine id: {"label", "target": {"cname"}, "hosts": sorted list}}, in file order."""
        return {
            engine_id: {
                "label": engine["label"],
                "target": {"cname": engine["cname"]},
                "hosts": list(engine["hosts"]),
            }
            for engine_id, engine in self._engines.items()
        }

    def enabled_engine_ids(self, conn: sqlite3.Connection) -> list[str]:
        """The engines SafeSearch covers, in file order: all of them while the setting is unset, else
        the ids it lists (comma-separated; an empty value means none, unknown ids are ignored)."""
        chosen = db.get_setting(conn, ENGINES_SETTING)

        if chosen is None:
            return list(self._engines)

        wanted = set(chosen.split(","))
        return [engine_id for engine_id in self._engines if engine_id in wanted]

    def rewrites(self, conn: sqlite3.Connection) -> list[dict]:
        """policy.json's safesearch.rewrites: one {"engine", "hosts", "cname"} per enabled engine."""
        return [self._rewrite(engine_id) for engine_id in self.enabled_engine_ids(conn)]

    def _rewrite(self, engine_id: str) -> dict:
        engine = self._engines[engine_id]
        return {"engine": engine_id, "hosts": list(engine["hosts"]), "cname": engine["cname"]}

    @staticmethod
    def _listed_hosts(data_dir: Path, hosts_file: str | None) -> set[str]:
        """A hosts file: '#' comment lines, then entries such as `.google.co.uk`, each answered as its
        www host."""
        if hosts_file is None:
            return set()

        hosts: set[str] = set()

        for line in (data_dir / hosts_file).read_text(encoding="utf-8").splitlines():
            line = line.strip()

            if not line or line.startswith("#"):
                continue

            for entry in line.split():
                if not entry.startswith("."):
                    raise ValueError(f"{hosts_file}: {entry!r} doesn't start with a dot")
                hosts.add("www" + entry)

        return hosts

    @staticmethod
    def _check(engine_id: str, spec: dict, hosts: list[str]) -> None:
        if not _ENGINE_ID.fullmatch(engine_id):
            raise ValueError(f"safesearch.json: engine id {engine_id!r} must be lower-case letters")

        if not spec.get("label"):
            raise ValueError(f"safesearch.json: {engine_id} has no label")

        target = spec.get("target", {})
        if set(target) != {"cname"} or not _HOST.fullmatch(target["cname"]):
            raise ValueError(f"safesearch.json: {engine_id} needs one target, a lower-case cname")

        if not hosts or not all(_HOST.fullmatch(host) for host in hosts):
            raise ValueError(f"safesearch.json: {engine_id} needs lower-case hosts")

        sources = spec.get("sources", [])
        if not sources or not all(source.startswith("https://") for source in sources):
            raise ValueError(f"safesearch.json: {engine_id} needs the vendor documentation it comes from")

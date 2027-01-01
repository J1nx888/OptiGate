#!/usr/bin/env python3
"""Shared stdin/stdout loop for the Squid helper scripts.

Squid speaks one line protocol to every ``external_acl_type`` helper: one
request per line, fields separated by a single space, reply ``OK`` or
``ERR`` flushed immediately. The two helpers (sni, authz) differ only in
the field count and the decision function -- everything else lived
duplicated in each ``main()`` before this module.

``external_acl_type`` percent-encodes every field, so each one is decoded.
It leaves a "%" that is already there as it is, so a decoded address is not
always the one Squid sends on: each field keeps what Squid wrote (Field).
"""
from __future__ import annotations

import sys
import urllib.parse
from typing import Callable

import db
from access_log_writer import AccessLogWriter, Decision


class Field(str):
    """One field of a helper's line: the decoded text, and in `raw` what
    Squid wrote. An address checked by its exact form is judged on `raw`
    (internal #612): decoded, an encoded "?" hides the rest of the path."""

    __slots__ = ("raw",)

    raw: str

    def __new__(cls, raw: str) -> Field:
        field = super().__new__(cls, urllib.parse.unquote(raw))
        field.raw = raw
        return field

    def __getnewargs__(self) -> tuple[str]:
        # A copy starts from `raw` too, or it would be decoded twice.
        return (self.raw,)


def run(
    name: str,
    field_count: int,
    handler: Callable[..., Decision],
) -> int:
    """Drive the Squid helper protocol until stdin closes.

    name                 label used in stderr diagnostics.
    field_count          number of space-separated fields expected per line.
    handler              called as ``handler(conn, *fields) -> Decision``.
                         Squid gets the verdict first; the decision's log
                         rows are queued afterwards (internal #166).
    """
    # No db.init_db() here (internal #64): proxy/entrypoint.sh runs it once
    # before Squid starts. Squid spawns helpers on demand, and each one
    # running the migration under BEGIN IMMEDIATE blocked on (or held) the
    # write lock at exactly the moment it should be answering.
    conn = db.get_conn()
    writer = AccessLogWriter(db.get_conn)

    try:
        for line in sys.stdin:
            line = line.rstrip("\n").rstrip("\r")
            parts = line.split()
            if len(parts) != field_count:
                sys.stdout.write("ERR\n")
                sys.stdout.flush()
                continue
            parts = [Field(p) for p in parts]
            try:
                decision = handler(conn, *parts)
            except Exception as exc:  # one bad line must never kill the helper
                print(f"{name} error: {exc}", file=sys.stderr, flush=True)
                decision = Decision.deny()

            # Only a real Decision that allows is OK; anything else fails closed.
            allowed = isinstance(decision, Decision) and decision.allowed is True
            sys.stdout.write("OK\n" if allowed else "ERR\n")
            sys.stdout.flush()
            _queue_log_rows(name, writer, decision)
    finally:
        writer.close()

    return 0


def _queue_log_rows(name: str, writer: AccessLogWriter, decision: Decision) -> None:
    """After the reply: nothing here can change or delay a verdict."""
    try:
        for entry in decision.entries:
            writer.submit(entry)
    except Exception as exc:  # noqa: BLE001 -- logging never kills the helper (internal #64)
        print(f"{name} log error: {exc}", file=sys.stderr, flush=True)

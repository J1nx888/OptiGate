"""Runs a Squid helper handler the way common/squid_helper.py's loop
does, minus the queue: takes the verdict, then writes the decision's log
rows straight away so a test can read them back."""
from __future__ import annotations

from dataclasses import asdict

import logging_util
from access_log_writer import Decision


def decided(handler, conn, *args) -> bool:
    decision = handler(conn, *args)
    assert isinstance(decision, Decision), f"{handler.__name__} must return a Decision, got {decision!r}"

    for entry in decision.entries:
        logging_util.write_access(conn, **asdict(entry))

    return decision.allowed

"""Runs a Squid helper handler the way common/squid_helper.py's loop
does, minus the queue: takes the verdict, then writes the decision's log
rows straight away so a test can read them back."""
from __future__ import annotations

from dataclasses import asdict

from urllib.parse import quote

import logging_util
from access_log_writer import Decision
from squid_helper import Field

# What Squid leaves as it is in a helper's line. "%" is one of them: it
# escapes what is unsafe and never an address's own encoding (internal #612,
# seen on a real Squid).
_LEFT_ALONE = "%!*(),$&;=:@/?+-._"


def as_squid_writes(value: str) -> Field:
    """`value` as a helper's handler gets it from Squid."""
    return Field(quote(value, safe=_LEFT_ALONE).replace("~", "%7E"))


def decided_as_squid_asks(handler, conn, *args: str) -> bool:
    """decided(), each argument a field of a line as Squid writes it."""
    return decided(handler, conn, *(as_squid_writes(arg) for arg in args))


def decided(handler, conn, *args) -> bool:
    decision = handler(conn, *args)
    assert isinstance(decision, Decision), f"{handler.__name__} must return a Decision, got {decision!r}"

    for entry in decision.entries:
        logging_util.write_access(conn, **asdict(entry))

    return decision.allowed

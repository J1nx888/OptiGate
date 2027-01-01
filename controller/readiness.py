#!/usr/bin/env python3
"""Blocks controller startup on its real dependencies actually
answering, not just on their containers having started (`depends_on`
only guarantees the latter).

The ARP worker's Unix socket is REQUIRED -- the control loop cannot do
anything without it. wait_for_worker() below retries for a bounded
time and then re-raises, so a genuinely-broken worker still surfaces
as a process exit (Docker's `restart: unless-stopped` catches that)
-- it just turns the ordinary "arp-worker hasn't created its socket
file yet" startup race into a fast in-process retry instead of a full
container restart cycle.

Technitium needs no gate here: controller/technitium_sync.py and
controller/dns_policy.py retry on their own schedules, and policy.json
waits on the optigate_dns volume until the DNS App reads it.
"""
from __future__ import annotations

import logging
import time

from ipc_client import WorkerClient

log = logging.getLogger("controller.readiness")


def wait_for_worker(
    socket_path: str,
    timeout: float = 30.0,
    poll_interval: float = 0.5,
    connect_timeout: float = 5.0,
    sleep=time.sleep,
    now=time.monotonic,
) -> WorkerClient:
    """Retries WorkerClient.connect(socket_path) until it succeeds or
    `timeout` seconds have elapsed. Raises the last OSError seen
    (FileNotFoundError if the socket doesn't exist yet,
    ConnectionRefusedError if it exists but nothing is listening,
    ...) once the deadline passes -- deliberately not silent about a
    dependency that's still unreachable after 30s of retrying; that is
    a real problem, not an ordinary startup race.

    `sleep`/`now` are injectable purely for fast, deterministic tests --
    every caller besides tests should use the defaults.
    """
    deadline = now() + timeout
    attempt = 0
    while True:
        attempt += 1
        try:
            return WorkerClient.connect(socket_path, timeout=connect_timeout)
        except OSError as exc:
            if now() >= deadline:
                log.warning(
                    "giving up waiting for worker socket %s after %d attempt(s): %s",
                    socket_path, attempt, exc,
                )
                raise
            log.info(
                "worker socket %s not ready yet (attempt %d): %s -- retrying",
                socket_path, attempt, exc,
            )
            sleep(poll_interval)


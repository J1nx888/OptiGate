#!/usr/bin/env python3
"""Entrypoint for the interception-controller.

Wires a WorkerClient, a desired-state source, reconcile(), and the
heartbeat pacer together into the control loop: versioned Unix-socket
IPC, generations, leases, idempotent reconciliation, systemd
sd_notify/watchdog integration, interception_runtime health reporting,
and computing/publishing the DesiredPolicy blob phase3/nftables-manager
reads.

Deployed live as the interception profile (controller/Dockerfile,
docker-compose.yml's controller service). The gateway is still passed
in on the command line rather than resolved live -- verifying it's the
right gateway over a real ARP exchange stays the ARP worker's own job
at startup (see phase3/arp-worker/internal/worker/safety.go's
ResolveGateway). The control loop DOES use it for a second, different purpose,
though: gateway_keepalive.run_loop() periodically nudges it to keep the
KERNEL's own neighbor-table entry resolved, since arp-worker's
raw-socket verification never touches that table at all -- see that
module's own docstring for the real incident this closes. See
the internal design notes.

The parts: controller_arguments.py (flags), controller_startup.py (the
database and which loops run), controller_options.py, worker_link.py
(heartbeat, reconnects, one reconcile cycle) and background_tasks.py.
"""
from __future__ import annotations

import logging
import signal
import sqlite3
import sys
import time
from pathlib import Path
from typing import Callable

# common/*.py lives in ../common relative to this file when run from a
# repo checkout. controller/Dockerfile instead flat-copies common/*.py
# alongside controller/*.py into one directory,
# matching proxy/Dockerfile and dashboard/Dockerfile's own pattern --
# in that layout ../common doesn't exist, but it doesn't need to:
# Python already puts this script's own directory (where the flat-
# copied common/*.py sit) on sys.path[0] by default. Only insert the
# repo-checkout path when it's actually there, so both layouts work.
_common_dir = Path(__file__).resolve().parent.parent / "common"
if _common_dir.is_dir():
    sys.path.insert(0, str(_common_dir))

import readiness
import sdnotify
from background_tasks import BackgroundTasks, ControllerTasks, LoopEvents
from newcomers import Newcomers
from controller_arguments import ControllerArguments
from controller_options import ControllerOptions
from controller_startup import ControllerStartup
from ipc_client import WorkerConnectionError
from lease import HeartbeatPacer
from reconcile import AppliedState, DesiredState
from worker_link import ArpSendHealth, ReconcileCycle, WorkerLink

log = logging.getLogger("controller")


class ControlLoop:
    """The main control loop; runs until SIGTERM or SIGINT.

    It waits for the worker's socket, starts the heartbeat and every background loop, then runs one
    ReconcileCycle per poll interval. A dead socket, found by a cycle or by a heartbeat, gets one
    reconnect attempt per iteration, which the poll interval rate-limits. The signal handlers are
    installed here so a test can run the loop against a real worker socket.
    """

    def __init__(
        self,
        options: ControllerOptions,
        desired_state_provider: Callable[[], DesiredState],
        health_conn: sqlite3.Connection | None = None,
        policy_conn: sqlite3.Connection | None = None,
    ) -> None:
        self._options = options
        self._cycle = ReconcileCycle(desired_state_provider, health_conn, policy_conn)
        self._health_conn = health_conn
        self._stop_requested = False

    def run(self) -> None:
        options = self._options
        client = readiness.wait_for_worker(options.socket_path, timeout=options.worker_ready_timeout)
        arp_health = ArpSendHealth()
        newcomers = Newcomers()
        link = WorkerLink(options.socket_path, client, arp_health, self._health_conn, newcomers)

        signal.signal(signal.SIGTERM, self._request_stop)
        signal.signal(signal.SIGINT, self._request_stop)

        pacer = HeartbeatPacer(options.heartbeat_interval, link.heartbeat, on_error=link.heartbeat_failed)
        pacer.start()
        tasks = BackgroundTasks(LoopEvents(log))
        try:
            ControllerTasks(options, arp_health, tasks, newcomers).start()
            sdnotify.ready()
            self._loop(link, arp_health)
        finally:
            pacer.stop()
            tasks.stop_all()
            link.close()

    def _request_stop(self, signum, frame) -> None:  # noqa: ARG002 -- the signal handler signature
        self._stop_requested = True

    def _loop(self, link: WorkerLink, arp_health: ArpSendHealth) -> None:
        applied: AppliedState | None = None
        while not self._stop_requested:
            if link.found_dead():
                if link.reconnect("detected via a failed heartbeat"):
                    applied = None
            else:
                try:
                    applied = self._cycle.run(link.client, applied, arp_health.consecutive_failures)
                except WorkerConnectionError as exc:
                    if link.reconnect(str(exc)):
                        applied = None
                link.report_repair_only()
            time.sleep(self._options.poll_interval)


def main(argv: list[str] | None = None) -> int:
    args = ControllerArguments(__doc__).parse(argv)
    logging.basicConfig(level=logging.INFO)

    plan = ControllerStartup(args).plan()
    ControlLoop(plan.options, plan.desired_state_provider, plan.conn, plan.conn).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""The controller's side of the arp-worker socket: the heartbeat, reconnecting and one reconcile cycle.

ReconcileCycle is the single writer of interception_runtime's mode: the heartbeat thread only records
what it saw (a dead socket, a lease-expiry fault, ARP send failures) and the main thread reports it.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
from typing import Callable

import health
import sdnotify
import system_events
from ipc_client import WorkerClient, WorkerConnectionError, WorkerError
from newcomers import Newcomers
from reconcile import AppliedState, DesiredState, reconcile

log = logging.getLogger("controller")

# Consecutive ARP send failures (reported in each heartbeat ack) before a cycle reports fail_open even
# though the socket is healthy. The worker sends for every target each 2 s tick, so 3 trips within a few
# ticks of a real outage (the bound interface down) without flapping on one dropped frame.
ARP_SEND_FAILURE_THRESHOLD = 3

# The worker's unsolicited lease-expiry fault: it has already restored real MACs and stopped poisoning.
REPAIR_ONLY_ACTION = "entering_repair_only_mode"


class ArpSendHealth:
    """What the latest heartbeat ack said about ARP sends.

    Written by the heartbeat thread and read by the main thread and the stall detector. Each ack
    replaces one dict in a single assignment, which the GIL makes atomic, so readers never see half
    of an update.
    """

    def __init__(self) -> None:
        self._latest = {"consecutive_failures": 0, "sent_counters": {}, "sent_counters_at": None}

    def record(self, consecutive_failures: int, sent_counters: dict) -> None:
        self._latest = {
            "consecutive_failures": consecutive_failures,
            "sent_counters": sent_counters,
            "sent_counters_at": time.time(),
        }

    @property
    def consecutive_failures(self) -> int:
        return self._latest["consecutive_failures"]

    def snapshot(self) -> dict:
        return dict(self._latest)


class WorkerLink:
    """One arp-worker connection, replaced when it dies.

    The heartbeat is what notices a dead worker: with an unchanged desired state a cycle never touches
    the socket. A heartbeat that races a reconnect may hit the closed client; it is logged and the
    next heartbeat uses the new one.
    """

    def __init__(
        self,
        socket_path: str,
        client: WorkerClient,
        arp_health: ArpSendHealth,
        health_conn: sqlite3.Connection | None,
        newcomers: Newcomers,
    ) -> None:
        if not socket_path:
            raise ValueError("the worker link needs the worker's socket path")
        self._socket_path = socket_path
        self._client = client
        self._arp_health = arp_health
        self._health_conn = health_conn
        self._newcomers = newcomers
        self._sequence = 0
        self._dead = threading.Event()
        self._repair_reason: str | None = None

    @property
    def client(self) -> WorkerClient:
        return self._client

    def heartbeat(self) -> None:
        self._sequence += 1
        ack = self._client.heartbeat(self._sequence)
        self._arp_health.record(ack.consecutive_send_failures, ack.sent_counters)
        self._newcomers.report(ack.unknown_requesters)
        sdnotify.watchdog()

    def heartbeat_failed(self, exc: Exception) -> None:
        log.warning("heartbeat failed: %s", exc)
        if isinstance(exc, WorkerConnectionError):
            self._dead.set()
        elif isinstance(exc, WorkerError) and exc.action == REPAIR_ONLY_ACTION:
            self._repair_reason = str(exc)
        self._log_heartbeat_event(exc)

    def found_dead(self) -> bool:
        """True once after a heartbeat found the socket dead."""
        if not self._dead.is_set():
            return False
        self._dead.clear()
        return True

    def reconnect(self, reason: str) -> bool:
        """Closes the dead client and tries one new connection; True when it connected. A new
        connection may be a brand-new worker process, so the caller starts again from no generation."""
        log.warning("worker connection lost (%s) -- attempting to reconnect", reason)
        self._client.close()
        connected = self._connect()
        if self._health_conn is not None:
            # Nothing listening means no worker, so nothing is intercepted. A worker that answers may
            # be the old one, with its targets, or a new one with none: the next cycle settles it.
            health.report_fail_open(
                self._health_conn, f"worker connection lost: {reason}",
                still_intercepting=None if connected else False,
            )
        return connected

    def _connect(self) -> bool:
        try:
            self._client = WorkerClient.connect(self._socket_path)
        except OSError as exc:
            log.warning("reconnect attempt failed, will retry next cycle: %s", exc)
            return False
        log.info("reconnected to worker")
        return True

    def report_repair_only(self) -> None:
        """Reports a lease-expiry fault a heartbeat received; runs on the main thread."""
        reason = self._repair_reason
        if reason is None:
            return
        self._repair_reason = None
        if self._health_conn is not None:
            health.report_repair_only(self._health_conn, reason)

    def close(self) -> None:
        try:
            self._client.shutdown("controller_requested")
        except WorkerConnectionError:
            pass
        self._client.close()

    @staticmethod
    def _log_heartbeat_event(exc: Exception) -> None:
        """An Events row for each failed heartbeat; no recovery row, the Health page already shows it."""
        import db

        conn = None
        try:
            conn = db.get_conn()
            system_events.log_event(conn, "controller_heartbeat", "error", f"heartbeat failed: {exc}")
        finally:
            if conn is not None:
                conn.close()


class ReconcileCycle:
    """One reconcile, policy and health pass of the main loop.

    A failure is logged and reported as health rather than raised, except WorkerConnectionError: only
    the loop, which owns the WorkerLink, can reconnect.
    """

    def __init__(
        self,
        desired_state_provider: Callable[[], DesiredState],
        health_conn: sqlite3.Connection | None,
        policy_conn: sqlite3.Connection | None,
    ) -> None:
        if desired_state_provider is None:
            raise ValueError("a reconcile cycle needs a desired-state source")
        self._desired_state_provider = desired_state_provider
        self._health_conn = health_conn
        self._policy_conn = policy_conn

    def run(
        self,
        client: WorkerClient,
        applied: AppliedState | None,
        consecutive_send_failures: int = 0,
    ) -> AppliedState | None:
        """Returns the (possibly unchanged) applied state to pass back next cycle.
        consecutive_send_failures comes from the last heartbeat, not a new request."""
        try:
            desired = self._desired_state_provider()
            # Before arp-worker, which may refuse the device list: a pause must never wait for it (internal #823).
            policy_error = self._policy_failure(desired)
            applied = self._apply(client, applied, desired)
            if policy_error is not None:
                raise policy_error
            if self._health_conn is not None:
                self._report_health(applied, consecutive_send_failures)
        except WorkerConnectionError:
            raise
        except WorkerError as exc:
            if exc.action == REPAIR_ONLY_ACTION and self._health_conn is not None:
                log.warning("reconcile cycle failed: %s", exc)
                health.report_repair_only(self._health_conn, str(exc))
            else:
                self._report_failed_cycle(exc, applied, consecutive_send_failures)
        except Exception as exc:  # noqa: BLE001 -- one bad cycle must not stop the controller
            self._report_failed_cycle(exc, applied, consecutive_send_failures)

        return applied

    def _report_failed_cycle(
        self, exc: Exception, applied: AppliedState | None, consecutive_send_failures: int,
    ) -> None:
        """The heartbeat keeps the worker's lease through a failed cycle, so it goes on with the
        targets it has, unless its ARP sends fail. With nothing applied on this connection yet, what
        it has isn't known."""
        log.warning("reconcile cycle failed: %s", exc)
        if self._health_conn is None:
            return
        if consecutive_send_failures >= ARP_SEND_FAILURE_THRESHOLD:
            still_intercepting = False
        else:
            still_intercepting = None if applied is None else bool(applied.desired.targets)
        health.report_fail_open(self._health_conn, str(exc), still_intercepting=still_intercepting)

    @staticmethod
    def _apply(client: WorkerClient, applied: AppliedState | None, desired: DesiredState) -> AppliedState | None:
        next_gen = reconcile(applied, desired)
        if next_gen is None:
            return applied

        result = client.replace_targets(next_gen, desired.gateway, list(desired.targets), desired.full_duplex)
        if result.resolution_failures:
            log.warning("worker rejected some targets: %s", result.resolution_failures)
        log.info("applied generation %d (%d targets)", next_gen, result.target_count)
        return AppliedState(generation=next_gen, desired=desired)

    def _policy_failure(self, desired: DesiredState) -> Exception | None:
        """Writes the policy; what went wrong is returned, so arp-worker still gets its device list."""
        if self._policy_conn is None:
            return None
        try:
            self._write_policy(desired)
        except Exception as exc:  # noqa: BLE001 -- run() reports it once the worker has its list
            log.warning("policy not written: %s", exc)
            return exc
        return None

    def _write_policy(self, desired: DesiredState) -> None:
        """nftables-manager reads DesiredPolicy from the DB, so writing it every cycle is the only push."""
        import interception_off
        from policy_state import compute_desired_policy, write_desired_policy

        # A timed off from the dashboard that has ended is cleared and logged here (internal #142).
        interception_off.end_if_due(self._policy_conn)
        # The gateway is never a household device.
        gateway_ips = frozenset(ip for ip in [desired.gateway.ip if desired.gateway else None] if ip)
        write_desired_policy(
            self._policy_conn,
            compute_desired_policy(self._policy_conn, exclude_ips=gateway_ips),
            interception_off=interception_off.read(self._policy_conn) is not None,
        )

    def _report_health(self, applied: AppliedState | None, consecutive_send_failures: int) -> None:
        generation = applied.generation if applied else 0
        if consecutive_send_failures >= ARP_SEND_FAILURE_THRESHOLD:
            health.report_fail_open(
                self._health_conn,
                f"arp-worker: {consecutive_send_failures} consecutive ARP send "
                "failures (the bound network interface is likely down)",
                applied_generation=generation,
                still_intercepting=False,
            )
        else:
            health.report_healthy(self._health_conn, generation)

#!/usr/bin/env python3
"""Client for sni-router's HAProxy runtime admin socket (the `stats
socket ... level admin` UNIX socket configured in
sni-router/haproxy.cfg.template).

Shared between `controller/sni_router_sync.py` (which drives the live
domain-list sync via `show acl` and `prepare`/`add`/`commit acl`) and
`dashboard/dashboard.py` (which does a best-effort, read-only `show
stat` for the Health page's own live traffic summary) -- same
placement precedent as common/adguard_client.py, the shared AdGuard
HTTP client used by both controller/adguard_sync.py and
dashboard/dashboard.py/dashboard/adguard_config_sync.py.
"""
from __future__ import annotations

import socket

# Shared by controller/sni_router_sync.py (the writer) and
# dashboard/dashboard.py (a best-effort, read-only "show stat" reader
# for the Health page) so both always agree on where sni-router's
# admin socket actually lives, instead of two independently-maintained
# copies of the same path string.
# Its own volume (optigate_sni_router_run), not optigate_run: see
# docker-compose.yml, internal #92.
DEFAULT_ADMIN_SOCKET_PATH = "/run/sni-router/haproxy-admin.sock"


class HAProxyAdminError(RuntimeError):
    """Raised for any failure talking to HAProxy's runtime admin socket
    -- unreachable, or a command HAProxy itself rejected. Callers must
    treat this the same way every other periodic loop/best-effort read
    in this codebase treats a transient failure: log it and move on,
    never crash the caller over it."""


class HAProxyAdminConnectionError(HAProxyAdminError):
    """Raised specifically when the underlying socket itself is the
    problem (connect/send/recv failure) -- as opposed to a healthy
    connection carrying a command HAProxy rejected. Mirrors
    controller/ipc_client.py's WorkerError/WorkerConnectionError split,
    for the same reason: a caller could in principle react differently
    to "the socket is dead" versus "HAProxy is up but unhappy with what
    I sent it.\""""


class HAProxyAdminClient:
    """One-shot connections to HAProxy's runtime admin socket -- one
    command per connection, mirroring the plain `echo "<command>" |
    socat unix-connect:<path> -` usage HAProxy's own docs describe,
    rather than its "prompt" mode's interactive multi-command protocol
    (whose exact response framing was not independently verified live
    against a real instance, unlike this plain single-command form --
    see the internal development log's Phase 0 writeup for this project's own standing
    practice of not trusting an unverified protocol detail). Reconnecting
    per command is negligible overhead at this call volume (a handful of
    commands per controller sync cycle, plus an occasional dashboard
    page load).
    """

    def __init__(self, socket_path: str, timeout: float = 5.0) -> None:
        self._socket_path = socket_path
        self._timeout = timeout

    @property
    def socket_path(self) -> str:
        return self._socket_path

    def command(self, line: str) -> str:
        """Sends one command line, returns HAProxy's full text response
        (read until the socket closes, matching the runtime API's own
        one-command-per-connection convention). HAProxy reports a
        rejected command as reply text, not a connection error, so this
        does not raise for it -- use command_ok() where success means an
        empty reply."""
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self._timeout)
        try:
            sock.connect(self._socket_path)
        except OSError as exc:
            raise HAProxyAdminConnectionError(f"connect to {self._socket_path} failed: {exc}") from exc
        try:
            try:
                sock.sendall(line.encode("utf-8") + b"\n")
            except OSError as exc:
                raise HAProxyAdminConnectionError(f"send failed: {exc}") from exc
            chunks: list[bytes] = []
            while True:
                try:
                    chunk = sock.recv(65536)
                except OSError as exc:
                    raise HAProxyAdminConnectionError(f"recv failed: {exc}") from exc
                if not chunk:
                    break
                chunks.append(chunk)
            return b"".join(chunks).decode("utf-8", errors="replace")
        finally:
            sock.close()

    def command_ok(self, line: str) -> None:
        """Like command(), for commands whose success reply is empty
        (`add acl`, `commit acl`, ...): any non-blank reply is HAProxy
        rejecting the command, raised as HAProxyAdminError instead of
        being silently discarded (internal #50)."""
        reply = self.command(line)
        if reply.strip():
            raise HAProxyAdminError(f"HAProxy rejected {line.split(' ', 1)[0]!r} command: {reply.strip()}")


def escape_cli_arg(value: str) -> str:
    r"""Escapes one argument for HAProxy's CLI parser, which treats a
    backslash as an escape character and splits on spaces and ';'.
    Verified live on HAProxy 2.6 (internal #50): `add acl ... x\.com` stored
    `x.com`, silently turning every escaped dot in a pushed ACL regex into
    a wildcard. Doubling backslashes and escaping ';'/space makes the
    argument arrive verbatim."""
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(" ", "\\ ")

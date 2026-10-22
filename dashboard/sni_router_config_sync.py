#!/usr/bin/env python3
"""Writes sni-router's own HAProxy stats-page credential directly into
its stats-auth.cfg file -- the only way to change it, since HAProxy has
no REST API of its own to update auth credentials live (the same class
of limitation dashboard/adguard_config_sync.py's own module docstring
documents for AdGuard's REST API, just for a different third-party
service).

**Why a `userlist` block, not a bare `stats auth user:pass` line**:
the original design wrote a bare `stats auth` line, meant to apply to
the `frontend sni_router_stats` section declared in the OTHER file
(sni-router/entrypoint.sh's own assembled haproxy.cfg, loaded as the
first `-f` argument). Confirmed live 2026-09-20 in production that this
does not work at all: HAProxy does not carry a frontend's section
context across a file boundary the way a single multi-line file would,
and re-declaring `frontend sni_router_stats` a second time in THIS file
to "continue" it is a hard duplicate-name error, not a continuation --
either way, a fatal config-parse error that crash-looped the whole
`sni-router` service the very first time a real (non-empty) credential
was ever written here. A `userlist` is a different, independently-named
section type, so declaring one here doesn't collide with the frontend
in the other file at all -- haproxy.cfg.template's own `frontend
sni_router_stats` references it purely by name via `http_auth()`,
regardless of which `-f` file actually declared it. Confirmed live via
a real running HAProxy instance (401 with no/wrong credentials, 200
with the right one) before this fix shipped.

**How it takes effect (internal #132)**: sni-router applies it by itself.
A watcher in sni-router/entrypoint.sh notices the file changed within
about 2 seconds, checks it with `haproxy -c`, and gracefully reloads
HAProxy (master-worker mode, so in-flight connections carry on); a file
HAProxy rejects is never loaded, and the previous login stays in force.
It records the outcome in stats-auth.status next to this file, which
wait_for_apply() reads so the admin is told which happened. The
dashboard still needs no Docker socket access -- restarting another
container from here would be a far larger privilege grant than the
scoped, data-only volume mount this module uses.

**Hashed, in single quotes (internal #56):** the line is
`user '<name>' password '<bcrypt hash>'`. HAProxy's `password` keyword
takes a crypt(3) hash, and Debian's libcrypt (libxcrypt) in the
sni-router image verifies bcrypt. This used to be `insecure-password
"<plaintext>"`: inside double quotes HAProxy expands `$NAME`, so a `$`
in the admin password was either silently expanded away or a fatal
parse error that crash-looped sni-router (and with it every SSL-Bump
device's HTTPS). Single quotes do no expansion, and the admin password
is no longer stored in plain text anywhere. Confirmed live on the VM
(HAProxy 2.6): the config parses, and `Summer2026$` logs in (200) while
wrong passwords get 401.
"""
from __future__ import annotations

import hashlib
import os
import time

import bcrypt

DEFAULT_STATS_AUTH_PATH = "/config/sni_router/stats-auth.cfg"
# Written by sni-router's watcher (sni-router/entrypoint.sh): one line,
# "<applied|rejected> <sha256 of stats-auth.cfg> <UTC time> [detail]".
DEFAULT_STATUS_PATH = "/config/sni_router/stats-auth.status"


class SniRouterConfigSyncError(RuntimeError):
    """Raised for a failure writing stats-auth.cfg -- callers
    (update_admin()) must treat this as best-effort and never let it
    block the dashboard's own password change from saving; see that
    route's own try/except."""


def _single_quoted(value: str, field_name: str) -> str:
    """Single-quotes a value for HAProxy's config tokenizer, which does no
    `$` expansion or escape processing inside single quotes (internal #56). A
    `'` or newline can't be represented there, so they're refused."""
    for bad_char, description in (("'", "a single quote"), ("\n", "a newline")):
        if bad_char in value:
            raise SniRouterConfigSyncError(f"{field_name} contains {description}, which this can't safely quote")
    return f"'{value}'"


def sync_sni_router_credentials(username: str, password: str, path: str = DEFAULT_STATS_AUTH_PATH) -> str:
    """Rewrites stats-auth.cfg to carry a `userlist` block for
    sni-router's own HAProxy stats page (see
    sni-router/haproxy.cfg.template's `frontend sni_router_stats`,
    which references this userlist by name via an `http_auth()` ACL, and
    sni-router/entrypoint.sh, which assembles the final config from that
    template plus this file, loaded as a second `-f` argument -- kept
    separate from the routing config specifically so a credential write
    here never touches, or risks corrupting, that file).

    Returns the SHA-256 of what was written, for wait_for_apply().
    Raises SniRouterConfigSyncError (never a bare exception type) on
    any failure.
    """
    quoted_username = _single_quoted(username, "username")
    if len(password.encode("utf-8")) > 72:
        raise SniRouterConfigSyncError("the password is longer than bcrypt's 72-byte limit")
    password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=10)).decode("ascii")
    tmp_path = f"{path}.tmp"
    try:
        # Created 0600 (owner only), even though it now holds only a hash
        # (internal #67). sni-router's HAProxy runs as root, so it can read it.
        content = (
            "userlist sni_router_stats_users\n"
            f"    user {quoted_username} password {_single_quoted(password_hash, 'hash')}\n"
        ).encode("utf-8")
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(content)
        try:
            os.chmod(tmp_path, 0o600)  # in case the tmp file already existed with a wider mode
        except OSError:
            pass  # e.g. Windows in local dev
        os.replace(tmp_path, path)
    except OSError as exc:
        raise SniRouterConfigSyncError(f"couldn't write {path}: {exc}") from exc
    return hashlib.sha256(content).hexdigest()


def read_status(path: str = DEFAULT_STATUS_PATH) -> dict | None:
    """sni-router's last recorded outcome for stats-auth.cfg, or None when
    there's none (an sni-router from before internal #132, or not started)."""
    try:
        with open(path, encoding="utf-8") as f:
            line = f.readline().strip()
    except OSError:
        return None
    parts = line.split(" ", 3)
    if len(parts) < 3 or parts[0] not in ("applied", "rejected"):
        return None
    return {"state": parts[0], "sha256": parts[1], "at": parts[2], "detail": parts[3] if len(parts) > 3 else ""}


def wait_for_apply(sha256: str, timeout: float = 6.0, path: str = DEFAULT_STATUS_PATH,
                   poll: float = 0.25) -> str:
    """Waits for sni-router to report on the file written with this
    `sha256`: returns "applied", "rejected", or "pending" if it hasn't
    said within `timeout` seconds (its watcher checks every 2 s). With no
    sni-router volume mounted at all, nothing will ever answer, so that
    is "pending" straight away."""
    if not os.path.isdir(os.path.dirname(path) or "."):
        return "pending"
    deadline = time.monotonic() + timeout
    while True:
        status = read_status(path)
        if status is not None and status["sha256"] == sha256:
            return status["state"]
        if time.monotonic() >= deadline:
            return "pending"
        time.sleep(poll)

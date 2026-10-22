#!/usr/bin/env python3
"""Hands AdGuard Home a new admin credential for its own entrypoint to
apply -- the only way to actually change it.

AdGuard Home's REST API has no password field: `PUT
/control/profile/update`'s `ProfileInfo` request schema has only
`name`/`language`/`theme`. The credential lives in AdGuardHome.yaml
(`users[0]`, a bcrypt hash) and AdGuard only reads that file at startup.

This used to edit AdGuardHome.yaml directly underneath the running
AdGuard. Confirmed live 2026-09-27 (internal #55): AdGuard re-serialises its
in-memory config, old hash included, on its next config save (e.g. the
controller pushing rules), silently reverting the change before anyone
restarted it. So now the dashboard only writes the new username and
hash to a handoff file (PENDING_LOGIN_NAME, next to AdGuardHome.yaml).
adguard/entrypoint.sh pre-creates that file writable by group 13, and
its repair loop notices content within ~5s, stops AdGuard, writes the
credential into AdGuardHome.yaml while nothing can overwrite it, and
starts AdGuard again. No Docker socket access is needed, and the admin
no longer has to restart the `adguard` container by hand.

AdGuard stores `users[].password` as a bcrypt hash (`$2a$10$...`). Go's
`golang.org/x/crypto/bcrypt` (what AdGuard Home uses) and Python's
`bcrypt` package both implement the same standardized algorithm; the
`$2a$`/`$2b$` prefix difference (Python's default) is a historical
null-termination detail that doesn't affect verification in either
library.

**Single-admin-user assumption**: this project only ever creates ONE
AdGuard user (`adguard/entrypoint.sh`'s first-boot bootstrap). If
`users` has more than one entry, only the FIRST is updated.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Callable, TypeVar

import bcrypt

log = logging.getLogger("dashboard.adguard_config_sync")

DEFAULT_CONF_PATH = Path("/opt/adguardhome/conf/AdGuardHome.yaml")

# The handoff file adguard/entrypoint.sh applies (see the module docstring).
# Must match PENDING in that script.
PENDING_LOGIN_NAME = "optigate-pending-login"

# bcrypt only hashes the first 72 bytes of a password, and bcrypt 5 raises
# ValueError for anything longer (internal #117).
MAX_PASSWORD_BYTES = 72

# AdGuard resets file permissions in its conf directory back to 0600 at
# startup (its "permcheck") and when it saves its config.
# adguard/entrypoint.sh runs a background repair loop (re-applies access
# every 5s), but that still leaves a narrow window -- up to one poll
# interval wide -- where a write here could land between a reset and the
# next repair tick. _with_permission_retry below covers that residual
# window, so the two fixes together make the failure effectively
# unreachable rather than just less likely.
_PERMISSION_RETRY_ATTEMPTS = 3
_PERMISSION_RETRY_DELAY_SECONDS = 2.0

_T = TypeVar("_T")


def _with_permission_retry(action: Callable[[], _T]) -> _T:
    """Calls `action()`, retrying briefly on PermissionError only -- see
    the module-level comment above for why this narrow race exists even
    with adguard/entrypoint.sh's own repair loop in place. Any other
    exception -- including FileNotFoundError, a DIFFERENT OSError
    subclass, not a PermissionError one -- propagates immediately,
    unretried: a missing file is a real, non-transient problem retrying
    on a timer would never fix."""
    last_exc: PermissionError | None = None
    for attempt in range(_PERMISSION_RETRY_ATTEMPTS):
        try:
            return action()
        except PermissionError as exc:
            last_exc = exc
            if attempt < _PERMISSION_RETRY_ATTEMPTS - 1:
                time.sleep(_PERMISSION_RETRY_DELAY_SECONDS)
    assert last_exc is not None  # loop always either returns or sets this
    raise last_exc


class AdGuardConfigSyncError(RuntimeError):
    """Raised when the new credential couldn't be handed to AdGuard --
    callers (update_admin()) must treat this as best-effort and never let
    it block the dashboard's own password change from saving; see that
    route's own try/except."""


def sync_adguard_credentials(username: str, password: str, conf_path: Path = DEFAULT_CONF_PATH) -> None:
    """Writes `username` and a fresh bcrypt hash of `password` to the
    handoff file next to `conf_path`, for adguard/entrypoint.sh to apply
    within a few seconds (see the module docstring). Raises
    AdGuardConfigSyncError (never a bare exception type) when AdGuard
    hasn't configured itself yet, the handoff file doesn't exist (an
    adguard container from before this change), the password is longer
    than bcrypt allows, or the write fails. Silent on success -- the
    change is queued, not yet live."""
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        # bcrypt 5 raises ValueError past 72 bytes (4.x silently truncated);
        # update_admin() checks this first, this is the backstop (internal #117).
        raise AdGuardConfigSyncError(f"password is longer than bcrypt's {MAX_PASSWORD_BYTES}-byte limit")
    if not conf_path.exists():
        raise AdGuardConfigSyncError(
            f"{conf_path} doesn't exist yet -- adguard hasn't booted/configured itself, "
            "or this dashboard container doesn't have the config volume mounted"
        )
    pending = conf_path.parent / PENDING_LOGIN_NAME
    if not pending.exists():
        raise AdGuardConfigSyncError(
            f"{pending} doesn't exist -- the adguard container predates this version; "
            "rebuild and restart it, then save the password again"
        )

    password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=10)).decode("ascii")
    # One JSON string per line: a valid YAML double-quoted scalar for the
    # name (whatever characters it has), then the hash.
    content = f"{json.dumps(username)}\n{password_hash}\n"

    def _write() -> None:
        # Truncate and rewrite in place: the conf directory belongs to
        # AdGuard's own user, so the dashboard can't create a temp file
        # there to rename over this one.
        with open(pending, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)

    try:
        _with_permission_retry(_write)
    except OSError as exc:
        raise AdGuardConfigSyncError(f"couldn't write {pending}: {exc}") from exc

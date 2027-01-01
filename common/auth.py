#!/usr/bin/env python3
"""PBKDF2-SHA256 password hashing, used for the dashboard admin login and
kids' captive-portal logins. Stdlib-only because common/ is also copied into
the proxy container, which must never need pip.
"""
from __future__ import annotations

import hashlib
import hmac
import os

ITERATIONS = 260_000
# Far above any hash this code writes; a larger count in a stored hash would stall every sign-in.
MAX_ITERATIONS = 10 * ITERATIONS
ALGORITHM = "pbkdf2_sha256"


def hash_password(password: str) -> str:
    salt = os.urandom(16).hex()
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), ITERATIONS)
    return f"{ALGORITHM}${ITERATIONS}${salt}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    """False for a wrong password and for a hash that isn't one of ours: a
    damaged or restored value must not raise or stall (internal #463)."""
    try:
        algorithm, iterations_s, salt_hex, expected_hex = encoded.split("$", 3)
        iterations = int(iterations_s)
        salt = bytes.fromhex(salt_hex)
    except (ValueError, AttributeError):
        return False
    if algorithm != ALGORITHM or not 1 <= iterations <= MAX_ITERATIONS:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(digest.hex(), expected_hex)


def verify_admin_credentials(
    username: str, password: str, expected_username: str | None, expected_hash: str | None
) -> bool:
    """The admin-credential check for the admin app's sign-in
    (`dashboard/webapi/auth_routes.py`, `POST /api/v1/auth/login`). (The
    captive portal's admin action used to share it; that action was
    removed in internal #43.) Kept in one place so
    exactly one function decides what counts as valid admin credentials.

    Deliberately takes the expected username/hash as plain arguments
    rather than a DB connection -- this module stays stdlib-only, zero
    external dependencies (see its own module docstring; the `proxy`
    container needs that to hold), so fetching `settings.admin_username`/
    `admin_password_hash` is the caller's job.

    `expected_username`/`expected_hash` being falsy (no admin account
    configured yet) always fails closed.
    """
    if not expected_username or not expected_hash:
        return False
    # Both checks always run, and the username compare is constant-time:
    # skipping the PBKDF2 hash for a wrong username made the response
    # measurably faster, revealing the admin username (internal #79).
    password_ok = verify_password(password, expected_hash)
    return admin_username_matches(username, expected_username) and password_ok


def admin_username_matches(username: str, expected_username: str | None) -> bool:
    """Constant-time, so its timing never reveals the admin username (internal #79)."""
    if not expected_username:
        return False
    return hmac.compare_digest(username.encode("utf-8"), expected_username.encode("utf-8"))

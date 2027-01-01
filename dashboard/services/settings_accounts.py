"""The logins OptiGate keeps: the dashboard's admin login, plus the start-up checks on how secrets
are stored.

Security: the admin password is stored only as a PBKDF2 hash (internal #81, #176)."""
from __future__ import annotations

import admin_sessions
import auth
import db
import stored_secrets
import system_events
from services import health
from services.result import Notice, ServiceError

FIRST_RUN_PASSWORD_VARIABLES = ("DASHBOARD_PASSWORD",)
# Characters below this, and DELETE, are control characters.
FIRST_PRINTABLE_CHARACTER = 32
DELETE_CHARACTER = 127


class AdminLogin:
    """The dashboard's own admin login."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def username(self) -> str:
        return db.get_setting(self._conn, "admin_username", "")

    def password_matches(self, password: str) -> bool:
        """Re-confirms the signed-in admin's password before a sensitive action. False when no admin login
        exists."""
        return auth.verify_password(password or "", db.get_setting(self._conn, "admin_password_hash", "") or "")

    def refused(self, *, client_ip: str) -> None:
        system_events.log_event(self._conn, "settings", "error",
                                f"Admin login change refused: wrong current password from {client_ip}.")

    def update(self, username: str, password: str, *, keep_token: str | None) -> Notice:
        """A blank password keeps the current one. A new password ends every other sign-in. Validated
        before anything is written (internal #117, #118)."""
        username = (username or "").strip()
        if not username:
            raise ServiceError("settings.admin.username_required", "Admin username can't be empty.",
                               field="admin_username")
        if ":" in username or any(self._is_control(ch) for ch in username):
            # HTTP Basic Auth splits "user:password" at the first colon (internal #118).
            raise ServiceError("settings.admin.username_invalid",
                               "The admin username can't contain a colon or control characters.",
                               field="admin_username")

        # Hashed before the write lock is taken: it is deliberately slow.
        password_hash = auth.hash_password(password) if password else None
        # One transaction: a new password must never be saved without the
        # other sign-ins being ended with it (internal #463).
        with db.transaction(self._conn):
            db.set_setting(self._conn, "admin_username", username)
            if password_hash:
                db.set_setting(self._conn, "admin_password_hash", password_hash)
                # A new password ends every other sign-in, including a stolen
                # session; the admin making the change stays signed in (the internal planning notes).
                admin_sessions.revoke_all(self._conn, keep_token=keep_token)
        return Notice("settings.admin.saved", "Saved.")

    @staticmethod
    def _is_control(ch: str) -> bool:
        return ord(ch) < FIRST_PRINTABLE_CHARACTER or ord(ch) == DELETE_CHARACTER


class StartupSecrets:
    """The dashboard's start-up checks on how secrets are stored (internal #176)."""

    def __init__(self, conn) -> None:
        self._conn = conn

    def encrypt(self) -> list[str]:
        """Encrypts a secret (the YouTube key, ...) still stored in plain text (an install from before
        internal #176); returns what it converted. Waits while an interception controller is running: it may
        still be an image from before this change, which can only read plain text. The controller converts
        them at its own start."""
        if health.interception_controller_is_up(self._conn):
            return []
        done = stored_secrets.encrypt_stored(self._conn)
        if done:
            system_events.log_event(self._conn, "stored_secrets", "info",
                                    f"Now stored encrypted in the database: {', '.join(done)} (internal #176).")
            self._conn.commit()
        return done

    def leftover_first_run_passwords(self, environ) -> list[str]:
        """The first-run password variables this container still holds although nothing reads them any
        more: the admin login is already in the database. setup.sh blanks them in .env; this is how a
        hand-made install finds out."""
        if not db.get_setting(self._conn, "admin_password_hash", ""):
            return []
        return [name for name in FIRST_RUN_PASSWORD_VARIABLES if environ.get(name)]

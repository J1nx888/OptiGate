"""Alerts on a child's device when a parent approves something (internal #265,
the internal design notes): the household and per-person switches, the
signing key, and each device's subscriptions. The sending is
dashboard/alert_sender.py.

Off means off: with the household switch off no subscription is kept,
nothing is offered to a device and the worker file is not served.
"""
from __future__ import annotations

import sqlite3

import db
import stored_secrets
from services.result import Notice, ServiceError, not_found
from services.web_push import PushEndpoint, PushKeys, VapidKey


class AlertKey:
    """The VAPID key pair, made the first time alerts are switched on."""

    NAME = "kids_alerts_vapid_key"

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get(self) -> VapidKey | None:
        stored = stored_secrets.get_secret(self._conn, self.NAME)

        return VapidKey.from_stored(stored) if stored else None

    def ensure(self) -> VapidKey:
        key = self.get()

        if key is None:
            key = VapidKey.generate()
            stored_secrets.set_secret(self._conn, self.NAME, key.stored())

        return key


class AlertSwitches:
    """The household switch, the lock-screen wording and who has alerts on."""

    SETTING = "kids_alerts"
    TEXT_SETTING = "kids_alerts_text"
    TEXT_TITLE = "title"
    TEXT_GENERIC = "generic"
    TEXTS = (TEXT_TITLE, TEXT_GENERIC)

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    @property
    def household_on(self) -> bool:
        return db.get_setting(self._conn, self.SETTING, "0") == "1"

    @property
    def generic_text(self) -> bool:
        return db.get_setting(self._conn, self.TEXT_SETTING, self.TEXT_TITLE) == self.TEXT_GENERIC

    def person_on(self, user_id: int | None) -> bool:
        if user_id is None:
            return False

        row = self._conn.execute("SELECT kids_alerts FROM users WHERE id = ?", (user_id,)).fetchone()

        return bool(row is not None and row["kids_alerts"])

    def on_for(self, user_id: int | None) -> bool:
        return self.household_on and self.person_on(user_id)

    def view(self) -> dict:
        people = self._conn.execute(
            "SELECT u.id, u.display_name, u.kids_alerts, "
            "(SELECT COUNT(DISTINCT s.device_id) FROM push_subscriptions s JOIN devices d ON d.id = s.device_id "
            "WHERE d.user_id = u.id) AS devices_on "
            "FROM users u ORDER BY u.display_name COLLATE NOCASE"
        ).fetchall()

        return {
            "enabled": self.household_on,
            "text": self.TEXT_GENERIC if self.generic_text else self.TEXT_TITLE,
            "people": [{"id": row["id"], "name": row["display_name"], "on": bool(row["kids_alerts"]),
                        "devices_on": row["devices_on"]} for row in people],
        }

    def update(self, enabled: bool, text: str, people: list[int]) -> Notice:
        """Switching on makes the key; switching off, for the household or a
        person, deletes the subscriptions it covered."""
        if text not in self.TEXTS:
            raise ServiceError("kids_alerts.bad_text", "Choose what the lock screen shows.", field="text")

        known = {row["id"] for row in self._conn.execute("SELECT id FROM users")}

        if not set(people) <= known:
            raise ServiceError("kids_alerts.unknown_person", "One of those people no longer exists.",
                               field="people")

        with db.transaction(self._conn):
            if enabled:
                self._ensure_key()

            db.set_setting(self._conn, self.SETTING, "1" if enabled else "0")
            db.set_setting(self._conn, self.TEXT_SETTING, text)

            for user_id in known:
                self._set_person(user_id, user_id in people)

            if not enabled:
                self._conn.execute("DELETE FROM push_subscriptions")

        if enabled:
            return Notice("kids_alerts.on", "Alerts are on.")

        return Notice("kids_alerts.off", "Alerts are off, and every device's alerts were removed.")

    def _ensure_key(self) -> None:
        try:
            AlertKey(self._conn).ensure()
        except stored_secrets.StoredSecretError as exc:
            raise ServiceError("kids_alerts.no_key", "OptiGate couldn't store the key alerts are signed with.",
                               status=500) from exc

    def set_person(self, user_id: int, on: bool) -> None:
        """Runs inside the caller's write."""
        self._set_person(user_id, on)

    def _set_person(self, user_id: int, on: bool) -> None:
        self._conn.execute("UPDATE users SET kids_alerts = ? WHERE id = ?", (1 if on else 0, user_id))

        if not on:
            self._conn.execute(
                "DELETE FROM push_subscriptions WHERE device_id IN (SELECT id FROM devices WHERE user_id = ?)",
                (user_id,),
            )


class DeviceAlerts:
    """One device's subscriptions: a browser, the installed app, one spare."""

    MAX = 3

    def __init__(self, conn: sqlite3.Connection, device_id: int) -> None:
        self._conn = conn
        self._device_id = device_id

    def add(self, endpoint: PushEndpoint, keys: PushKeys, installed: bool, user_id: int | None) -> None:
        """Stores or refreshes a subscription. What the person was already
        told about is not news to it, so it starts from now."""
        stamp = db.now_iso()

        with db.transaction(self._conn):
            self._conn.execute(
                "INSERT INTO push_subscriptions (device_id, user_id, endpoint, p256dh, auth, installed, told_through, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (endpoint) DO UPDATE SET device_id = excluded.device_id, user_id = excluded.user_id, "
                "p256dh = excluded.p256dh, auth = excluded.auth, installed = excluded.installed, "
                "told_through = CASE WHEN push_subscriptions.device_id = excluded.device_id "
                "AND push_subscriptions.user_id IS excluded.user_id THEN push_subscriptions.told_through "
                "ELSE excluded.told_through END, failures = 0, retry_after = NULL",
                (self._device_id, user_id, endpoint.url, keys.p256dh, keys.auth, 1 if installed else 0, stamp, stamp),
            )
            self._conn.execute(
                "DELETE FROM push_subscriptions WHERE device_id = ? AND id NOT IN "
                "(SELECT id FROM push_subscriptions WHERE device_id = ? ORDER BY created_at DESC, id DESC LIMIT ?)",
                (self._device_id, self._device_id, self.MAX),
            )

    def remove(self, endpoint: str) -> None:
        self._conn.execute(
            "DELETE FROM push_subscriptions WHERE device_id = ? AND endpoint = ?", (self._device_id, endpoint)
        )

    def count(self) -> int:
        return self._conn.execute(
            "SELECT COUNT(*) FROM push_subscriptions WHERE device_id = ?", (self._device_id,)
        ).fetchone()[0]

    def to_json(self) -> list[dict]:
        """For the parents' device page. The endpoint is never shown."""
        rows = self._conn.execute(
            "SELECT id, installed, created_at, last_sent_at FROM push_subscriptions WHERE device_id = ? "
            "ORDER BY created_at, id",
            (self._device_id,),
        ).fetchall()

        return [{"id": row["id"], "installed": bool(row["installed"]), "created_at": row["created_at"],
                 "last_sent_at": row["last_sent_at"]} for row in rows]

    def delete(self, subscription_id: int) -> Notice:
        removed = self._conn.execute(
            "DELETE FROM push_subscriptions WHERE id = ? AND device_id = ?", (subscription_id, self._device_id)
        ).rowcount

        if not removed:
            raise not_found("kids_alerts.not_found", "Those alerts were already removed.")

        return Notice("kids_alerts.removed", "Alerts removed from this device.")


class KidAlertsOffer:
    """What the Kids Dashboard's home answer says about alerts."""

    def __init__(self, conn: sqlite3.Connection, device_id: int, user_id: int | None) -> None:
        self._conn = conn
        self._device_id = device_id
        self._user_id = user_id

    def to_json(self) -> dict:
        key = AlertKey(self._conn).get() if AlertSwitches(self._conn).on_for(self._user_id) else None

        if key is None:
            return {"offered": False, "public_key": None, "subscribed": False}

        return {
            "offered": True,
            "public_key": key.public_key(),
            "subscribed": DeviceAlerts(self._conn, self._device_id).count() > 0,
        }

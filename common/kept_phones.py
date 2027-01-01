"""The managed phones a restore leaves alone (internal #819).

A managed phone's tunnel and enrolment live on the box, and its lockdown
lets it reach nothing else: a phone whose rows a restore deletes has no
internet, and no way to hear of it. So a restore keeps this box's managed
phones as they are now, whatever the backup says of them: keys, tunnel
address, and the live settings a backup leaves out on purpose (pause or
lock, safety scanning, location sharing, and what hangs from them).

A phone is kept when it can still reach the box afterwards:

- the restore leaves the box's tunnel key as it is, because the backup has
  no keys (configuration only) or the same one: a backup of this box; or
- the backup holds the very same enrolment, so it was made while the
  phone used the key the backup brings.

Any other is lost with the rest of this box's data: the backup is another
box's. survey() names both kinds before anything is written.

Kept rows are never deleted: detach() hangs them from a stand-in device
while the restore replaces the real ones, and reattach() hangs them from
the restored device with the phone's MAC. A phone set up since the backup
also keeps whose it is, and its device when the backup doesn't know it.
Runs inside the restore's transaction.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any

import db
import parent_secrets
import stored_secrets
import tunnel
from tunnel_key import BoxKey

_MANAGED_TABLE = "managed_devices"
_PEER_TABLE = "tunnel_peers"
_PHONE_TABLES = (_MANAGED_TABLE, _PEER_TABLE)

# What of a device isn't whose it is or how it is treated.
_IDENTITY_COLUMNS = ("id", "mac_address")


@dataclass(frozen=True)
class PhoneOutcome:
    """What a restore does to one phone managed now."""

    name: str
    kept: bool


@dataclass(frozen=True)
class _Phone:
    """A managed phone as it is now, before the restore."""

    device: dict[str, Any]
    username: str | None
    group_name: str | None
    signing_key: str
    public_key: str | None
    address: str | None
    parent_secret: str | None

    @property
    def device_id(self) -> int:
        return self.device["id"]

    @property
    def mac_address(self) -> str:
        return self.device["mac_address"]

    @property
    def name(self) -> str:
        return self.device["label"] or self.mac_address

    @property
    def stand_in_id(self) -> int:
        """No real device has a negative id."""
        return -self.device_id


class _BackupPhones:
    """The phones a backup brings, by MAC address and by their keys."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.device_ids = {row.get("mac_address"): row.get("id") for row in data["devices"]}
        peers = {row.get("device_id"): row.get("public_key") for row in data.get(_PEER_TABLE, [])}
        managed = {row.get("device_id"): row.get("signing_key") for row in data.get(_MANAGED_TABLE, [])}
        self._managed_ids = frozenset(managed)
        self._enrolments = frozenset((key, peers.get(device_id)) for device_id, key in managed.items())

    def has_enrolment(self, phone: _Phone) -> bool:
        return (phone.signing_key, phone.public_key) in self._enrolments

    def manages(self, phone: _Phone) -> bool:
        """Whether the phone's device was managed then, by these keys or older ones."""
        return self.device_ids.get(phone.mac_address) in self._managed_ids


class KeptPhones:
    """One restore's kept phones. `data` is the tables of a validated
    backup, `secrets` its decrypted settings, or None without any."""

    def __init__(self, conn: sqlite3.Connection, data: dict[str, Any], secrets: dict[str, Any] | None) -> None:
        self._conn = conn
        self._backup = _BackupPhones(data)
        self._phones = self._managed_now()

        same_key = self._box_key_stays(secrets)
        self._kept = [phone for phone in self._phones if same_key or self._backup.has_enrolment(phone)]
        self._tunnel_on = tunnel.enabled(conn)

    def survey(self) -> list[PhoneOutcome]:
        """Every phone managed now, by name."""
        kept = {phone.device_id for phone in self._kept}
        outcomes = [PhoneOutcome(phone.name, phone.device_id in kept) for phone in self._phones]

        return sorted(outcomes, key=lambda outcome: (outcome.name.lower(), outcome.name))

    def settings(self) -> frozenset[str]:
        """The settings the backup must not change: the kept phones' tunnel
        addresses are inside the range, they connect to the endpoint, and
        with the tunnel off they have no internet."""
        if not self._kept:
            return frozenset()

        kept = {tunnel.RANGE_SETTING, tunnel.ENDPOINT_SETTING}

        return frozenset(kept | {tunnel.ENABLED_SETTING} if self._tunnel_on else kept)

    def detach(self) -> None:
        """Before the restore deletes the devices: those with an id above 0."""
        for phone in self._kept:
            self._conn.execute(
                "INSERT INTO devices (id, mac_address, created_at) VALUES (?, ?, ?)",
                (phone.stand_in_id, f"kept phone {phone.device_id}", db.now_iso()),
            )
            self._hang_from(phone.device_id, phone.stand_in_id)

    def rows_beside(self, table: str, data: dict[str, Any]) -> list[dict[str, Any]]:
        """The backup's rows for `table`, without the ones a kept phone
        stands in the way of. A phone the box no longer manages may have
        left its tunnel address to a kept one: its rows are left out."""
        if table not in _PHONE_TABLES or not self._kept:
            return data[table]

        left_out = self._devices_in_the_way(data)

        return [
            {column: value for column, value in row.items() if column != "id"}
            for row in data[table] if row.get("device_id") not in left_out
        ]

    def reattach(self) -> None:
        """After the backup's rows are in place."""
        for phone in self._kept:
            device_id = self._restored_device(phone)
            self._hang_from(phone.stand_in_id, device_id)
            self._conn.execute("DELETE FROM devices WHERE id = ?", (phone.stand_in_id,))
            self._seal_parent_secret(phone, device_id)

    def with_own_parent_secret(self) -> frozenset[int]:
        """The restored devices whose parent-code secret isn't the backup's to
        replace. One that can't be opened here is, by the same enrolment's."""
        kept = [phone for phone in self._kept if phone.parent_secret or not self._backup.has_enrolment(phone)]

        return frozenset(self._device_id_of(phone) for phone in kept)

    def _managed_now(self) -> list[_Phone]:
        rows = self._conn.execute(
            """
            SELECT d.*, u.username AS _username, g.name AS _group_name, m.signing_key AS _signing_key,
                   m.parent_secret AS _parent_secret, p.public_key AS _public_key, p.address AS _address
            FROM managed_devices m
            JOIN devices d ON d.id = m.device_id
            LEFT JOIN tunnel_peers p ON p.device_id = m.device_id
            LEFT JOIN users u ON u.id = d.user_id
            LEFT JOIN groups g ON g.id = d.group_id
            """
        ).fetchall()

        return [
            _Phone(
                device={column: row[column] for column in row.keys() if not column.startswith("_")},
                username=row["_username"],
                group_name=row["_group_name"],
                signing_key=row["_signing_key"],
                public_key=row["_public_key"],
                address=row["_address"],
                parent_secret=self._opened(parent_secrets.setting_name(row["id"]), row["_parent_secret"]),
            )
            for row in rows
        ]

    def _box_key_stays(self, secrets: dict[str, Any] | None) -> bool:
        """A key that can't be read here counts as the same: the backup is
        then the way to get it back."""
        offered = (secrets or {}).get(BoxKey.NAME)
        row = self._conn.execute("SELECT value FROM settings WHERE key = ?", (BoxKey.NAME,)).fetchone()
        current = self._opened(BoxKey.NAME, row["value"] if row is not None else None)

        return not offered or not current or offered == current

    def _devices_in_the_way(self, data: dict[str, Any]) -> set[Any]:
        """The backup's ids of the kept phones' own devices, and of those that hold a kept phone's keys or address."""
        signing_keys = {phone.signing_key for phone in self._kept}
        public_keys = {phone.public_key for phone in self._kept} - {None}
        addresses = {phone.address for phone in self._kept} - {None}

        own = {self._backup.device_ids.get(phone.mac_address) for phone in self._kept}
        peers = {row.get("device_id") for row in data.get(_PEER_TABLE, [])
                 if row.get("public_key") in public_keys or row.get("address") in addresses}
        managed = {row.get("device_id") for row in data.get(_MANAGED_TABLE, [])
                   if row.get("signing_key") in signing_keys}

        return own | peers | managed

    def _hang_from(self, old_id: int, new_id: int) -> None:
        for table in _PHONE_TABLES:
            self._conn.execute(f"UPDATE {table} SET device_id = ? WHERE device_id = ?", (new_id, old_id))

    def _restored_device(self, phone: _Phone) -> int:
        """The device the phone hangs from now, made or brought up to date first where the backup is older than it."""
        device_id = self._device_id_of(phone)
        if device_id is not None and self._backup.manages(phone):
            return device_id

        now = self._treatment(phone)
        if device_id is not None:
            assignments = ", ".join(f"{column} = ?" for column in now)
            self._conn.execute(f"UPDATE devices SET {assignments} WHERE id = ?", (*now.values(), device_id))
            return device_id

        now = {"id": self._free_id(phone), "mac_address": phone.mac_address, **now}
        marks = ", ".join("?" for _ in now)

        return self._conn.execute(
            f"INSERT INTO devices ({', '.join(now)}) VALUES ({marks})", tuple(now.values()),
        ).lastrowid

    def _treatment(self, phone: _Phone) -> dict[str, Any]:
        """The device's columns as they were, for the person or group of the
        same name. Without them, a parent has to say whose it is."""
        now = {column: value for column, value in phone.device.items() if column not in _IDENTITY_COLUMNS}
        now["user_id"] = self._id_of("users", "username", phone.username)
        now["group_id"] = self._id_of("groups", "name", phone.group_name)

        had_owner = phone.username is not None or phone.group_name is not None
        if had_owner and now["user_id"] is None and now["group_id"] is None:
            now["needs_owner"] = 1

        return now

    def _id_of(self, table: str, column: str, value: str | None) -> int | None:
        row = self._conn.execute(f"SELECT id FROM {table} WHERE {column} = ?", (value,)).fetchone()

        return row["id"] if row is not None else None

    def _device_id_of(self, phone: _Phone) -> int | None:
        return self._id_of("devices", "mac_address", phone.mac_address)

    def _free_id(self, phone: _Phone) -> int | None:
        """Its own id, or None for a new one when the backup gave that to another device."""
        taken = self._conn.execute("SELECT 1 FROM devices WHERE id = ?", (phone.device_id,)).fetchone()

        return None if taken else phone.device_id

    def _seal_parent_secret(self, phone: _Phone, device_id: int) -> None:
        """The secret is sealed under the device's id (common/parent_secrets.py)."""
        if device_id == phone.device_id or not phone.parent_secret:
            return

        try:
            sealed = stored_secrets.protect(parent_secrets.setting_name(device_id), phone.parent_secret)
        except stored_secrets.StoredSecretError as exc:
            raise parent_secrets.ParentSecretError(f"This install can't store its parent codes safely: {exc}") from exc

        self._conn.execute(f"UPDATE {_MANAGED_TABLE} SET parent_secret = ? WHERE device_id = ?", (sealed, device_id))

    @staticmethod
    def _opened(name: str, stored: str | None) -> str | None:
        """None for a secret that isn't there or can't be read."""
        try:
            return stored_secrets.reveal(name, stored) or None
        except stored_secrets.StoredSecretError:
            return None

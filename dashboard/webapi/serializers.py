"""Row -> JSON helpers used by every route module.

Security rule: API responses always build objects with an explicit
`only=` list (or hand-written dicts). Never dict(row) a `users` or
`settings` row: password_hash, admin_password_hash, adguard_password and
secret_key must never leave the server."""
from __future__ import annotations

from services.timefmt import iso_utc


def ts(value) -> str | None:
    return iso_utc(value)


def flag(value) -> bool:
    return bool(value)


def row(record, *, bools: tuple[str, ...] = (), timestamps: tuple[str, ...] = (),
        only: tuple[str, ...] | None = None) -> dict:
    """A sqlite3.Row (or dict) as a JSON-safe dict: listed columns become
    booleans / normalised UTC timestamps; `only` restricts the keys (never
    leak a column, e.g. password_hash, by accident -- list what you send)."""
    data = dict(record)
    if only is not None:
        data = {key: data.get(key) for key in only}
    for key in bools:
        if key in data:
            data[key] = bool(data[key])
    for key in timestamps:
        if key in data:
            data[key] = iso_utc(data[key])
    return data

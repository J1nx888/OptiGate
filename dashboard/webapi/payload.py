"""Typed, validated access to a JSON request body. Every method raises an
ApiError naming the field, so the SPA can highlight it."""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TypeVar

from flask import request

from services.access import AccessSelection
from webapi.errors import ApiError
from services.result import ServiceError
from webapi.stored_id import LARGEST_ID

log = logging.getLogger("dashboard.webapi")

T = TypeVar("T")


def _invalid(field: str, text: str, code: str = "validation.invalid") -> ApiError:
    return ApiError(400, code, text, params={"field": field}, field=field)


class Body:
    def __init__(self, data: dict):
        self._data = data

    def has(self, name: str) -> bool:
        return name in self._data

    def text(self, name: str, *, required: bool = False, strip: bool = True,
             max_len: int | None = None, default: str = "") -> str:
        value = self._data.get(name, default)
        if value is None:
            value = default
        if not isinstance(value, str):
            raise _invalid(name, f"{name} must be text.")
        if strip:
            value = value.strip()
        if required and not value:
            raise _invalid(name, f"{name} is required.", "validation.required")
        if max_len is not None and len(value) > max_len:
            raise _invalid(name, f"{name} is too long ({max_len} characters max).", "validation.too_long")
        return value

    def optional_text(self, name: str, **kwargs) -> str | None:
        """None when the key is absent or null (e.g. "leave the name as is")."""
        if self._data.get(name) is None:
            return None
        return self.text(name, **kwargs)

    def flag(self, name: str, default: bool = False, *, required: bool = False) -> bool:
        if required and name not in self._data:
            raise _invalid(name, f"{name} is required.", "validation.required")
        value = self._data.get(name, default)
        if not isinstance(value, bool):
            raise _invalid(name, f"{name} must be true or false.")
        return value

    def optional_flag(self, name: str) -> bool | None:
        """None when the key is absent (e.g. "leave the switch as is")."""
        return self.flag(name) if self.has(name) else None

    def integer(self, name: str, *, required: bool = True, minimum: int | None = None,
                maximum: int = LARGEST_ID) -> int | None:
        value = self._data.get(name)
        if value is None:
            if required:
                raise _invalid(name, f"{name} is required.", "validation.required")
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise _invalid(name, f"{name} must be a whole number.")
        if value < (-LARGEST_ID if minimum is None else minimum) or value > maximum:
            raise _invalid(name, f"{name} is out of range.", "validation.out_of_range")
        return value

    def id_set(self, name: str) -> set[int]:
        value = self._data.get(name, [])
        if not isinstance(value, list) or not all(
            isinstance(v, int) and not isinstance(v, bool) and 0 < v <= LARGEST_ID for v in value
        ):
            raise _invalid(name, f"{name} must be a list of ids.")
        return set(value)

    def text_list(self, name: str, *, max_items: int = 1000) -> list[str]:
        value = self._data.get(name, [])
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise _invalid(name, f"{name} must be a list of text values.")
        if len(value) > max_items:
            raise _invalid(name, f"{name} has too many entries.", "validation.too_many")
        return value

    def raw(self, name: str):
        """The untyped value (None when absent) -- for "absent vs present"
        checks such as an optional list."""
        return self._data.get(name)

    def object_list(self, name: str, *, max_items: int = 1000) -> list["Body"]:
        """A list of JSON objects, each wrapped as a Body (e.g. schedule windows)."""
        value = self._data.get(name, [])
        if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
            raise _invalid(name, f"{name} must be a list of objects.")
        if len(value) > max_items:
            raise _invalid(name, f"{name} has too many entries.", "validation.too_many")
        return [Body(v) for v in value]

    def readable(self, name: str, read: Callable[["Body"], T], *, max_items: int = 1000) -> list[T]:
        """The list's first `max_items` entries, each as `read` makes it. One it refuses is left out with a log
        warning: a phone sends the same list until it is taken, so one bad entry must not hold back the rest
        (internal #819)."""
        value = self._data.get(name, [])
        if not isinstance(value, list):
            raise _invalid(name, f"{name} must be a list.")

        entries = []
        for item in value[:max_items]:
            try:
                if not isinstance(item, dict):
                    raise ValueError("not an object")
                entries.append(read(Body(item)))
            except (ValueError, ServiceError, ApiError) as error:
                log.warning("an entry of %s was left out: %s", name, error)
        return entries

    def cut_text(self, name: str, max_len: int) -> str:
        """Text that only explains something: what is too long is cut, not refused."""
        return self.text(name)[:max_len]

    def optional_object(self, name: str) -> "Body | None":
        """A JSON object wrapped as a Body; None when the key is absent or null."""
        value = self._data.get(name)
        if value is None:
            return None
        if not isinstance(value, dict):
            raise _invalid(name, f"{name} must be an object.")
        return Body(value)

    def choice(self, name: str, options: tuple, default=None):
        """One of `options`, text or whole numbers (a bool is never a number here)."""
        value = self._data.get(name, default)
        if isinstance(value, bool) or value not in options:
            raise _invalid(name, f"{name} must be one of: {', '.join(str(o) for o in options)}.")
        return value

    def access(self, name: str = "access") -> AccessSelection:
        """{"is_global": bool, "user_ids": [...], "group_ids": [...], "device_ids": [...]}"""
        raw = self._data.get(name)
        if not isinstance(raw, dict):
            raise _invalid(name, f"{name} is required.", "validation.required")
        inner = Body(raw)
        return AccessSelection(
            inner.flag("is_global"),
            frozenset(inner.id_set("user_ids")),
            frozenset(inner.id_set("group_ids")),
            frozenset(inner.id_set("device_ids")),
        )


def json_body() -> Body:
    if request.mimetype != "application/json":
        raise ApiError(415, "request.json_required", "Send this request as JSON.")
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError(400, "request.bad_json", "The request body isn't a JSON object.")
    return Body(data)

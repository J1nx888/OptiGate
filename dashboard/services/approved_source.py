"""What an integration's approved list is made of (internal #226,
the internal design notes). approved_lists.py holds the built-in
integrations' sources; an integration folder's is its approved_list.py."""
from __future__ import annotations

import sqlite3
from typing import ClassVar

import integration_registry
from services.integration_audience import IntegrationAudience, PersonApprovals
from services.kid_home import KidDevice
from services.result import Notice


class ApprovedSource:
    """One integration's approved items for one person. A subclass lists
    every item of a kind, hidden ones included, sorted by title."""

    KEY: ClassVar[str] = ""
    PAGE = 48

    def __init__(self, conn: sqlite3.Connection, device: KidDevice, client_ip: str) -> None:
        if device.user_id is None:
            raise ValueError("an approved list belongs to a person")

        self._conn = conn
        self._device = device
        self._client_ip = client_ip
        self._entry = integration_registry.get(self.KEY)

    def count(self, kind: str) -> int:
        return len(self.items(kind))

    def page(self, kind: str, page: int) -> dict:
        items = self.items(kind)
        start = max(0, page) * self.PAGE

        return {
            "items": items[start:start + self.PAGE],
            "next_page": page + 1 if len(items) > start + self.PAGE else None,
        }

    def items(self, kind: str) -> list[dict]:
        raise NotImplementedError

    def remove(self, kind: str, target_id: str) -> Notice:
        raise NotImplementedError

    def put_back(self, kind: str, target_id: str) -> Notice:
        raise NotImplementedError

    def _item(self, kind: str, target_id: str, title: str, *, thumbnail_url: str | None = None,
              notes: tuple[str, ...] = (), hidden: bool = False) -> dict:
        """The shape every frontend draws. A hidden item leads nowhere."""
        link = None if hidden else self._entry.item_url(kind, target_id)

        return {
            "integration": self._entry.key,
            "kind": kind,
            "target_id": target_id,
            "title": title or target_id,
            "thumbnail_url": thumbnail_url if self._picture_allowed(thumbnail_url) else None,
            "notes": list(notes),
            "link": link,
            "external": link is not None and not link.startswith("/"),
            "hidden": hidden,
        }

    def _picture_allowed(self, url: str | None) -> bool:
        return bool(url) and any(url.startswith(f"https://{host}/") for host in self._entry.image_hosts)

    @staticmethod
    def _by_title(items: list[dict]) -> list[dict]:
        return sorted(items, key=lambda item: (item["title"].casefold(), item["target_id"]))


class AudienceSource(ApprovedSource):
    """A source whose removals IntegrationAudience keeps. A subclass sets
    APPROVALS."""

    APPROVALS: ClassVar[PersonApprovals]

    def __init__(self, conn: sqlite3.Connection, device: KidDevice, client_ip: str) -> None:
        super().__init__(conn, device, client_ip)

        self._audience = IntegrationAudience(conn, self.APPROVALS)

    def removed_ids(self) -> set[str]:
        return self._audience.removed_ids(self._device.user_id)

    def remove(self, kind: str, target_id: str) -> Notice:
        return self._audience.remove(self._device.user_id, target_id)

    def put_back(self, kind: str, target_id: str) -> Notice:
        return self._audience.put_back(self._device.user_id, target_id)

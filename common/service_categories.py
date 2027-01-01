#!/usr/bin/env python3
"""Blocked services as categories (docs/features/blocked-services.md): turning a service on makes it a category
(categories.service_id) whose entries are the service's rules read as entries (common/service_catalog.py). From
then on the policy compiler and the DNS App treat it as any category; who it blocks and when are its page's.

ServiceCategories is the only writer of a service category's category_domains rows (_replace_entries), so its
version is bumped exactly when its entries change and no hand-added row outlives turning it off.
"""
from __future__ import annotations

import hashlib
import sqlite3

import db
from service_catalog import CatalogService, ServiceCatalogStore

# Added to the service's name when an ordinary category already has it.
SERVICE_NAME_SUFFIX = " (service)"


class ServiceNameTaken(Exception):
    """Both the service's name and the name with SERVICE_NAME_SUFFIX are other categories'."""

    def __init__(self, name: str) -> None:
        super().__init__(f"categories named {name!r} and {name + SERVICE_NAME_SUFFIX!r} already exist")
        self.name = name


class ServiceCategories:
    """Turns services on and off as categories and keeps their entries in step with the stored catalog.
    turn_on and turn_off write inside the caller's transaction, so the dashboard sets a new category's access in
    the same one; refresh runs its own."""

    def __init__(self, conn: sqlite3.Connection, catalog: ServiceCatalogStore) -> None:
        self._conn = conn
        self._catalog = catalog

    def find(self, service_id: str) -> sqlite3.Row | None:
        return self._conn.execute("SELECT * FROM categories WHERE service_id = ?", (service_id,)).fetchone()

    def turn_on(self, service: CatalogService, now: str) -> tuple[int, bool]:
        """(the category's id, whether it was created). A category turned off before keeps its targets; a new one
        has none, and the caller sets its access."""
        row = self.find(service.id)
        created = row is None
        if created:
            category_id = self._create(service, now)
        else:
            category_id = row["id"]
            self._conn.execute("UPDATE categories SET service_enabled = 1 WHERE id = ?", (category_id,))
        self._replace_entries(category_id, service.entries(), now)
        return category_id, created

    def turn_off(self, category_id: int, now: str) -> None:
        """No entries, so the policy leaves the category out; its targets and schedule links stay."""
        self._conn.execute("UPDATE categories SET service_enabled = 0 WHERE id = ?", (category_id,))
        self._replace_entries(category_id, [], now)

    def refresh(self, now: str) -> list[str]:
        """Every turned-on service category the stored catalog lists gets the catalog's entries; one it no longer
        lists keeps its last entries (dropping them would silently unblock it). Which services are on is read
        inside the transaction, so a switch the dashboard turns at the same time is never undone. Answers the
        names of the categories whose entries changed."""
        changed = []
        with db.transaction(self._conn):
            services = {service.id: service for service in self._catalog.services()}
            rows = self._conn.execute(
                "SELECT id, name, service_id FROM categories WHERE service_id IS NOT NULL AND service_enabled = 1"
                " ORDER BY name"
            ).fetchall()
            for row in rows:
                service = services.get(row["service_id"])
                if service is not None and self._replace_entries(row["id"], service.entries(), now):
                    changed.append(row["name"])
        return changed

    def _create(self, service: CatalogService, now: str) -> int:
        name = service.name
        if self._name_taken(name):
            name = service.name + SERVICE_NAME_SUFFIX
            if self._name_taken(name):
                raise ServiceNameTaken(service.name)
        return self._conn.execute(
            "INSERT INTO categories (name, is_global, created_at, service_id, service_enabled) VALUES (?, 0, ?, ?, 1)",
            (name, now, service.id),
        ).lastrowid

    def _name_taken(self, name: str) -> bool:
        return self._conn.execute("SELECT 1 FROM categories WHERE name = ?", (name,)).fetchone() is not None

    def _replace_entries(self, category_id: int, patterns: list[str], now: str) -> bool:
        """The only writer of a service category's rows; whether they changed. The digest is category_fetch's
        (SHA-256 of the sorted, unique, newline-joined patterns): unchanged, only last_synced_at moves and the
        version stays, so the DNS App keeps its copy. A service has at most a few hundred entries, so every row is
        rewritten in the caller's transaction (not CategoryListStore, which splits a long list's writes)."""
        unique = sorted(set(patterns))
        digest = hashlib.sha256("\n".join(unique).encode("utf-8")).hexdigest()
        row = self._conn.execute(
            "SELECT last_subscription_hash, (SELECT COUNT(*) FROM category_domains WHERE category_id = categories.id)"
            " AS stored FROM categories WHERE id = ?",
            (category_id,),
        ).fetchone()
        if row["last_subscription_hash"] == digest and row["stored"] == len(unique):
            self._conn.execute("UPDATE categories SET last_synced_at = ? WHERE id = ?", (now, category_id))
            return False

        self._conn.execute("DELETE FROM category_domains WHERE category_id = ?", (category_id,))
        self._conn.executemany(
            "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'subscription', ?)",
            [(category_id, pattern, now) for pattern in unique],
        )
        self._conn.execute(
            "UPDATE categories SET last_subscription_hash = ?, last_synced_at = ? WHERE id = ?",
            (digest, now, category_id),
        )
        db.bump_category_domains_version(self._conn, category_id)
        return True

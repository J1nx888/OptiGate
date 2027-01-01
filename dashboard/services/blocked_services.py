"""Blocked services (docs/features/blocked-services.md): the Categories page's Services card. Every service of the
stored catalog with its category, if it has one; turning a service on and off; asking the controller for a new
catalog. A service's category is then an ordinary category: its own page narrows who it blocks and when."""
from __future__ import annotations

import sqlite3

import db
import integration_registry
from filter_lists import RUN_NOW_SETTING
from service_catalog import ID_PATTERN, SOURCE_URL, CatalogService, ServiceCatalogStore
import matching
from service_categories import ServiceCategories, ServiceNameTaken
from services.access import AccessSelection
from services.categories import (
    access_of, catalog_service_json, replace_category_access, service_entries, service_json,
)
from services.service_overlap import ServiceOverlap
from services.dns_apply import apply_note
from services.result import Notice, ServiceError, chain, not_found


class BlockedServices:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._catalog = ServiceCatalogStore(conn)
        self._categories = ServiceCategories(conn, self._catalog)

    def view(self) -> dict:
        """Every catalog service, plus any service category the catalog no longer lists, by name."""
        rows = {row["service_id"]: row for row in self._conn.execute(
            "SELECT c.*, (SELECT COUNT(*) FROM schedule_categories sc WHERE sc.category_id = c.id) AS schedule_count,"
            f" {matching.CATEGORY_DOMAIN_COUNT_SQL} AS domain_count"
            " FROM categories c WHERE c.service_id IS NOT NULL")}
        services = {service.id: service for service in self._catalog.services()}
        unlisted = {service_id: None for service_id in rows if service_id not in services}
        every = {**services, **unlisted}
        overlap = ServiceOverlap(self._conn).covering(
            {service_id: service_entries(self._conn, rows.get(service_id), service)
             for service_id, service in every.items()},
            {service_id: row["id"] for service_id, row in rows.items()},
        )
        watched = self._watched_on_the_watch_page()
        items = [{**self._item(service_id, rows.get(service_id), service),
                  "also_blocked_by": overlap.get(service_id, []), "integration": watched.get(service_id)}
                 for service_id, service in every.items()]
        items.sort(key=lambda item: (item["name"].casefold(), item["id"]))
        return {
            "catalog": {"source": SOURCE_URL, "updated_at": self._catalog.updated_at(), "error": self._catalog.error()},
            "update_requested_at": db.get_setting(self._conn, RUN_NOW_SETTING),
            "items": items,
        }

    def set_enabled(self, service_id: str, enabled: bool) -> Notice:
        """On: the service's category with its entries; a new one is blocked for everyone in the same transaction.
        Off: no entries, its targets and schedule links kept."""
        if not ID_PATTERN.fullmatch(service_id):
            raise self._not_found()
        try:
            with db.transaction(self._conn):
                service = self._catalog.service(service_id)
                row = self._categories.find(service_id)
                if service is None and row is None:
                    raise self._not_found()
                if enabled:
                    if service is None:
                        raise ServiceError("blocked_services.not_listed",
                                           "The service list no longer has this service, so it can't be turned on.",
                                           status=409)
                    if not service.entries():
                        # On, it would show as blocked and block nothing.
                        raise ServiceError("blocked_services.no_domains",
                                           f"None of {service.name}'s rules can block a domain, so it can't be turned on.",
                                           params={"name": service.name}, status=409)
                    category_id, created = self._categories.turn_on(service, db.now_iso())
                    if created:
                        replace_category_access(self._conn, category_id, AccessSelection(True))
                    name = self._name(category_id)
                elif row is None:
                    return Notice("blocked_services.already_off", f"{service.name} isn't blocked.",
                                  {"name": service.name})
                else:
                    self._categories.turn_off(row["id"], db.now_iso())
                    created, name = False, row["name"]
        except ServiceNameTaken as exc:
            raise ServiceError("blocked_services.name_taken",
                               f"Categories named {exc.name} and {exc.name} (service) already exist; rename one first.",
                               params={"name": exc.name}, status=409) from exc

        if not enabled:
            notice = Notice("blocked_services.disabled",
                            f"Stopped blocking {name}. Who it blocked is kept for when it's turned on again.",
                            {"name": name})
        elif created:
            notice = Notice("blocked_services.enabled.new",
                            f"Blocking {name} for everyone. Choose who on its page.", {"name": name})
        else:
            notice = Notice("blocked_services.enabled.again",
                            f"Blocking {name} again, for whoever it blocked before.", {"name": name})
        return chain(notice, [apply_note(self._conn)])

    def update_now(self) -> Notice:
        """The controller downloads the catalog with the filter lists, within a minute."""
        db.set_setting(self._conn, RUN_NOW_SETTING, db.now_iso())
        notice = Notice("blocked_services.update.requested", "Updating the service list and the filter lists.")
        return chain(notice, [apply_note(self._conn)])

    def _item(self, service_id: str, row: sqlite3.Row | None, service: CatalogService | None) -> dict:
        if service is not None:
            item = catalog_service_json(service)
        else:  # a service category the catalog no longer lists
            item = service_json(self._conn, row, row["domain_count"])
        item["category"] = None if row is None else {
            "id": row["id"], "name": row["name"], "enabled": bool(row["service_enabled"]),
            "access": access_of(self._conn, row["id"]), "schedule_count": row["schedule_count"],
        }
        return item

    def _watched_on_the_watch_page(self) -> dict[str, dict]:
        """The switched-on integrations whose service has the same id in the list (YouTube, an integration folder's): blocking that
        service blocks their Watch page too, unless a parent unticks it on the integration's page."""
        return {
            entry.key: {"key": entry.key, "name": entry.name, "admin_path": entry.admin_path}
            for entry in integration_registry.embedded()
            if entry.embed.category_skips_setting and integration_registry.enabled(self._conn, entry.key)
        }

    def _name(self, category_id: int) -> str:
        return self._conn.execute("SELECT name FROM categories WHERE id = ?", (category_id,)).fetchone()["name"]

    @staticmethod
    def _not_found() -> ServiceError:
        return not_found("blocked_services.not_found", "That service isn't in the service list.")

#!/usr/bin/env python3
"""The blocked-services catalog's cycle in the controller (docs/features/blocked-services.md): download the
catalog (common/service_catalog.py), then bring every turned-on service's category in step with the stored one
(common/service_categories.py). controller/filter_lists_sync.run_loop runs it after the filter lists, at the
same times and on the same "Update now".

The refresh runs even when the download fails, so after a backup restore (which empties every service category
and asks for this cycle) the stored catalog puts the entries back.
"""
from __future__ import annotations

import logging
import sqlite3

import db
from service_catalog import ServiceCatalogDownload, ServiceCatalogStore
from service_categories import ServiceCategories

log = logging.getLogger("controller.service_catalog_sync")


class ServiceCatalogSync:
    def __init__(self, download: ServiceCatalogDownload, categories: ServiceCategories) -> None:
        self._download = download
        self._categories = categories

    @classmethod
    def build(cls, conn: sqlite3.Connection) -> ServiceCatalogSync:
        return cls(ServiceCatalogDownload(conn), ServiceCategories(conn, ServiceCatalogStore(conn)))

    def run_once(self) -> list[str]:
        """The names of the categories whose entries changed. A database error raises, so the caller retries."""
        self._download.run_once()
        changed = self._categories.refresh(db.now_iso())
        for name in changed:
            log.info("blocked service %r: entries updated from the catalog", name)
        return changed

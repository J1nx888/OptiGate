"""controller/service_catalog_sync.py: the blocked-services catalog's download, then the refresh of the turned-on
services' categories, run by the filter lists' loop. Every catalog here is made up."""
from __future__ import annotations

import json

import category_fetch
import db
import filter_lists_sync
from category_fetch import CategoryFetchError
from filter_lists import RUN_NOW_SETTING
from service_catalog import SOURCE_URL, CatalogService, ServiceCatalog, ServiceCatalogDownload, ServiceCatalogStore
from service_catalog_sync import ServiceCatalogSync
from service_categories import ServiceCategories

NOW = "2026-11-21T12:00:00Z"


def _text(*rules: str) -> str:
    return json.dumps({"blocked_services": [{"id": "chat", "name": "Chat", "group": "messenger", "rules": list(rules)}]})


def _sync(conn, fetch) -> ServiceCatalogSync:
    return ServiceCatalogSync(ServiceCatalogDownload(conn, fetch), ServiceCategories(conn, ServiceCatalogStore(conn)))


def _turn_on_chat(conn, *rules: str) -> int:
    store = ServiceCatalogStore(conn)
    service = CatalogService("chat", "Chat", "messenger", rules)
    store.replace(ServiceCatalog([service]), NOW)
    with db.transaction(conn):
        category_id, _ = ServiceCategories(conn, store).turn_on(service, NOW)
    return category_id


def _patterns(conn, category_id: int) -> list[str]:
    return [row[0] for row in conn.execute(
        "SELECT pattern FROM category_domains WHERE category_id = ? ORDER BY pattern", (category_id,))]


def test_run_once_downloads_the_catalog_then_refreshes_the_turned_on_services(conn):
    category_id = _turn_on_chat(conn, "||chat.example^")

    changed = _sync(conn, lambda url: _text("||chat.example^", "||talk.example^")).run_once()

    assert changed == ["Chat"]
    assert _patterns(conn, category_id) == [r"chat\.example", r"talk\.example"]


def test_the_refresh_runs_from_the_stored_catalog_after_a_failed_download(conn):
    category_id = _turn_on_chat(conn, "||chat.example^")
    conn.execute("DELETE FROM category_domains")  # as a restore leaves it

    def fetch(url):
        raise CategoryFetchError("HTTP 503")

    assert _sync(conn, fetch).run_once() == ["Chat"]
    assert _patterns(conn, category_id) == [r"chat\.example"]
    assert ServiceCatalogStore(conn).error() == "HTTP 503"


def test_the_list_loop_runs_the_catalog_after_the_lists_on_the_same_request(conn, tmp_path, monkeypatch, wait_until):
    monkeypatch.setattr(filter_lists_sync, "TICK_SECONDS", 0.05)
    fetched = []

    def fetch(url, timeout=category_fetch.DEFAULT_TIMEOUT):
        fetched.append(url)
        return _text("||chat.example^")

    monkeypatch.setattr(category_fetch, "_fetch", fetch)

    task = filter_lists_sync.run_loop(86400.0, str(tmp_path))
    try:
        assert wait_until(lambda: fetched.count(SOURCE_URL) == 1)
        # The catalog is stored after it is fetched, on the loop's thread:
        # wait for the store, not just the fetch (it raced on a busy runner).
        assert wait_until(lambda: [s.id for s in ServiceCatalogStore(conn).services()] == ["chat"])

        db.set_setting(conn, RUN_NOW_SETTING, "2026-11-21T12:05:00Z")
        assert wait_until(lambda: fetched.count(SOURCE_URL) == 2)
    finally:
        task.stop()

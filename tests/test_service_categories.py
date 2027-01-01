"""common/service_categories.py: blocked services as categories, turned on and off and kept in step with the stored
catalog. Every catalog here is made up."""
from __future__ import annotations

import pytest

import db
from service_catalog import CatalogService, ServiceCatalog, ServiceCatalogStore
from service_categories import SERVICE_NAME_SUFFIX, ServiceCategories, ServiceNameTaken

NOW = "2026-11-21T12:00:00Z"
LATER = "2026-11-22T12:00:00Z"
CHAT = CatalogService("chat", "Chat", "messenger", ("||chat.example^", "||cdn*.chat.example^", "@@||ok.chat.example^"))
VIDEO = CatalogService("video", "Video", "streaming", ("||video.example^",))


def _store(conn, *services: CatalogService) -> ServiceCatalogStore:
    store = ServiceCatalogStore(conn)
    store.replace(ServiceCatalog(list(services)), NOW)
    return store


def _categories(conn, *services: CatalogService) -> ServiceCategories:
    return ServiceCategories(conn, _store(conn, *services))


def _turn_on(conn, categories: ServiceCategories, service: CatalogService) -> tuple[int, bool]:
    with db.transaction(conn):
        return categories.turn_on(service, NOW)


def _turn_off(conn, categories: ServiceCategories, category_id: int) -> None:
    with db.transaction(conn):
        categories.turn_off(category_id, NOW)


def _entries(conn, category_id: int) -> list[tuple[str, str]]:
    return [tuple(row) for row in conn.execute(
        "SELECT pattern, source FROM category_domains WHERE category_id = ? ORDER BY pattern", (category_id,))]


def _version(conn, category_id: int) -> int:
    return conn.execute("SELECT domains_version FROM categories WHERE id = ?", (category_id,)).fetchone()[0]


def _row(conn, category_id: int):
    return conn.execute("SELECT * FROM categories WHERE id = ?", (category_id,)).fetchone()


def _ordinary(conn, name: str) -> int:
    return conn.execute("INSERT INTO categories (name, created_at) VALUES (?, ?)", (name, NOW)).lastrowid


def test_turning_on_creates_a_category_with_the_services_entries_and_no_targets(conn):
    categories = _categories(conn, CHAT)

    category_id, created = _turn_on(conn, categories, CHAT)

    row = _row(conn, category_id)
    assert created is True
    assert (row["name"], row["service_id"], row["service_enabled"], row["is_global"]) == ("Chat", "chat", 1, 0)
    assert _entries(conn, category_id) == [(r"cdn.*\.chat\.example", "subscription"), (r"chat\.example", "subscription")]
    assert _version(conn, category_id) != 0
    assert categories.find("chat")["id"] == category_id


def test_turning_on_takes_the_suffixed_name_when_an_ordinary_category_has_the_services(conn):
    _ordinary(conn, "Chat")

    category_id, _ = _turn_on(conn, _categories(conn, CHAT), CHAT)

    assert _row(conn, category_id)["name"] == "Chat" + SERVICE_NAME_SUFFIX


def test_turning_on_refuses_when_both_names_are_taken_and_writes_nothing(conn):
    _ordinary(conn, "Chat")
    _ordinary(conn, "Chat" + SERVICE_NAME_SUFFIX)

    with pytest.raises(ServiceNameTaken) as raised:
        _turn_on(conn, _categories(conn, CHAT), CHAT)

    assert raised.value.name == "Chat"
    assert conn.execute("SELECT COUNT(*) FROM categories WHERE service_id IS NOT NULL").fetchone()[0] == 0


def test_turning_off_empties_the_category_and_keeps_its_targets_and_schedules(conn):
    categories = _categories(conn, CHAT)
    category_id, _ = _turn_on(conn, categories, CHAT)
    user_id = conn.execute("INSERT INTO users (username, display_name, password_hash, created_at) "
                           "VALUES ('kid', 'Kid', 'x', ?)", (NOW,)).lastrowid
    schedule_id = conn.execute("INSERT INTO schedules (name, time_zone, created_at) VALUES ('School', 'UTC', ?)",
                              (NOW,)).lastrowid
    conn.execute("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (category_id, user_id))
    conn.execute("INSERT INTO schedule_categories (schedule_id, category_id) VALUES (?, ?)", (schedule_id, category_id))
    before = _version(conn, category_id)

    _turn_off(conn, categories, category_id)

    assert _row(conn, category_id)["service_enabled"] == 0
    assert _entries(conn, category_id) == []
    assert _version(conn, category_id) != before
    assert conn.execute("SELECT user_id FROM category_users WHERE category_id = ?", (category_id,)).fetchone()[0] == user_id
    assert conn.execute("SELECT COUNT(*) FROM schedule_categories WHERE category_id = ?", (category_id,)).fetchone()[0] == 1


def test_turning_on_again_brings_the_entries_back_on_the_same_category(conn):
    categories = _categories(conn, CHAT)
    category_id, _ = _turn_on(conn, categories, CHAT)
    conn.execute("UPDATE categories SET is_global = 1 WHERE id = ?", (category_id,))
    _turn_off(conn, categories, category_id)

    again, created = _turn_on(conn, categories, CHAT)

    assert (again, created) == (category_id, False)
    assert (_row(conn, again)["service_enabled"], _row(conn, again)["is_global"]) == (1, 1)
    assert len(_entries(conn, again)) == 2


def test_refresh_rewrites_only_the_services_whose_entries_changed(conn):
    categories = _categories(conn, CHAT, VIDEO)
    chat_id, _ = _turn_on(conn, categories, CHAT)
    video_id, _ = _turn_on(conn, categories, VIDEO)
    video_version = _version(conn, video_id)
    chat_version = _version(conn, chat_id)
    _store(conn, CHAT, CatalogService("video", "Video", "streaming", ("||video.example^", "||clips.example^")))

    assert categories.refresh(LATER) == ["Video"]

    assert _entries(conn, video_id) == [(r"clips\.example", "subscription"), (r"video\.example", "subscription")]
    assert _version(conn, video_id) != video_version
    assert _version(conn, chat_id) == chat_version
    assert _row(conn, chat_id)["last_synced_at"] == LATER


def test_refresh_refills_a_turned_on_service_emptied_by_a_restore(conn):
    categories = _categories(conn, CHAT)
    category_id, _ = _turn_on(conn, categories, CHAT)
    conn.execute("DELETE FROM category_domains WHERE category_id = ?", (category_id,))  # as a restore leaves it

    assert categories.refresh(LATER) == ["Chat"]
    assert len(_entries(conn, category_id)) == 2


def test_a_service_the_catalog_no_longer_lists_keeps_its_last_entries(conn):
    categories = _categories(conn, CHAT, VIDEO)
    category_id, _ = _turn_on(conn, categories, CHAT)
    version = _version(conn, category_id)
    _store(conn, VIDEO)

    assert categories.refresh(LATER) == []
    assert len(_entries(conn, category_id)) == 2
    assert _version(conn, category_id) == version


def test_refresh_never_refills_a_turned_off_service(conn):
    categories = _categories(conn, CHAT)
    category_id, _ = _turn_on(conn, categories, CHAT)
    _turn_off(conn, categories, category_id)

    assert categories.refresh(LATER) == []
    assert _entries(conn, category_id) == []


def test_refresh_leaves_ordinary_categories_alone(conn):
    category_id = _ordinary(conn, "Games")
    conn.execute("INSERT INTO category_domains (category_id, pattern, source, created_at) "
                 "VALUES (?, 'game\\.example', 'manual', ?)", (category_id, NOW))

    assert _categories(conn, CHAT).refresh(LATER) == []
    assert _entries(conn, category_id) == [(r"game\.example", "manual")]

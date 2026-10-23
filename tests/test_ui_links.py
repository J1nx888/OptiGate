"""Old classic URL -> admin app URL mapping (the internal planning notes and 20)."""
from __future__ import annotations

import pytest
from werkzeug.datastructures import MultiDict

from services import ui_links


@pytest.mark.parametrize("classic,spa", [
    ("/", "/app/report"),
    ("/report", "/app/report"),
    ("/users", "/app/users"),
    ("/users/3", "/app/users/3"),
    ("/domains", "/app/domains"),
    ("/domains/12", "/app/domains/12"),
    ("/adguard-allowlist/5", "/app/allowlist/5"),
    ("/allowlist-groups/2", "/app/allowlist-groups/2"),
    ("/categories", "/app/categories"),
    ("/categories/4", "/app/categories/4"),
    ("/schedules", "/app/schedules"),
    ("/schedules/6", "/app/schedules/6"),
    ("/devices", "/app/devices"),
    ("/devices/7", "/app/devices/7"),
    ("/groups/8", "/app/groups/8"),
    ("/integrations", "/app/integrations/crunchyroll"),
    ("/integrations/crunchyroll", "/app/integrations/crunchyroll"),
    ("/integrations/youtube", "/app/integrations/youtube"),
    ("/health", "/app/health"),
    ("/events", "/app/events"),
    ("/settings", "/app/settings"),
])
def test_every_classic_page_maps_to_its_spa_page(classic, spa):
    assert ui_links.spa_url_for(classic, MultiDict()) == spa


def test_only_known_query_keys_are_carried_and_flash_keys_never_are():
    args = MultiDict([
        ("target", "user:3"), ("user_id", "3"), ("page", "2"), ("message", "Saved."),
        ("error", "1"), ("evil", "https://evil.example"),
    ])
    assert ui_links.spa_url_for("/domains", args) == (
        "/app/domains?page=2&target=user%3A3&user_id=3"
    )


def test_the_from_token_is_carried_url_encoded():
    assert ui_links.spa_url_for("/users/3", MultiDict([("from", "group:2")])) == (
        "/app/users/3?from=group%3A2"
    )


@pytest.mark.parametrize("path", [
    "/blocked", "/ca-cert", "/users/add", "/sw.js", "/users/3/extra", "//evil.example", "/users/abc",
])
def test_pages_without_an_spa_equivalent_map_to_nothing(path):
    assert ui_links.spa_url_for(path, MultiDict()) is None



def test_every_redirect_rule_has_a_target():
    """dashboard.py routes each rule to a redirect; one without a target
    would send a bookmark to the admin app's front page instead."""
    for rule in ui_links.CLASSIC_PAGE_RULES:
        path = rule.replace("<int:item_id>", "5")
        assert ui_links.spa_url_for(path, MultiDict()), rule

"""Old classic-interface addresses redirect to the admin app (the internal planning notes).

The classic pages were removed in 20c; their addresses live on in
bookmarks, browser history and an installed app's old start address, so
each one answers with a redirect to the same page, carrying only the
query keys that page understands. Everything else the classic interface
had (its forms, CSV and backup downloads, Basic auth) is gone."""
from __future__ import annotations

import json

import pytest

from services import ui_links

PAGES = [
    ("/", "/app/report"),
    ("/report", "/app/report"),
    ("/users", "/app/users"),
    ("/users/7", "/app/users/7"),
    ("/domains", "/app/domains"),
    ("/domains/7", "/app/domains/7"),
    ("/adguard-allowlist/7", "/app/allowlist/7"),
    ("/allowlist-groups/7", "/app/allowlist-groups/7"),
    ("/categories", "/app/categories"),
    ("/categories/7", "/app/categories/7"),
    ("/schedules", "/app/schedules"),
    ("/schedules/7", "/app/schedules/7"),
    ("/devices", "/app/devices"),
    ("/devices/7", "/app/devices/7"),
    ("/groups/7", "/app/groups/7"),
    ("/integrations", "/app/integrations/crunchyroll"),
    ("/integrations/crunchyroll", "/app/integrations/crunchyroll"),
    ("/integrations/youtube", "/app/integrations/youtube"),
    ("/health", "/app/health"),
    ("/events", "/app/events"),
    ("/settings", "/app/settings"),
    ("/logout", "/app/"),
]


@pytest.mark.parametrize("classic, new", PAGES)
def test_every_classic_page_redirects_to_its_page_in_the_admin_app(api_client, classic, new):
    resp = api_client.get(classic)  # no sign-in: the admin app asks for it
    # 302, never 301: a browser caches a 301 for good.
    assert resp.status_code == 302
    assert resp.headers["Location"] == new


def test_the_table_above_covers_every_redirect_rule(api_app):
    """A rule added to (or left out of) ui_links fails here, not in production."""
    rules = {r.rule for r in api_app.url_map.iter_rules() if r.endpoint == "classic_page_moved"}
    assert rules == {*ui_links.CLASSIC_PAGE_RULES, "/logout"}
    adapter = api_app.url_map.bind("localhost")
    assert {adapter.match(classic, method="GET")[0] for classic, _ in PAGES} == {"classic_page_moved"}
    assert len(PAGES) == len(rules)


def test_only_the_query_keys_the_new_page_understands_are_carried_over(api_client):
    resp = api_client.get("/report?days=7&status=blocked&message=Saved.&error=x&next=https://evil.example")
    assert resp.headers["Location"] == "/app/report?status=blocked&days=7"
    resp = api_client.get("/users/3?from=group:2")
    assert resp.headers["Location"] == "/app/users/3?from=group%3A2"


def test_the_redirects_answer_without_a_build_too(api_app, api_client):
    """There is no classic page to fall back to any more: the admin app
    itself says when its build is missing (spa_host.py)."""
    assert api_app.config["OG_SPA_DIST"]  # conftest: an empty directory
    assert api_client.get("/users").headers["Location"] == "/app/users"


@pytest.mark.parametrize("value", [None, "legacy", "spa", "https://evil.example"])
def test_root_ignores_the_retired_interface_switch(api_client, value):
    """`ui_default` (classic or new) decided where `/` went until 20c. An
    install that still has the row is never sent anywhere else, and a
    stored value is never used as an address."""
    if value is not None:
        import db
        conn = db.get_conn()
        db.set_setting(conn, "ui_default", value)
        conn.commit()
        conn.close()
    assert api_client.get("/").headers["Location"] == "/app/report"


def test_the_installed_app_opens_at_root(api_client):
    """"Install as app" opens the manifest's start_url, which `/` sends on
    to the admin app (owner, 2026-10-03: it was the classic /report)."""
    manifest = json.loads(api_client.get("/static/manifest.webmanifest").data)
    assert manifest["start_url"] == "/" and manifest["scope"] == "/"


@pytest.mark.parametrize("method, url", [
    ("post", "/users/add"),
    ("post", "/settings/admin"),
    ("post", "/settings/backup/restore"),
    ("post", "/report/approve"),
    ("get", "/settings/backup/download"),
    ("get", "/users/export"),
    ("post", "/users"),
])
def test_the_classic_forms_and_downloads_are_gone(signed_in, method, url):
    """Removed, not redirected: even a signed-in browser gets nothing from
    them (the admin app saves through the session-and-CSRF API)."""
    resp = getattr(signed_in.client, method)(url, data={"x": "1"})
    assert resp.status_code in (404, 405)


def test_public_routes_are_not_redirected(api_client):
    assert api_client.get("/sw.js").status_code == 200
    assert api_client.get("/static/manifest.webmanifest").status_code == 200
    assert api_client.get("/blocked").status_code == 403
    assert api_client.get("/ca-cert").status_code in (200, 404)
    assert api_client.get("/app/").status_code != 302

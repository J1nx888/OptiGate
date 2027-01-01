"""Contract tests for the API foundation and the SPA host
(the internal planning notes)."""
from __future__ import annotations

import pytest


def test_api_requires_a_session_and_never_triggers_the_browser_basic_auth_prompt(api_client):
    resp = api_client.get("/api/v1/meta")
    assert resp.status_code == 401
    assert "WWW-Authenticate" not in resp.headers
    assert resp.get_json()["error"]["code"] == "auth.required"


def test_unknown_api_path_is_a_json_404_not_an_html_page(api_client):
    resp = api_client.get("/api/v1/does-not-exist")
    assert resp.status_code == 404
    assert resp.get_json()["error"]["code"] == "http.404"


def test_a_404_outside_the_api_is_still_an_html_page(api_client):
    resp = api_client.get("/does-not-exist")
    assert resp.status_code == 404
    assert resp.mimetype == "text/html"


def test_api_responses_are_never_cached(api_client):
    assert api_client.get("/api/v1/meta").headers["Cache-Control"] == "no-store"


def test_write_without_json_content_type_is_refused_before_auth_is_even_checked(api_client):
    resp = api_client.post("/api/v1/auth/login", data="username=admin", content_type="text/plain")
    assert resp.status_code == 415


def test_cross_origin_write_is_blocked_by_the_existing_origin_check(api_client):
    resp = api_client.post(
        "/api/v1/auth/login", json={"username": "x", "password": "y"},
        headers={"Origin": "http://evil.example"},
    )
    assert resp.status_code == 403


def test_app_answers_503_when_the_spa_is_not_built(api_client):
    resp = api_client.get("/app/")
    assert resp.status_code == 503
    assert "frame-ancestors 'none'" in resp.headers["Content-Security-Policy"]


def _build_fake_spa(api_app, tmp_path):
    dist = tmp_path / "spa_dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><div id=root></div>", encoding="utf-8")
    (dist / "assets" / "index-abc123.js").write_text("console.log(1)", encoding="utf-8")
    api_app.config["OG_SPA_DIST"] = str(dist)


def test_client_side_routes_get_index_html_uncached_with_the_spa_csp(api_app, api_client, tmp_path):
    _build_fake_spa(api_app, tmp_path)
    resp = api_client.get("/app/users/3")
    assert resp.status_code == 200
    assert b"id=root" in resp.data
    # dashboard._no_store_html makes every HTML response "no-store, must-revalidate".
    assert resp.headers["Cache-Control"].startswith("no-store")
    assert "script-src 'self'" in resp.headers["Content-Security-Policy"]


def test_hashed_assets_are_cached_for_a_year(api_app, api_client, tmp_path):
    _build_fake_spa(api_app, tmp_path)
    resp = api_client.get("/app/assets/index-abc123.js")
    assert resp.status_code == 200
    assert "immutable" in resp.headers["Cache-Control"]


def test_missing_asset_is_404_not_index_html(api_app, api_client, tmp_path):
    _build_fake_spa(api_app, tmp_path)
    assert api_client.get("/app/assets/nope.js").status_code == 404


def test_asset_path_traversal_is_refused(api_app, api_client, tmp_path):
    _build_fake_spa(api_app, tmp_path)
    assert api_client.get("/app/assets/../../dashboard.py").status_code == 404


def test_app_without_trailing_slash_redirects(api_client):
    resp = api_client.get("/app")
    assert resp.status_code in (301, 308)
    assert resp.headers["Location"].endswith("/app/")


# ---- the internal planning notes: replacements for tests/test_dashboard.py's header and
# Origin-check rows (the internal planning notes)

def test_same_origin_and_origin_less_writes_pass_the_origin_check(api_client):
    """Refused for the missing session (401), not by the Origin check (403)."""
    body = {"username": "x", "password": "y"}
    same = api_client.post("/api/v1/auth/login", json=body, headers={"Origin": "http://localhost"})
    assert same.status_code == 401
    assert api_client.post("/api/v1/auth/login", json=body).status_code == 401
    cross = api_client.post("/api/v1/auth/login", json=body, headers={"Origin": "http://evil.example"})
    assert cross.status_code == 403


@pytest.mark.parametrize("header", ["Origin", "Referer"])
def test_a_malformed_origin_is_refused_like_a_foreign_one(api_client, header):
    resp = api_client.post("/api/v1/auth/login", json={}, headers={header: "http://[bad"})

    assert resp.status_code == 403


def test_every_kind_of_response_forbids_framing(api_app, api_client, tmp_path):
    dist = tmp_path / "spa_dist"
    dist.mkdir(exist_ok=True)
    (dist / "index.html").write_text("<!doctype html><div id=root></div>", encoding="utf-8")
    api_app.config["OG_SPA_DIST"] = str(dist)
    for path in ("/app/", "/app/users", "/api/v1/meta", "/blocked", "/users"):
        resp = api_client.get(path)
        assert resp.headers["X-Frame-Options"] == "DENY", path
        assert "frame-ancestors 'none'" in resp.headers["Content-Security-Policy"], path


def test_pages_of_the_new_interface_are_never_cached_but_static_files_can_be(api_app, api_client, tmp_path):
    dist = tmp_path / "spa_dist"
    dist.mkdir(exist_ok=True)
    (dist / "index.html").write_text("<!doctype html><div id=root></div>", encoding="utf-8")
    api_app.config["OG_SPA_DIST"] = str(dist)
    assert "no-store" in api_client.get("/app/settings").headers["Cache-Control"]
    assert "no-store" not in api_client.get("/static/manifest.webmanifest").headers.get("Cache-Control", "")

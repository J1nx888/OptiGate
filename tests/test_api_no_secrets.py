"""No GET endpoint may ever return a credential or secret
(spa/steps/07-testing-strategy.md). Detail endpoints with ids get the same
assertion in their own area tests."""
from __future__ import annotations

import re

FORBIDDEN = ("password_hash", "admin_password_hash", "adguard_password", "secret_key", "token_hash",
             "yt_api_key", "api_key")

# Endpoints that need a query to answer at all get a sample one, so they are
# still scanned rather than skipped.
SAMPLE_QUERY = {"/api/v1/categories/lookup": "?domain=example.com"}


def _parameterless_get_urls(api_app) -> list[str]:
    return [
        rule.rule for rule in api_app.url_map.iter_rules()
        if rule.rule.startswith("/api/v1/") and "GET" in rule.methods and "<" not in rule.rule
        and not rule.rule.endswith((".csv", "/backup"))
    ]


def test_no_parameterless_get_endpoint_returns_a_secret(api_app, signed_in):
    from api_factories import make_device, make_domain, make_group, make_user
    make_user()
    make_group()
    make_device()
    make_domain()
    # A YouTube API key is set, so the scan would catch an endpoint that
    # returned it.
    import db
    conn = db.get_conn()
    db.set_setting(conn, "yt_api_key", "AIza" + "x" * 35)
    conn.close()
    urls = _parameterless_get_urls(api_app)
    assert urls, "no API routes found"
    for url in urls:
        resp = signed_in.get(url + SAMPLE_QUERY.get(url, ""))
        assert resp.status_code == 200, f"{url} answered {resp.status_code}"
        text = resp.get_data(as_text=True)
        for key in FORBIDDEN:
            assert not re.search(rf'"{key}"', text), f"{url} returned {key}"


def test_the_guard_covers_the_endpoints_that_exist_today(api_app):
    """Guards the guard: if route discovery broke, the test above would pass
    with nothing checked."""
    urls = set(_parameterless_get_urls(api_app))
    assert {"/api/v1/meta", "/api/v1/auth/session", "/api/v1/lookups/entities"} <= urls

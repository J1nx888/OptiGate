"""No GET endpoint may ever return a credential or secret
(the internal planning notes). Detail endpoints with ids get the same
assertion in their own area tests."""
from __future__ import annotations

import re

import stored_secrets

# Every stored secret's name (stored_secrets.SECRET_SETTINGS, so a new one
# is covered without an edit here), plus the hashes and keys kept elsewhere.
FORBIDDEN = ("password_hash", "admin_password_hash", "secret_key", "token_hash", "api_key", "p256dh",
             *stored_secrets.SECRET_SETTINGS)
# Each stored secret is set to this, followed by its name, so the scan also
# catches an endpoint that returned the value under another name.
SECRET_VALUE = "og-secret-value-"

# Endpoints that need a query to answer at all get a sample one, so they are
# still scanned rather than skipped.
SAMPLE_QUERY = {
    "/api/v1/categories/lookup": "?domain=example.com",
    "/api/v1/dns/explain": "?name=example.com&client=unknown",
    # The first person, who has the first device.
    "/api/v1/site-check": "?user=1&site=example.com",
}


class _AllowingApp:
    """ExplainLookup's shape: the DNS App allows every name."""

    def ask(self, request, client):
        return [b"v=1", b"policy=none", b"name=" + request.name.encode(), b"qtype=A", b"client=unknown",
                b"kind=allow", b"step=13"]


def _parameterless_get_urls(api_app) -> list[str]:
    return [
        rule.rule for rule in api_app.url_map.iter_rules()
        if rule.rule.startswith("/api/v1/") and "GET" in rule.methods and "<" not in rule.rule
        # File downloads: the phone setup kit's contents are pinned in tests/test_phone_setup_kit.py.
        and not rule.rule.endswith((".csv", "/backup", "/setup-kit"))
    ]


def test_no_parameterless_get_endpoint_returns_a_secret(api_app, signed_in, monkeypatch, tmp_path):
    from api_factories import make_access_log_row, make_device, make_domain, make_group, make_user
    from technitium_fakes import TOKEN, FakeTechnitiumApi, use_token
    person = make_user()
    make_group()
    device = make_device(label="Tablet", user_id=person)
    make_domain()
    lookup = make_access_log_row(user_id=person, device_id=device, path="/video", ip_address="192.168.1.200")
    samples = {**SAMPLE_QUERY, "/api/v1/report/times": f"?log_id={lookup}"}
    # Every stored secret is set, so the scan would catch an endpoint that
    # returned one.
    import db
    conn = db.get_conn()
    for name in stored_secrets.SECRET_SETTINGS:
        stored_secrets.set_secret(conn, name, SECRET_VALUE + name)
    conn.close()
    # Technitium's API token file is readable and a fake Technitium
    # answers, so the DNS endpoints run their real code.
    use_token(monkeypatch, tmp_path)
    FakeTechnitiumApi().install(monkeypatch)
    # The DNS App explains a name; its answer carries no secret, and the explanation must add none.
    from services import dns_explain
    monkeypatch.setattr(dns_explain.ExplainLookup, "from_env", lambda timeout=None: _AllowingApp())
    monkeypatch.setattr(dns_explain, "DNS_DIR", str(tmp_path))
    urls = _parameterless_get_urls(api_app)
    assert urls, "no API routes found"
    for url in urls:
        resp = signed_in.get(url + samples.get(url, ""))
        assert resp.status_code == 200, f"{url} answered {resp.status_code}"
        text = resp.get_data(as_text=True)
        for key in FORBIDDEN:
            assert not re.search(rf'"{key}"', text), f"{url} returned {key}"
        assert SECRET_VALUE not in text, f"{url} returned a stored secret's value"
        assert TOKEN not in text, f"{url} returned Technitium's API token"


def test_the_guard_covers_the_endpoints_that_exist_today(api_app):
    """Guards the guard: if route discovery broke, the test above would pass
    with nothing checked."""
    urls = set(_parameterless_get_urls(api_app))
    assert {"/api/v1/meta", "/api/v1/auth/session", "/api/v1/lookups/entities",
            "/api/v1/report/dns-activity"} <= urls

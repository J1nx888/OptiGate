"""The kids' front on port 443 (internal #174): kids-tls's HAProxy configuration
(dashboard-tls/kids.cfg), the dashboard's own guard for what it passes
(dashboard/kids_front.py), and the two origins of a household
(common/household_origins.py). Static checks on the configuration; its
live behavior (names refused before a certificate is shown, the path
list, spoofed headers) was verified on HAProxy 2.6.12 on the smoke-test
VM -- see the internal design notes, V2."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

import block_page_server
from household_origins import HouseholdOrigins
from kids_front import KidsFront

REPO = Path(__file__).resolve().parent.parent
KIDS_CFG = (REPO / "dashboard-tls" / "kids.cfg").read_text()
ADMIN_CFG = (REPO / "dashboard-tls" / "haproxy.cfg").read_text()
DOCKERFILE = (REPO / "dashboard-tls" / "Dockerfile").read_text()
COMPOSE = yaml.safe_load((REPO / "docker-compose.yml").read_text())

KIDS_MARK = {KidsFront.HEADER: KidsFront.KIDS}
ADMIN_MARK = {KidsFront.HEADER: KidsFront.ADMIN}


def _section(config: str, name: str) -> list[str]:
    match = re.search(rf"^(?:frontend|backend) {name}\n(.*?)(?=^\S|\Z)", config, re.M | re.S)
    assert match, f"no section {name}"
    lines = (line.strip() for line in match.group(1).splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def _index(lines: list[str], start: str) -> int:
    return next(i for i, line in enumerate(lines) if line.startswith(start))


# ---- kids.cfg ----

def test_port_443_refuses_every_name_but_the_certificates_own():
    front = _section(KIDS_CFG, "kids_in")

    assert "bind 0.0.0.0:443 ssl crt /tls/dashboard.pem strict-sni alpn http/1.1" in front
    assert [line for line in front if line.startswith("bind")] == [front[0]]
    assert "ssl-min-ver TLSv1.2" in KIDS_CFG


def test_the_fronts_path_list_is_the_dashboards_own():
    front = _section(KIDS_CFG, "kids_in")
    exact = next(line for line in front if line.startswith("acl kid_path path "))
    prefixes = next(line for line in front if line.startswith("acl kid_path path_beg "))

    assert tuple(exact.split()[3:]) == KidsFront.EXACT
    assert tuple(prefixes.split()[3:]) == KidsFront.PREFIXES
    assert len([line for line in front if line.startswith("acl ")]) == 2


def test_only_listed_paths_reach_the_dashboard_and_the_rest_is_the_landing_page():
    front = _section(KIDS_CFG, "kids_in")

    assert "use_backend dashboard if kid_path" in front
    assert [line for line in front if line.startswith("use_backend")] == ["use_backend dashboard if kid_path"]
    assert "default_backend landing" in front
    # Besides the JS/CSS compression (test_dashboard_tls_front.py).
    dashboard = [line for line in _section(KIDS_CFG, "dashboard") if not line.startswith("compression ")]
    assert dashboard == ["server app 127.0.0.1:8788"]
    assert _section(KIDS_CFG, "landing") == [f"server page 127.0.0.1:{block_page_server.LANDING_FRONT_PORT}"]


def test_a_path_that_could_climb_out_of_the_list_is_refused_before_the_list_is_read():
    """path_beg compares the path as sent: /watch/yt/../../api/v1/users
    starts with a listed prefix."""
    front = _section(KIDS_CFG, "kids_in")
    deny = "http-request deny deny_status 400 if { path -m sub .. } || { path -m sub // } || { path -m sub % }"

    assert deny in front
    assert front.index(deny) < _index(front, "http-request set-header X-OptiGate-Front")
    assert front.index(deny) < _index(front, "use_backend")


def test_a_client_cannot_choose_its_own_address_or_mark():
    front = _section(KIDS_CFG, "kids_in")

    assert front.index("http-request del-header X-Forwarded-For") < front.index(
        "http-request set-header X-Forwarded-For %[src]")
    assert "http-request set-header X-Forwarded-Proto https" in front
    assert front.index("http-request del-header X-OptiGate-Front") < front.index(
        "http-request set-header X-OptiGate-Front kids if kid_path")


def test_the_admin_port_marks_its_requests_too():
    for name in ("dashboard_https", "dashboard_http"):
        # set-header replaces whatever the client sent under the name.
        assert "http-request set-header X-OptiGate-Front admin" in _section(ADMIN_CFG, name)


# ---- the kids-tls service ----

def test_kids_tls_is_its_own_service_with_only_the_right_to_bind_a_low_port():
    kids = COMPOSE["services"]["kids-tls"]

    assert kids["build"] == COMPOSE["services"]["dashboard-tls"]["build"]
    assert kids["cap_drop"] == ["ALL"] and kids["cap_add"] == ["NET_BIND_SERVICE"]
    assert kids["read_only"] is True
    assert kids["volumes"] == ["optigate_dashboard_tls:/tls:ro"]
    assert "HAPROXY_CFG=/etc/haproxy/kids.cfg" in kids["environment"]
    assert "HAPROXY_BIN=/usr/local/sbin/haproxy-lowport" in kids["environment"]


def test_the_admin_front_keeps_no_new_privileges_and_the_plain_binary():
    admin = COMPOSE["services"]["dashboard-tls"]

    assert "no-new-privileges:true" in admin["security_opt"]
    assert "cap_add" not in admin
    assert "environment" in admin and not any(e.startswith("HAPROXY_") for e in admin["environment"])
    assert "setcap 'cap_net_bind_service=+ep' /usr/local/sbin/haproxy-lowport" in DOCKERFILE
    assert DOCKERFILE.count("setcap") == 1
    assert "COPY dashboard-tls/kids.cfg /etc/haproxy/kids.cfg" in DOCKERFILE


def test_the_dashboard_no_longer_listens_on_port_443():
    assert not hasattr(block_page_server, "start_tls")
    assert "start_tls" not in (REPO / "dashboard" / "dashboard.py").read_text()


# ---- the dashboard's own guard ----

@pytest.mark.parametrize("path", [
    "/", "/app/", "/app/index.html", "/api/v1/meta", "/api/v1/users", "/blocked/", "/blocked/other", "/ca-certx",
    "/settings/ca-cert/upload", "/sw.js", "/static/sw.js", "/report", "/settings", "/kids/", "/watchx",
    "/watch/other",
])
def test_nothing_but_a_kids_path_answers_a_request_from_the_kids_front(api_client, path):
    assert api_client.get(path, headers=KIDS_MARK).status_code == 404


def test_the_admin_sign_in_is_not_reachable_through_the_kids_front(api_client):
    response = api_client.post("/api/v1/auth/login", json={"username": "x", "password": "y"}, headers=KIDS_MARK)

    assert response.status_code == 404


def test_the_kids_paths_answer_through_the_kids_front(api_client):
    assert api_client.get("/watch/api/v1/me", headers=KIDS_MARK).status_code == 200
    # No SPA build in the test app: the page itself answers 503, not 404.
    assert api_client.get("/watch", headers=KIDS_MARK).status_code == 503


def test_the_guard_runs_before_every_other_check(api_app):
    assert api_app.before_request_funcs[None][0].__name__ == "_only_kids_paths_on_the_kids_front"


def test_without_the_mark_nothing_changes(api_client):
    assert api_client.get("/api/v1/meta").status_code != 404
    assert api_client.get("/api/v1/meta", headers=ADMIN_MARK).status_code != 404


def test_the_guards_list():
    front = KidsFront()

    for path in ("/kids", "/watch", "/kids/api/v1/home", "/watch/api/v1/me", "/watch/yt/iframe_api.js",
                 "/app/assets/watch-abc.js", "/static/icons/favicon.ico", "/blocked", "/blocked/request-approval",
                 "/ca-cert"):
        assert front.allows(path), path

    for path in ("/", "/kids/", "/kidsx", "/app/", "/app/assetsx", "/api/v1/meta", "/static/sw.js", "",
                 "/blocked/", "/blockedx", "/ca-cert/", "/settings/ca-cert/regenerate"):
        assert not front.allows(path), path


# ---- the Watch page's old address ----

def test_the_watch_page_on_the_admin_port_leads_to_the_kids_origin(api_client):
    response = api_client.get("/watch", headers=ADMIN_MARK)

    assert response.status_code == 302
    assert response.headers["Location"] == "https://optigate.home/watch"


def test_the_watch_page_is_served_where_no_front_is_involved(api_client):
    """The development and e2e servers have no front."""
    assert api_client.get("/watch").status_code == 503


# ---- the two origins ----

@pytest.mark.parametrize("dashboard_url,dashboard", [
    ("", "https://optigate.home:8787"),
    ("http://192.168.1.200:8787", "https://optigate.home:8787"),
    ("http://192.168.1.200:9000/blocked", "https://optigate.home:9000"),
    ("http://192.168.1.200", "https://optigate.home:8787"),
    ("http://[bad", "https://optigate.home:8787"),
])
def test_the_kids_origin_has_no_port_and_the_dashboards_follows_dashboard_url(dashboard_url, dashboard):
    origins = HouseholdOrigins("OptiGate.Home.", dashboard_url)

    assert origins.kids == "https://optigate.home"
    assert origins.dashboard == dashboard
    assert origins.away_from_home == f"{dashboard}/app/integrations/away-from-home"
    assert origins.health == f"{dashboard}/app/system?tab=health"


def test_origins_follow_the_households_own_name(conn, monkeypatch):
    import db

    monkeypatch.setenv("DASHBOARD_URL", "http://192.168.1.200:8787")
    db.set_setting(conn, "optigate_hostname_prefix", "house")
    origins = HouseholdOrigins.for_household(conn)

    assert (origins.kids, origins.dashboard) == ("https://house.home", "https://house.home:8787")


def test_a_household_without_a_name_is_refused():
    with pytest.raises(ValueError):
        HouseholdOrigins("")


# ---- the block page and the certificate on the kids' origin (internal #209) ----

def _denied_row(api_app, ip="127.0.0.1"):
    import db

    conn = db.get_conn()
    user_id = conn.execute(
        "INSERT INTO users (username, password_hash, display_name, created_at) VALUES ('kid1', 'x', 'Alex', ?)",
        (db.now_iso(),),
    ).lastrowid
    row_id = conn.execute(
        "INSERT INTO access_log (ts, user_id, username, domain, path, allowed, reason, ip_address) "
        "VALUES (?, ?, 'kid1', 'www.crunchyroll.com', '/watch/x', 0, 'show_not_approved', ?)",
        (db.now_iso(), user_id, ip),
    ).lastrowid
    conn.commit()
    conn.close()

    return row_id


def _requested(row_id):
    import db

    conn = db.get_conn()
    try:
        return conn.execute("SELECT approval_requested_at FROM access_log WHERE id = ?", (row_id,)).fetchone()[0]
    finally:
        conn.close()


def test_the_block_page_answers_through_the_kids_front(api_app, api_client):
    _denied_row(api_app)
    response = api_client.get("/blocked", headers=KIDS_MARK)

    assert response.status_code == 403
    assert b"Request approval" in response.data and b"<script" not in response.data


def test_a_child_asks_from_the_block_page_on_the_kids_origin(api_app, api_client):
    row_id = _denied_row(api_app)
    same_origin = {**KIDS_MARK, "Origin": "http://localhost"}
    response = api_client.post("/blocked/request-approval", data={"log_id": row_id}, headers=same_origin)

    assert response.status_code == 302 and response.headers["Location"].endswith("/blocked")
    assert _requested(row_id) is not None


def test_another_site_cannot_press_the_button(api_app, api_client):
    row_id = _denied_row(api_app)

    for other in ({"Origin": "https://elsewhere.example"}, {"Origin": "null"},
                  {"Referer": "https://elsewhere.example/page"}):
        response = api_client.post("/blocked/request-approval", data={"log_id": row_id}, headers={**KIDS_MARK, **other})
        assert response.status_code == 403

    assert _requested(row_id) is None


def test_the_button_marks_only_the_callers_own_row(api_app, api_client):
    row_id = _denied_row(api_app, ip="192.168.1.200")
    api_client.post("/blocked/request-approval", data={"log_id": row_id}, headers=KIDS_MARK)

    assert _requested(row_id) is None


def test_the_block_page_on_the_admin_port_leads_to_the_kids_origin(api_app, api_client):
    row_id = _denied_row(api_app)
    page = api_client.get("/blocked", headers=ADMIN_MARK)
    button = api_client.post("/blocked/request-approval", data={"log_id": row_id}, headers=ADMIN_MARK)

    assert (page.status_code, page.headers["Location"]) == (302, "https://optigate.home/blocked")
    assert (button.status_code, button.headers["Location"]) == (303, "https://optigate.home/blocked")
    assert _requested(row_id) is None


def test_the_block_page_is_served_where_no_front_is_involved(api_client):
    assert api_client.get("/blocked").status_code == 403


def test_the_certificate_is_downloaded_from_either_front(api_app, api_client, tmp_path, monkeypatch):
    import dashboard

    certificate = tmp_path / "ca_cert.pem"
    certificate.write_bytes(b"-----BEGIN CERTIFICATE-----\nexample\n-----END CERTIFICATE-----\n")
    monkeypatch.setattr(dashboard, "CA_CERT_PATH", certificate)

    for mark in (KIDS_MARK, ADMIN_MARK, {}):
        response = api_client.get("/ca-cert", headers=mark)

        assert response.status_code == 200 and response.data == certificate.read_bytes()
        assert response.headers["Content-Type"] == "application/x-x509-ca-cert"
        assert "optigate-ca.crt" in response.headers["Content-Disposition"]


def test_a_private_key_in_the_certificate_file_is_never_downloaded(api_app, api_client, tmp_path, monkeypatch):
    import dashboard

    public = b"-----BEGIN CERTIFICATE-----\nexample\n-----END CERTIFICATE-----\n"
    combined = tmp_path / "ca_cert.pem"
    combined.write_bytes(public + b"-----BEGIN RSA PRIVATE KEY-----\nTm90QVJlYWxLZXk=\n-----END RSA PRIVATE KEY-----\n")
    monkeypatch.setattr(dashboard, "CA_CERT_PATH", combined)

    assert api_client.get("/ca-cert").data == public


def test_the_block_page_and_the_certificate_have_their_own_addresses():
    origins = HouseholdOrigins("optigate.home", "http://192.168.1.200:8787")

    assert origins.blocked_page == "https://optigate.home/blocked"
    assert origins.certificate == "http://optigate.home/ca-cert"


def test_squid_sends_a_refused_device_to_the_kids_origin():
    entrypoint = (REPO / "proxy" / "entrypoint.sh").read_text()

    assert "HouseholdOrigins.for_household(db.get_conn()).blocked_page" in entrypoint
    assert 'echo "deny_info ${BLOCKED_URL} authz_refused" >> /etc/squid/squid.conf' in entrypoint
    # Only a well-formed address of the household's own is written into
    # squid.conf; anything else falls back to the admin port's, which
    # redirects.
    assert "https://*.home/blocked) ;;" in entrypoint
    assert '*) BLOCKED_URL="${DASHBOARD_URL}/blocked" ;;' in entrypoint
    assert entrypoint.count("deny_info ") == 1


def test_the_block_page_waits_for_a_denial_the_proxy_has_not_written_yet(api_app, api_client, monkeypatch):
    """The proxy writes its row a moment after Squid redirects the device."""
    import dashboard

    naps = []

    def _the_row_arrives(seconds):
        naps.append(seconds)

        if len(naps) == 3:
            _denied_row(api_app)

    monkeypatch.setattr(dashboard.time, "sleep", _the_row_arrives)
    response = api_client.get("/blocked", headers=KIDS_MARK)

    assert b"Request approval" in response.data and len(naps) == 3


def test_the_block_page_lets_the_new_denial_land_before_it_takes_an_older_one(api_app, api_client, monkeypatch):
    import dashboard
    import db

    old = _denied_row(api_app)
    new = []

    def _the_row_arrives(seconds):
        if not new:
            fresh = db.get_conn()
            new.append(fresh.execute(
                "INSERT INTO access_log (ts, user_id, username, domain, path, allowed, reason, ip_address) "
                "SELECT ?, user_id, username, 'other.example', '/', 0, reason, ip_address FROM access_log WHERE id = ?",
                (db.now_iso(), old),
            ).lastrowid)
            fresh.commit()
            fresh.close()

    monkeypatch.setattr(dashboard.time, "sleep", _the_row_arrives)
    page = api_client.get("/blocked", headers=KIDS_MARK).get_data(as_text=True)

    assert f'value="{new[0]}"' in page and f'value="{old}"' not in page
    # Longer than the proxy's batch delay.
    from access_log_writer import AccessLogWriter
    import inspect

    batch = inspect.signature(AccessLogWriter.__init__).parameters["batch_seconds"].default
    assert dashboard.BLOCKED_ROW_SETTLE_SECONDS > batch


def test_the_block_page_does_not_wait_long_when_nothing_was_denied(api_client):
    import dashboard

    assert dashboard.BLOCKED_ROW_WAIT_SECONDS <= 1
    response = api_client.get("/blocked", headers=KIDS_MARK)

    assert response.status_code == 403 and b"Request approval" not in response.data


def test_only_a_few_block_pages_wait_at_once_so_the_admin_app_keeps_its_threads_gh463(api_client, monkeypatch):
    import dashboard

    slept = []
    monkeypatch.setattr(dashboard.time, "sleep", slept.append)
    for _ in range(dashboard.BLOCKED_PAGE_WAITERS):
        assert dashboard._BLOCKED_PAGE_WAITS.acquire(blocking=False)
    try:
        response = api_client.get("/blocked", headers=KIDS_MARK)
    finally:
        for _ in range(dashboard.BLOCKED_PAGE_WAITERS):
            dashboard._BLOCKED_PAGE_WAITS.release()

    assert response.status_code == 403
    assert slept == []
    assert dashboard.BLOCKED_PAGE_WAITERS < dashboard.DASHBOARD_THREADS // 2

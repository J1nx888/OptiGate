"""dashboard-tls (the dashboard's HTTPS front) and the dashboard's side
of that pairing. Static checks on haproxy.cfg / entrypoint.sh /
docker-compose.yml; the live behavior (TLS and plain HTTP on one port,
redirect, client address reaching the dashboard) was verified on the
smoke-test VM and production -- see the internal development log 2026-09-24."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parent.parent
CFG = (REPO / "dashboard-tls" / "haproxy.cfg").read_text()
ENTRYPOINT = (REPO / "dashboard-tls" / "entrypoint.sh").read_text()
COMPOSE = yaml.safe_load((REPO / "docker-compose.yml").read_text())


def _section(name: str) -> str:
    match = re.search(rf"^(?:frontend|backend) {name}\n(.*?)(?=^\S|\Z)", CFG, re.M | re.S)
    assert match, f"no section {name}"
    return "\n".join(line for line in match.group(1).splitlines() if not line.strip().startswith("#"))


def test_one_public_port_routes_tls_and_plain_http_by_their_first_bytes():
    front = _section("dashboard_in")
    assert 'bind "${DASHBOARD_BIND}:8787"' in front
    assert "mode tcp" in front
    assert "tcp-request content accept if { req.ssl_hello_type 1 }" in front
    # Plain HTTP must be accepted as soon as it's recognizable, not after
    # waiting out the inspect delay.
    assert "tcp-request content accept if HTTP" in front
    assert "use_backend to_https if { req.ssl_hello_type 1 }" in front
    assert "default_backend to_http" in front


def test_internal_hops_use_private_unix_sockets_with_the_client_address():
    for backend, sock in (("to_https", "/tmp/dashboard-https.sock"), ("to_http", "/tmp/dashboard-http.sock")):
        assert f"{sock} send-proxy-v2" in _section(backend)
    assert "bind /tmp/dashboard-https.sock accept-proxy ssl crt /tls/dashboard.pem" in _section("dashboard_https")
    assert "bind /tmp/dashboard-http.sock accept-proxy" in _section("dashboard_http")
    # abns@ sockets would be shared with every process on the host
    # (network_mode: host), letting any of them forge a client address.
    assert not any("abns@" in line for line in CFG.splitlines() if not line.strip().startswith("#"))


def test_https_frontend_sets_forwarded_headers_from_the_real_connection():
    https = _section("dashboard_https")
    assert https.index("http-request del-header X-Forwarded-For") < https.index("http-request set-header X-Forwarded-For %[src]")
    assert "http-request set-header X-Forwarded-Proto https" in https
    assert "redirect" not in https


def test_plain_http_is_redirected_to_https_except_the_ca_download():
    plain = _section("dashboard_http")
    assert "http-request redirect scheme https code 302 unless { path /ca-cert }" in plain
    assert "http-request set-header X-Forwarded-Proto http" in plain
    assert plain.index("http-request del-header X-Forwarded-For") < plain.index("http-request set-header X-Forwarded-For %[src]")


def test_both_frontends_reach_the_dashboard_on_its_internal_port():
    assert "server app 127.0.0.1:8788" in _section("dashboard")
    assert "default_backend dashboard" in _section("dashboard_https")
    assert "default_backend dashboard" in _section("dashboard_http")


def test_tls_is_at_least_1_2():
    assert "ssl-min-ver TLSv1.2" in CFG


def test_entrypoint_waits_for_the_certificate_and_reloads_on_change():
    assert 'while [ ! -s "$CERT" ]' in ENTRYPOINT
    assert 'kill -USR2 "$haproxy_pid"' in ENTRYPOINT
    assert "haproxy_pid=$$" in ENTRYPOINT
    assert 'HAPROXY_CFG="${HAPROXY_CFG:-/etc/haproxy/haproxy.cfg}"' in ENTRYPOINT
    assert 'HAPROXY_BIN="${HAPROXY_BIN:-haproxy}"' in ENTRYPOINT
    assert ENTRYPOINT.rstrip().endswith('exec "$HAPROXY_BIN" -W -db -f "$HAPROXY_CFG"')
    assert 'export DASHBOARD_BIND="${DASHBOARD_BIND:-127.0.0.1}"' in ENTRYPOINT


def test_entrypoint_is_valid_sh():
    result = subprocess.run(["sh", "-n", str(REPO / "dashboard-tls" / "entrypoint.sh")], capture_output=True)
    assert result.returncode == 0, result.stderr


def test_compose_keeps_the_ca_key_out_of_dashboard_tls():
    front = COMPOSE["services"]["dashboard-tls"]
    assert front["volumes"] == ["optigate_dashboard_tls:/tls:ro"]
    assert front["cap_drop"] == ["ALL"]
    assert front["read_only"] is True
    assert "DASHBOARD_BIND=${DASHBOARD_BIND:-127.0.0.1}" in front["environment"]
    dash = COMPOSE["services"]["dashboard"]
    assert "optigate_dashboard_tls:/tls" in dash["volumes"]
    assert "DASHBOARD_HOST=127.0.0.1" in dash["environment"]
    assert "DASHBOARD_PORT=8788" in dash["environment"]
    assert "optigate_dashboard_tls" in COMPOSE["volumes"]


@pytest.fixture
def dashboard_module(conn):
    import dashboard
    return dashboard


def test_dashboard_trusts_forwarded_headers_only_from_the_local_front(dashboard_module):
    options = dashboard_module._waitress_options("127.0.0.1", 8788)
    assert options["trusted_proxy"] == "127.0.0.1"
    assert options["trusted_proxy_count"] == 1
    assert options["trusted_proxy_headers"] == {"x-forwarded-for", "x-forwarded-proto"}
    assert options["clear_untrusted_proxy_headers"] is True
    assert (options["host"], options["port"]) == ("127.0.0.1", 8788)


@pytest.mark.parametrize(("config", "front"), [("haproxy.cfg", "dashboard_in"), ("kids.cfg", "kids_in")])
def test_one_address_cannot_use_up_the_dashboards_connections(dashboard_module, config, front):
    """internal #819: a body sent very slowly holds a connection for as long as it likes."""
    text = (REPO / "dashboard-tls" / config).read_text()
    section = re.search(rf"^frontend {front}\n(.*?)(?=^\S|\Z)", text, re.M | re.S).group(1)

    assert re.search(r"stick-table type ip size \S+ expire \S+ store conn_cur", section)
    assert "tcp-request connection track-sc0 src" in section
    limit = int(re.search(r"tcp-request connection reject if \{ sc0_conn_cur gt (\d+) \}", section).group(1))
    assert limit * 10 < dashboard_module._waitress_options("127.0.0.1", 8788)["connection_limit"]


@pytest.mark.parametrize("config", ["haproxy.cfg", "kids.cfg"])
def test_only_javascript_and_css_are_compressed(config):
    """internal #360: the SPA's JS and CSS go out gzipped. Nothing else does:
    compressing an answer that mixes a secret with text a client can
    steer leaks the secret through the answer's length (BREACH)."""
    text = (REPO / "dashboard-tls" / config).read_text()
    lines = [line.split("#")[0].split() for line in text.splitlines()]
    types = [word for line in lines if line[:2] == ["compression", "type"] for word in line[2:]]
    assert sorted(types) == ["application/javascript", "text/css", "text/javascript"]
    assert ["compression", "algo", "gzip"] in lines
    assert sum(1 for line in lines if line[:1] == ["compression"]) == 2, "only the dashboard backend compresses"
    assert "compression" in re.search(r"^backend dashboard\n(.*?)(?=^\S|\Z)", text, re.M | re.S).group(1)


def test_the_dashboard_serves_its_assets_as_the_types_the_fronts_compress():
    import mimetypes

    assert mimetypes.guess_type("x.js")[0] in ("text/javascript", "application/javascript")
    assert mimetypes.guess_type("x.css")[0] == "text/css"

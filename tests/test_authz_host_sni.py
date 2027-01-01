"""A decrypted request must name the site its TLS connection was opened to.
Squid checks the server certificate against the SNI only and sends the
request down that connection, so a different Host would be judged as
another site while the connected one answers it."""
from __future__ import annotations

import io
import re
from pathlib import Path

import pytest

import authz_helper
import destination_check
import squid_helper
from test_helpers_protocol import _add_domain, _add_user, _bind_ip_to_user

KID_IP = "192.168.1.200"
SITE = "example.com"
TEMPLATE = Path(__file__).resolve().parent.parent / "proxy" / "squid.conf.template"


@pytest.fixture
def ask(conn, monkeypatch):
    """The whole line protocol: Squid's reply to one request."""
    kid = _add_user(conn, "kid", "pw")
    _bind_ip_to_user(conn, kid["id"], KID_IP)
    site = _add_domain(conn, r"example\.com", mode="bump", is_global=1)
    conn.execute("INSERT INTO domain_paths (domain_id, pattern) VALUES (?, '^/ok')", (site["id"],))
    conn.commit()

    def reply(host, path, sni, port="443"):
        line = f"{KID_IP} {host} {path} 203.0.113.1 {port} - GET {sni} -\n"
        out = io.StringIO()
        monkeypatch.setattr("sys.stdin", io.StringIO(line))
        monkeypatch.setattr("sys.stdout", out)
        squid_helper.run("authz_helper", authz_helper.FIELD_COUNT, authz_helper.decide)
        return out.getvalue().strip()
    return reply


def _last_reason(conn):
    return conn.execute("SELECT allowed, reason FROM access_log ORDER BY id DESC LIMIT 1").fetchone()


def test_a_host_that_isnt_the_sni_is_refused_and_logged(conn, ask):
    assert ask("anything.example", "/secret", SITE) == "ERR"
    row = _last_reason(conn)
    assert (row["allowed"], row["reason"]) == (0, "address_mismatch")


def test_an_allowed_path_is_refused_too_when_the_host_isnt_the_sni(ask):
    assert ask("anything.example", "/ok", SITE) == "ERR"


@pytest.mark.parametrize("host, sni", [
    (SITE, SITE),
    (f"{SITE}:443", SITE),
    ("Example.COM", SITE),
    (f"{SITE}.", SITE),
    (SITE, f"{SITE}."),
], ids=["same", "with-port", "case", "host-trailing-dot", "sni-trailing-dot"])
def test_the_same_name_is_judged_as_before(ask, host, sni):
    assert ask(host, "/ok", sni) == "OK"
    assert ask(host, "/secret", sni) == "ERR"


def test_plain_http_has_no_sni_to_compare(conn, ask, monkeypatch):
    monkeypatch.setattr(authz_helper._DESTINATIONS, "check", lambda *_args: destination_check.OK)
    assert ask("unknown.example", "/", "-", port="80") == "OK"


def test_squid_sends_the_sni_to_the_helper():
    text = TEMPLATE.read_text(encoding="utf-8")
    fmt = re.search(r"^external_acl_type authz_check [^\n]*\\\n([^\n]*)\\$", text, re.MULTILINE).group(1)
    assert fmt.split() == ["%>a", "%DST", "%PATH", "%>la", "%>lp", "%{Referer}>h", "%METHOD", "%ssl::>sni", "%DATA"]

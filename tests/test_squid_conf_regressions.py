"""Regression tests for proxy/squid.conf.template's own text/structure --
Squid's ACL/protocol semantics aren't something a pure Python unit test
of the helper *logic* can catch, so these tests check the rendered
config directly instead.

1. Every external_acl_type FORMAT string needs an explicit %DATA macro:
   Squid always appends %DATA to a FORMAT unless it's already present, so
   an omitted macro means the helper receives one more field on the wire
   than its registered field_count expects, and the line is rejected as
   malformed.

2. `http_access allow step1`/`step2` must be qualified with CONNECT --
   left bare, they also grant access to the real *decrypted* HTTP request
   that follows a bump decision, since Squid's at_step state doesn't
   reset after step2 is reached.
"""
from __future__ import annotations

import re
from pathlib import Path

import authz_helper
import sni_helper
import squid_helper

TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "proxy" / "squid.conf.template"


def _expected_field_count(acl_name: str) -> int:
    """How many fields Squid will actually send on the wire for the named
    external_acl_type: its FORMAT line's %macro count, plus 1 for the
    implicit %DATA Squid appends unless %DATA is already present."""
    text = TEMPLATE_PATH.read_text()
    # `external_acl_type NAME options... \` then `FORMAT... \` then the helper
    # command line -- two backslash-continued lines.
    pattern = re.compile(
        rf"external_acl_type\s+{re.escape(acl_name)}\s+.*?\\\s*\n(.*?)\\\s*\n",
        re.DOTALL,
    )
    match = pattern.search(text)
    assert match, f"could not find external_acl_type {acl_name!r} in {TEMPLATE_PATH}"
    format_line = match.group(1)
    macros = re.findall(r"%\S+", format_line)
    assert macros, f"no %macros found for {acl_name}: {format_line!r}"
    return len(macros) if "%DATA" in macros else len(macros) + 1


def _captured_field_count(monkeypatch, call) -> int:
    captured: dict = {}

    def fake_run(name, field_count, handler, **kwargs):
        captured["field_count"] = field_count
        return 0

    # sni_helper and authz_helper both `import squid_helper` -- same cached
    # module object, so patching it here intercepts either's main().
    monkeypatch.setattr(squid_helper, "run", fake_run)
    call()
    assert "field_count" in captured, "squid_helper.run was never called"
    return captured["field_count"]


def test_sni_helper_field_count_matches_squid_conf_template(monkeypatch):
    for mode, acl_name in [
        ("bump", "sni_bump_check"),
        ("trusted", "sni_trusted_check"),
        ("splice", "sni_splice_check"),
        ("block_page", "sni_block_page_check"),
    ]:
        monkeypatch.setattr("sys.argv", ["sni_helper.py", mode])
        actual = _captured_field_count(monkeypatch, sni_helper.main)
        expected = _expected_field_count(acl_name)
        assert actual == expected, (
            f"sni_helper.py {mode}: registered field_count={actual} but "
            f"squid.conf.template's {acl_name} FORMAT actually sends {expected} fields"
        )


def test_authz_helper_field_count_matches_squid_conf_template(monkeypatch):
    actual = _captured_field_count(monkeypatch, authz_helper.main)
    expected = _expected_field_count("authz_check")
    assert actual == expected, (
        f"authz_helper.py: registered field_count={actual} but "
        f"squid.conf.template's authz_check FORMAT actually sends {expected} fields"
    )


def test_step_acls_in_http_access_are_qualified_with_connect():
    """A bare `http_access allow step2` (or step1) also grants access to
    the real *decrypted* HTTP request that follows a bump decision --
    Squid's at_step state doesn't reset after step2 is reached, so that
    request is still evaluated as "at step2" too. This would let an
    authenticated user reach ANY bump-mode content without ever being
    checked by authz_allowed. Fixed by requiring CONNECT alongside
    step1/step2, which only ever matches during the tunnel/negotiation
    phase (the decrypted inner request's method is GET/POST/etc., never
    CONNECT). This test can't reproduce Squid's own ACL semantics, but it
    stops the fix from being silently reverted to a bare `allow
    step1`/`allow step2` line.
    """
    text = TEMPLATE_PATH.read_text()
    for line in text.splitlines():
        stripped = line.strip()
        if re.fullmatch(r"http_access\s+allow\s+step[12]", stripped):
            raise AssertionError(
                f"{stripped!r} must be qualified with CONNECT "
                f"(e.g. 'http_access allow CONNECT step1') -- see "
                f"the internal development history for why a bare step1/step2 "
                f"bypasses authz_allowed entirely."
            )


def test_a_connect_is_refused_on_every_port_but_the_tls_one():
    """internal #463: port 3129 takes a bump-enabled device's port 80. Before any
    `http_access allow CONNECT`, a CONNECT on any port but the named https_port must
    be refused, or a device gets an unfiltered tunnel by sending its own CONNECT."""
    text = TEMPLATE_PATH.read_text()
    rules = [line.split() for line in text.splitlines() if line.startswith("http_access ")]
    assert re.search(r"^https_port 127\.0\.0\.1:3140 .*\bname=tls_intercept\b", text, re.MULTILINE)
    assert re.search(r"^acl tls_intercept_port myportname tls_intercept$", text, re.MULTILINE)
    deny = rules.index(["http_access", "deny", "CONNECT", "!tls_intercept_port"])
    allow = rules.index(["http_access", "allow", "CONNECT", "step1"])
    assert deny < allow


def _rules(directive: str) -> list[list[str]]:
    return [line.split()[1:] for line in TEMPLATE_PATH.read_text().splitlines() if line.startswith(f"{directive} ")]


def test_a_tunnel_passes_only_when_a_splice_rule_chose_it():
    """internal #823, both seen on Squid 5.7: a CONNECT sent inside a decrypted connection got a
    tunnel to that site, and so did a connection Squid spliced for want of an answer."""
    connects = [rule for rule in _rules("http_access") if "CONNECT" in rule]
    assert connects == [
        ["deny", "CONNECT", "!SSL_ports"],
        ["deny", "CONNECT", "!tls_intercept_port"],
        ["allow", "CONNECT", "step1"],
        ["allow", "CONNECT", "step2", "marked_spliced"],
        ["deny", "CONNECT"],
    ]
    acls = _rules("acl")
    assert ["mark_spliced", "annotate_client", "optigate_spliced=yes"] in acls
    assert ["marked_spliced", "note", "optigate_spliced", "yes"] in acls
    # The mark goes last: Squid sets it only once the rule's other parts matched.
    splices = [rule for rule in _rules("ssl_bump") if rule[0] == "splice"]
    assert [rule[-1] for rule in splices] == ["mark_spliced", "mark_spliced"]
    assert not [rule for rule in _rules("ssl_bump") if rule[0] != "splice" and "mark_spliced" in rule]


def test_a_burst_of_connections_waits_for_its_checks():
    """internal #823: past the default queue of 20, Squid 5.7 skipped the check and spliced."""
    text = TEMPLATE_PATH.read_text()
    checks = re.findall(r"^external_acl_type (sni_\w+) (.*)$", text, re.MULTILINE)
    assert len(checks) == 4
    for name, options in checks:
        size = re.search(r"\bqueue-size=(\d+)\b", options)
        assert size and int(size.group(1)) >= 65536, name


def test_no_proxy_auth_left_in_intercept_mode():
    """An intercepted connection has no CONNECT handshake for Squid to
    challenge with a 407, so auth_param basic/proxy_auth must never creep
    back in -- if it did, every intercepted connection would be denied
    outright (fails closed, but silently breaks the entire bump-tier
    feature)."""
    text = TEMPLATE_PATH.read_text()
    assert "auth_param basic" not in text
    assert "proxy_auth" not in text


def test_ports_are_intercept_mode_not_explicit_proxy():
    """The old explicit-proxy `http_port 3128 ssl-bump` must not come
    back -- it's fundamentally incompatible with NAT-redirected traffic
    (no CONNECT is ever sent for an intercepted HTTPS connection).

    `http_port 127.0.0.1:3128` is NOT that port coming back -- it's a
    deliberate, loopback-only, non-intercept port that exists purely so
    Squid has a "normal" address to build its own internal URLs from
    (built-in icons for e.g. FTP listings); without it, an intercept-only
    Squid FATALs at startup with "mimeLoadIcon: cannot parse internal
    URL" before ever opening the real intercept listeners. It's never
    reachable from outside the container and never carries real traffic,
    so the meaningful guard is "no *explicit ssl-bump proxy* on 3128",
    not "the digits 3128 never appear in the file"."""
    text = TEMPLATE_PATH.read_text()
    assert re.search(r"^http_port\s+3129\s+intercept\s*$", text, re.MULTILINE)
    # https_port moved to 127.0.0.1:3140 as of the sni-router work -- port
    # 3130 itself is now owned by the sni-router (HAProxy) service, which
    # relays to Squid here via a plain `nft` redirect (see
    # sni-router/entrypoint.sh). `intercept`, not `tproxy`: switched back
    # 2026-09-21+ (the internal development log, Bug 3b) after `tproxy` was confirmed live
    # to make Squid's own fake-CONNECT machinery misidentify this port's
    # own literal bind address as the connection's destination -- see
    # squid.conf.template's own PORT/TLS section comment for the full
    # history of both changes.
    assert re.search(r"^https_port\s+127\.0\.0\.1:3140\s+intercept\s+ssl-bump\b", text, re.MULTILINE)
    assert not re.search(r"^https_port\s+127\.0\.0\.1:3140\s+tproxy\b", text, re.MULTILINE)
    assert not re.search(r"^https_port\s+3130\b", text, re.MULTILINE)
    assert not re.search(r"^http_port\s+3128\s+ssl-bump\b", text, re.MULTILINE)
    assert re.search(r"^http_port\s+127\.0\.0\.1:3128\s*$", text, re.MULTILINE)


def test_ssl_bump_catchall_is_still_terminate_not_splice():
    """Guards against flipping `ssl_bump terminate step2 all` to `splice`
    before the DNS tier is trusted as the
    domain-level gate: doing so now would make block_page_mode='terminate'
    (the default) silently splice unconfigured/unassigned domains through
    unfiltered instead of denying them -- a real regression, not a no-op.
    See squid.conf.template's own comment on this line. Revisit together
    only once that changes."""
    text = TEMPLATE_PATH.read_text()
    assert re.search(r"^ssl_bump\s+terminate\s+step2\s+all\s*$", text, re.MULTILINE), (
        "the ssl_bump catch-all must stay 'terminate' until the DNS tier "
        "is the trusted gate -- see the comment above this rule "
        "in squid.conf.template"
    )
    assert not re.search(r"^ssl_bump\s+splice\s+step2\s+all\s*$", text, re.MULTILINE)


def test_squids_status_pages_are_refused_before_anything_is_allowed():
    """They list every decrypted device's open requests with their full addresses (internal #823)."""
    assert _rules("http_access")[0] == ["deny", "manager"]
    assert _rules("cachemgr_passwd") == [["disable", "all"]]


def test_http_access_catchall_is_still_deny_not_allow():
    """Companion guard to the ssl_bump catch-all test above, for the same
    reason: plain HTTP (intercept, no ssl_bump) falls straight through to
    the final http_access line with no other check in front of it, so it
    must stay deny-by-default until the DNS tier is the authoritative
    domain-level gate."""
    text = TEMPLATE_PATH.read_text()
    lines = [l.strip() for l in text.splitlines() if l.strip().startswith("http_access")]
    assert lines[-1] == "http_access deny all", (
        f"expected the final http_access rule to be 'http_access deny all', got {lines[-1]!r}"
    )


def test_a_refused_request_is_denied_by_a_line_that_names_the_block_page_acl():
    """Squid picks a deny_info page by the last ACL of the DENYING line.
    With only `allow authz_allowed` then `deny all`, a refused request got
    Squid's own "Access Denied" page and the block-page redirect never
    happened (internal #209, seen on Squid 5.7 on the smoke-test VM). The line
    names an ACL that matches everything, not `!authz_allowed`, which asked
    the helper a second time for every refusal (internal #463)."""
    text = TEMPLATE_PATH.read_text()
    lines = [l.strip() for l in text.splitlines() if l.strip().startswith("http_access")]

    assert lines[-3:] == [
        "http_access allow authz_allowed", "http_access deny authz_refused", "http_access deny all",
    ]
    assert re.search(r"^acl authz_refused src all$", text, re.MULTILINE)
    assert "external" not in re.search(r"^acl authz_refused .*$", text, re.MULTILINE).group(0)
    entrypoint = (TEMPLATE_PATH.parent / "entrypoint.sh").read_text()
    assert 'deny_info ${BLOCKED_URL} authz_refused' in entrypoint


def test_alt_svc_response_header_is_stripped():
    """controller/dns_rules.py's EchStripRules already
    withholds the DNS HTTPS record's alpn="h3" hint for every bump-mode
    domain, but that alone doesn't stop Chrome's ERR_QUIC_PROTOCOL_ERROR
    -- Chrome also caches h3 support from a real Alt-Svc response header,
    independent of DNS.

    This also guards against scoping the rule with an ACL like `acl
    bumped ssl::bumped` again: `ssl::bumped` is not a real Squid ACL type
    ("FATAL: Invalid ACL type 'ssl::bumped'"), so that crash-loops the
    proxy container. An unconditional `reply_header_access Alt-Svc deny
    all` is used instead -- still effectively scoped to bumped traffic in
    practice, since a spliced connection is never HTTP-parsed by Squid at
    all regardless of any ACL."""
    text = TEMPLATE_PATH.read_text()
    active_lines = [
        line for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert not any("ssl::bumped" in line for line in active_lines), (
        "ssl::bumped is not a real Squid ACL type -- confirmed FATAL on "
        "production Squid 5.7 ('Invalid ACL type'). Do not reintroduce it "
        "as an active directive (mentioning it in a comment, e.g. this "
        "incident's own writeup, is fine)."
    )
    assert re.search(r"^reply_header_access\s+Alt-Svc\s+deny\s+all\s*$", text, re.MULTILINE), (
        "expected `reply_header_access Alt-Svc deny all` -- see squid.conf.template's "
        "RESPONSE HEADER HYGIENE section"
    )


def test_host_verify_strict_is_off_for_intercept_mode():
    """With Squid's stricter host verification, an intercepted connection
    to a large multi-IP CDN gets killed with `SECURITY ALERT: Host header
    forgery detected` + NONE_NONE/409 whenever the client's connected IP
    isn't in Squid's own fresh re-resolution of the SNI name -- which is
    most of the time for a short-TTL CDN pool. `host_verify_strict off`
    makes Squid treat the intercepted destination as authoritative
    instead. It must sit BEFORE the ssl_bump chain (it governs how the
    intercepted destination is established, which happens first)."""
    text = TEMPLATE_PATH.read_text()
    m = re.search(r"^host_verify_strict\s+off\s*$", text, re.MULTILINE)
    assert m, "host_verify_strict off must be set -- see the comment block above it in squid.conf.template"
    first_ssl_bump = text.index("ssl_bump ")
    assert m.start() < first_ssl_bump, "host_verify_strict must be configured before the ssl_bump rules"


def test_squid_does_not_leak_the_device_ip_or_its_own_version_upstream():
    """internal #106: defaults add X-Forwarded-For (the device's LAN IP) and Via
    (host + Squid version) to every bumped request sent upstream."""
    text = TEMPLATE_PATH.read_text(encoding="utf-8")
    assert re.search(r"^forwarded_for delete$", text, re.M)
    assert re.search(r"^via off$", text, re.M)


ENTRYPOINT_PATH = TEMPLATE_PATH.parent / "entrypoint.sh"


DOCKER_STOP_SECONDS = 10


def test_squid_stops_before_docker_kills_it():
    """Squid's default 30 s shutdown outlasted Docker's 10 s stop timeout, so
    every stop ended in a kill that could leave the certificate cache broken."""
    match = re.search(r"^shutdown_lifetime (\d+) seconds$", TEMPLATE_PATH.read_text(), re.MULTILINE)
    assert match and int(match.group(1)) < DOCKER_STOP_SECONDS


def test_the_certificate_cache_is_rebuilt_at_every_start():
    """A cache left half-written by a kill crashed the certificate helper at
    every start after; it is only a cache, so it is made afresh each time."""
    entrypoint = (TEMPLATE_PATH.parent / "entrypoint.sh").read_text()
    remove = entrypoint.index("rm -rf /var/lib/squid/ssl_db\n")
    create = entrypoint.index("security_file_certgen -c -s /var/lib/squid/ssl_db")
    assert remove < create
    assert "if [ ! -d /var/lib/squid/ssl_db ]" not in entrypoint

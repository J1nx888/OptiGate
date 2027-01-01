"""An integration's own site is decrypted per person (internal #140, step A3;
the internal design notes, Q1): sni_helper decrypts it only for a
device whose person the integration is switched on for, and passes it
untouched for every other device, so their apps for that service keep
working. Shown on a made-up site integration, so it runs without any
integration folder."""
from __future__ import annotations

import pytest

import authz_helper
import db
import integration_switch as switch
import sni_helper
from helper_decisions import decided
from test_helpers_protocol import _add_domain, _add_user, _bind_ip_to_bare_device, _bind_ip_to_user
from test_integration_registry import _with_example_site

MANAGED = "192.168.1.5"
OTHER = "192.168.1.6"
SITE = "chat.example.com"


@pytest.fixture
def site(conn, monkeypatch):
    """The example site on, switched on for one person (MANAGED's) and not
    for another (OTHER's)."""
    _with_example_site(monkeypatch)
    managed = _add_user(conn, "kid1", "pw")
    other = _add_user(conn, "kid2", "pw")
    _bind_ip_to_user(conn, managed["id"], MANAGED)
    _bind_ip_to_user(conn, other["id"], OTHER)
    with db.transaction(conn):
        switch.set_enabled(conn, "examplechat", True)
        switch.set_person(conn, "examplechat", managed["id"], True)
    return managed


def _log(conn):
    return [(r["domain"], r["allowed"], r["reason"]) for r in conn.execute("SELECT * FROM access_log ORDER BY id")]


def test_the_site_is_decrypted_for_a_switched_on_persons_device_only(conn, site):
    assert decided(sni_helper.handle_bump, conn, MANAGED, SITE) is True
    assert decided(sni_helper.handle_bump, conn, OTHER, SITE) is False


def test_everyone_elses_connection_to_the_site_passes_untouched(conn, site):
    assert decided(sni_helper.handle_splice, conn, OTHER, SITE) is True
    assert _log(conn) == [(SITE, 1, "unconfigured_domain")]


def test_a_subdomain_of_the_site_follows_the_same_rule(conn, site):
    """The row's pattern also matches subdomains; they are decrypted (or
    not) with it."""
    assert decided(sni_helper.handle_bump, conn, MANAGED, "status.chat.example.com") is True
    assert decided(sni_helper.handle_bump, conn, OTHER, "status.chat.example.com") is False
    assert decided(sni_helper.handle_splice, conn, OTHER, "status.chat.example.com") is True


def test_a_device_with_no_person_is_not_decrypted_and_passes(conn, site):
    _bind_ip_to_bare_device(conn, "192.168.1.7")
    assert decided(sni_helper.handle_bump, conn, "192.168.1.7", SITE) is False
    assert decided(sni_helper.handle_splice, conn, "192.168.1.7", SITE) is True


def test_an_unknown_device_is_not_decrypted_and_is_refused_as_ever(conn, site):
    assert decided(sni_helper.handle_bump, conn, "192.168.1.99", SITE) is False
    assert decided(sni_helper.handle_splice, conn, "192.168.1.99", SITE) is False
    assert _log(conn)[-1] == (SITE, 0, "not_authenticated")


def test_a_managed_device_never_passes_undecrypted(conn, site):
    """If the person was switched on between the bump and splice checks,
    the splice check refuses rather than let them through unchecked."""
    assert decided(sni_helper.handle_splice, conn, MANAGED, SITE) is False


def test_switching_the_person_off_stops_decrypting_at_once(conn, site):
    with db.transaction(conn):
        switch.set_person(conn, "examplechat", site["id"], False)
    # Nobody left: the row is gone, so the site is an ordinary unconfigured domain.
    assert decided(sni_helper.handle_bump, conn, MANAGED, SITE) is False
    assert decided(sni_helper.handle_splice, conn, MANAGED, SITE) is True


def test_other_bump_domains_are_still_decrypted_for_every_device(conn, site):
    """Only an integration's own site changes; the household's own bump
    domains (and players) stay decrypted for every intercepted device."""
    _add_domain(conn, r"manga\.example", "bump")
    assert decided(sni_helper.handle_bump, conn, MANAGED, "manga.example") is True
    assert decided(sni_helper.handle_bump, conn, OTHER, "manga.example") is True


def test_a_subdomain_reaches_the_sites_own_check_once_decrypted(conn, site, monkeypatch):
    """authz_helper routes by the row a request matched, so a decrypted
    subdomain gets the integration's check, not the bare-root-only
    default for bump domains without path rules."""
    seen = []
    monkeypatch.setitem(authz_helper._HOST_DECISIONS, "examplechat",
                        lambda c, device, user, host, path, referer, ip, local_ip, method="-":
                        seen.append(host) or authz_helper.Decision.allow())
    assert decided(authz_helper.decide, conn, MANAGED, "status.chat.example.com:443", "/api/v2/x",
                   "-", "443", "-", "GET") is True
    assert seen == ["status.chat.example.com"]

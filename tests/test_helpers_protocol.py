"""Drive the Squid helper scripts' actual decision logic and the shared
stdin/stdout protocol loop (common/squid_helper.py) directly -- no Docker,
no real Squid, no network. The helper modules' own `sys.path.insert(0,
"/opt/optigate")` is a no-op off-container (that path doesn't exist),
which is fine: conftest.py already puts common/ and proxy/ on sys.path so
their real `import auth` / `import db` etc. resolve correctly either way.
"""
from __future__ import annotations

import copy
import io
import itertools
import pickle
from dataclasses import asdict

import pytest

import auth
import authz_helper
import cr_api
import db
import identity
import logging_util
import matching
import series_resolve
import sni_helper
import squid_helper
from access_log_writer import AccessLogEntry, Decision
from helper_decisions import as_squid_writes, decided_as_squid_asks as decided
from services.kid_home import KidDevice, KidRequests


def _add_user(conn, username, password, display_name=None):
    conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?,?,?,?)",
        (username, display_name or username, auth.hash_password(password), db.now_iso()),
    )
    conn.commit()
    user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    # Managed by the Crunchyroll integration (internal #172), as every person in
    # these tests was before it had a per-person switch.
    conn.execute("INSERT INTO integration_people (integration, user_id) VALUES ('crunchyroll', ?)", (user["id"],))
    return user


_mac_counter = itertools.count(1)


def _bind_ip_to_user(conn, user_id, ip):
    """Give `ip` a resolvable device identity: a `devices` row assigned to
    user_id, bound to ip via a real common/identity.record_binding() call --
    the same path the DNS tier's own identity resolution goes through,
    exercised here instead of inserting device_bindings rows by hand. A
    fresh MAC per call, since device_bindings is unique on
    (mac_address, ipv4_address) and several tests reuse the same IP for
    different users."""
    mac = f"aa:bb:cc:dd:ee:{next(_mac_counter):02x}"
    conn.execute(
        "INSERT INTO devices (mac_address, user_id, created_at) VALUES (?, ?, ?)",
        (mac, user_id, db.now_iso()),
    )
    conn.commit()
    identity.record_binding(conn, mac, ip, source="rtnetlink")


def _bind_ip_to_group(conn, group_id, ip):
    """Same as _bind_ip_to_user, but for a device assigned to a GROUP
    instead of a user (user_id NULL, group_id set)."""
    mac = f"aa:bb:cc:dd:ee:{next(_mac_counter):02x}"
    conn.execute(
        "INSERT INTO devices (mac_address, group_id, created_at) VALUES (?, ?, ?)",
        (mac, group_id, db.now_iso()),
    )
    conn.commit()
    identity.record_binding(conn, mac, ip, source="rtnetlink")
    return conn.execute("SELECT id FROM devices WHERE mac_address = ?", (mac,)).fetchone()["id"]


def _bind_ip_to_bare_device(conn, ip):
    """A device with neither user_id nor group_id -- only ever authorized
    via a direct device_domains grant."""
    mac = f"aa:bb:cc:dd:ee:{next(_mac_counter):02x}"
    conn.execute("INSERT INTO devices (mac_address, created_at) VALUES (?, ?)", (mac, db.now_iso()))
    conn.commit()
    identity.record_binding(conn, mac, ip, source="rtnetlink")
    return conn.execute("SELECT id FROM devices WHERE mac_address = ?", (mac,)).fetchone()["id"]


def _add_group(conn, name="TVs"):
    conn.execute("INSERT INTO groups (name, created_at) VALUES (?, ?)", (name, db.now_iso()))
    conn.commit()
    return conn.execute("SELECT * FROM groups WHERE name = ?", (name,)).fetchone()["id"]


def _add_domain(conn, pattern, mode, is_global=1, kind="generic"):
    conn.execute(
        "INSERT INTO domains (pattern, mode, kind, is_global, note, created_at) VALUES (?,?,?,?,NULL,?)",
        (pattern, mode, kind, is_global, db.now_iso()),
    )
    if kind == "crunchyroll":
        db.set_setting(conn, "crunchyroll_enabled", "1")  # its row exists only while it is on
    conn.commit()
    return conn.execute("SELECT * FROM domains WHERE pattern = ?", (pattern,)).fetchone()


# ============================================================
# squid_helper.run() -- the shared protocol loop itself
# ============================================================

def _run_protocol(monkeypatch, lines, field_count, handler):
    monkeypatch.setattr("sys.stdin", io.StringIO("\n".join(lines) + "\n" if lines else ""))
    out = io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    # squid_helper.run() opens its own db connection via db.get_conn(); the
    # `conn` fixture already monkeypatched db.DB_PATH for this test.
    squid_helper.run("test", field_count, handler)
    return out.getvalue().splitlines()


def test_protocol_ok_err_per_line(conn, monkeypatch):
    def handler(c, a, b):
        return Decision(a == "yes")

    replies = _run_protocol(monkeypatch, ["yes x", "no x"], 2, handler)
    assert replies == ["OK", "ERR"]


def test_protocol_wrong_field_count_is_err(conn, monkeypatch):
    def handler(c, a, b):
        return Decision.allow()

    replies = _run_protocol(monkeypatch, ["only-one-field"], 2, handler)
    assert replies == ["ERR"]


def test_protocol_unquotes_percent_encoded_fields(conn, monkeypatch):
    seen = {}

    def handler(c, a):
        seen["value"] = a
        return Decision.allow()

    _run_protocol(monkeypatch, ["hello%20world"], 1, handler)
    assert seen["value"] == "hello world"


def test_protocol_fields_keep_what_squid_wrote(conn, monkeypatch):
    seen = []

    def handler(c, a):
        seen.append(a)
        return Decision.allow()

    _run_protocol(monkeypatch, ["/a%3f/..%2520/b%20c"], 1, handler)
    assert seen[0] == "/a?/..%20/b c" and seen[0].raw == "/a%3f/..%2520/b%20c"


def test_the_tests_write_a_line_as_the_real_squid_did():
    """Seen on the proxy image's Squid (internal #612, K35): only these are escaped, never "%"."""
    assert as_squid_writes("/a%3f/..%2520?x=a+b&y=(1)!*,$@;:").raw == "/a%3f/..%2520?x=a+b&y=(1)!*,$@;:"
    assert as_squid_writes("[]{}|~'#").raw == "%5B%5D%7B%7D%7C%7E%27%23"


def test_a_field_is_its_decoded_text_to_everything_else(conn):
    field = squid_helper.Field("/a%2526b%20c")
    text = "/a%26b c"
    assert field == text and hash(field) == hash(text) and f"{field}" == text and {text: 1}[field] == 1
    assert (field or "/") is field
    assert type(field.split("?")[0]) is str and field.encode() == text.encode()
    assert conn.execute("SELECT ?, typeof(?)", (field, field)).fetchone()[:] == (text, "text")


def test_copying_a_field_never_decodes_it_again(conn):
    """A log row is copied field by field (dataclasses.asdict) on its way
    to the database."""
    field = squid_helper.Field("/a%2526b%20c")
    entry = AccessLogEntry(1, "kid", "example.com", field, True, "global_domain").stamped()
    for copied in (copy.copy(field), copy.deepcopy(field), pickle.loads(pickle.dumps(field)), entry.path,
                   asdict(entry)["path"], entry.stamped().path):
        assert copied == "/a%26b c" and copied.raw == field.raw

    logging_util.write_access(conn, **asdict(entry))
    assert conn.execute("SELECT path FROM access_log").fetchone()[0] == "/a%26b c"


def test_protocol_handler_exception_is_err_and_does_not_kill_the_loop(conn, monkeypatch):
    def handler(c, a):
        if a == "boom":
            raise ValueError("kaboom")
        return Decision.allow()

    replies = _run_protocol(monkeypatch, ["boom", "ok"], 1, handler)
    assert replies == ["ERR", "OK"]


# ============================================================
# sni_helper -- ssl_bump step2 decisions
# ============================================================

def test_sni_handle_bump_true_only_for_bump_mode(conn):
    _add_domain(conn, r"crunchyroll\.com", mode="bump")
    _add_domain(conn, r"example\.com", mode="splice")
    assert decided(sni_helper.handle_bump, conn, "1.2.3.4", "crunchyroll.com") is True
    assert decided(sni_helper.handle_bump, conn, "1.2.3.4", "example.com") is False
    assert decided(sni_helper.handle_bump, conn, "1.2.3.4", "unknown.com") is False


def test_sni_handle_trusted_true_only_for_trusted_mode(conn):
    _add_domain(conn, r"crunchyrollcdn\.com", mode="trusted")
    assert decided(sni_helper.handle_trusted, conn, "1.2.3.4", "crunchyrollcdn.com") is True
    assert decided(sni_helper.handle_trusted, conn, "1.2.3.4", "elsewhere.com") is False


def test_sni_handle_splice_unresolved_identity_denied_and_logged(conn):
    # No device_bindings row at all for this IP -- device_identity.resolve_user
    # returns None, so this counts as unauthenticated.
    _add_domain(conn, r"example\.com", mode="splice")
    assert decided(sni_helper.handle_splice, conn, "192.168.1.5", "example.com") is False
    row = conn.execute("SELECT * FROM access_log").fetchone()
    assert row["reason"] == "not_authenticated"
    assert row["allowed"] == 0


def test_sni_handle_splice_outside_lan_denied_and_logged(conn):
    db.set_setting(conn, "local_network", "192.168.1.0/24")
    conn.commit()
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "10.0.0.9")
    _add_domain(conn, r"example\.com", mode="splice")
    assert decided(sni_helper.handle_splice, conn, "10.0.0.9", "example.com") is False
    row = conn.execute("SELECT * FROM access_log").fetchone()
    assert row["reason"] == "outside_lan"


def test_sni_handle_splice_global_domain_allowed(conn):
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"example\.com", mode="splice", is_global=1)
    assert decided(sni_helper.handle_splice, conn, "192.168.1.5", "example.com") is True
    row = conn.execute("SELECT * FROM access_log").fetchone()
    assert row["allowed"] == 1
    assert row["reason"] == "global_domain"


def test_sni_handle_splice_per_user_domain_requires_assignment(conn):
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    domain = _add_domain(conn, r"example\.com", mode="splice", is_global=0)
    assert decided(sni_helper.handle_splice, conn, "192.168.1.5", "example.com") is False

    conn.execute("INSERT INTO user_domains (user_id, domain_id) VALUES (?,?)", (user["id"], domain["id"]))
    conn.commit()
    assert decided(sni_helper.handle_splice, conn, "192.168.1.5", "example.com") is True


def test_sni_handle_splice_group_assigned_device_gets_access(conn):
    """A device assigned to a GROUP, not a user, must still resolve to a
    real device identity and be checked against group_domains, rather than
    being denied outright before ever reaching a domain check."""
    group_id = _add_group(conn, "TVs")
    _bind_ip_to_group(conn, group_id, "192.168.1.5")
    domain = _add_domain(conn, r"example\.com", mode="splice", is_global=0)
    assert decided(sni_helper.handle_splice, conn, "192.168.1.5", "example.com") is False
    row = conn.execute("SELECT * FROM access_log ORDER BY id DESC LIMIT 1").fetchone()
    assert row["reason"] == "domain_not_assigned"
    assert row["username"] != "(unauthenticated)"  # a real device identity, just no user

    conn.execute("INSERT INTO group_domains (group_id, domain_id) VALUES (?,?)", (group_id, domain["id"]))
    conn.commit()
    assert decided(sni_helper.handle_splice, conn, "192.168.1.5", "example.com") is True
    row = conn.execute("SELECT * FROM access_log ORDER BY id DESC LIMIT 1").fetchone()
    assert row["reason"] == "group_domain"
    assert row["user_id"] is None
    assert row["device_id"] is not None


def test_sni_handle_splice_wrong_mode_domain_denied(conn):
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1)
    assert decided(sni_helper.handle_splice, conn, "192.168.1.5", "crunchyroll.com") is False


def test_sni_handle_splice_unconfigured_domain_allowed_and_logged(conn):
    """An unconfigured domain (no `domains` row at all) must still
    default-allow at Squid, matching the DNS tier -- otherwise turning
    bump mode on for a device would silently switch its entire traffic to
    a stricter policy than the rest of the household gets."""
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    assert decided(sni_helper.handle_splice, conn, "192.168.1.5", "unknown-site.example") is True
    row = conn.execute("SELECT * FROM access_log").fetchone()
    assert row is not None
    assert row["username"] == "kid1"
    assert row["domain"] == "unknown-site.example"
    assert row["allowed"] == 1
    assert row["reason"] == "unconfigured_domain"


def test_sni_handle_block_page_terminate_default(conn):
    assert decided(sni_helper.handle_block_page, conn, "1.2.3.4", "anything.com") is False


def test_sni_handle_block_page_redirect_when_configured(conn):
    db.set_setting(conn, "block_page_mode", "redirect")
    conn.commit()
    assert decided(sni_helper.handle_block_page, conn, "1.2.3.4", "anything.com") is True


def test_sni_handle_block_page_unrecognized_mode_value_denies(conn):
    """The deny condition matches any mode value other than the literal
    'redirect', not just the literal string 'terminate', so a
    corrupted/unexpected setting value still denies rather than silently
    defaulting to the more permissive (bump-for-a-real-page) behavior."""
    db.set_setting(conn, "block_page_mode", "some-unexpected-value")
    conn.commit()
    assert decided(sni_helper.handle_block_page, conn, "192.168.1.5", "unknown-site.example") is False


def test_sni_handle_block_page_terminate_does_not_double_log_configured_domain(conn):
    """A configured splice-mode domain the user isn't permitted is already
    logged by handle_splice before this rule is ever reached -- logging it
    again here would just be a worse duplicate. handle_block_page never
    logs anything itself; that responsibility belongs entirely to
    handle_splice."""
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"example\.com", mode="splice", is_global=0)
    decided(sni_helper.handle_block_page, conn, "192.168.1.5", "example.com")
    assert conn.execute("SELECT * FROM access_log").fetchone() is None


# ============================================================
# authz_helper.decide -- HTTP-layer decision (every request that reaches
# this helper: bump-mode domains fully, plus every other mode via the
# plain-HTTP path)
# ============================================================

def test_authz_unresolved_identity_denied(conn):
    # No device_bindings row at all for this IP.
    assert decided(authz_helper.decide, conn, "192.168.1.5", "example.com:443", "/") is False


def test_authz_outside_lan_denied_and_logged(conn):
    db.set_setting(conn, "local_network", "192.168.1.0/24")
    conn.commit()
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "10.0.0.1")
    assert decided(authz_helper.decide, conn, "10.0.0.1", "example.com:443", "/") is False
    row = conn.execute("SELECT * FROM access_log").fetchone()
    assert row["reason"] == "outside_lan"


def test_authz_unconfigured_domain_allowed(conn):
    """An unconfigured domain (mode isn't 'bump') must still be allowed on
    the plain-HTTP path, matching handle_splice's behavior on the SNI
    tier."""
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    assert decided(authz_helper.decide, conn, "192.168.1.5", "unknown.example:443", "/") is True
    row = conn.execute("SELECT * FROM access_log").fetchone()
    assert row["allowed"] == 1
    assert row["reason"] == "unconfigured_domain"


def test_authz_trusted_mode_domain_always_allowed_unlogged(conn):
    """Matches sni_helper.py's handle_trusted()/"trusted mode is
    deliberately never logged" convention at every layer."""
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"example\.com", mode="trusted", is_global=1)
    assert decided(authz_helper.decide, conn, "192.168.1.5", "example.com:443", "/") is True
    assert conn.execute("SELECT * FROM access_log").fetchone() is None


def test_authz_splice_mode_global_domain_allowed(conn):
    """A splice-mode domain reaching this plain-HTTP path must be checked
    for actual authorization, not denied outright as not-bump-mode --
    matches sni_helper.py's handle_splice() exactly."""
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"example\.com", mode="splice", is_global=1)
    assert decided(authz_helper.decide, conn, "192.168.1.5", "example.com:443", "/") is True
    row = conn.execute("SELECT * FROM access_log").fetchone()
    assert row["allowed"] == 1
    assert row["reason"] == "global_domain"


def test_authz_splice_mode_domain_not_assigned_denied(conn):
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"example\.com", mode="splice", is_global=0)
    assert decided(authz_helper.decide, conn, "192.168.1.5", "example.com:443", "/") is False
    row = conn.execute("SELECT * FROM access_log").fetchone()
    assert row["allowed"] == 0
    assert row["reason"] == "domain_not_assigned"


def test_authz_bump_domain_not_assigned_to_user_denied(conn):
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"example\.com", mode="bump", is_global=0)
    assert decided(authz_helper.decide, conn, "192.168.1.5", "example.com:443", "/") is False
    row = conn.execute("SELECT * FROM access_log").fetchone()
    assert row["reason"] == "domain_not_assigned"


def test_authz_device_only_assignment_works_with_no_user_or_group(conn):
    """A device with NEITHER user_id NOR group_id, authorized only via a
    direct device_domains grant."""
    device_id = _bind_ip_to_bare_device(conn, "192.168.1.5")
    domain = _add_domain(conn, r"example\.com", mode="bump", is_global=0)
    assert decided(authz_helper.decide, conn, "192.168.1.5", "example.com:443", "/") is False

    conn.execute("INSERT INTO device_domains (device_id, domain_id) VALUES (?,?)", (device_id, domain["id"]))
    conn.commit()
    assert decided(authz_helper.decide, conn, "192.168.1.5", "example.com:443", "/") is True
    row = conn.execute("SELECT * FROM access_log ORDER BY id DESC LIMIT 1").fetchone()
    assert row["reason"] == "device_domain"
    assert row["user_id"] is None
    assert row["device_id"] == device_id


def test_authz_generic_bump_domain_no_path_rules_denies_beyond_root(conn):
    """A domain with zero domain_paths rows must only allow the bare root
    by default -- otherwise switching a domain to bump mode would silently
    open its entire site until an admin narrows it."""
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"example\.com", mode="bump", is_global=1)
    assert decided(authz_helper.decide, conn, "192.168.1.5", "example.com:443", "/whatever") is False
    row = conn.execute("SELECT * FROM access_log ORDER BY id DESC LIMIT 1").fetchone()
    assert row["reason"] == "path_not_allowed"


def test_authz_generic_bump_domain_no_path_rules_still_allows_bare_root(conn):
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"example\.com", mode="bump", is_global=1)
    assert decided(authz_helper.decide, conn, "192.168.1.5", "example.com:443", "/") is True


def test_authz_generic_bump_domain_with_path_rules_enforces_them(conn):
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    domain = _add_domain(conn, r"example\.com", mode="bump", is_global=1)
    conn.execute("INSERT INTO domain_paths (domain_id, pattern) VALUES (?, ?)", (domain["id"], r"^/allowed"))
    conn.commit()
    assert decided(authz_helper.decide, conn, "192.168.1.5", "example.com:443", "/allowed/x") is True
    assert decided(authz_helper.decide, conn, "192.168.1.5", "example.com:443", "/blocked") is False


def test_authz_strips_port_from_dst(conn):
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"example\.com", mode="bump", is_global=1)
    assert decided(authz_helper.decide, conn, "192.168.1.5", "example.com:8443", "/") is True


def test_authz_crunchyroll_cms_objects_always_allowed(conn):
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")
    assert decided(authz_helper.decide, 
        conn, "192.168.1.5", "www.crunchyroll.com:443",
        "/content/v2/cms/objects/GYE5K0XVR",
    ) is True


def test_authz_crunchyroll_cms_series_always_allowed(conn):
    """/content/v2/cms/series/<id> (and its /seasons suffix) is a show's
    own metadata -- same "just metadata, matches v1 behavior" treatment
    as cms/objects. Missing entirely before 2026-09-18: fell through to
    OTHER's static path allowlist and was denied outright for every
    device, even an already-approved show, since defaults.py's seeded
    path list was never given this shape."""
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")
    assert decided(authz_helper.decide, 
        conn, "192.168.1.5", "www.crunchyroll.com:443",
        "/content/v2/cms/series/GYEXQKJG6",
    ) is True
    assert decided(authz_helper.decide, 
        conn, "192.168.1.5", "www.crunchyroll.com:443",
        "/content/v2/cms/series/GYEXQKJG6/seasons",
    ) is True


def test_authz_crunchyroll_denied_when_device_has_no_resolvable_user(conn):
    """A group-assigned device can be authorized for the crunchyroll DOMAIN
    itself (via group_domains), but user_shows is keyed by user_id only --
    there's no group/device-level show list to check, so this must fail
    closed with a distinct reason rather than allow blindly or crash."""
    group_id = _add_group(conn, "TVs")
    _bind_ip_to_group(conn, group_id, "192.168.1.5")
    domain = _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=0, kind="crunchyroll")
    conn.execute("INSERT INTO group_domains (group_id, domain_id) VALUES (?,?)", (group_id, domain["id"]))
    conn.commit()

    path = "/series/GYE5K0XVR/ace-attorney"
    assert decided(authz_helper.decide, conn, "192.168.1.5", "www.crunchyroll.com:443", path) is False
    row = conn.execute("SELECT * FROM access_log ORDER BY id DESC LIMIT 1").fetchone()
    assert row["reason"] == "show_requires_user"


def test_authz_crunchyroll_series_page_always_allowed(conn):
    """A show's own page (/series/<id>) is browsing, not watching --
    owner policy from 2026-09-19: a kid can look at any show's page and
    ask for approval, without needing to already be approved just to
    look. Same "metadata only" treatment as CMS_OBJECTS/CMS_SERIES,
    unconditionally allowed regardless of user_shows. A prior version of
    this test asserted the old, now-reversed behavior (denied until
    approved)."""
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")
    path = "/series/GYE5K0XVR/ace-attorney"
    assert decided(authz_helper.decide, conn, "192.168.1.5", "www.crunchyroll.com:443", path) is True


def test_authz_crunchyroll_up_next_always_allowed(conn):
    """The "up next" recommendation feed is discovery, not watching --
    owner policy from 2026-09-19: browsing/discovery is always allowed,
    only WATCH_PAGE/PLAYBACK require show approval. No series_resolve
    mock needed any more (unlike the old gated version of this test)
    since there's no show-level check left to perform for this kind. A
    prior version of this test asserted the old, now-reversed behavior
    (denied until approved, via a series_resolve round-trip)."""
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")
    path = "/content/v2/discover/up_next/GT00371630"
    assert decided(authz_helper.decide, conn, "192.168.1.5", "www.crunchyroll.com:443", path) is True


def test_authz_crunchyroll_cms_season_episodes_always_allowed(conn):
    """/content/v2/cms/seasons/<id>/episodes -- a season's episode list --
    is metadata (titles/thumbnails/episode numbers), not a way to watch
    anything, same "just metadata, matches v1 behavior" treatment as
    cms/objects and cms/series. Missing entirely before 2026-09-19: fell
    through to OTHER's static path allowlist and was denied outright for
    every device, even an already-approved show -- confirmed live as the
    actual cause of a real "series page loads but shows Videos Aren't
    available" report, since this is what a series page's own frontend
    calls to populate its episode grid."""
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")
    assert decided(authz_helper.decide, 
        conn, "192.168.1.5", "www.crunchyroll.com:443",
        "/content/v2/cms/seasons/GYX0C4DGQ/episodes",
    ) is True


def test_authz_crunchyroll_up_next_malformed_shape_fails_closed(conn):
    """The '/discover/up_next/' guarded marker is present but no id
    follows -- must be BLOCKED_SHAPE, not fall through to OTHER (and from
    there to the domain's own broader /content/v.../discover/ path rule,
    which deliberately excludes up_next but shouldn't need to matter here
    at all -- this shape should never reach path matching in the first
    place)."""
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")
    path = "/content/v2/discover/up_next/"
    assert decided(authz_helper.decide, conn, "192.168.1.5", "www.crunchyroll.com:443", path) is False
    row = conn.execute("SELECT * FROM access_log ORDER BY id DESC LIMIT 1").fetchone()
    assert row["reason"] == "blocked_shape"


def test_authz_crunchyroll_watch_page_resolves_series_and_checks_approval(conn, monkeypatch):
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")

    monkeypatch.setattr(
        series_resolve, "resolve_series_ids", lambda c, ids: {i: "GYE5K0XVR" for i in ids}
    )
    path = "/watch/G6NQ5DWX6/episode-1"
    assert decided(authz_helper.decide, conn, "192.168.1.5", "www.crunchyroll.com:443", path) is False

    conn.execute(
        "INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'GYE5K0XVR', 'Ace Attorney')",
        (user["id"],),
    )
    conn.commit()
    assert decided(authz_helper.decide, conn, "192.168.1.5", "www.crunchyroll.com:443", path) is True


def test_authz_crunchyroll_resolution_failure_fails_closed(conn, monkeypatch):
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")

    monkeypatch.setattr(series_resolve, "resolve_series_ids", lambda c, ids: None)
    path = "/watch/G6NQ5DWX6/episode-1"
    assert decided(authz_helper.decide, conn, "192.168.1.5", "www.crunchyroll.com:443", path) is False
    row = conn.execute("SELECT * FROM access_log").fetchone()
    assert row["reason"] == "resolution_failed"


def test_authz_crunchyroll_blocked_shape_denied(conn):
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")
    # '/watch/' marker present but id has an invalid character -> BLOCKED_SHAPE
    path = "/watch/bad!id"
    assert decided(authz_helper.decide, conn, "192.168.1.5", "www.crunchyroll.com:443", path) is False
    row = conn.execute("SELECT * FROM access_log").fetchone()
    assert row["reason"] == "blocked_shape"


def test_authz_crunchyroll_does_not_check_a_person_it_is_switched_off_for(conn):
    """internal #172: a person's switch decides whether they are managed. Off:
    no show check, no path check, nothing logged. The site is still
    decrypted on their device."""
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")
    conn.execute("DELETE FROM integration_people WHERE user_id = ?", (user["id"],))
    for path in ("/watch/bad!id", "/not-configured", "/watch/GABCDEFGH/an-episode"):
        assert decided(authz_helper.decide, conn, "192.168.1.5", "www.crunchyroll.com:443", path) is True
    assert conn.execute("SELECT COUNT(*) AS c FROM access_log").fetchone()["c"] == 0
    # Switched back on, the same request is checked again.
    conn.execute("INSERT INTO integration_people (integration, user_id) VALUES ('crunchyroll', ?)", (user["id"],))
    assert decided(authz_helper.decide, conn, "192.168.1.5", "www.crunchyroll.com:443", "/watch/bad!id") is False


def test_authz_crunchyroll_other_shape_falls_back_to_path_allowlist(conn):
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    domain = _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")
    conn.execute("INSERT INTO domain_paths (domain_id, pattern) VALUES (?, ?)", (domain["id"], r"^/discover"))
    conn.commit()
    assert decided(authz_helper.decide, conn, "192.168.1.5", "www.crunchyroll.com:443", "/discover") is True
    assert decided(authz_helper.decide, conn, "192.168.1.5", "www.crunchyroll.com:443", "/not-configured") is False


def test_authz_crunchyroll_other_shape_with_no_path_rules_denies_beyond_root(conn):
    """Same deny-by-default-beyond-root behavior as the generic bump-domain
    test above, for Crunchyroll's own OTHER-shape fallback -- in practice
    defaults.py always seeds a real path list for this domain, so this
    only matters for a hand-configured Crunchyroll-kind domain that
    hasn't had paths added yet."""
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")
    assert decided(authz_helper.decide, conn, "192.168.1.5", "www.crunchyroll.com:443", "/") is True
    assert decided(authz_helper.decide, conn, "192.168.1.5", "www.crunchyroll.com:443", "/some-other-page") is False


def test_authz_crunchyroll_content_v2_no_longer_blanket_allowed(conn):
    """The narrower discover/watchlist domain_paths rules (replacing the
    old blanket `^/content/v[0-9]+/` allow) should allow genuinely id-free
    endpoints while an arbitrary unrecognized /content/v.../ shape still
    denies."""
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    domain = _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")
    for pattern in (
        r"^/content/v[0-9]+/discover/(?!up_next/)",
        r"^/content/v[0-9]+/[^/]+/watchlist",
    ):
        conn.execute("INSERT INTO domain_paths (domain_id, pattern) VALUES (?, ?)", (domain["id"], pattern))
    conn.commit()

    # Id-free endpoints under the narrower replacements: allowed.
    assert decided(authz_helper.decide, conn, "192.168.1.5", "www.crunchyroll.com:443", "/content/v2/discover/browse") is True
    assert decided(authz_helper.decide, 
        conn, "192.168.1.5", "www.crunchyroll.com:443", "/content/v2/some-account-uuid/watchlist"
    ) is True
    # A hypothetical future /content/v.../ shape that isn't one of the
    # narrow replacements -- outside both "discover/" and ".../watchlist"
    # -- and isn't recognized by cr_urls.classify() either now denies
    # instead of the old blanket-allow.
    assert decided(authz_helper.decide, 
        conn, "192.168.1.5", "www.crunchyroll.com:443", "/content/v2/some-unrecognized-endpoint"
    ) is False


def test_authz_crunchyroll_discover_path_rule_negative_lookahead_excludes_up_next(conn):
    """The narrow `^/content/v[0-9]+/discover/(?!up_next/)` replacement
    rule's own negative lookahead never actually matters in practice --
    cr_urls.classify() always intercepts and gates a real up_next URL as
    its own RequestKind before path rules are ever consulted (see
    test_authz_crunchyroll_up_next_requires_approval) -- but this
    confirms the lookahead itself holds, directly against
    matching.path_allowed(), as a belt-and-suspenders check independent
    of the classifier."""
    domain = _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")
    conn.execute(
        "INSERT INTO domain_paths (domain_id, pattern) VALUES (?, ?)",
        (domain["id"], r"^/content/v[0-9]+/discover/(?!up_next/)"),
    )
    conn.commit()
    assert matching.path_allowed(conn, domain["id"], "/content/v2/discover/browse") is True
    assert matching.path_allowed(conn, domain["id"], "/content/v2/discover/up_next/GYE5K0XVR") is False


# ============================================================
# ip_address capture on every Squid-helper log_access() call site -- the
# raw client IP is already a parameter of decide()/handle_splice(); these
# confirm it reaches the access_log row, on both the SNI tier and the
# HTTP tier, including the branch threaded through _decide_crunchyroll().
# ============================================================

_CLIENT_IP = "192.168.1.77"


def _last_log(conn):
    return conn.execute("SELECT * FROM access_log ORDER BY id DESC LIMIT 1").fetchone()


def test_sni_splice_records_client_ip_on_an_unresolved_identity_denial(conn):
    _add_domain(conn, r"example\.com", mode="splice")
    assert decided(sni_helper.handle_splice, conn, _CLIENT_IP, "example.com") is False
    assert _last_log(conn)["ip_address"] == _CLIENT_IP


def test_sni_splice_records_client_ip_on_outside_lan(conn):
    db.set_setting(conn, "local_network", "192.168.1.0/24")
    conn.commit()
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "10.0.0.9")
    _add_domain(conn, r"example\.com", mode="splice")
    assert decided(sni_helper.handle_splice, conn, "10.0.0.9", "example.com") is False
    assert _last_log(conn)["ip_address"] == "10.0.0.9"


def test_sni_splice_records_client_ip_on_an_allowed_unconfigured_domain(conn):
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], _CLIENT_IP)
    assert decided(sni_helper.handle_splice, conn, _CLIENT_IP, "brand-new.example") is True
    row = _last_log(conn)
    assert row["allowed"] == 1 and row["ip_address"] == _CLIENT_IP


def test_sni_splice_records_client_ip_on_a_domain_not_assigned_denial(conn):
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], _CLIENT_IP)
    _add_domain(conn, r"example\.com", mode="splice", is_global=0)
    assert decided(sni_helper.handle_splice, conn, _CLIENT_IP, "example.com") is False
    assert _last_log(conn)["ip_address"] == _CLIENT_IP


def test_authz_records_client_ip_on_outside_lan(conn):
    db.set_setting(conn, "local_network", "192.168.1.0/24")
    conn.commit()
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "10.0.0.1")
    assert decided(authz_helper.decide, conn, "10.0.0.1", "example.com:443", "/") is False
    assert _last_log(conn)["ip_address"] == "10.0.0.1"


def test_authz_records_client_ip_on_an_allowed_unconfigured_domain(conn):
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], _CLIENT_IP)
    assert decided(authz_helper.decide, conn, _CLIENT_IP, "unknown.example:443", "/") is True
    row = _last_log(conn)
    assert row["allowed"] == 1 and row["ip_address"] == _CLIENT_IP


def test_authz_records_client_ip_on_a_bump_domain_not_assigned_denial(conn):
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], _CLIENT_IP)
    _add_domain(conn, r"example\.com", mode="bump", is_global=0)
    assert decided(authz_helper.decide, conn, _CLIENT_IP, "example.com:443", "/") is False
    assert _last_log(conn)["ip_address"] == _CLIENT_IP


def test_authz_records_client_ip_through_decide_crunchyroll(conn, monkeypatch):
    """The one branch where client_ip has to be threaded into a helper --
    _decide_crunchyroll() got a new param. A watch-page hit for an
    unapproved show must still stamp the row with the client IP. Uses
    WATCH_PAGE rather than SERIES_PAGE (browsing, always allowed and
    unlogged as of 2026-09-19 -- see cr_urls.py) since this test needs a
    gated, logged decision; the identity monkeypatch just makes the id
    resolve to itself so it can keep standing in for a series id
    directly, same as before."""
    monkeypatch.setattr(series_resolve, "resolve_series_ids", lambda c, ids: {i: i for i in ids})
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], _CLIENT_IP)
    _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")
    path = "/watch/GYE5K0XVR/ace-attorney"
    assert decided(authz_helper.decide, conn, _CLIENT_IP, "www.crunchyroll.com:443", path) is False
    row = _last_log(conn)
    assert row["reason"] == "show_not_approved"
    assert row["ip_address"] == _CLIENT_IP


def test_a_refused_show_is_listed_on_the_kids_dashboard_of_the_device_that_asked(conn, monkeypatch):
    """internal #143: the row for a refused show names the device, because
    "Recently blocked on this device" on the Kids Dashboard is read by
    device. Without it a child had nowhere to ask for the show. Nobody
    has approved this one, so its title is looked up, as on the Report."""
    monkeypatch.setattr(series_resolve, "resolve_series_ids", lambda c, ids: {i: "GRE50KV36" for i in ids})
    monkeypatch.setattr(cr_api, "series_title", lambda series_id: "Black Clover")
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], _CLIENT_IP)
    _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")

    path = "/playback/v3/G50UZ4E20/web/chrome/play"
    assert decided(authz_helper.decide, conn, _CLIENT_IP, "www.crunchyroll.com:443", path) is False

    row = _last_log(conn)
    device = KidDevice.at(conn, _CLIENT_IP)
    assert row["device_id"] == device.row["id"]
    assert KidRequests(conn, device, _CLIENT_IP).to_json()["recent"] == [{
        "id": row["id"], "site": "www.crunchyroll.com", "show": "Black Clover",
        "cause": {"kind": "show", "name": "Black Clover"}, "ask": "can",
    }]


@pytest.mark.parametrize("path, reason", [
    ("/watch/GYE5K0XVR/ace-attorney", "resolution_failed"),
    ("/some/unlisted/endpoint", "path_not_allowed"),
])
def test_every_crunchyroll_refusal_names_the_device(conn, monkeypatch, path, reason):
    monkeypatch.setattr(series_resolve, "resolve_series_ids", lambda c, ids: None)
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], _CLIENT_IP)
    _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")

    assert decided(authz_helper.decide, conn, _CLIENT_IP, "www.crunchyroll.com:443", path) is False

    row = _last_log(conn)
    assert row["reason"] == reason
    assert row["device_id"] == KidDevice.at(conn, _CLIENT_IP).row["id"]


def test_authz_stamps_the_show_name_on_the_row_when_any_user_has_it_approved(conn, monkeypatch):
    """The Report page needs the show NAME next to the id on a blocked
    row. If any user has the show approved, its title is on file in
    user_shows -- authz_helper stamps it onto the access_log row for free
    (cheap indexed lookup, no network). Uses WATCH_PAGE rather than
    SERIES_PAGE -- see test_authz_records_client_ip_through_decide_crunchyroll's
    own comment above for why."""
    monkeypatch.setattr(series_resolve, "resolve_series_ids", lambda c, ids: {i: i for i in ids})
    watcher = _add_user(conn, "kid1", "pw")
    other = _add_user(conn, "kid2", "pw")
    _bind_ip_to_user(conn, watcher["id"], _CLIENT_IP)
    _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")
    conn.execute(
        "INSERT INTO user_shows (user_id, series_id, series_name) VALUES (?, 'GRE50KV36', 'Black Clover')",
        (other["id"],),
    )
    conn.commit()

    # kid1 has NOT approved Black Clover -> denied, but the name is known.
    assert decided(authz_helper.decide, 
        conn, _CLIENT_IP, "www.crunchyroll.com:443", "/watch/GRE50KV36/black-clover"
    ) is False
    row = _last_log(conn)
    assert row["reason"] == "show_not_approved"
    assert row["series_id"] == "GRE50KV36"
    assert row["series_name"] == "Black Clover"


def test_authz_leaves_series_name_null_when_no_one_has_the_show(conn, monkeypatch):
    """Uses WATCH_PAGE rather than SERIES_PAGE -- see
    test_authz_records_client_ip_through_decide_crunchyroll's own comment
    above for why."""
    monkeypatch.setattr(series_resolve, "resolve_series_ids", lambda c, ids: {i: i for i in ids})
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], _CLIENT_IP)
    _add_domain(conn, r"crunchyroll\.com", mode="bump", is_global=1, kind="crunchyroll")
    assert decided(authz_helper.decide, 
        conn, _CLIENT_IP, "www.crunchyroll.com:443", "/watch/GUNKNOWN99/whatever"
    ) is False
    row = _last_log(conn)
    assert row["series_id"] == "GUNKNOWN99"
    assert row["series_name"] is None  # Report page back-fills this via cr_api at render time


# ---- internal #68: plain HTTP must really go to the site it names ----

@pytest.fixture
def fake_destination_check(monkeypatch):
    calls, asked_resolvers = [], []

    class FakeCheck:
        def __init__(self, verdict):
            self.verdict = verdict

        def check(self, host, destination, resolvers):
            calls.append((host, destination))
            asked_resolvers.append(resolvers)
            return self.verdict

    def set_verdict(verdict):
        monkeypatch.setattr(authz_helper, "_DESTINATIONS", FakeCheck(verdict))
        return calls
    set_verdict.resolvers = asked_resolvers
    return set_verdict


@pytest.mark.parametrize("verdict, reason", [("mismatch", "address_mismatch"), ("unverified", "address_unverified")])
def test_authz_plain_http_to_another_address_is_denied_and_logged(conn, fake_destination_check, verdict, reason):
    calls = fake_destination_check(verdict)
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    _add_domain(conn, r"example\.com", mode="trusted", is_global=1)  # would otherwise always pass
    assert decided(authz_helper.decide, conn, "192.168.1.5", "example.com", "/", "45.33.32.156", "80", "-") is False
    assert calls == [("example.com", "45.33.32.156")]
    row = conn.execute("SELECT * FROM access_log").fetchone()
    assert row["allowed"] == 0 and row["reason"] == reason


def test_authz_asks_technitiums_box_listener(conn, fake_destination_check):
    """The address check asks the resolver the device asked."""
    import destination_check
    fake_destination_check("ok")
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    assert decided(authz_helper.decide, conn, "192.168.1.5", "unknown.example", "/", "93.184.215.14", "80", "-") is True
    assert fake_destination_check.resolvers == [destination_check.LOOKUPS]


def test_authz_plain_http_to_the_right_address_continues_as_before(conn, fake_destination_check):
    fake_destination_check("ok")
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    assert decided(authz_helper.decide, conn, "192.168.1.5", "unknown.example", "/", "93.184.215.14", "80", "-") is True
    assert conn.execute("SELECT reason FROM access_log").fetchone()["reason"] == "unconfigured_domain"


@pytest.mark.parametrize("local_ip, local_port", [("93.184.215.14", "443"), ("-", "-")])
def test_authz_https_and_unknown_destinations_skip_the_check(conn, fake_destination_check, local_ip, local_port):
    calls = fake_destination_check("mismatch")
    user = _add_user(conn, "kid1", "pw")
    _bind_ip_to_user(conn, user["id"], "192.168.1.5")
    assert decided(authz_helper.decide, conn, "192.168.1.5", "unknown.example", "/", local_ip, local_port, "-") is True
    assert calls == []


def test_authz_unknown_devices_are_denied_before_any_lookup(conn, fake_destination_check):
    calls = fake_destination_check("ok")
    assert decided(authz_helper.decide, conn, "192.168.1.77", "example.com", "/", "93.184.215.14", "80", "-") is False
    assert calls == []

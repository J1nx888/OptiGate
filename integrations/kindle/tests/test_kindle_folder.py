"""Amazon Kindle's folder, step B1 of internal #612: the registry entry, the
tables and what a backup carries (the check: test_kindle_paths.py and
test_kindle_proxy.py). Off by default, and off is as if never installed (tests/test_integration_switch.py
runs the standing test on this folder too; tests/test_site_dns.py its DNS
rules)."""
from __future__ import annotations

import json
import sqlite3

import pytest

import authz_helper
import backup
import db
import integration_registry as registry
import integration_switch as switch
import sni_helper
from helper_decisions import decided
from test_helpers_protocol import _bind_ip_to_user
from og_integrations.kindle import config, proxy

KINDLE = "kindle"
HOST = "read.amazon.com"
KID_IP = "192.168.1.200"
OTHER_IP = "192.168.1.201"
BOOK = "B0TESTBK0E"


def _user(conn, name="kid"):
    return conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
        (name, name.title(), db.now_iso()),
    ).lastrowid


def _approve(conn, user_id):
    conn.execute("INSERT INTO kd_books (asin, title, added_at) VALUES (?, 'Book', ?)", (BOOK, db.now_iso()))
    conn.execute("INSERT INTO kd_approvals (user_id, asin, approved_at) VALUES (?, ?, ?)",
                 (user_id, BOOK, db.now_iso()))


@pytest.fixture
def kid(conn):
    """Kindle on, for one person (KID_IP's) and not for another (OTHER_IP's)."""
    kid = _user(conn, "kid")
    other = _user(conn, "other")
    _bind_ip_to_user(conn, kid, KID_IP)
    _bind_ip_to_user(conn, other, OTHER_IP)
    with db.transaction(conn):
        switch.set_enabled(conn, KINDLE, True)
        switch.set_person(conn, KINDLE, kid, True)
    return kid


# ---- the registry entry ----

def test_the_entry_owns_the_reader_site():
    entry = registry.get(KINDLE)
    assert entry in registry.with_site() and entry not in registry.embedded()
    assert (entry.name, entry.tile_kind) == ("Amazon Kindle", registry.TILE_SITE)
    assert registry.by_decrypted_host("Read.Amazon.com.") is entry


def test_only_readers_are_denied_never_a_host_the_reader_or_sign_in_needs():
    for host in config.OTHER_READER_HOSTS:
        assert host.split(".")[0] in {"read", "lesen", "lire", "leggi", "leer", "ler", "lezen"} \
            or host.endswith(".cloudfront.net"), host
    # The alias of read.amazon.com: denying it would deny the site (K33).
    assert "d3uye3v7bpwqwr.cloudfront.net" not in config.OTHER_READER_HOSTS
    # The reader's own assets and pictures (K25).
    for needed in ("d3fpmv3m8wlug6", "d2oc8o3x5gjafu", "d3lzhnl3ghk4fg"):
        assert f"{needed}.cloudfront.net" not in config.OTHER_READER_HOSTS


def test_the_kindle_app_is_denied_where_it_gets_books_and_nothing_shared():
    """K66, O8: the app's delivery, download and library-sync hosts, never
    one the web reader, sign-in, covers or the Amazon site need."""
    entry = registry.get(KINDLE)
    assert entry.site.denied_hosts == config.OTHER_READER_HOSTS + config.APP_BOOK_HOSTS
    assert len(set(entry.site.denied_hosts)) == len(entry.site.denied_hosts)
    assert {"kindle-digital-delivery.amazon.com", "cde-ta-g7g.amazon.com"} <= set(config.APP_BOOK_HOSTS)
    shared = {
        "read.amazon.com", "www.amazon.com", "amazon.com", "api.amazon.com", config.COVER_HOST,
        "images-na.ssl-images-amazon.com", "d3uye3v7bpwqwr.cloudfront.net", "d3fpmv3m8wlug6.cloudfront.net",
    }
    for host in config.APP_BOOK_HOSTS:
        assert host == host.lower() and host not in shared, host
        assert host.endswith((".amazon.com", ".amazon.dev")), host


# ---- off by default, and the switches ----

def test_a_fresh_install_has_it_off_and_nothing_of_it(conn):
    assert registry.enabled(conn, KINDLE) is False
    assert db.get_setting(conn, config.ENABLED_SETTING) is None
    assert registry.people_switched_on(conn, KINDLE) == []
    assert conn.execute("SELECT 1 FROM domains WHERE pattern LIKE '%amazon%'").fetchone() is None


def test_switched_on_the_site_is_decrypted_for_that_person_only(conn, kid):
    row = conn.execute(r"SELECT mode, is_global, protected FROM domains WHERE pattern = 'read\.amazon\.com'").fetchone()
    assert tuple(row) == ("bump", 1, 1)
    assert decided(sni_helper.handle_bump, conn, KID_IP, HOST) is True
    assert decided(sni_helper.handle_bump, conn, OTHER_IP, HOST) is False
    assert decided(sni_helper.handle_splice, conn, OTHER_IP, HOST) is True


@pytest.mark.parametrize("host", ["www.amazon.com", "amazon.com", "m.media-amazon.com", "notread.amazon.com"])
def test_the_rest_of_amazon_is_never_decrypted(conn, kid, host):
    assert decided(sni_helper.handle_bump, conn, KID_IP, host) is False


# ---- the check (test_kindle_proxy.py) ----

def test_the_proxy_uses_the_folders_check():
    assert authz_helper._HOST_DECISIONS[KINDLE] is proxy.decide


# ---- the tables ----

def test_approvals_go_with_their_person_or_book(conn):
    kid = _user(conn)
    _approve(conn, kid)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO kd_approvals (user_id, asin, approved_at) VALUES (?, 'B000000000', ?)",
                     (kid, db.now_iso()))

    conn.execute("DELETE FROM kd_books")
    assert conn.execute("SELECT COUNT(*) FROM kd_approvals").fetchone()[0] == 0

    _approve(conn, kid)
    conn.execute("DELETE FROM users WHERE id = ?", (kid,))
    assert conn.execute("SELECT COUNT(*) FROM kd_approvals").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM kd_books").fetchone()[0] == 1


# ---- backups ----

def test_a_backup_carries_the_books_the_approvals_and_the_switch(conn):
    kid = _user(conn)
    _approve(conn, kid)
    db.set_setting(conn, config.ENABLED_SETTING, "1")
    conn.commit()

    data = json.loads(json.dumps(backup.export_config(conn)))
    section = data["integrations"][KINDLE]
    assert section["name"] == "Amazon Kindle" and section["settings"] == {config.ENABLED_SETTING: "1"}
    assert set(section["tables"]) == {"kd_books", "kd_approvals"}

    conn.execute("DELETE FROM kd_books")
    db.set_setting(conn, config.ENABLED_SETTING, "0")
    conn.commit()
    backup.restore_config(conn, data, backup.export_secrets(conn))
    assert conn.execute("SELECT user_id FROM kd_approvals WHERE asin = ?", (BOOK,)).fetchone()[0] == kid
    assert conn.execute("SELECT title FROM kd_books").fetchone()[0] == "Book"
    assert db.get_setting(conn, config.ENABLED_SETTING) == "1"

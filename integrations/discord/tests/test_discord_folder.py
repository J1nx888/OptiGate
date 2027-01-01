"""Discord's folder, step B1 of internal #140: the registry entry, the tables,
the settings and what a backup carries (the proxy check:
test_discord_proxy.py). Off by default, and off is as if never installed
(tests/test_integration_switch.py runs the standing test on this folder
too)."""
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
import stored_secrets
from helper_decisions import decided
from test_helpers_protocol import _bind_ip_to_user
from og_integrations.discord import config, proxy

DISCORD = "discord"
KID_IP = "192.168.1.200"
OTHER_IP = "192.168.1.201"
SERVER = "1000000000000000001"
TABLES = {"dc_servers", "dc_approvals", "dc_invites", "dc_accounts", "dc_memberships", "dc_lookups",
          "dc_connect_states"}


def _user(conn, name="kid"):
    return conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
        (name, name.title(), db.now_iso()),
    ).lastrowid


@pytest.fixture
def kid(conn):
    """Discord on, switched on for one person (KID_IP's) and not for
    another (OTHER_IP's)."""
    kid = _user(conn, "kid")
    other = _user(conn, "other")
    _bind_ip_to_user(conn, kid, KID_IP)
    _bind_ip_to_user(conn, other, OTHER_IP)
    with db.transaction(conn):
        switch.set_enabled(conn, DISCORD, True)
        switch.set_person(conn, DISCORD, kid, True)
    return kid


# ---- the registry entry ----

def test_the_entry_follows_the_built_in_ones_and_owns_the_site():
    entry = registry.get(DISCORD)
    assert entry in registry.with_site() and entry not in registry.embedded()
    assert (entry.name, entry.content_type, entry.tile_kind) == ("Discord", "chat", registry.TILE_SITE)
    assert entry.enabled_setting == config.ENABLED_SETTING
    assert registry.by_decrypted_host("Discord.com.") is entry
    assert entry.site.domain_pattern == r"discord\.com"


# ---- off by default, and the switches ----

def test_a_fresh_install_has_discord_off_and_nothing_of_it(conn):
    assert registry.enabled(conn, DISCORD) is False
    assert db.get_setting(conn, config.ENABLED_SETTING) is None
    assert registry.people_switched_on(conn, DISCORD) == []
    assert conn.execute("SELECT 1 FROM domains WHERE pattern LIKE '%discord%'").fetchone() is None


def test_switched_on_the_site_is_decrypted_for_that_person_only(conn, kid):
    row = conn.execute(r"SELECT mode, is_global, protected FROM domains WHERE pattern = 'discord\.com'").fetchone()
    assert tuple(row) == ("bump", 1, 1)
    assert decided(sni_helper.handle_bump, conn, KID_IP, "discord.com") is True
    assert decided(sni_helper.handle_bump, conn, OTHER_IP, "discord.com") is False
    assert decided(sni_helper.handle_splice, conn, OTHER_IP, "discord.com") is True
    assert authz_helper._HOST_DECISIONS[DISCORD] is proxy.decide


# ---- the tables ----

def test_init_db_creates_every_table(conn):
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE 'dc_%'")}
    assert names == TABLES


def test_approvals_go_with_their_person_or_server(conn):
    kid = _user(conn)
    conn.execute("INSERT INTO dc_servers (server_id, name, first_seen_at) VALUES (?, 'Server', ?)",
                 (SERVER, db.now_iso()))
    conn.execute("INSERT INTO dc_approvals (user_id, server_id, approved_at) VALUES (?, ?, ?)",
                 (kid, SERVER, db.now_iso()))
    conn.execute("DELETE FROM dc_servers")
    assert conn.execute("SELECT COUNT(*) FROM dc_approvals").fetchone()[0] == 0
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO dc_approvals (user_id, server_id, approved_at) VALUES (?, 'missing', ?)",
                     (kid, db.now_iso()))


# ---- backups ----

def test_the_secret_and_account_tokens_never_travel_in_the_readable_backup(conn):
    assert config.CLIENT_SECRET_SETTING in stored_secrets.SECRET_SETTINGS
    kid = _user(conn)
    conn.execute("INSERT INTO dc_servers (server_id, name, first_seen_at) VALUES (?, 'Server', ?)",
                 (SERVER, db.now_iso()))
    conn.execute("INSERT INTO dc_approvals (user_id, server_id, approved_at) VALUES (?, ?, ?)",
                 (kid, SERVER, db.now_iso()))
    conn.execute("INSERT INTO dc_accounts (user_id, discord_user_id, discord_name, refresh_token, connected_at) "
                 "VALUES (?, '2', 'kidname', 'refresh-token-xyz', ?)", (kid, db.now_iso()))
    db.set_setting(conn, config.ENABLED_SETTING, "1")
    db.set_setting(conn, config.CLIENT_ID_SETTING, "client-id-abc")
    stored_secrets.set_secret(conn, config.CLIENT_SECRET_SETTING, "client-secret-xyz")

    data = json.loads(json.dumps(backup.export_config(conn)))
    text = json.dumps(data)
    for secret in ("client-secret-xyz", "client-id-abc", "refresh-token-xyz"):
        assert secret not in text
    section = data["integrations"][DISCORD]
    assert section["name"] == "Discord" and section["settings"] == {config.ENABLED_SETTING: "1"}
    assert set(section["tables"]) == {"dc_servers", "dc_approvals"}
    assert "refresh-token-xyz" not in json.dumps(backup.export_secrets(conn))

    conn.execute("DELETE FROM dc_servers")
    conn.commit()
    backup.restore_config(conn, data, backup.export_secrets(conn))
    assert conn.execute("SELECT user_id FROM dc_approvals WHERE server_id = ?", (SERVER,)).fetchone()[0] == kid
    assert stored_secrets.get_secret(conn, config.CLIENT_SECRET_SETTING) == "client-secret-xyz"

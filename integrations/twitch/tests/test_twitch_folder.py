"""Twitch's folder, step B1 of internal #152: the registry entry, the tables,
the switches, the settings and what a backup carries. Off by default, and
off is as if never installed (tests/test_integration_switch.py runs the
standing test on this folder too)."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

import authz_helper
import backup
import db
import dns_rules
import integration_registry as registry
import integration_switch as switch
import stored_secrets
from og_integrations.twitch import config, proxy
from og_integrations.twitch.config import TwitchConfig

TWITCH = "twitch"
TABLES = {
    "tw_channels", "tw_channel_users", "tw_channel_groups", "tw_channel_devices", "tw_live", "tw_labels",
    "tw_user_labels", "tw_label_exceptions", "tw_stream_exceptions", "tw_blocked", "tw_requests",
    "tw_stream_flags", "tw_watch_events", "tw_api_calls", "tw_searches", "tw_search_items", "tw_people", "tw_alerts",
    "tw_assets", "tw_broadcasts", "tw_broadcast_approvals", "tw_broadcast_reads", "tw_stream_categories",
    "tw_broadcast_wont_play",
}


def _user(conn, name="kid"):
    return conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
        (name, name.title(), db.now_iso()),
    ).lastrowid


def _channel(conn, channel_id="1001", user_id=None):
    conn.execute("INSERT INTO tw_channels (channel_id, login, display_name, approved_at) VALUES (?, ?, ?, ?)",
                 (channel_id, f"streamer{channel_id}", f"Streamer {channel_id}", db.now_iso()))
    if user_id is not None:
        conn.execute("INSERT INTO tw_channel_users (channel_id, user_id) VALUES (?, ?)", (channel_id, user_id))


# ---- the registry entry ----

def test_the_entry_follows_the_built_in_ones_and_owns_the_player_host():
    entry = registry.get(TWITCH)
    assert [e.key for e in registry.all_integrations()][-1] == TWITCH
    assert (entry.name, entry.content_type, entry.tile_kind) == ("Twitch", "live", registry.TILE_WATCH_PAGE)
    assert entry.enabled_setting == config.ENABLED_SETTING
    assert registry.by_embed_host("Player.Twitch.TV.") is entry
    assert entry in registry.embedded()


def test_only_exact_twitch_hosts_are_ever_named():
    embed = registry.get(TWITCH).embed
    assert embed.site_hosts == ("twitch.tv", "www.twitch.tv", "m.twitch.tv", "embed.twitch.tv", "clips.twitch.tv",
                                "irc-ws.chat.twitch.tv", "irc.chat.twitch.tv")
    for host in embed.site_hosts + embed.blocking_hosts + (embed.host,):
        assert "*" not in host and (host == "twitch.tv" or host.endswith(".twitch.tv"))
    # The video, playlist and picture hosts are never denied or decrypted.
    assert not {h for h in embed.site_hosts if "ttvnw" in h or "jtvnw" in h or "live-video" in h}
    assert embed.needs_bump and not embed.safe_search_exempt


# ---- off by default, and the switches ----

def test_a_fresh_install_has_twitch_off_and_nothing_of_it(conn):
    assert registry.enabled(conn, TWITCH) is False
    assert db.get_setting(conn, config.ENABLED_SETTING) is None
    assert registry.people_switched_on(conn, TWITCH) == []
    assert conn.execute("SELECT 1 FROM domains WHERE pattern LIKE '%twitch%'").fetchone() is None
    assert dns_rules.EmbeddedPlayerRules(conn, dns_rules.EligibleDevices.load(conn), datetime.now(timezone.utc)).rules() == []


def test_switched_on_for_someone_the_player_host_is_decrypted_and_routed_to_the_folder(conn):
    kid = _user(conn)
    with db.transaction(conn):
        switch.set_enabled(conn, TWITCH, True)
    # On for nobody: still nothing.
    assert conn.execute(r"SELECT 1 FROM domains WHERE pattern = 'player\.twitch\.tv'").fetchone() is None
    with db.transaction(conn):
        switch.set_person(conn, TWITCH, kid, True)
    row = conn.execute(r"SELECT mode, is_global, protected FROM domains WHERE pattern = 'player\.twitch\.tv'").fetchone()
    assert tuple(row) == ("bump", 1, 1)
    assert registry.enabled_for_user(conn, TWITCH, kid)
    # The folder's check (test_twitch_proxy.py) answers for the host.
    assert authz_helper._HOST_DECISIONS[TWITCH] is proxy.decide


def test_the_dashboard_switches_it_on_only_with_the_client_id_and_secret(signed_in):
    """Twitch's own route (webapi.py, B7) answers, not the generic one,
    and refuses until the Client ID and secret are pasted."""
    resp = signed_in.put("/api/v1/integrations/twitch/enabled", json={"enabled": True})
    assert resp.status_code == 409
    assert resp.get_json()["error"]["code"] == "twitch.enable.needs_credentials"


# ---- the tables ----

def test_init_db_creates_every_table(conn):
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE 'tw_%'")}
    assert names == TABLES


def test_approvals_and_exceptions_go_with_their_person_or_channel(conn):
    kid = _user(conn)
    _channel(conn, "1001", kid)
    conn.execute("INSERT INTO tw_user_labels (user_id, label_id) VALUES (?, 'MatureGame')", (kid,))
    conn.execute("INSERT INTO tw_label_exceptions (user_id, channel_id, label_id, created_at) "
                 "VALUES (?, '1001', 'MatureGame', ?)", (kid, db.now_iso()))
    conn.execute("DELETE FROM tw_channels WHERE channel_id = '1001'")
    assert conn.execute("SELECT COUNT(*) FROM tw_channel_users").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM tw_label_exceptions").fetchone()[0] == 0
    conn.execute("DELETE FROM users WHERE id = ?", (kid,))
    assert conn.execute("SELECT COUNT(*) FROM tw_user_labels").fetchone()[0] == 0


def test_a_stream_exception_belongs_to_someone(conn):
    import sqlite3
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO tw_stream_exceptions (channel_id, stream_id, created_at) VALUES ('1', '2', ?)",
                     (db.now_iso(),))


# ---- the settings ----

def test_every_setting_has_a_default_and_a_damaged_one_falls_back(conn):
    settings = TwitchConfig(conn)
    assert (settings.poll_seconds(), settings.state_max_age_seconds(), settings.alert()) == (60, 300, (3, 7))
    db.set_setting(conn, config.POLL_SECONDS_SETTING, "5")
    db.set_setting(conn, config.STATE_MAX_AGE_SETTING, "lots")
    db.set_setting(conn, config.ALERT_DAYS_SETTING, "14")
    assert (settings.poll_seconds(), settings.state_max_age_seconds(), settings.alert()) == (60, 300, (3, 14))
    db.set_setting(conn, config.ALERT_STREAMS_SETTING, "0")
    assert settings.alert() is None


# ---- backups ----

def test_the_secret_is_stored_encrypted_and_travels_only_in_the_envelope(conn):
    assert {config.CLIENT_SECRET_SETTING, config.APP_TOKEN_SETTING} <= set(stored_secrets.SECRET_SETTINGS)
    kid = _user(conn)
    _channel(conn, "1001", kid)
    conn.execute("INSERT INTO tw_live (channel_id, live, checked_at) VALUES ('1001', 1, ?)", (db.now_iso(),))
    db.set_setting(conn, config.ENABLED_SETTING, "1")
    db.set_setting(conn, config.CLIENT_ID_SETTING, "client-id-abc")
    stored_secrets.set_secret(conn, config.CLIENT_SECRET_SETTING, "client-secret-xyz")
    assert "client-secret-xyz" not in db.get_setting(conn, config.CLIENT_SECRET_SETTING)
    stored_secrets.set_secret(conn, config.APP_TOKEN_SETTING, "app-token-xyz")

    data = json.loads(json.dumps(backup.export_config(conn)))
    text = json.dumps(data)
    assert "client-secret-xyz" not in text and "client-id-abc" not in text
    section = data["integrations"][TWITCH]
    assert section["name"] == "Twitch" and section["settings"] == {config.ENABLED_SETTING: "1"}
    assert "tw_live" not in section["tables"]
    secrets = backup.export_secrets(conn)
    assert (secrets[config.CLIENT_ID_SETTING], secrets[config.CLIENT_SECRET_SETTING]) == (
        "client-id-abc", "client-secret-xyz")

    conn.execute("DELETE FROM tw_channels")
    conn.execute("DELETE FROM settings WHERE key LIKE 'tw_%' OR key = ?", (config.ENABLED_SETTING,))
    conn.commit()
    backup.restore_config(conn, data, secrets)
    assert conn.execute("SELECT user_id FROM tw_channel_users WHERE channel_id = '1001'").fetchone()[0] == kid
    assert stored_secrets.get_secret(conn, config.CLIENT_SECRET_SETTING) == "client-secret-xyz"
    assert db.get_setting(conn, config.CLIENT_ID_SETTING) == "client-id-abc"
    assert registry.enabled(conn, TWITCH)

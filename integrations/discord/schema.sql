-- Discord's tables (internal #140, design "Data model"). Servers are keyed by
-- Discord's numeric id, so a renamed server keeps its approvals. Which
-- tables a backup carries: backup.py.

-- A server OptiGate has named: from an invite lookup, a child's
-- connected account or a parent's pasted invite.
CREATE TABLE IF NOT EXISTS dc_servers (
    server_id      TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    icon           TEXT,
    -- Discord's own age-restricted mark (design Q6).
    age_restricted INTEGER NOT NULL DEFAULT 0,
    first_seen_at  TEXT NOT NULL,
    refreshed_at   TEXT
);

-- A server one person may join or preview (design Q2: per person).
CREATE TABLE IF NOT EXISTS dc_approvals (
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    server_id   TEXT NOT NULL REFERENCES dc_servers(server_id) ON DELETE CASCADE,
    approved_by TEXT,
    approved_at TEXT NOT NULL,
    PRIMARY KEY (user_id, server_id)
);

-- The invite lookup's cache. server_id NULL = Discord knows no such
-- invite. Kept until keep_until: the invite's expiry, at most a day.
CREATE TABLE IF NOT EXISTS dc_invites (
    code       TEXT PRIMARY KEY,
    server_id  TEXT,
    expires_at TEXT,
    checked_at TEXT NOT NULL,
    keep_until TEXT NOT NULL
);

-- A person's connected Discord account (design Q7). The refresh token
-- is stored encrypted and never leaves the box.
CREATE TABLE IF NOT EXISTS dc_accounts (
    user_id           INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    discord_user_id   TEXT NOT NULL,
    discord_name      TEXT NOT NULL,
    refresh_token     TEXT NOT NULL,
    connected_at      TEXT NOT NULL,
    checked_at        TEXT,
    reconnect_needed  INTEGER NOT NULL DEFAULT 0
);

-- The servers a connected account is in, as last read (daily).
CREATE TABLE IF NOT EXISTS dc_memberships (
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    server_id     TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL,
    gone_since    TEXT,
    PRIMARY KEY (user_id, server_id)
);

-- A child's "Connect Discord" on its way through Discord's consent
-- screen: the state sent there, hashed, for the device that asked. Used
-- once, within minutes (accounts.py).
CREATE TABLE IF NOT EXISTS dc_connect_states (
    state_hash  TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    device_id   INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    created_at  TEXT NOT NULL
);

-- One row per invite lookup the box made, for its own cap.
CREATE TABLE IF NOT EXISTS dc_lookups (
    id           INTEGER PRIMARY KEY,
    looked_up_at TEXT NOT NULL
);

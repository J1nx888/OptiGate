-- Twitch's tables (internal #152, design "Data model"). Shaped like YouTube's
-- yt_* tables so the shared curated layer works over both
-- (common/curated_tables.py, dashboard/services/curated_requests.py).
-- Channels are keyed by Twitch's numeric user id, so a renamed channel
-- keeps its approvals. Which tables a backup carries: backup.py.

-- An approved channel. A row exists only while it is approved for
-- someone (everyone, a person, a group or a device).
CREATE TABLE IF NOT EXISTS tw_channels (
    channel_id     TEXT PRIMARY KEY,
    login          TEXT NOT NULL,
    display_name   TEXT NOT NULL,
    picture_url    TEXT,
    everyone       INTEGER NOT NULL DEFAULT 0,
    approved_at    TEXT NOT NULL,
    -- When login, display name and picture were last re-read (daily).
    refreshed_at   TEXT
);

CREATE TABLE IF NOT EXISTS tw_channel_users (
    id         INTEGER PRIMARY KEY,
    channel_id TEXT NOT NULL REFERENCES tw_channels(channel_id) ON DELETE CASCADE,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE(channel_id, user_id)
);

CREATE TABLE IF NOT EXISTS tw_channel_groups (
    id         INTEGER PRIMARY KEY,
    channel_id TEXT NOT NULL REFERENCES tw_channels(channel_id) ON DELETE CASCADE,
    group_id   INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    UNIQUE(channel_id, group_id)
);

CREATE TABLE IF NOT EXISTS tw_channel_devices (
    id         INTEGER PRIMARY KEY,
    channel_id TEXT NOT NULL REFERENCES tw_channels(channel_id) ON DELETE CASCADE,
    device_id  INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    UNIQUE(channel_id, device_id)
);

-- What the live poll last saw for each approved channel. No row, or a
-- checked_at older than tw_state_max_age_seconds, is "unknown": the
-- stream decision refuses (design check 5).
CREATE TABLE IF NOT EXISTS tw_live (
    channel_id    TEXT PRIMARY KEY REFERENCES tw_channels(channel_id) ON DELETE CASCADE,
    live          INTEGER NOT NULL DEFAULT 0,
    stream_id     TEXT,
    started_at    TEXT,
    title         TEXT,
    -- NULL category = the streamer set none: allowed, and flagged.
    category_id   TEXT,
    category_name TEXT,
    -- JSON array of Twitch's content classification label ids.
    labels        TEXT NOT NULL DEFAULT '[]',
    checked_at    TEXT NOT NULL
);

-- Twitch's labels and their names, as last read (daily). A label not
-- here is shown by its id, and refused like every other.
CREATE TABLE IF NOT EXISTS tw_labels (
    label_id   TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    read_at    TEXT NOT NULL
);

-- The labels a person is allowed. No row = refused: the default, and
-- what a label Twitch adds later starts as.
CREATE TABLE IF NOT EXISTS tw_user_labels (
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    label_id TEXT NOT NULL,
    PRIMARY KEY (user_id, label_id)
);

-- A standing exception, set by a parent only: on this channel, these
-- labels don't refuse this person. Each label is its own row, so lifting
-- one never lifts another.
CREATE TABLE IF NOT EXISTS tw_label_exceptions (
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    channel_id TEXT NOT NULL REFERENCES tw_channels(channel_id) ON DELETE CASCADE,
    label_id   TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, channel_id, label_id)
);

-- A one-stream exception from an answered request: this person, this
-- stream, exactly these labels and this category. It ends with the
-- stream (a new broadcast has a new id).
CREATE TABLE IF NOT EXISTS tw_stream_exceptions (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER REFERENCES users(id) ON DELETE CASCADE,
    device_id   INTEGER REFERENCES devices(id) ON DELETE CASCADE,
    channel_id  TEXT NOT NULL,
    stream_id   TEXT NOT NULL,
    labels      TEXT NOT NULL DEFAULT '[]',
    category_id TEXT,
    request_id  INTEGER,
    created_at  TEXT NOT NULL,
    CHECK (user_id IS NOT NULL OR device_id IS NOT NULL)
);

-- The household block list, for everyone: channels, and categories by
-- Twitch's category id (common/curated_tables.BlockList; the category
-- columns stay empty, a block list entry has no parent). A blocked
-- category is lifted only by a stream exception; a blocked channel never.
CREATE TABLE IF NOT EXISTS tw_blocked (
    kind          TEXT NOT NULL CHECK (kind IN ('channel', 'category')),
    target_id     TEXT NOT NULL,
    title         TEXT NOT NULL,
    category_id   TEXT,
    category_name TEXT,
    created_at    TEXT NOT NULL,
    PRIMARY KEY (kind, target_id)
);

-- Requests (curated_requests.RequestTable): a channel to approve, or an
-- exception for one stream. Everything shown is copied from OptiGate's
-- own state when the request is made, never from the request body.
CREATE TABLE IF NOT EXISTS tw_requests (
    id            INTEGER PRIMARY KEY,
    user_id       INTEGER REFERENCES users(id) ON DELETE CASCADE,
    device_id     INTEGER REFERENCES devices(id) ON DELETE CASCADE,
    -- channel: target_id is the channel id. stream: the stream id.
    -- broadcast: the past broadcast's video id (internal #332).
    kind          TEXT NOT NULL CHECK (kind IN ('channel', 'stream', 'broadcast')),
    target_id     TEXT NOT NULL,
    title         TEXT NOT NULL,
    channel_id    TEXT,
    channel_title TEXT,
    thumbnail_url TEXT,
    -- The channel's login, for the parent's link to it on twitch.tv.
    login         TEXT,
    -- A stream request: what refused it. A broadcast request: what
    -- OptiGate saw in its stream while it was live.
    labels        TEXT,
    category_id   TEXT,
    category_name TEXT,
    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'declined')),
    parent_note   TEXT,
    created_at    TEXT NOT NULL,
    decided_at    TEXT,
    kid_dismissed INTEGER NOT NULL DEFAULT 0,
    declined_by_block INTEGER NOT NULL DEFAULT 0,
    -- Shared by the past broadcasts a child asked for together, the
    -- parent's one grouped card, internal #332 step 8. NULL on a single ask.
    -- (No close-paren-semicolon in comments: migrate.py splits on it.)
    batch_id      TEXT
);

-- Each approved channel's stream that carried a refused label or a
-- blocked category: the parent's summary and alert. Pruned after 30 days.
CREATE TABLE IF NOT EXISTS tw_stream_flags (
    channel_id    TEXT NOT NULL,
    stream_id     TEXT NOT NULL,
    labels        TEXT NOT NULL DEFAULT '[]',
    category_id   TEXT,
    category_name TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL,
    PRIMARY KEY (channel_id, stream_id)
);

-- What the Watch page played, with the stream and its category as the
-- decision saw them (B8): common/curated_tables.WatchLog's shape plus
-- those columns, so kids.py writes it itself. An
-- 'unapproved' row is the channel the page was given; the one the player
-- showed instead is in access_log. Columns added later: migrate.py.
CREATE TABLE IF NOT EXISTS tw_watch_events (
    id               INTEGER PRIMARY KEY,
    ts               TEXT NOT NULL,
    device_id        INTEGER,
    user_id          INTEGER,
    channel_id       TEXT NOT NULL,
    event            TEXT NOT NULL CHECK (event IN ('play', 'pause', 'end', 'progress', 'unapproved')),
    position_seconds REAL,
    stream_id        TEXT,
    category_id      TEXT,
    category_name    TEXT,
    -- A past broadcast's id (internal #332); NULL for a live stream.
    video_id         TEXT
);

-- OptiGate's own copy of Twitch's embed script (owner decision O4),
-- served to the Watch page so its script policy stays 'self'. One row;
-- player_script.py refreshes it daily and never serves it older than a
-- day.
CREATE TABLE IF NOT EXISTS tw_assets (
    name       TEXT PRIMARY KEY,
    body       BLOB NOT NULL,
    sha256     TEXT NOT NULL,
    source_url TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

-- Every call to Twitch's API (common/curated_tables.ApiCallLog).
CREATE TABLE IF NOT EXISTS tw_api_calls (
    id        INTEGER PRIMARY KEY,
    ts        TEXT NOT NULL,
    quota_day TEXT NOT NULL,
    method    TEXT NOT NULL,
    units     INTEGER NOT NULL,
    purpose   TEXT NOT NULL CHECK (purpose IN ('setup', 'poll', 'refresh', 'approval', 'search')),
    user_id   INTEGER,
    device_id INTEGER,
    outcome   TEXT NOT NULL,
    detail    TEXT
);

-- The kids' searches.
CREATE TABLE IF NOT EXISTS tw_searches (
    id           INTEGER PRIMARY KEY,
    ts           TEXT NOT NULL,
    user_id      INTEGER,
    device_id    INTEGER,
    query        TEXT NOT NULL,
    result_count INTEGER NOT NULL DEFAULT 0
);

-- Channels kid search showed (search.py): what a channel request copies
-- its name and picture from, never the request body. Kept 30 days.
CREATE TABLE IF NOT EXISTS tw_search_items (
    channel_id   TEXT PRIMARY KEY,
    login        TEXT NOT NULL,
    display_name TEXT NOT NULL,
    picture_url  TEXT,
    last_seen_at TEXT NOT NULL
);

-- A person's search settings (design "Search"): off by default, a daily
-- cap (NULL = "No cap") and extra searches a parent gave for one
-- household-local day. No row = the defaults.
CREATE TABLE IF NOT EXISTS tw_people (
    user_id        INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    search_enabled INTEGER NOT NULL DEFAULT 0,
    search_cap     INTEGER DEFAULT 10,
    search_bonus   INTEGER NOT NULL DEFAULT 0,
    search_bonus_day TEXT
);

-- Each approved channel's past broadcasts (broadcasts.py, internal #332): its
-- newest page from Twitch, plus older ones while approved. Rebuilt by the
-- daily read, so not backed up. A broadcast whose stream is still live
-- isn't stored until it ends.
CREATE TABLE IF NOT EXISTS tw_broadcasts (
    video_id      TEXT PRIMARY KEY,
    channel_id    TEXT NOT NULL REFERENCES tw_channels(channel_id) ON DELETE CASCADE,
    stream_id     TEXT,
    title         TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    duration_s    INTEGER,
    thumbnail_url TEXT,
    -- Always 'archive': highlights, uploads and clips are never offered.
    type          TEXT NOT NULL DEFAULT 'archive' CHECK (type = 'archive'),
    first_seen    TEXT NOT NULL,
    -- When Twitch stopped answering for it; deleted a week later.
    gone_since    TEXT,
    -- The streamer's description, from Twitch (step 7). Columns added
    -- later: migrate.py.
    description   TEXT
);
CREATE INDEX IF NOT EXISTS idx_tw_broadcasts_channel ON tw_broadcasts(channel_id, created_at);

-- Who the Watch page reported a broadcast wouldn't start for (subscribers
-- only, design "Subscriber-only broadcasts"): left out of their list until
-- a parent approves it again. The person when known, else the device.
CREATE TABLE IF NOT EXISTS tw_broadcast_wont_play (
    video_id    TEXT NOT NULL REFERENCES tw_broadcasts(video_id) ON DELETE CASCADE,
    user_id     INTEGER REFERENCES users(id) ON DELETE CASCADE,
    device_id   INTEGER REFERENCES devices(id) ON DELETE CASCADE,
    reported_at TEXT NOT NULL,
    CHECK ((user_id IS NULL) <> (device_id IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_tw_broadcast_wont_play_video ON tw_broadcast_wont_play(video_id);

-- Every category each approved channel's live stream was seen in by the
-- poll (live.py, internal #332 step 7): what a past broadcast "played", since
-- Twitch's videos list has none. Pruned 60 days after last seen, Twitch's
-- longest archive.
CREATE TABLE IF NOT EXISTS tw_stream_categories (
    stream_id     TEXT NOT NULL,
    channel_id    TEXT NOT NULL,
    category_id   TEXT NOT NULL,
    category_name TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL,
    PRIMARY KEY (stream_id, category_id)
);

-- A parent's approval of one past broadcast. No audience of its own: it
-- is for whoever the channel is approved for (owner decision). Keyed by
-- the video id alone, with no reference to tw_broadcasts, so a restored
-- backup's approvals stand until the daily read finds them again.
CREATE TABLE IF NOT EXISTS tw_broadcast_approvals (
    video_id      TEXT PRIMARY KEY,
    channel_id    TEXT NOT NULL REFERENCES tw_channels(channel_id) ON DELETE CASCADE,
    approved_at   TEXT NOT NULL,
    approved_by   TEXT,
    -- When Twitch stopped answering for the broadcast; deleted a week
    -- later.
    missing_since TEXT
);

-- When each approved channel's past broadcasts were last read (daily).
CREATE TABLE IF NOT EXISTS tw_broadcast_reads (
    channel_id TEXT PRIMARY KEY REFERENCES tw_channels(channel_id) ON DELETE CASCADE,
    read_at    TEXT NOT NULL
);

-- The summarised alert (design "Telling the parent"): when it was last
-- raised for a channel, so it is raised once per alert window.
CREATE TABLE IF NOT EXISTS tw_alerts (
    channel_id TEXT PRIMARY KEY,
    raised_at  TEXT NOT NULL
);

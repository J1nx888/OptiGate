-- Amazon Kindle's tables (internal #612, design "Data"). Books are keyed by
-- Amazon's ten-character ID (ASIN), one per edition.

-- A book a parent named. The title comes only from a parent.
CREATE TABLE IF NOT EXISTS kd_books (
    asin     TEXT PRIMARY KEY,
    title    TEXT NOT NULL,
    added_by TEXT,
    added_at TEXT NOT NULL
);

-- A book one person may read, its sample included.
CREATE TABLE IF NOT EXISTS kd_approvals (
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    asin        TEXT NOT NULL REFERENCES kd_books(asin) ON DELETE CASCADE,
    approved_by TEXT,
    approved_at TEXT NOT NULL,
    PRIMARY KEY (user_id, asin)
);

-- What Amazon answered about an ID (titles.py): found, unknown or failed.
-- A cache: it can be emptied at any time.
CREATE TABLE IF NOT EXISTS kd_lookups (
    asin         TEXT PRIMARY KEY,
    title        TEXT NOT NULL,
    binding      TEXT NOT NULL,
    outcome      TEXT NOT NULL,
    looked_up_at TEXT NOT NULL
);

# Twitch tables

The `tw_*` tables and settings of the Twitch integration: what each holds, who writes and reads it, whether a backup carries it, and how long it is kept. Read it before adding a table, a column or a setting, or before writing SQL against one. The column-by-column comments are in `schema.sql` itself; this doc doesn't repeat every column.

**Source:** `integrations/twitch/schema.sql` (every table), `migrate.py` (columns added later), `backup.py` (what a backup carries), `config.py` (settings), `live.py` `LivePoll.prune()` and `broadcasts.py` `BroadcastList.prune()` (retention)

**Related:** [What the integration does](features.md) · [Application setup](setup.md) · [Database schema](../../../docs/database/schema.md) (the shared tables, conventions and backup format) · [Integration folders](../../../docs/architecture/integration-folders.md)

## At a glance

- **In the shared database**, created by the folder's `schema.sql`, which `common/db.py` runs after its own `SCHEMA` on every start (`CREATE TABLE IF NOT EXISTS`, so a new table reaches an existing database on its own). An install without the folder has none of these tables.
- **23 tables, all `tw_`.** Shaped like YouTube's `yt_*` so the shared curated layer works over both (`common/curated_tables.py`, `common/curated_scope.py`, `dashboard/services/curated_requests.py`).
- **Channels are keyed by Twitch's numeric user id** (`channel_id`, TEXT), never the login, so a renamed channel keeps its approvals. A stream is Twitch's stream id, new for each broadcast.
- **Conventions are the shared ones:** TEXT UTC timestamps from `db.now_iso()`, INTEGER 0/1 booleans, JSON arrays as TEXT (`labels`), foreign keys enforced with `ON DELETE CASCADE` from `users`, `groups`, `devices` and `tw_channels`.
- **Backups** carry what a parent decided (10 tables, 8 settings); everything else is listed in `backup.py` with the reason it is left out. `tests/test_backup.py` fails on a table or setting that is in neither list, and `test_twitch_folder.py` pins the table list.
- **Retention:** logs, answered requests and stream exceptions go after 30 days, the summary's flags after 30 days, search items after 30 days. What a parent decided is never pruned, except a past broadcast's approval a week after Twitch stopped answering for the broadcast.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add a table | `schema.sql` | `backup.py` (`TABLES`, or `EXCLUDED_TABLES` with a reason; `tests/test_backup.py` checks); `TABLES` in `tests/test_twitch_folder.py`; this doc |
| Add a column to an existing table | The table in `schema.sql` **and** a new `Migration` appended to `migrate.py`'s `MIGRATIONS` (guarded by a `PRAGMA table_info` check: a fresh database runs it too) | A migration test (fresh database, existing database keeps its rows, runs twice); this doc |
| Add a setting | A `*_SETTING` constant in `config.py` (a `Bounded` for a number) | `backup.py` `SETTINGS` or `EXCLUDED_SETTINGS`; [Settings](#settings) |
| Change how long something is kept | `live.py` `HISTORY_DAYS`, `_HISTORY`, `FLAG_DAYS`; `search.py` `ITEM_DAYS`; `broadcasts.py` `GONE_DAYS` | `test_twitch_live.py` and the broadcast prune tests; this doc |
| Back up a table that is left out (or the reverse) | `backup.py` | `backup.py`'s reason; `tests/test_backup.py` |

## Tables

| Table | What it holds | Written by | Backed up | Kept |
|---|---|---|---|---|
| `tw_channels` | An approved channel: login, display name, picture, `everyone`. A row exists only while it is approved for someone | `admin.py` (approve, remove, block), `live.py` (daily name refresh) | Yes | Until removed |
| `tw_channel_users`, `_groups`, `_devices` | Who a channel is approved for (the shared scoping, `decision.SCOPE`) | `admin.py` | Yes | With the channel |
| `tw_live` | The live poll's last answer per approved channel: live, stream id, title, category, labels, `checked_at` | `live.py` | No: the poll looks again | With the channel |
| `tw_labels` | Twitch's content classification labels and names | `live.py` (daily) | No: re-read daily | Replaced on each read |
| `tw_user_labels` | The labels each person may watch; no row = refused | `admin.py` | Yes | Until changed |
| `tw_label_exceptions` | Standing exception: person, channel, one label per row | `admin.py` | Yes | Until removed |
| `tw_stream_exceptions` | One-stream exception from an answered request: person or device, stream id, the labels and category it lifts | `admin.py` | No: each ends with its stream | 30 days |
| `tw_blocked` | Household block list: `kind` `channel` or `category`, Twitch's id, a title | `admin.py` through `config.BLOCKED` | Yes | Until unblocked |
| `tw_requests` | Kids' requests, `kind` `channel`, `stream` or `broadcast`, with what was shown copied from OptiGate's own state, the channel's `login` for the parent's twitch.tv link, and `batch_id`, shared by past broadcasts asked for together (both added by `migrate.py`) | `kids.py`, `search.py`, `admin.py` (answers) | Yes | Waiting: until answered. Answered: 30 days after |
| `tw_stream_flags` | Each approved channel's stream that carried a refused label or a blocked category: the summary and alert | `live.py` | No | 30 days after last seen |
| `tw_stream_categories` | Every category each approved channel's live stream was seen in by the poll, first and last seen: what a past broadcast played | `live.py` | No: rebuilt by the poll | 60 days after last seen |
| `tw_alerts` | When the alert was last raised per channel | `live.py` | No | Small; overwritten |
| `tw_watch_events` | What the Watch page played (`play`, `pause`, `end`, `progress`, `unapproved`), with the stream and category | `kids.py` | No | 30 days |
| `tw_assets` | OptiGate's copy of Twitch's embed script (one row) | `player_script.py` | No: fetched again | Replaced daily; never served older than 24 hours |
| `tw_api_calls` | Every call to Twitch: method, purpose, outcome | `helix.py` (`CALLS`) | No | 30 days |
| `tw_searches` | Kids' searches: person, device, text, result count | `search.py` | No | 30 days |
| `tw_search_items` | Channels search showed, so a channel request copies name and picture from here | `search.py` | No | 30 days after last shown |
| `tw_broadcasts` | Each approved channel's past broadcasts (`type` always `archive`): its newest page from Twitch, plus older ones while approved. Not stored while its stream is still live. `gone_since` when Twitch stopped answering for it; `description`, the streamer's (step 7, added by `migrate.py`) | `broadcasts.py` (daily) | No: read again | Off the page and not approved: at the next read. Gone: a week after |
| `tw_broadcast_approvals` | A parent's approval of one past broadcast, for whoever the channel is approved for. No reference to `tw_broadcasts`, so a restored backup's approvals stand until the read finds them; `missing_since` when Twitch stopped answering | `admin.py` (step 2 of internal #332), `broadcasts.py` | Yes | Until removed, or a week after `missing_since` |
| `tw_broadcast_wont_play` | Who the Watch page reported a past broadcast wouldn't start for: the person, or the device without one | `wont_play.py` | No: found again | With the broadcast, the person or the device, or when a parent approves it again |
| `tw_broadcast_reads` | When each channel's past broadcasts were last read | `broadcasts.py` | No | With the channel |
| `tw_people` | A person's search settings: on or off, daily cap (NULL = No cap), extra searches for one day. No row = the defaults (off, 10) | `admin.py` | Yes | With the person |

Readers: `decision.py` reads the approval, live, label, exception and block tables for every decision; `admin.py` reads them all for the admin page; `kids.py` and `search.py` read what the Watch page shows. The proxy reads only through `decision.py`.

### Columns added later

`migrate.py`'s `MIGRATIONS`, numbered migrations (`common/schema_migrations.py`) that `common/db.py` runs after `schema.sql`, each once and in its own transaction. Migration 1 is every change from before the numbering, so each of its checks is idempotent; a new change is a new `Migration` appended after it.

| Table | Column or change | Added in |
|---|---|---|
| `tw_watch_events` | `stream_id`, `category_id`, `category_name` | B8a |
| `tw_watch_events` | `video_id` (the past broadcast played) | internal #332 step 4 |
| `tw_requests` | `kind` gains `broadcast` (the table is rebuilt, since a `CHECK` can't be widened in place) | internal #332 step 5 |
| `tw_broadcasts` | `description` (the streamer's own) | internal #332 step 7 |
| `tw_requests` | `login` (after B11), `batch_id` | internal #332 step 8 |
| `tw_broadcasts` | `wont_play_at` removed: the mark is per person, in `tw_broadcast_wont_play` (migration 2; old marks are dropped) | internal #823 |

### Enumerations

| Column | Values |
|---|---|
| `tw_blocked.kind` | `channel`, `category` |
| `tw_requests.kind` | `channel` (target is the channel id), `stream` (target is the stream id), `broadcast` (target is the video id) |
| `tw_requests.status` | `pending`, `approved`, `declined` |
| `tw_watch_events.event` | `play`, `pause`, `end`, `progress`, `unapproved` |
| `tw_api_calls.purpose` | `setup`, `poll`, `refresh`, `approval`, `search` |

## Settings

In the shared `settings` table (`config.py`):

| Key | Default | Backed up | Notes |
|---|---|---|---|
| `twitch_enabled` | off | Yes | The household switch; people are rows of `integration_people` (`integration = 'twitch'`) |
| `tw_client_id` | none | Yes, encrypted | Pasted on the admin page only |
| `tw_client_secret` | none | Yes, encrypted | Stored through `common/stored_secrets.py`; never read with `db.get_setting()`, never returned |
| `tw_poll_seconds` | 60 | Yes | 30 to 600 |
| `tw_state_max_age_seconds` | 300 | Yes | 120 to 1800; older live state is "unknown" and refused |
| `tw_alert_streams` | 3 | Yes | 0 to 50; 0 turns the alert off |
| `tw_alert_days` | 7 | Yes | 1 to 30 |
| `tw_category_skips` | `[]` | Yes | The categories unticked under "Categories that block Twitch", as a JSON list of category ids; a damaged value unticks nothing |
| `tw_app_token` | none | No | The app access token, encrypted and bound to the Client ID it was issued for |
| `tw_rate_limit` | none | No | Twitch's per-minute bucket as its last answer reported it |
| `tw_credentials_check` | none | No | How Twitch took the last request, and a fingerprint of the Client ID and secret it was sent with (`common/credential_check.py`) |

A number outside its range, or not a number, reads as its default (`Bounded.read()`), so a damaged setting never stops the poll.

## Access-log reasons

Twitch's rows in the shared `access_log` (`report.py`): `tw_channel_approved`, `tw_stream_exception` and `tw_broadcast_approved` (allowed); `tw_broadcast_not_approved` and `tw_broadcast_gone` (a past broadcast refused: not approved, or no longer on Twitch); `tw_not_approved`, `tw_blocked_by_parent`, `tw_state_unknown`, `tw_not_live`, `tw_category_blocked`, `tw_label_refused`, `tw_bad_referer`, `tw_blocked_shape` (refused by the proxy); `tw_unapproved_play` (the Watch page closed a player showing another channel); `tw_search` (a kid's search, path `/search?term=...`). The channel id and name are in `series_id` and `series_name`, with the refused labels or blocked category after the name.

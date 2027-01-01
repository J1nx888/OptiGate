# Discord tables

The `dc_*` tables and settings of the Discord integration: what each holds, who writes it, whether a backup carries it, and how long it is kept. Read it before adding a table, a column or a setting, or before writing SQL against one. The column comments are in `schema.sql` itself.

**Source:** `integrations/discord/schema.sql` (every table), `backup.py` (what a backup carries), `config.py` (settings and fixed numbers)

**Related:** [What the integration does](features.md) · [Application setup](setup.md) · [Database schema](../../../docs/database/schema.md) (the shared tables, conventions and backup format) · [Integration folders](../../../docs/architecture/integration-folders.md)

## At a glance

- **In the shared database**, created by the folder's `schema.sql`, which `common/db.py` runs after its own schema on every start (`CREATE TABLE IF NOT EXISTS`). An install without the folder has none of these tables.
- **7 tables, all `dc_`.** Servers are keyed by Discord's numeric id (TEXT), so a renamed server keeps its approvals.
- **Shared conventions:** TEXT UTC timestamps (`YYYY-MM-DDTHH:MM:SSZ`), INTEGER 0/1 booleans, foreign keys with `ON DELETE CASCADE` from `users` and `devices`.
- **Backups** carry what a parent decided: 2 tables and 4 settings. A kid's ask is the Report's, on its `access_log` row, not a `dc_` table. The rest is listed in `backup.py`'s `EXCLUDED_TABLES` with the reason. `tests/test_backup.py` fails on a table in neither list; `test_discord_folder.py` pins the table list.
- **A child's account token never leaves the box**: not in a backup, a log or an API answer.

## Tables

| Table | What it holds | Written by | Backed up | Kept |
|---|---|---|---|---|
| `dc_servers` | Every server OptiGate has named: id, name (`''` when known only by its id), icon, age-restricted mark, first seen, refreshed | `lookup.py` (`ServerStore`: invite lookups, guild previews), `accounts.py` (a connected account's list), `admin.py` | Yes | Not pruned |
| `dc_approvals` | (person, server): who may join or preview it, when approved | `admin.py`, `report_approve.py` | Yes | Until removed; with the person |
| `dc_invites` | The lookup cache: invite code → server, or unknown; its expiry and `keep_until` | `lookup.py` (`InviteCache`) | No: short-lived invite codes | Until the invite expires, at most 1 day; unknown codes 10 minutes |
| `dc_lookups` | One row per invite lookup the box made, for its own cap (30 in 10 minutes) | `lookup.py` (`LookupCap`) | No | 10 minutes |
| `dc_accounts` | Per person: the connected Discord account's id and username, the **encrypted** refresh token (`stored_secrets.protect` under `dc_refresh_token`), connected and checked times, "reconnect needed" | `accounts.py` | No: the child connects again | Until disconnected; with the person |
| `dc_memberships` | Per person: each server the account was seen in, first and last seen, `gone_since` once it was left | `accounts.py` (connect, the daily check) | No: read again daily | Until disconnected or the account changes |
| `dc_connect_states` | A connect on its way through Discord's consent screen: the state's SHA-256, person, device, when | `accounts.py` (`ConnectStates`) | No | Used once; 10 minutes |

## Settings

| Setting | Holds | Stored | Backed up |
|---|---|---|---|
| `discord_enabled` | The household switch | Plain | Yes |
| `dc_client_id` | The application's Client ID | Plain in the database; encrypted in a backup (half of one credential) | Yes, in `secrets.enc` |
| `dc_client_secret` | The application's Client Secret | **Encrypted** (`common/stored_secrets.py`) | Yes, in `secrets.enc` |
| `dc_bot_token` | The application's bot token, only for naming a server by its id | **Encrypted** | Yes, in `secrets.enc` |

Who Discord is on for is the shared `integration_people` table (`integration = 'discord'`), switched with `integration_switch`.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add a table | `schema.sql` | `backup.py` (`TABLES`, or `EXCLUDED_TABLES` with a reason); `TABLES` in `tests/test_discord_folder.py`; this doc |
| Add a column to a released table | `schema.sql` **and** a `migrate.py` with a `Migration` (the folder has none yet; see Twitch's) | A migration test; this doc |
| Add a setting | `config.py` | `backup.py` `SETTINGS` (and `ENCRYPTED_SETTINGS` / `SECRET_SETTINGS` for a secret); [Settings](#settings) |

# Amazon Kindle tables

The `kd_*` tables and the setting of the Amazon Kindle integration. Read it before adding a table, a column or a setting, or before writing SQL against one.

**Source:** `integrations/kindle/schema.sql`, `backup.py` (what a backup carries), `config.py`

**Related:** [What the integration does](features.md) · [Setup](setup.md) · [Database schema](../../../docs/database/schema.md) (the shared tables, conventions and backup format) · [Integration folders](../../../docs/architecture/integration-folders.md)

## At a glance

- **In the shared database**, created by the folder's `schema.sql` on every start (`CREATE TABLE IF NOT EXISTS`). An install without the folder has none of them.
- **3 tables**, keyed by Amazon's ten-character ID of one edition (`asin`, TEXT).
- **Nothing in them is secret.** A title is a parent's, or Amazon's answer about the ID.
- `kd_approvals` is read for every decision, so it isn't in `db.GENERATION_TABLES`.

## Tables

| Table | What it holds | Written by | Backed up | Kept |
|---|---|---|---|---|
| `kd_books` | A book a parent named: its title (`''` for none), who added it, when | `admin.py` (`Bookshelf`) | Yes | Not pruned; kept when the approval is removed, for a later request |
| `kd_approvals` | (person, book): who may read it and its sample, who approved it, when | `admin.py` (also for `report_approve.py`) | Yes | Until removed; with the person |
| `kd_lookups` | What Amazon answered about an ID: title, edition, `found`, `unknown` or `failed`, when | `titles.py` (`LookupStore`) | No: asked again when needed | A year |

A kid's ask is the Report's, on its `access_log` row. "New" and what a child removed from their list are shared (`IntegrationNews`, `IntegrationAudience`).

## Settings

| Setting | Holds | Backed up |
|---|---|---|
| `kindle_enabled` | The household switch | Yes |

Who it is on for is the shared `integration_people` table (`integration = 'kindle'`), switched with `integration_switch`.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add a table | `schema.sql` | `backup.py` (`TABLES`, or `EXCLUDED_TABLES` with a reason); `tests/test_kindle_folder.py`; this doc |
| Add a column to a released table | `schema.sql` **and** a `migrate.py` with a `Migration` (see Twitch's) | A migration test; this doc |
| Add a setting | `config.py` | `backup.py` `SETTINGS`; this doc |

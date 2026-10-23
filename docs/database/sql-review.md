# OptiGate SQL and database review

> A point-in-time review, kept as the reference for internal #166. Line numbers refer to the reviewed commit, not to today's code; the links open today's files.

| | |
|---|---|
| Date | 2026-10-04 |
| Code reviewed | branch `docs-by-scope` at `346f18d` (line numbers below refer to this commit) |
| Scope | The schema in `common/db.py` and every SQLite caller: the Squid helpers, `common/`, `controller/`, `dashboard/` (classic pages, JSON API, services, Watch page, background threads) and `phase3/nftables-manager/internal/dbsource/` |
| Method | Read-only. Nothing was executed against the project: no tests, no app, no SQL, no `EXPLAIN QUERY PLAN`, no timings. Query plans are reasoned from the schema and SQLite's default planner behaviour (the project never runs `ANALYZE`, so production has no planner statistics either). Figures marked *est.* are estimates. |

Severity labels: **High** = can delay real user traffic or lose data; **Medium** = measurable CPU, lock or latency cost on a regular cadence; **Low** = rare, small, or structural only.

## Contents

1. [Executive summary](#1-executive-summary)
2. [How the database is used today](#2-how-the-database-is-used-today)
3. [Write-lock contention: the proxy waits](#3-write-lock-contention-the-proxy-waits)
4. [Read cost: policy is re-derived per request and per cycle](#4-read-cost-policy-is-re-derived-per-request-and-per-cycle)
5. [Index review](#5-index-review)
6. [Schema structure review](#6-schema-structure-review)
7. [Code structure review: where the SQL lives](#7-code-structure-review-where-the-sql-lives)
8. [Correctness issues found in passing](#8-correctness-issues-found-in-passing)
9. [Recommendations and roadmap](#9-recommendations-and-roadmap)
10. [What is already done well](#10-what-is-already-done-well)
- [Appendix A: loop cadences](#appendix-a-loop-cadences)
- [Appendix B: table growth and retention](#appendix-b-table-growth-and-retention)
- [Appendix C: `init_db()` call sites](#appendix-c-init_db-call-sites)
- [Appendix D: current named indexes](#appendix-d-current-named-indexes)

---

## 1. Executive summary

The table design is mostly sound: normalized, consistently keyed, foreign keys enforced, conventions documented in [docs/database/schema.md](../../docs/database/schema.md). The performance risk comes from **how the single database file is used**. The "monolithic" feel comes from **how the SQL is organized** more than from the tables themselves.

### Three root causes

1. **One file, one write lock, four very different workloads.** SQLite allows one writer per database file. That one lock is shared by:
   - latency-critical per-request writes (the Squid helpers insert into `access_log` *before* answering Squid);
   - bulk rewrites (up to ~950K `category_domains` rows per list sync; hourly retention deletes that walk hundreds of thousands of rows);
   - a steady stream of small machine writes (neighbour sightings, health stamps, counters);
   - admin edits.

   With `busy_timeout=5000`, any long holder delays a real user connection by up to 5 s, after which the log row is dropped. Several holders run for seconds, and some of them are triggered by dashboard **GET** requests.
2. **Policy is re-derived from raw tables on every decision and every sync cycle.** There is no compiled representation of the configuration.
   - Every TLS connection reaching Squid scans the whole `domains` table with a Python regex per row, in up to three separate helper processes.
   - Every bumped HTTP request issues ~6–15 statements.
   - The controller rebuilds AdGuard rules from roughly 10,000 point queries every 30 s (*est.*, 30-device household).
   - Lookups that filter `category_domains` (~950K rows) by an unindexed column walk almost the whole table, and run on the Watch page and in the controller every cycle.
3. **The SQL has no owner.**
   - 806 `execute` call sites are spread across 57 files.
   - The same queries are copied across controller modules and between the classic dashboard and the services layer, and one copy has already drifted.
   - There are 21 near-identical grant tables, each with its own helper functions.
   - The `settings` table holds both configuration and machine scratch state.
   - Migrations re-run every check on every start, under the write lock.

### Highest-value changes (details in §9)

| # | Change | Effort | Payoff |
|---|---|---|---|
| 1 | `PRAGMA synchronous=NORMAL` (+ `journal_size_limit`) in `get_conn()` | trivial | removes an fsync from every commit made while holding the lock |
| 2 | Five indexes (§5.2) + periodic `PRAGMA optimize` | small | removes near-full scans of the two largest tables from hot paths |
| 3 | `init_db_once()` at three background call sites | trivial | removes three ~1M-row scans under the write lock per start |
| 4 | No writes on GET (Report title back-fill, YouTube reconcile) | small | stops browsing the dashboard from taking full-scan write locks |
| 5 | Answer Squid first; batch log writes on a writer thread | medium | takes the proxy off the write lock entirely |
| 6 | Diff-apply category list syncs; chunk retention deletes | medium | turns the longest lock holds (seconds to tens of seconds, *est.*) into short ones |
| 7 | A compiled policy snapshot keyed by a config generation counter | medium–large | ~2 statements per request; the controller's N+1 loops disappear; keeps "an edit applies on the next connection" |
| 8 | Numbered migrations (`PRAGMA user_version`) | medium | an up-to-date database takes no write lock at start |
| 9 | Split the file by workload; data-access classes; `runtime_state`; grant consolidation | large | structural fix for contention and for the "monolith" |

### Correctness issues found in passing (§8)

- `system_events.log_event()` commits its caller's open transaction. That breaks `record_binding()`'s lock on the "device moved" and "new device" paths.
- A backup restore silently deletes the kids' YouTube favourites, watch history, "removed" choices and requests.
- The Report sends YouTube video ids to the Crunchyroll API on every render: up to 12 sequential calls with a 5 s timeout each, and misses are never cached.

---

## 2. How the database is used today

### 2.1 Storage and connections

- One file, `/config/optigate.db`, in WAL mode. It is opened directly by `proxy`, `dashboard`, `controller` and `nftables-manager`.
- 64 tables and 23 named indexes, all defined in one `SCHEMA` string ([common/db.py:21](../../common/db.py#L21)).
- `get_conn()` ([common/db.py:1190](../../common/db.py#L1190)) sets:
  - `timeout=5.0`
  - `isolation_level=None` (autocommit)
  - `PRAGMA journal_mode=WAL`
  - `PRAGMA busy_timeout=5000`
  - `PRAGMA foreign_keys=ON`
  - `sqlite3.Row` row factory
- **Not set anywhere** in the repository (Python, Go, shell scripts, compose):
  - `synchronous`: SQLite's default, `FULL`, applies, so every commit fsyncs the WAL.
  - `wal_autocheckpoint`: default 1000 pages.
  - `journal_size_limit`.
  - `cache_size`: default ~2 MB per connection.
  - `mmap_size` and `temp_store`.

  Nothing runs `ANALYZE`, `PRAGMA optimize`, `VACUUM` or an explicit `wal_checkpoint`.
- Two Python behaviours under `isolation_level=None` matter for several findings:
  - Every statement outside an explicit `BEGIN` is its own transaction, **including each row of an `executemany()`**.
  - `Connection.commit()` is a no-op when no transaction is open. When one *is* open, it commits it, whoever opened it (§8.1).

### 2.2 Who writes, and how often

| Process | Writer | Cadence | What it writes | Transaction shape |
|---|---|---|---|---|
| proxy | `log_access()` from `sni_helper` / `authz_helper` | every logged decision | dedupe `SELECT` + ≤1 `INSERT` into `access_log` | one autocommit per row, **before** the reply to Squid |
| proxy | `series_resolve` | Crunchyroll cache misses | `series_cache` upsert, `settings` error key | autocommit |
| proxy | `resolve_device()` self-heal | orphaned binding (rare) | `devices`, `device_bindings` | `BEGIN IMMEDIATE` |
| controller | main reconcile loop | 5 s | policy JSON + health in `interception_runtime` | 3 autocommits, unconditional |
| controller | discovery | 30 s | `device_bindings` | one `BEGIN IMMEDIATE` per neighbour |
| controller | rtnetlink listener | every RTM_NEWNEIGH event | `device_bindings` | one `BEGIN IMMEDIATE` per event |
| controller | adguard_discovery | 60 s | `device_bindings.last_seen_at` | autocommit per IP |
| controller | adguard_sync | 30 s | rewrite marker in `settings`, events | autocommit |
| controller | sni_router_sync | 30 s | 2 counters in `settings`, health | autocommits |
| controller | arp_stall_detector | 10 s | prune `arp_stall_incidents` | autocommit |
| controller | category_fetch | start + 24 h | full rewrite of each changed list in `category_domains` | one `BEGIN IMMEDIATE` per list |
| controller | yt_sync | prune every 300 s; sync on the admin-set interval | 7 DELETEs; catalogue upserts | autocommit per statement / per row |
| dashboard | adguard_report_sync | 15 s cycle; prune hourly | `access_log` rows from AdGuard's query log; retention DELETEs | autocommit per row / per DELETE |
| dashboard | request handlers | admin actions, and some GETs (§3.2.4, §3.2.5) | config tables; `access_log` back-fill; `yt_unwatched` | mostly `db.transaction()` |
| nftables-manager | Go | 5 s health; 60 s pinning | `interception_runtime`, `dns_unpinned` (≤16,384 rows), `settings` | one transaction per write |

Interval sources are in [Appendix A](#appendix-a-loop-cadences).

### 2.3 Per-request cost on the proxy

Squid evaluates the `ssl_bump` step-2 rules in order ([proxy/squid.conf.template:309-349](../../proxy/squid.conf.template#L309)). Each `external_acl_type` is a separate pool of helper processes, declared with `ttl=0 negative_ttl=0` and no `concurrency` ([proxy/squid.conf.template:202-238](../../proxy/squid.conf.template#L202)), so nothing is cached between decisions and each helper handles one request at a time.

| Decision | Helpers consulted | Full `domains` scans | Statements (*est.*) | Writes |
|---|---|---|---|---|
| TLS to a `trusted` domain | trusted | 1 | 1 | 0 |
| TLS to a `bump` domain | trusted, bump | 2 | 2 | 0 |
| TLS to a `splice` domain | trusted, bump, splice (+ block_page if denied) | 3 | 7–11 | 1 log row |
| Bumped HTTP request, generic domain | authz | 1 | 6–12 | 1 log row |
| Crunchyroll watch / playback | authz | 1 | 10–20 (cache, show, title and log per object id) | 1+ log rows, cache upserts |
| YouTube embed page | authz | 1 | 12–15 (stage, origins, six in `decide_video()`) | 1 log row; on a cache miss, a Data API call + upserts |

A "full `domains` scan" is `SELECT * FROM domains ORDER BY id` followed by one Python regex test per row until the first match ([common/matching.py:352-372](../../common/matching.py#L352)). Each test installs and removes a SIGALRM handler and interval timer ([common/matching.py:328-349](../../common/matching.py#L328)), which costs four system calls per row. For a domain with no row, the whole table is tested.

**Mitigating context:** sni-router forwards to Squid only bump-enabled devices' connections to *configured* bump/splice domains ([docs/server/sni-router.md](../../docs/server/sni-router.md)), so unconfigured traffic never reaches these helpers. The load is bounded by the deliberately small set of bump devices. Those are, however, exactly the devices whose streaming (Crunchyroll, YouTube embeds) issues many requests.

---

## 3. Write-lock contention: the proxy waits

### 3.1 Logging sits on the decision path — **High**

`log_access()` is called inside the helper's handler, and `squid_helper.run()` writes the reply only after the handler returns ([common/squid_helper.py:66-71](../../common/squid_helper.py#L66)). The function's own docstring says so: "the Squid helpers log before answering" ([common/logging_util.py:33-41](../../common/logging_util.py#L33)). Each row is a dedupe `SELECT` plus an `INSERT`, committed as its own transaction.

Consequences:

- **Waiting on the lock.** If any other connection holds the write lock, the `INSERT` waits up to `busy_timeout` (5 s). The verdict is safe (internal #64 drops the row on `OperationalError`), but the user's connection is not answered until the wait ends.
- **Helper pool exhaustion.** Helpers process one request at a time. A blocked helper is unavailable to Squid, and with `children-max=10` per SNI check and `20` for authz, a few seconds of lock hold can exhaust the pool for every bump device.
- **fsync under the lock.** With `synchronous=FULL`, every log row's commit fsyncs the WAL while holding the lock.
- **Checkpoints on the decision path.** The automatic checkpoint (every 1000 WAL pages) runs synchronously inside whichever connection's commit crosses the threshold. Sometimes that is a Squid helper in the middle of a request.

The fix is in §9 Phase 1: answer first, then hand the row to a batching writer thread.

### 3.2 Long lock holders

#### 3.2.1 Category list sync — the longest hold — **High**

- **Where:** [common/category_fetch.py:298-314](../../common/category_fetch.py#L298).

  ```sql
  BEGIN IMMEDIATE;
  DELETE FROM category_domains WHERE category_id = ? AND source = 'subscription';
  INSERT OR IGNORE INTO category_domains (category_id, pattern, source, created_at)
      VALUES (?, ?, 'subscription', ?);          -- executemany: up to ~953K rows
  UPDATE categories SET last_synced_at = ?, last_subscription_hash = ? WHERE id = ?;
  COMMIT;
  ```

- **When:** at controller start, then every 24 h ([controller/main.py:990](../../controller/main.py#L990)), plus the dashboard's Sync now and add-with-URL actions. It runs only for a list whose *parsed* content changed; the hash skip is at [common/category_fetch.py:281-284](../../common/category_fetch.py#L281).
- **Why it's long:**
  - Every row of the list is removed from and re-inserted into three b-trees: the table, `UNIQUE(category_id, pattern)` and `idx_category_domains_pattern`. *Est.* seconds on SSD, tens of seconds on SD card or HDD.
  - The transaction outgrows the default ~2 MB page cache and spills into the WAL. The WAL grows by hundreds of MB (*est.*) and stays that size, because `journal_size_limit` isn't set.
- **Fix:** apply the difference (§9 Phase 2).
  - Parse the list into a temp table, and compute "rows to delete" and "patterns to insert" without the write lock (temp tables live in the connection's temp database).
  - Apply them in transactions of ~5,000 rows, writing the new hash last, so an interrupted sync resumes on the next run.
  - Upstream lists usually change by a small fraction, so most syncs become one short transaction.

#### 3.2.2 Every `init_db()` scans `category_domains` under `BEGIN IMMEDIATE` — **Medium**

- **What happens:** `_migrate()` opens `BEGIN IMMEDIATE` ([common/db.py:1269](../../common/db.py#L1269)) and ends by calling `escape_legacy_dot_patterns()`, which runs:

  ```sql
  SELECT id, pattern FROM category_domains WHERE source = 'manual'
  ```

  ([common/db.py:1666-1671](../../common/db.py#L1666)). `source` isn't indexed, so this is a full scan of ~1M rows while holding the write lock.
- **How often:** seven `init_db()` calls per full stack restart ([Appendix C](#appendix-c-init_db-call-sites)). Three of them run in background threads of processes that have already run it, and could call `init_db_once()` today:
  - [common/category_fetch.py:352](../../common/category_fetch.py#L352)
  - [dashboard/adguard_report_sync.py:525](../../dashboard/adguard_report_sync.py#L525)
  - [common/category_catalog_sync.py:288](../../common/category_catalog_sync.py#L288)
- **Context:** this is the "database is locked on every start" problem that `init_db_once()` was introduced to fix ([common/db.py:1219-1238](../../common/db.py#L1219)). The fix has only been applied in part.
- **Fix:** use `init_db_once()` at those three sites, add the partial index in §5.2, and move to numbered migrations (§6.7).

#### 3.2.3 Hourly `access_log` retention — **High**

- **Where:** [dashboard/adguard_report_sync.py:461](../../dashboard/adguard_report_sync.py#L461) and [:472](../../dashboard/adguard_report_sync.py#L472):

  ```sql
  DELETE FROM access_log WHERE reason = 'dns_tier_allowed' AND ts < :thirty_days_ago;
  DELETE FROM access_log WHERE reason = 'dns_native_filter_deny' AND ts < :thirty_days_ago
                         AND approval_requested_at IS NULL;
  ```

- **When:** hourly ([dashboard/adguard_report_sync.py:541-549](../../dashboard/adguard_report_sync.py#L541)), and on the first cycle after every dashboard start, because `last_pruned = 0.0` ([:520](../../dashboard/adguard_report_sync.py#L520)).
- **Why it's long:**
  - No index contains `reason`. Each statement walks every row older than 30 days, through `idx_access_log_ts` or the table, with a table seek per row to test `reason`. That is the whole 30-to-365-day band of retained rows, twice an hour, however few rows actually qualify.
  - A `DELETE` holds the write lock from its first step.
  - Nothing is chunked, so the first prune after downtime deletes the whole backlog in one statement.
- **Fine as they are:** the 365-day pass (a small range at the old end) and the `network_events` pass (indexed).
- **Fix:** index `access_log(reason, ts)`, or move the sampled DNS rows into their own table (§6.5). Delete in chunks via `rowid IN (SELECT rowid … LIMIT 5000)`.

#### 3.2.4 The Report page writes to `access_log` while rendering — **High**

- **Where:** `resolve_series_names()` at [dashboard/services/report.py:269-276](../../dashboard/services/report.py#L269). Both the classic Report ([dashboard/dashboard.py:6269](../../dashboard/dashboard.py#L6269)) and the API ([dashboard/services/report.py:373](../../dashboard/services/report.py#L373)) call it.

  ```sql
  UPDATE access_log SET series_name = ?
  WHERE series_id = ? AND (series_name IS NULL OR series_name = '');
  ```

- **Why it's long:**
  - `series_id` is only the fourth column of `idx_access_log_dedupe`, so each `UPDATE` scans all of `access_log` (up to 365 days) while holding the write lock.
  - There is one `UPDATE` per title found. Each autocommits on its own; the trailing `conn.commit()` is a no-op.
- **When:**
  - Whenever displayed rows carry a `series_id` with no name. That keeps happening, because the proxy logs unapproved Crunchyroll shows without a title: `_series_name()` only knows titles of approved shows ([proxy/authz_helper.py:88-102](../../proxy/authz_helper.py#L88)).
  - The SPA Report polls every 30 s ([spa/src/api/endpoints/report.ts:110](../../spa/src/api/endpoints/report.ts#L110)).
- **External calls on the same path:** up to 12 sequential `cr_api.series_title()` calls with a 5 s timeout each ([dashboard/services/report.py:258-266](../../dashboard/services/report.py#L258); `SERIES_TITLE_LOOKUP_CAP = 12`, `cr_api.DEFAULT_TIMEOUT = 5.0`). Misses are never cached, and YouTube ids are included (§8.3).
- **Fix:** never write log rows on a read.
  - Keep titles in a small lookup table, `(kind, id) → title, fetched_at, failed_at`, filled off the request path, with negative results cached.
  - The Report `LEFT JOIN`s it; the proxy's `_series_name()` can read the same table.

#### 3.2.5 The YouTube admin page (a GET) takes the write lock around full `yt_videos` scans — **Medium**

- **Call chain:** `GET /api/v1/integrations/youtube` → `youtube.view()` ([dashboard/services/youtube.py:213](../../dashboard/services/youtube.py#L213)) → `youtube_audience.unwatched()` ([dashboard/services/youtube_audience.py:172](../../dashboard/services/youtube_audience.py#L172)) → `reconcile()` → `with db.transaction(conn): _reconcile(conn)` ([:126](../../dashboard/services/youtube_audience.py#L126)).
- **Inside the lock:**
  - `_approved()` runs `SELECT video_id FROM yt_videos WHERE everyone = 1 OR video_id IN (…)` ([:93-98](../../dashboard/services/youtube_audience.py#L93)).
  - For every switched-on user, and every device of theirs, `yt_policy.approved_ids()` runs. Its first `UNION` branch is `SELECT video_id FROM yt_videos WHERE everyone = 1` ([common/yt_policy.py:217-229](../../common/yt_policy.py#L217)).
  - `everyone` isn't indexed, and since internal #158 `yt_videos` holds whole back catalogues (up to `yt_channel_video_limit`, default 5,000 per kind per channel), with descriptions stored inline.
- **When:**
  - Every load of the admin YouTube page. The SPA also refetches on window focus ([spa/src/api/queryClient.ts:12](../../spa/src/api/queryClient.ts#L12)).
  - A kid's "remove from my page" and "put back" ([:65](../../dashboard/services/youtube_audience.py#L65), [:82](../../dashboard/services/youtube_audience.py#L82)).
  - Only while the integration is on.
- **Fix:**
  - Compute both sets outside the transaction, and open a transaction only to apply the (usually empty) diff to `yt_unwatched`. Alternatively, move the reconciliation into the controller's `yt_sync` loop.
  - Add `idx_yt_videos_everyone` (§5.2).
  - Compute `approved_ids` once per distinct (user, group, device) identity, not once per device.

#### 3.2.6 `yt_sync.prune()` every five minutes — **Medium**

- **Where:** [controller/yt_sync.py:198-219](../../controller/yt_sync.py#L198). It is called on every 300 s tick, *before* the "is a sync due" check ([:334](../../controller/yt_sync.py#L334)).
- **What it does:** seven autocommit DELETEs. The last one:

  ```sql
  DELETE FROM yt_videos WHERE everyone = 0 AND last_synced_at < ?
    AND channel_id NOT IN (SELECT channel_id FROM yt_channels)
    AND video_id NOT IN (<directly approved videos>);
  ```

  - This statement has no usable index, so it scans all of `yt_videos` with the lock held, every 5 minutes.
  - The `yt_searches` and `yt_api_calls` DELETEs filter on `ts`, which neither table indexes. Both are small today.
- **Fix:**
  - Run the prune hourly or daily.
  - Index `yt_videos(last_synced_at)`.
  - Prune `yt_api_calls` and `yt_searches` by `quota_day`, which is indexed.

#### 3.2.7 Rare but very long — **Low** (frequency) / **High** (duration)

- **Backup restore** is one `BEGIN IMMEDIATE` ([common/backup.py:431](../../common/backup.py#L431)). Inside it:
  - `DELETE FROM` each of the six root tables ([:452-453](../../common/backup.py#L452)), which cascades to every `category_domains` row (~1M), every grant, and the kids' YouTube state (§8.2).
  - `UPDATE yt_videos SET everyone = 0, approved_at = NULL` on every row ([:464](../../common/backup.py#L464)).
  - The re-inserts, then the repair functions.

  *Est.* seconds to tens of seconds. Afterwards, each subscription category's next sync rewrites its whole list.
- **Deleting a category** cascades its ~950K rows in one statement.
- **Changing a subscription URL** deletes the old source's rows in one autocommit statement and updates the category in a second one ([dashboard/services/categories.py:458-460](../../dashboard/services/categories.py#L458)).
- **Fix:** treat the restore as a maintenance operation (warn in the UI). Where semantics allow, delete large re-fetchable child sets in chunks before the main transaction. §6.1 removes `category_domains` from the shared lock entirely.

### 3.3 The steady drizzle of small writes — **Medium** (cumulative)

Each of these is cheap on its own. Together they keep the lock busy, and every commit fsyncs (§3.4).

| Writer | Cadence | Notes | Fix |
|---|---|---|---|
| `identity.record_binding()` ([common/identity.py:132](../../common/identity.py#L132)) | per neighbour per 30 s snapshot ([controller/discovery.py:110](../../controller/discovery.py#L110)), and per RTM_NEWNEIGH event ([controller/rtnetlink_listener.py:192](../../controller/rtnetlink_listener.py#L192)) | one `BEGIN IMMEDIATE` + fsync per sighting; in steady state it only refreshes `last_seen_at` ([common/identity.py:163-171](../../common/identity.py#L163)); ~3–4 transactions/s for ~40 devices (*est.*) | one transaction per snapshot; skip refreshing a `last_seen_at` under ~60 s old (active_scan treats 300 s as stale); debounce rtnetlink per (MAC, IP) |
| `write_desired_policy()` ([controller/policy_state.py:143-153](../../controller/policy_state.py#L143)) | 5 s | upserts the same JSON every cycle | write only when the JSON changed (keep the last value in memory) |
| `report_healthy()` → `_safe_write()` ([controller/health.py:39-43](../../controller/health.py#L39)) | 5 s | two autocommits: status upsert, then `last_reported_at` | one statement or one transaction |
| `sni_router_sync` counters ([controller/sni_router_sync.py:373-375](../../controller/sni_router_sync.py#L373)) | 30 s | two `set_setting()` calls | write on change; move to `runtime_state` (§6.3) |
| `sync_optigate_rewrite()` ([common/optigate_rewrite.py:111](../../common/optigate_rewrite.py#L111)) | each AdGuard sync | rewrites the marker even when it is already correct | write only when it changed |
| `arp_stall_detector.prune()` ([controller/arp_stall_detector.py:206](../../controller/arp_stall_detector.py#L206), [:253](../../controller/arp_stall_detector.py#L253)) | 10 s | takes the write lock to delete nothing most of the time | hourly |
| `yt_sync` catalogue writes ([controller/yt_sync.py:56](../../controller/yt_sync.py#L56), [:191](../../controller/yt_sync.py#L191); [common/yt_api.py:319](../../common/yt_api.py#L319)) | per sync | `executemany` under autocommit = one transaction per row; each API call is logged with its own `INSERT` | one transaction per page of 50 videos |
| `adguard_report_sync` | 15 s | up to 1,000 query-log entries per cycle (5 pages × 200); each logged entry is a dedupe `SELECT` + autocommit `INSERT` | buffer the rows and insert them in one transaction at the end of the cycle |
| nftables-manager pinning ([pinning.go:78-87](../../phase3/nftables-manager/internal/dbsource/pinning.go#L78)) | 60 s | deletes and re-inserts all of `dns_unpinned` (≤16,384 rows, [pinned.go:52](../../phase3/nftables-manager/internal/nft/pinned.go#L52)), because `observed_at` and `expires_in_s` change every minute | store an absolute expiry; upsert changed rows, delete vanished ones |
| nftables-manager health | 5 s | one upsert; the dashboard's staleness threshold is 30 s | 10–15 s is enough |
| `system_events.log_event()` ([common/system_events.py:68-108](../../common/system_events.py#L68)) | per event | `INSERT`, then `DELETE … WHERE id NOT IN (SELECT id … ORDER BY id DESC LIMIT 5000)` on every insert | prune hourly; see §8.1 for its `commit()` |

### 3.4 Durability and checkpoint settings — **Medium**

- **`PRAGMA synchronous=NORMAL`** is the standard setting for WAL databases.
  - Commits stop fsyncing; the WAL is synced at checkpoints.
  - A power cut can lose the most recent commits, but cannot corrupt the database.
  - For an appliance whose writes are mostly logs, health stamps and admin edits, that trade is normally right.
  - It is a per-connection setting, so it can be applied selectively if wanted: NORMAL for helpers, controller and background threads, FULL for admin edits.
- **Keep auto-checkpoints off the decision path.** Once logging moves to a writer thread (§9 Phase 1), checkpoints triggered by log commits happen on that thread. Until then, `PRAGMA wal_autocheckpoint=0` on helper connections, plus a periodic `PRAGMA wal_checkpoint(PASSIVE)` from a background loop, does the same job.
- **`PRAGMA journal_size_limit`** (e.g. 64 MB) truncates the WAL after a checkpoint. Without it, the file stays at its high-water mark after a big list sync.
- **Watch for checkpoint starvation.** A checkpoint can only reset the WAL when no reader is using it. With up to 60 helper processes plus the dashboard and controller reading continuously, it is worth watching the `-wal` file size on the production box.

---

## 4. Read cost: policy is re-derived per request and per cycle

### 4.1 The proxy recomputes everything for each decision — **Medium**

The design decision is explicit: "Every `external_acl_type` is `ttl=0 negative_ttl=0`; nothing caches a verdict … the price is a fresh SQLite read per decision in long-lived helper processes" ([docs/architecture/design-decisions.md:91-92](../../docs/architecture/design-decisions.md#L91)). The guarantee, that an edit applies on the next connection, is worth keeping. Paying that price is not necessary to keep it: §9 Phase 3 keeps the guarantee with a generation counter.

What each decision recomputes today (§2.3):

- **`find_domain()`** reads every `domains` row and tests the regexes in id order ([common/matching.py:352-372](../../common/matching.py#L352)). `domains` grows with every report approval, since each one creates a `splice` row.
- **`device_domain_reason()`** makes up to three round trips ([common/matching.py:415-442](../../common/matching.py#L415)). The single-statement form already exists in [`yt_policy.approved_for()`](../../common/yt_policy.py#L200).
- **`ip_in_configured_lan()`** re-reads and re-parses the `local_network` setting on every request ([common/matching.py:751-776](../../common/matching.py#L751)).
- **`path_allowed()`** re-reads the domain's path rules and tests them one by one ([common/matching.py:375-383](../../common/matching.py#L375)), after a separate "has any rules" query.

### 4.2 Off the main thread, each regex test is a subprocess round trip — **Medium**

- **Mechanism:** `_search_with_timeout()` can only use SIGALRM on the main thread. Everywhere else it calls `_search_in_subprocess()` ([common/matching.py:278-285](../../common/matching.py#L278)). That sends one JSON request to a single worker process and waits for the answer, serialized by one process-wide lock ([common/matching.py:258-272](../../common/matching.py#L258)).
- **Effect:** in the dashboard and the controller, every per-row test inside `find_domain()` is a pipe round trip. All waitress request threads and background threads queue behind the same lock.
- **Callers on threads:**
  - The Watch page, on every API call: `resolve_viewer()` → `yt_block.block_reason()` → `find_domain()` for two hosts ([dashboard/services/youtube_watch.py:83](../../dashboard/services/youtube_watch.py#L83), [common/yt_block.py:94-98](../../common/yt_block.py#L94)).
  - `block_page_server`.
  - `adguard_report_sync._is_managed_hard_deny()` ([dashboard/adguard_report_sync.py:280-294](../../dashboard/adguard_report_sync.py#L280)).
  - The controller's `build_youtube_stage_rules()`.
- **Fix:** match each pattern kind with the cheapest safe method.
  - Patterns produced by `wildcard_to_pattern()` (literal labels plus `[a-z0-9_-]*` label wildcards, recognisable with `pattern_to_wildcard()`) cannot backtrack catastrophically on a ≤253-character hostname, so they can be matched in-process.
  - Literal patterns need no regex at all; a suffix comparison is enough.
  - Only raw-regex rows need the guard, and the guard can take the whole candidate list in one round trip.

### 4.3 The category lookup's slow path walks the whole table — **High**

`find_categories_for_hostname()` ([common/matching.py:588-685](../../common/matching.py#L588)) has two paths:

- **Fast path:** an indexed exact-suffix lookup.
- **Slow path,** for every category the fast path didn't match ([common/matching.py:653-671](../../common/matching.py#L653)):

  ```sql
  SELECT category_id, pattern FROM category_domains
  WHERE category_id IN (<every unmatched category>)
    AND source = 'manual'
    AND pattern GLOB '*[*+?(|[]*';
  ```

**Why it walks the whole table:**

- The leading `*` prevents any index use for the `GLOB`, and `source` isn't indexed.
- So SQLite walks the `(category_id, pattern)` index for every unmatched category. For a typical host that is all of them: ~950K entries.
- The `GLOB` is evaluated on the index entries before any row is fetched, so the cost is CPU rather than I/O: roughly 0.1–0.5 s per call (*est.*).
- The code comment and `test_find_categories_for_hostname_slow_path_never_scans_subscription_rows` describe the *result* correctly, but not the work done.

**Callers and how often:**

- **Watch page:** every API call, for two hosts (`yt_block.block_reason()`). The player reports progress every 30 s while a video plays ([common/db.py:1077-1079](../../common/db.py#L1077)).
- **Controller:** `build_youtube_stage_rules()` calls it per switched-on device per 30 s cycle, for two hosts each ([controller/adguard_sync.py:1146-1157](../../controller/adguard_sync.py#L1146)). The membership answer doesn't depend on the device, so it can be computed once per cycle.
- **DNS-log import:** `adguard_report_sync._is_managed_hard_deny()` runs it for each hard-denied query-log entry, *before* the dedupe check. `block_page_server` runs it for each port-80 hit.
- **Admin pages:** the Categories page's lookup tool.
- **Related:** `yt_block._allowlisted()` re-reads the whole `adguard_allowlist` table for each match ([common/yt_block.py:35-43](../../common/yt_block.py#L35)).

**Fix:** the partial index on manual rows (§5.2). The query already contains the literal `source = 'manual'`, so SQLite can use it.

### 4.4 `adguard_sync` rebuilds every rule from point queries every 30 s — **Medium**

What each cycle does:

- **Counts:** a `COUNT(*)` over each category's rows, twice per cycle ([controller/adguard_sync.py:974-977](../../controller/adguard_sync.py#L974), [:1350-1353](../../controller/adguard_sync.py#L1350)). That is ~2M index entries counted every 30 s, just to compare against 5,000.
- **Category rules**, per category × eligible device ([controller/adguard_sync.py:987-1006](../../controller/adguard_sync.py#L987)):
  - `category_applies_to_device()`: up to 3 queries.
  - For each gating schedule, `schedule_is_active_for_device()` and then `schedule_applies_to_device()`.
  - The time/override check runs *before* the cheap "does it apply" check.
- **Domain and allowlist rules:**
  - Per domain × device: `device_domain_reason()` (≤3 queries). The ECH rules repeat it, and so does `sni_router_sync`'s ECH check.
  - Per allowlist entry × device: `device_allowlist_reason()`.
- **Native-block exceptions:** `_native_block_allow_rules()` ([controller/adguard_sync.py:1233-1257](../../controller/adguard_sync.py#L1233)) runs `SELECT DISTINCT lower(domain) FROM access_log WHERE reason = 'dns_native_filter_deny' AND ts >= ?`. With no index on `reason`, that visits every `access_log` row from the last 30 days, routine DNS rows included. It then tests each host against every in-scope category pattern.
- **Every 5 s in the main loop:** the same pattern repeats per active binding via `is_full_lockout_active()` ([controller/policy_state.py:109](../../controller/policy_state.py#L109)).

Order of magnitude: about 10,000 point queries per cycle (*est.*) for a household with 30 devices, 60 scoped splice domains, 40 allowlist entries and 6 scoped categories with 2 gating schedules each. All of it is rebuilt even when nothing changed.

**Fix:** use the same snapshot as the proxy (§9 Phase 3).
- Load the assignments once per cycle as sets.
- Evaluate each schedule's active state once per cycle.
- Store `categories.domain_count` at sync time.
- Add the `(reason, ts)` index.

### 4.5 Watch page — **Medium**

- **Per request:** `resolve_viewer()` runs on every API call, at roughly 15–30 statements (*est.*), including the costs in §4.2 and §4.3.
- **Feeds:**
  - `_visible_videos()` calls `approved_ids("video")`, a full `yt_videos` scan for `everyone = 1`, and `catalog()` calls it several times.
  - The feed query ends `ORDER BY published_at IS NULL, published_at DESC LIMIT ? OFFSET ?` ([dashboard/services/youtube_watch.py:252](../../dashboard/services/youtube_watch.py#L252), [:304](../../dashboard/services/youtube_watch.py#L304)). `idx_yt_videos_channel(channel_id, published_at DESC)` can locate the rows, but the `IS NULL` sort key and the multi-channel filter mean every candidate video is fetched and sorted for each page.
  - Channel pages paginate with `OFFSET`.
- **Fix:**
  - Use the snapshot for approvals.
  - Add a partial index for `everyone = 1`.
  - Make `published_at` sortable without the `IS NULL` key (a non-null sentinel, or a dedicated sort column).
  - Use keyset pagination (`published_at < :last_seen`) instead of `OFFSET`.

### 4.6 Report page queries — **Medium**

- **The shared filter:** every Report query uses one `where()` ([dashboard/services/report.py:161-186](../../dashboard/services/report.py#L161)):
  - always `ts >= ?`;
  - by default, `reason IS NOT 'dns_tier_allowed' AND reason IS NOT 'dns_native_filter_deny'`;
  - plus one of `username = ?`, `device_id IN (SELECT id FROM devices WHERE group_id = ?)`, `device_id = ?` or `allowed = ?`.
- **Default view, device filter and group filter:**
  - Only `idx_access_log_ts` applies. So the stat strip, top domains, the per-day chart and the activity table each read every row in the window, including the routine DNS rows they then discard.
  - The activity table orders by `access_log.id DESC LIMIT 200` ([:295-299](../../dashboard/services/report.py#L295)), which the `ts` index can't supply. SQLite will either walk the table backwards by rowid until it has 200 matches (slow when matches are sparse, e.g. a quiet device) or read the whole window and sort.
- **User filter:** with no statistics, the planner probably picks `idx_access_log_dedupe` (leading `username`) and walks that user's entire retained history for each query.
- **Cost:** all of this repeats every 30 s while the SPA Report is open.
- **Fix:** add a `(device_id, ts)` index; separate the sampled DNS rows (§6.5); give the planner statistics (§5.3).

**The Approve flow** has its own slow query. `covering_category_parents()` ([dashboard/services/report.py:419-440](../../dashboard/services/report.py#L419)) compares `replace(cd.pattern, '\', '') = ?`. The function call defeats `idx_category_domains_pattern`, so each parent label of the host is a full pass over `category_domains`, plus a correlated `COUNT(*)` per category. Normalise patterns at write time (or store an indexed normalised column), and use `categories.domain_count`.

### 4.7 Category and YouTube admin pages count large tables on every view — **Medium/Low**

- **Categories list:** one `COUNT(*)` per category ([dashboard/services/categories.py:35-39](../../dashboard/services/categories.py#L35); the API uses the correlated `_DOMAIN_COUNT_SQL` at [:21](../../dashboard/services/categories.py#L21)). That is ~950K index entries per page view.
- **Classic category detail:** counts twice ([dashboard/dashboard.py:4254](../../dashboard/dashboard.py#L4254), [:4275](../../dashboard/dashboard.py#L4275)), pages with `OFFSET`, and a search adds a `LIKE '%q%'` scan.
- **YouTube admin:**
  - A per-channel `COUNT(*)` with `embeddable` / `is_short` filters that the channel index doesn't cover ([dashboard/services/youtube.py:171-182](../../dashboard/services/youtube.py#L171)).
  - The video list is `WHERE everyone = 1 OR video_id IN (…)` ([:192](../../dashboard/services/youtube.py#L192)).
- **Fix:** store `categories.domain_count`, and per-channel video counts, at sync time.

### 4.8 Smaller N+1 patterns — **Low** (small tables)

- **Users list:** two `COUNT`s per user ([dashboard/services/users.py:58-59](../../dashboard/services/users.py#L58)).
- **Schedules:** two queries per schedule. The user page computes schedule coverage for everyone, then filters to one person.
- **Domains page with a target filter:** one query per domain. Allowlist scope labels cost three queries per entry.
- **Devices page:**
  - Reads all of `device_bindings` into Python ([dashboard/services/devices.py:117](../../dashboard/services/devices.py#L117)).
  - Runs four correlated `device_bindings` subqueries per device row where one would do ([:138](../../dashboard/services/devices.py#L138)).
- **CSV import:** autocommits each row.

---

## 5. Index review

### 5.1 What exists

The 23 named indexes are listed in [Appendix D](#appendix-d-current-named-indexes). They cover the obvious keys well, but four of the access paths that matter most at volume have no supporting index:
- `category_domains` manual rows;
- `access_log` by `reason` and by `device_id`;
- `yt_videos` by `everyone` and by `last_synced_at`.

### 5.2 Missing indexes

```sql
-- §3.2.2, §4.3: the category lookup's slow path (Watch page, controller, DNS-log import),
-- escape_legacy_dot_patterns() in every init_db(), and the backup's manual-row export.
CREATE INDEX IF NOT EXISTS idx_category_domains_manual
    ON category_domains(category_id, pattern) WHERE source = 'manual';

-- §3.2.3, §4.4: the 30-day retention DELETEs and adguard_sync's native-block scan.
CREATE INDEX IF NOT EXISTS idx_access_log_reason_ts ON access_log(reason, ts);

-- §4.6: the Report's device and group filters (nothing indexes device_id today).
CREATE INDEX IF NOT EXISTS idx_access_log_device_ts ON access_log(device_id, ts);

-- §3.2.5, §4.5: approved_ids(), the reconcile and the Watch feeds.
CREATE INDEX IF NOT EXISTS idx_yt_videos_everyone ON yt_videos(video_id) WHERE everyone = 1;

-- §3.2.6: the prune.
CREATE INDEX IF NOT EXISTS idx_yt_videos_synced ON yt_videos(last_synced_at);
```

Notes:

- **Partial indexes and literals.** SQLite uses a partial index only when the query's `WHERE` provably implies the index's `WHERE` at prepare time. Every query listed above uses literals (`source = 'manual'`, `everyone = 1`). Keep them literal; a bound parameter (`source = ?`) would make the partial index unusable.
- **The extra `access_log` indexes cost write time.** `idx_access_log_reason_ts` and `idx_access_log_device_ts` each add a b-tree update to every log insert; `access_log` maintains three b-trees today. That is acceptable once logging is batched (§9 Phase 1). The alternative to the `reason` index is §6.5.
- **Building them takes time once.** Building the `access_log` indexes on a large existing table can take seconds, under the write lock. Do it once in a numbered migration (§6.7), not on every start.

### 5.3 Planner statistics

No `sqlite_stat1` exists, so whenever several indexes could serve a query (the Report's user filter, for example), the planner guesses. Recommended:

- Once, after the index migration, during a quiet period: `PRAGMA analysis_limit=400; ANALYZE;`. The analysis limit (SQLite ≥ 3.32) keeps it fast and approximate.
- Then `PRAGMA optimize` hourly, for example from the retention loop.

### 5.4 Foreign-key child columns without a leading index — **Low**

When a parent row is deleted, SQLite searches each child table by its FK column. Without an index that leads with that column, each search is a full scan of the child table, once per deleted parent. Examples:

- `category_users/_groups/_devices` and `schedule_users/_groups/_devices` lead with the category or schedule id, so deleting a user, group or device scans them.
- `yt_channel_users/_devices` and `yt_video_users/_devices` lead with the channel or video id.
- These have no index on their FK columns: `yt_requests.user_id/device_id`, `schedule_overrides.user_id/group_id/device_id`, `binding_move_checks.device_id`, `spoof_quarantine.device_id`, `arp_stall_incidents.device_id`.
- Deleting a domain scans `*_domains` by `domain_id`.

All of these tables are small today; the cost shows only in bulk deletes and restore. Fix opportunistically, or by consolidation (§6.2).

---

## 6. Schema structure review

### 6.1 One file for four workloads — **structural**

SQLite's unit of write concurrency is the file. Splitting by write pattern lets each workload hold its own lock:

| File | Tables | Write pattern | Notes |
|---|---|---|---|
| `optigate.db` (config + runtime) | people, groups, devices; domains and grants; categories (metadata) and assignments; schedules; allowlists; YouTube approvals and per-person state; settings; sessions; bindings; interception state | admin edits + small machine writes | the only file backups need; the Go reader stays here |
| `optigate-lists.db` | `category_domains` | bulk rewrite, daily | re-fetchable except manual rows; loses the `ON DELETE CASCADE` from `categories` (delete in code, or keep manual rows in the main file) |
| `optigate-logs.db` | `access_log`, `system_events`, `yt_watch_events`, `yt_searches`, `yt_api_calls`, `network_events`, `arp_stall_incidents` | append + retention | `access_log` and the `yt_*` history tables already use soft references by design; `network_events` and `arp_stall_incidents` would trade `ON DELETE SET NULL` for soft references |
| optional `optigate-cache.db` | `yt_videos` catalogue, `yt_search_items`, `yt_search_cache`, `yt_assets`, `series_cache` | bulk sync | derived data |

- **Mechanics:** open the main file and `ATTACH` the others where a query needs both. For example, the Report joins `devices` for labels:

  ```sql
  ATTACH DATABASE '/config/optigate-logs.db' AS logs;
  SELECT … FROM logs.access_log a LEFT JOIN main.devices d ON d.id = a.device_id …;
  ```

- **Caveat:** in WAL mode, a transaction that writes to several attached files is atomic per file, not across files. Nothing on the hot path needs cross-file atomicity. The restore does, and can be ordered so that a failure leaves only re-fetchable data behind.
- **Payoff:**
  - List syncs and retention can no longer stall the proxy or admin edits.
  - Backups can become a file copy (`VACUUM INTO`).
  - If machine state also moves out of the main file, `PRAGMA data_version` on it becomes a free change detector for the policy snapshot.

### 6.2 Twenty-one grant tables — **structural**

**Inventory:**

- 21 grant tables: user / group / device × {`domains`, `adguard_allowlist`, `allowlist_groups`, `categories`, `schedules`, `yt_channels`, `yt_videos`}.
- Plus `schedule_overrides` (three nullable target columns) and `yt_requests` (`user_id` / `device_id`).
- Each resource has its own trio of helpers, in `common/matching.py` (`user_has_domain`, `group_has_domain`, `device_has_domain`, and the same for allowlists, categories and schedules) or in `yt_policy.SCOPE_TABLES`.

**Option A — keep the tables:**
- Make every check one statement, using the `EXISTS` chain that [`yt_policy.approved_for()`](../../common/yt_policy.py#L200) already uses.
- Use one parameterised reader per check, plus a `UNION ALL` view per resource for listing pages.

**Option B — consolidate onto subjects:**

```sql
CREATE TABLE subjects (
    id        INTEGER PRIMARY KEY,
    user_id   INTEGER UNIQUE REFERENCES users(id)   ON DELETE CASCADE,
    group_id  INTEGER UNIQUE REFERENCES groups(id)  ON DELETE CASCADE,
    device_id INTEGER UNIQUE REFERENCES devices(id) ON DELETE CASCADE,
    CHECK ((user_id IS NOT NULL) + (group_id IS NOT NULL) + (device_id IS NOT NULL) = 1)
);

CREATE TABLE domain_grants (
    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    domain_id  INTEGER NOT NULL REFERENCES domains(id)  ON DELETE CASCADE,
    PRIMARY KEY (subject_id, domain_id)
) WITHOUT ROWID;
CREATE INDEX idx_domain_grants_domain ON domain_grants(domain_id);
```

- `AFTER INSERT` triggers on `users`, `groups` and `devices` create the subject rows.
- A device check becomes `WHERE domain_id = ? AND subject_id IN (:device, :its_user, :its_group)`, and the reason string comes from which subject matched.
- The 21 tables become 7 (plus `subjects`), and the per-table helpers become one class.
- It needs parent-table rebuilds, which §6.7 shows how to do safely.

### 6.3 `settings` is both configuration and scratch space — **structural**

About two dozen machine-written keys share the table with admin configuration ([docs/database/schema.md, "State keys"](../../docs/database/schema.md)):
- HAProxy counters, written every 30 s;
- the `dns_pinning_status` JSON, written every minute;
- the query-log watermark;
- migration markers and seeded-item lists;
- quota flags and sync timestamps.

Split them into `settings` (admin configuration, backed up) and `runtime_state` (machine-written, never backed up). Benefits:

- Backup classification becomes structural: there are no longer `SETTINGS_ALLOWLIST` and `EXCLUDED_SETTINGS` lists to keep in sync.
- A change trigger on `settings` (for the policy snapshot, §9 Phase 3) no longer fires on counter updates.
- The settings read on the hot path stay on a table that rarely changes.

### 6.4 `interception_runtime` — **Low** (structural)

One singleton row holds two kinds of data:
- the desired-policy JSON;
- health for three components, each as a column group: `mode` / `last_healthy_at` / `fail_reason` / `last_reported_at`, then the `nft_*` columns, then the `sni_router_*` columns.

Each new component adds four columns and a migration, and three processes write the same row.

A cleaner shape is two tables:
- `component_health(component TEXT PRIMARY KEY, mode, last_healthy_at, fail_reason, last_reported_at)`;
- `desired_policy(singleton, generation, json)`, written only when the policy changes.

This is mostly a structure point. SQLite overwrites a same-size row in place and skips unchanged pages, so the 5 s health stamps don't rewrite the JSON's pages. They do still take the lock.

### 6.5 `access_log` mixes decisions with sampled DNS traffic — **Medium**

`dns_tier_allowed` (sampled successful lookups, stored as the last two labels) and `dns_native_filter_deny`:
- have their own retention (30 days, against 365 for everything else);
- are hidden by default;
- likely dominate the row count (*est.*).

Because they share the table:
- every default Report query filters them out with `reason IS NOT …`, which no index can serve;
- retention needs `reason` lookups (§3.2.3);
- the dedupe index is maintained for them too.

**Proposal:** move them to a `dns_log` table with the same columns.
- Retention becomes a plain `ts` range on its own index.
- The Report's default queries only see decision rows.
- `access_log`'s indexes shrink.
- The Report `UNION ALL`s the two tables only when "show routine" or "show native blocks" is on. Approving a `dns_native_filter_deny` row keeps working, since `approval_requested_at` moves with the row.

Separately, `series_name` is denormalised and back-filled by `UPDATE` (§3.2.4). A title lookup table removes both those writes and the external calls from the read path.

### 6.6 `category_domains` storage — **Low**

The ~950K rows are stored as a rowid table, plus `UNIQUE(category_id, pattern)`, plus `idx_category_domains_pattern`. So each pattern is stored three times, alongside a per-row `created_at` and `source` string.

- A `WITHOUT ROWID` table with `PRIMARY KEY (category_id, pattern)` drops one copy.
- Subscription rows don't need `created_at`; `categories.last_synced_at` says the same thing.
- Code that addresses rows by `id` (manual-domain delete, `escape_legacy_dot_patterns()`) would switch to `(category_id, pattern)`.
- Nothing references `category_domains`, so rebuilding it is safe even under today's rules.

This makes the file and every sync smaller. Diff-applying (§3.2.1) matters more, because that is what removes the lock hold.

### 6.7 Migrations: no versions, and an over-strict rebuild rule — **Medium**

**Today:**

- `init_db()` runs the whole `SCHEMA` script plus every check in `_migrate_locked()` on every start ([common/db.py:1241-1586](../../common/db.py#L1241)), in every process that calls it, under `BEGIN IMMEDIATE`.
  - The list only grows.
  - The one-time migrations need `settings` markers to avoid re-running.
  - The repairs re-run forever: dot escaping, `^/` anchoring, the `category_overrides` port and the authentication backfill.
- Rebuilding a **parent** table is documented as off-limits because `DROP TABLE` cascades. See schema.md "Table rebuilds", and the internal contributor notes: "Widening `domains.kind`'s CHECK means rebuilding `domains`, which cascade-deletes every grant."

**Proposal: numbered migrations.**

```python
@dataclass(frozen=True)
class Migration:
    number: int
    summary: str
    apply: Callable[[sqlite3.Connection], None]
    needs_foreign_keys_off: bool = False
```

- **Version tracking:** `PRAGMA user_version` holds the number of the last migration applied. Reading it takes no write lock, so an up-to-date database costs one PRAGMA per process at start.
- **Baseline:** migration 1 is today's `_migrate_locked()` body. It is idempotent, so running it once more on existing databases is harmless. New migrations are appended after it.
- **Applying:** each pending migration runs in its own `BEGIN IMMEDIATE`, re-reads `user_version` under the lock, and sets the new `user_version` in the same transaction. The header write is transactional.
- **Restore:** repairs that must also follow a backup restore stay callable from `restore_config()`, as they already are.

**Parent-table rebuilds are possible.** The cascade only happens because foreign keys stay on during the rebuild. SQLite's documented generalized procedure ([lang_altertable.html, "Making Other Kinds Of Table Schema Changes"](https://www.sqlite.org/lang_altertable.html#otheralter)) avoids it:

1. `PRAGMA foreign_keys=OFF`, *before* `BEGIN`. The pragma is a no-op inside a transaction, so this step can't run inside today's `_migrate()`.
2. `BEGIN`; `CREATE TABLE new_X (…)`; `INSERT INTO new_X SELECT … FROM X`.
3. `DROP TABLE X`. With foreign keys off, this does not cascade.
4. `ALTER TABLE new_X RENAME TO X`; recreate the indexes and triggers.
5. `PRAGMA foreign_key_check`; `COMMIT`; `PRAGMA foreign_keys=ON`.

**The order matters.** Since SQLite 3.26, renaming a table also rewrites the `REFERENCES` clauses in child tables. The rename-first pattern used by the `system_events` rebuild ([common/db.py:1448-1464](../../common/db.py#L1448)) is only safe because nothing references `system_events`. For a parent table, rename-first would point every child at the old copy.

This unblocks widening `domains.kind` and the grant consolidation in §6.2.

### 6.8 Vestigial schema — **Low**

According to the schema reference:

| Item | State |
|---|---|
| `devices.last_known_ip`, `devices.last_seen_at` | never written |
| `devices.youtube_stage` | never read |
| `schedules.is_mode` | never read |
| `device_bindings.confidence` | never read |
| `device_bindings.source = 'bettercap'` | never written |
| `category_overrides` | emptied at every start, but still read by `find_categories_for_hostname()` once per matched category, and by `adguard_sync._category_domain_patterns()` |

Dropping the columns (`ALTER TABLE … DROP COLUMN`), and dropping the table after porting old-backup rows during restore, removes those reads and the start-up port loop. It also makes the schema smaller.

---

## 7. Code structure review: where the SQL lives

### 7.1 Distribution

There are 806 `execute` / `executemany` / `executescript` call sites in 57 files, excluding tests:

| File | Calls |
|---|---|
| `common/db.py` | 108 |
| `dashboard/dashboard.py` | 95 |
| `dashboard/services/youtube.py` | 49 |
| `dashboard/services/youtube_watch.py` | 40 |
| `dashboard/services/domains.py` | 33 |
| `dashboard/services/schedules.py` | 32 |
| `dashboard/services/report.py` | 32 |
| `dashboard/services/devices.py` | 30 |
| `dashboard/services/categories.py` | 30 |
| `dashboard/services/users.py` | 25 |
| `common/identity.py` | 24 |
| `common/matching.py` | 20 |
| `dashboard/services/allowlist.py` | 19 |
| `controller/yt_sync.py` | 19 |
| `dashboard/services/youtube_audience.py` | 18 |
| `common/backup.py` | 18 |
| `controller/adguard_sync.py` | 17 |
| (40 more files) | … |

No layer owns a table: any module can, and does, read and write any table. Schema-wide rules are re-implemented at each call site:
- the `groups.ignored` / `bypass_login` OR rule;
- grant precedence;
- the Shorts rules.

### 7.2 Duplication

- **The device classification join** (`device_bindings` → `devices` → `LEFT JOIN groups`, with the OR rule that the `groups` schema comment says every caller must remember) exists in at least five places:
  - [controller/desired_state.py:52](../../controller/desired_state.py#L52)
  - [controller/policy_state.py:84](../../controller/policy_state.py#L84)
  - [controller/adguard_sync.py:476](../../controller/adguard_sync.py#L476)
  - [common/identity.py:326](../../common/identity.py#L326)
  - [controller/mdns_lookup.py:250](../../controller/mdns_lookup.py#L250)
- **Classic pages vs services:** about fifteen classic dashboard handlers carry their own copy of a query that the services layer already owns. For example, the devices page's `pending_sql` exists verbatim in [dashboard/dashboard.py:5119](../../dashboard/dashboard.py#L5119) and [dashboard/services/devices.py:190](../../dashboard/services/devices.py#L190).
- **One copy has already drifted.** On the user detail page, the "other approved shows" list is built two ways:

  | Version | Query | Result |
  |---|---|---|
  | Classic ([dashboard/dashboard.py:1720-1723](../../dashboard/dashboard.py#L1720)) | `WHERE user_id != ?` | also lists shows this person already has, if anyone else has them too |
  | API ([dashboard/services/users.py:272-276](../../dashboard/services/users.py#L272)) | `WHERE series_id NOT IN (SELECT series_id FROM user_shows WHERE user_id = ?)` | excludes the person's own shows |

- **Picker queries** are repeated in `dashboard.py`, and again in `webapi/meta.py`:
  - `SELECT * FROM users ORDER BY username`: 11 times
  - `SELECT * FROM groups ORDER BY name`: 11 times
  - the devices picker query: 9 times
- **Policy logic lives in three places:**
  - the proxy (`matching`);
  - the controller's rule builders (`adguard_sync`);
  - the Watch page (`yt_policy`, `yt_block`).

  Each has its own query loops. For example, the category-gating join appears in both [controller/adguard_sync.py:987](../../controller/adguard_sync.py#L987) and [common/yt_block.py:60-63](../../common/yt_block.py#L60).
- **Dead code:** `_write_transaction()` ([dashboard/dashboard.py:2731](../../dashboard/dashboard.py#L2731)) is never called. *(Update 2026-10-15: removed with the classic interface, SPA step 20c.)*

### 7.3 Connection management

- **Dashboard classic pages:** `get_db()` returns a new connection on every call ([dashboard/dashboard.py:156-161](../../dashboard/dashboard.py#L156)).
  - There are about 120 call sites and 8 `close()` calls in the file.
  - A page typically opens several connections (auth check, view, `render()`, timezone filter) and relies on garbage collection to close them.
  - Each new connection runs `mkdir`, connect and three PRAGMAs, and re-parses the schema on first use.
  - The JSON API (`g.api_conn`, [dashboard/webapi/context.py](../../dashboard/webapi/context.py)) and the Watch page (`g.watch_conn`) already use one connection per request, closed in teardown. `get_db()` should do the same.
  - *Update 2026-10-15: the classic pages were removed (SPA step 20c). `get_db()` is left with three callers in `dashboard.py` (bootstrap, the failed-login event, `/blocked`), so this item no longer applies.*
- **nftables-manager** opens a fresh `sql.DB` for every read and write: ~49 opens a minute across [sqlite.go:76](../../phase3/nftables-manager/internal/dbsource/sqlite.go#L76), [:148](../../phase3/nftables-manager/internal/dbsource/sqlite.go#L148), [:231](../../phase3/nftables-manager/internal/dbsource/sqlite.go#L231), [pinning.go:23](../../phase3/nftables-manager/internal/dbsource/pinning.go#L23) and [:66](../../phase3/nftables-manager/internal/dbsource/pinning.go#L66). Keep one long-lived handle per mode instead.
- **Go busy timeout (unverified).** The Go DSNs pass `_busy_timeout=5000` to `modernc.org/sqlite` v1.57.0 ([sqlite.go:69-76](../../phase3/nftables-manager/internal/dbsource/sqlite.go#L69)). The in-code comment says the driver accepts this key, but the driver documents `_pragma=busy_timeout(5000)` as the general form. A one-line test against the pinned version would settle it. If the key were ignored, Go writes would fail immediately on contention instead of waiting.

### 7.4 Target shape, aligned with the internal coding guidance

The project's coding guidance asks for:
- one role per class (reader, writer, model, policy, resolver);
- private data;
- collaborators passed through the constructor;
- no reimplementation of existing logic.

A data-access layer in `common/` fits that directly. `common/*.py` is copied into every image, so new modules need no Dockerfile change.

| Class | Role | Replaces |
|---|---|---|
| `PolicySnapshot` | model (immutable): domains (literal-suffix map + compiled regexes), path rules, grants as sets, LAN networks, YouTube approvals | per-request queries in `matching`, `sni_helper`, `authz_helper`, `yt_policy`, `yt_block`; per-pair loops in `adguard_sync` |
| `PolicySnapshotReader` | reader: builds a snapshot in one read transaction | — |
| `ConfigGeneration` | reader: the generation counter | — |
| `PolicyCache` | holds the current snapshot; rebuilds it when the generation changes | — |
| `DeviceDirectory` | reader: device rows with effective `ignored` / `bypass_login` | the five classification queries |
| `AccessLogWriter` | writer: queue, in-process dedupe, batched commits on its own thread | `logging_util.log_access()` on the decision path |
| `AccessLogQuery` | reader: Report filters and aggregates | the SQL in `services/report.py` |
| `CategoryListStore` | writer/reader: diff-applied syncs, stored counts | the `category_fetch` rewrite and the ad-hoc `COUNT(*)`s |
| `GrantStore` | writer: one parameterised implementation of grant writes | per-table grant code in the services |
| `SettingsStore`, `RuntimeState` | readers/writers for the two key-value tables | `get_setting` / `set_setting` everywhere |

**Migrate opportunistically:**
1. Start with `PolicySnapshot` and `AccessLogWriter`, which carry the performance wins.
2. Route the duplicated queries through `DeviceDirectory` and the services.
3. Retire the classic pages' private SQL as the SPA migration retires those pages. *(Done 2026-10-15, SPA step 20c.)*

---

## 8. Correctness issues found in passing

### 8.1 `system_events.log_event()` commits its caller's transaction — **High**

**The mechanism:**
- `log_event()` ends with `conn.commit()` ([common/system_events.py:108](../../common/system_events.py#L108)).
- Python's `Connection.commit()` commits any open transaction; `isolation_level=None` does not change that.
- `record_binding()` calls `log_event()` from inside its `BEGIN IMMEDIATE`, on the "device moved" path ([common/identity.py:248](../../common/identity.py#L248)) and the "new device" path ([common/identity.py:301](../../common/identity.py#L301)).

**The result:**
- The rest of that binding update runs in autocommit mode, outside the write lock. That reopens the race the transaction exists to prevent: two observers leaving two active bindings for one IP.
- A later failure can't roll back the half that already committed. The old binding is deactivated, but the new one is never written.
- The same `commit()` would end any other caller's transaction too.

**Fix:** remove the `commit()`. With `isolation_level=None`, the `INSERT` and the pruning `DELETE` already commit on their own when no transaction is open.

**Regression test:** a `record_binding()` move that raises after `log_event()` leaves the old binding active.

### 8.2 A backup restore deletes the kids' YouTube state — **Medium/High**

**The mechanism:**
- `restore_config()` deletes every row of the six root tables ([common/backup.py:452-453](../../common/backup.py#L452); `_ROOT_TABLES` at [:192](../../common/backup.py#L192)).
- `yt_favorites`, `yt_watch_progress`, `yt_user_removed` and `yt_requests` reference `users` / `devices` with `ON DELETE CASCADE`.
- Backups exclude those tables as install-local state ([common/backup.py:272-273](../../common/backup.py#L272): "kids' own favorite videos: live state, chosen on this install").
- They are not among the `kept_tables` that the restore saves and puts back ([:437-447](../../common/backup.py#L437)).

**The result:** a restore on the same install erases favourites, watch history and resume positions, "removed from my page" choices, and pending requests.

**Fix,** if that is not intended: save and re-attach those rows by username or MAC, the way `kept_tables` already does for older-format scope rows.

### 8.3 The Report calls the Crunchyroll API with YouTube video ids — **Medium**

- **What it collects:** `resolve_series_names()` collects every displayed row with a `series_id` and no name ([dashboard/services/report.py:243-247](../../dashboard/services/report.py#L243)).
- **Why YouTube ids get in:** YouTube rows store the video id in `series_id` and leave the name empty when the title is unknown.
- **The calls:** up to 12 sequential `cr_api.series_title()` calls with a 5 s timeout each, on every render ([:258-266](../../dashboard/services/report.py#L258)). Misses aren't cached, so the same ids are retried on every 30 s poll.
- **Fix:**
  - Only look up rows that are Crunchyroll rows, by domain or reason (not the `yt_*` reasons).
  - Cache negative results.
  - Move the lookups off the request path (§3.2.4).

### 8.4 Smaller

- **Subscription URL change isn't atomic.** It runs its `DELETE` and `UPDATE` as two separate autocommit statements ([dashboard/services/categories.py:458-460](../../dashboard/services/categories.py#L458)); the `conn.commit()` after them is a no-op.
- **YouTube history is only pruned by the controller.** `yt_watch_events`, `yt_searches`, `yt_api_calls` and `yt_search_items` are pruned only by `yt_sync` ([controller/main.py:555](../../controller/main.py#L555)), which runs only with the `interception` profile. Without that profile, the Watch page keeps inserting `yt_watch_events` and nothing prunes them.
- **`device_bindings` grows forever.** It keeps every inactive MAC/IP pairing; only off-LAN junk is purged, at controller start. With phones rotating private MACs it grows steadily, and the devices page reads it whole ([dashboard/services/devices.py:117](../../dashboard/services/devices.py#L117)).
- **The dedupe check isn't atomic across processes.** Two helpers can both insert the same key. The duplicates are harmless; it is noted only because a batched writer fixes it for free.

---

## 9. Recommendations and roadmap

Each phase can ship on its own. Tests follow the project's conventions: long descriptive test names, `tests/test_db_<topic>_migration.py` for schema changes, and docs updated in the same change.

### Phase 0 — quick wins (low risk, hours each)

| Change | Where | Test |
|---|---|---|
| `PRAGMA synchronous=NORMAL`, `PRAGMA journal_size_limit=67108864` | `db.get_conn()` | connection-settings test |
| `init_db_once()` in the three background threads | `category_fetch.py:352`, `adguard_report_sync.py:525`, `category_catalog_sync.py:288` | the `tests/test_db_init_once.py` pattern |
| The five indexes in §5.2; one approximate `ANALYZE`; hourly `PRAGMA optimize` | `SCHEMA` (or the first numbered migration); the retention loop | fresh-database and existing-database migration tests |
| `categories.domain_count`, maintained by sync and by manual add/delete; replace the `COUNT(*)`s | `adguard_sync.py:974`, `:1350`; `services/categories.py`; `services/report.py:436` | the count equals `COUNT(*)` after sync, add and delete |
| Remove `conn.commit()` from `log_event()` | `system_events.py:108` | the regression test in §8.1 |
| No writes on GET: a title lookup table instead of `UPDATE access_log`; the YouTube reconcile outside the transaction, writing only its diff | `services/report.py:269`; `services/youtube_audience.py:126` | rendering the Report performs no write; reconcile writes only changed rows |
| Write on change: policy JSON, health (one statement), rewrite marker, counters | `policy_state.py:143`; `controller/health.py:39`; `optigate_rewrite.py:111`; `sni_router_sync.py:373` | an unchanged cycle performs no write |
| Prune cadence: `yt_sync.prune()` and `arp_stall_detector.prune()` hourly | `yt_sync.py:334`; `arp_stall_detector.py:253` | — |
| Stop sending YouTube ids to the Crunchyroll API; cache misses | `services/report.py:243-266` | YouTube rows never reach `cr_api` |

### Phase 1 — take logging off the decision path

**Changes:**

- **Return a decision object.** Handlers return a `Decision`: the verdict plus zero or more log entries. `squid_helper.run()` writes the verdict, flushes, and only then submits the entries.
- **One `AccessLogWriter` per helper process:**
  - a bounded queue (e.g. 10,000 entries);
  - its own connection on its own thread, since connections are thread-affine;
  - commits a batch every ~250 ms or 200 rows, in one `BEGIN IMMEDIATE`, with the dedupe check inside the batch transaction;
  - drops the oldest entries when full, counting the drops for the Health page;
  - flushes on stdin EOF.
- **An in-process dedupe set.** Keys logged in the last 5 minutes are skipped before the dedupe `SELECT`. The database check remains the cross-process guard.
- **The guarantees:** internal #64's guarantee (a log failure never changes a verdict) stays, and a new one is added: a log write never delays a verdict.
- **The SIGALRM guard still works.** It still runs on the main thread; the writer thread touches only the database.

**Tests:**
- the verdict is written before any database write;
- a held write lock doesn't delay the reply;
- dedupe works within a batch;
- the drop counter counts.

```python
class AccessLogWriter:
    """Writer: queues access_log rows and commits them in batches on its
    own thread, so a held write lock never delays a Squid reply."""

    def __init__(self, connect: Callable[[], sqlite3.Connection], *, batch_seconds: float = 0.25,
                 batch_rows: int = 200, capacity: int = 10_000) -> None:
        ...

    def submit(self, entry: AccessLogEntry) -> None:
        """Never blocks; drops the oldest queued entry when full."""
        ...

    def close(self) -> None:
        """Flushes whatever is queued."""
        ...
```

### Phase 2 — shorten the long holds

- **Diff-applied category syncs** (sketch below), plus chunked retention deletes and chunked category deletes.
- **`record_binding()`:** one transaction per discovery snapshot; skip fresh `last_seen_at` refreshes; debounce rtnetlink events.
- **`adguard_report_sync`:** one insert transaction per cycle.
- **nftables-manager:** incremental `dns_unpinned` updates and one long-lived handle.

Category sync sketch:

```sql
-- 1. No write lock: temp tables live in this connection's temp database.
CREATE TEMP TABLE incoming (pattern TEXT PRIMARY KEY) WITHOUT ROWID;
-- executemany: INSERT OR IGNORE INTO temp.incoming (pattern) VALUES (?)

CREATE TEMP TABLE gone AS
    SELECT cd.rowid AS rid FROM category_domains cd
    WHERE cd.category_id = :cid AND cd.source = 'subscription'
      AND NOT EXISTS (SELECT 1 FROM temp.incoming i WHERE i.pattern = cd.pattern);

CREATE TEMP TABLE fresh AS
    SELECT i.pattern FROM temp.incoming i
    WHERE NOT EXISTS (SELECT 1 FROM category_domains cd
                      WHERE cd.category_id = :cid AND cd.pattern = i.pattern);

-- 2. Apply in chunks of ~5,000 rows (ordered by rid / pattern), each in its own short
--    BEGIN IMMEDIATE ... COMMIT, until both temp tables are drained.
DELETE FROM category_domains
WHERE rowid IN (SELECT rid FROM temp.gone WHERE rid > :last_rid ORDER BY rid LIMIT 5000);

INSERT OR IGNORE INTO category_domains (category_id, pattern, source, created_at)
SELECT :cid, pattern, 'subscription', :now FROM temp.fresh
WHERE pattern > :last_pattern ORDER BY pattern LIMIT 5000;

-- 3. Last, in its own transaction: the new last_synced_at and last_subscription_hash.
```

During a chunked sync the category is briefly a mix of the old and new lists. That is acceptable for a block list. Because the hash is written last, an interrupted sync resumes on the next run.

### Phase 3 — compiled policy snapshot

**The generation counter:**
- Add a `config_generation` singleton, bumped by `AFTER INSERT/UPDATE/DELETE` triggers on the small tables the snapshot reads:
  - `domains`, `domain_paths` and the domain grant tables;
  - `users`, `groups`, `devices`, `user_shows`;
  - `settings` (filtered to the snapshot's keys, or unfiltered after §6.3);
  - the YouTube approval tables and `yt_blocked`;
  - the allowlist and category assignment tables;
  - schedules, their windows and overrides (for the controller).
- **Never** on `category_domains`, the log tables, `device_bindings` or `yt_videos`. SQLite triggers fire once per row, so bulk writes would pay for them.

**Using the snapshot:**
- `PolicyCache.get()` reads the generation (one primary-key read) and rebuilds the snapshot only when it changed.
- Identity (`resolve_device()`) stays a per-request indexed query, because bindings change constantly.
- **Domain lookup:**
  - literal patterns go in a suffix dict;
  - wildcard patterns are compiled and matched in-process;
  - raw regexes go through the guard in one call;
  - first match = lowest id, which keeps today's `ORDER BY id` semantics.
- Use the same snapshot in `adguard_sync` (sets instead of per-pair queries; schedule activity computed once per cycle) and on the Watch page.

**Tests:**
- an edit is visible on the very next decision;
- verdicts are identical to today's functions over randomised configurations (a differential test);
- no rebuild happens across decisions when nothing was edited.

```sql
CREATE TABLE IF NOT EXISTS config_generation (
    singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
    generation   INTEGER NOT NULL
);
INSERT OR IGNORE INTO config_generation (singleton_id, generation) VALUES (1, 0);

CREATE TRIGGER IF NOT EXISTS domains_generation_insert AFTER INSERT ON domains
BEGIN UPDATE config_generation SET generation = generation + 1; END;
-- ... the same AFTER UPDATE and AFTER DELETE, for each snapshot table
```

### Phase 4 — numbered migrations

As in §6.7: `PRAGMA user_version`, today's `_migrate_locked()` as migration 1, and the documented rebuild procedure for parent tables.

### Phase 5 — structure

- `runtime_state` split (§6.3) and `component_health` (§6.4).
- Data-access classes (§7.4). Retire the duplicated classic-page SQL as the SPA migration retires pages, and make `get_db()` request-scoped.
- `dns_log` table (§6.5) and the title lookup table.
- File split (§6.1).
- Grant consolidation (§6.2).
- Vestigial schema cleanup (§6.8).

---

## 10. What is already done well

- **No transaction spans network I/O.** Downloads, AdGuard calls, YouTube and Crunchyroll lookups all happen before or after the write.
- **Category syncs skip unchanged lists by hash,** and download before taking the lock.
- **Logging can never change a verdict** (internal #64), and the dedupe lookup is fully indexed.
- **The pending-approval badge** uses a partial index that stays tiny however large `access_log` grows.
- **Check-then-write sequences take `BEGIN IMMEDIATE` up front:** `record_binding()`, `resolve_device()`'s self-heal, `_migrate()` and the restore.
- **`system_events` and `admin_sessions` stay small:** `system_events` suppresses repeated errors and is capped; `admin_sessions` expires itself and throttles its writes.
- **Connections are scoped correctly in the newer code:** API and Watch connections are request-scoped and closed in teardown, and background loops open their own connection on their own thread.
- **The Go reader** uses read-only handles, and the nftables listing happens before its write transaction.
- **The schema reference** ([docs/database/schema.md](../../docs/database/schema.md)) is unusually complete, which made this review possible without running anything.

---

## Appendix A: loop cadences

| Loop | Interval | Source |
|---|---|---|
| controller heartbeat | 2 s | [controller/main.py:885](../../controller/main.py#L885) |
| controller reconcile (`--poll-interval`) | 5 s | [controller/main.py:886](../../controller/main.py#L886) |
| discovery | 30 s | [controller/main.py:919](../../controller/main.py#L919) |
| adguard_sync | 30 s | [controller/main.py:950](../../controller/main.py#L950) |
| adguard_discovery | 60 s | [controller/main.py:955](../../controller/main.py#L955) |
| sni_router_sync | 30 s | [controller/main.py:969](../../controller/main.py#L969) |
| active_scan | 60 s | [controller/main.py:982](../../controller/main.py#L982) |
| category_fetch | 24 h | [controller/main.py:990](../../controller/main.py#L990) |
| mdns_lookup | 120 s | [controller/main.py:1038](../../controller/main.py#L1038) |
| arp_stall_detector | 10 s | [controller/main.py:1057](../../controller/main.py#L1057) |
| move_verifier | 10 s | [controller/main.py:527](../../controller/main.py#L527) |
| network_sweep (check) | 30 s | [controller/network_sweep.py:68](../../controller/network_sweep.py#L68) |
| yt_sync (check + prune) | 300 s | [controller/yt_sync.py:27](../../controller/yt_sync.py#L27) |
| adguard_report_sync | 15 s; prune hourly | [dashboard/adguard_report_sync.py:187](../../dashboard/adguard_report_sync.py#L187), [:165](../../dashboard/adguard_report_sync.py#L165) |
| SPA `/meta` and Report polls | 30 s | [spa/src/api/endpoints/meta.ts:30](../../spa/src/api/endpoints/meta.ts#L30), [report.ts:110](../../spa/src/api/endpoints/report.ts#L110) |
| nftables-manager health / pinning | 5 s / 60 s | `phase3/nftables-manager` |

## Appendix B: table growth and retention

| Table | Pruned by | Rule | Notes |
|---|---|---|---|
| `access_log` | `adguard_report_sync`, hourly | `dns_tier_allowed` and `dns_native_filter_deny` after 30 days; everything else after 365; rows with a pending approval never | §3.2.3, §6.5 |
| `network_events` | `adguard_report_sync`, hourly | 90 days | indexed |
| `system_events` | every insert | cap of 5,000 rows | |
| `arp_stall_incidents` | `arp_stall_detector`, every 10 s | closed incidents older than 30 days | |
| `yt_watch_events`, `yt_searches`, `yt_api_calls` | `yt_sync`, every 300 s (controller only) | 30 days | §8.4 |
| `yt_search_items` | `yt_sync` | `yt_search_retention_days` | |
| `yt_search_cache` | `yt_sync` | 24 h | |
| `yt_requests` | `yt_sync` | decided requests after 30 days | |
| `yt_videos` (unapproved lookup cache) | `yt_sync` | §3.2.6 | |
| `yt_watch_progress` | nothing | one row per person × video | bounded by use |
| `series_cache` | nothing (deliberate: it backs the stale fallback) | | |
| `device_bindings` | nothing (off-LAN junk only, at controller start) | | §8.4 |
| `dns_unpinned` | nftables-manager | ≤16,384 rows, replaced every minute | |
| `schedule_overrides` | replaced per target | | bounded |
| `admin_sessions` | at sign-in, plus a cap | | bounded |

No `VACUUM` runs, so freed pages are reused but never returned to the operating system.

## Appendix C: `init_db()` call sites

Every call opens `BEGIN IMMEDIATE` and runs every migration check, including the ~1M-row scan in §3.2.2.

| Call site | Process | Note |
|---|---|---|
| [defaults/seed_defaults.py:293](../../defaults/seed_defaults.py#L293) | proxy entrypoint | first of two back-to-back runs |
| [proxy/entrypoint.sh:35](../../proxy/entrypoint.sh#L35) | proxy entrypoint | second run, in a new process |
| [dashboard/dashboard.py:7639](../../dashboard/dashboard.py#L7639) | dashboard | once per process (needed) |
| [dashboard/adguard_report_sync.py:525](../../dashboard/adguard_report_sync.py#L525) | dashboard thread | could be `init_db_once()` |
| [common/category_catalog_sync.py:288](../../common/category_catalog_sync.py#L288) | dashboard thread | could be `init_db_once()` |
| [controller/main.py:772](../../controller/main.py#L772) | controller | once per process (needed) |
| [common/category_fetch.py:352](../../common/category_fetch.py#L352) | controller thread | could be `init_db_once()` |

## Appendix D: current named indexes

From `SCHEMA` in [common/db.py](../../common/db.py), plus one created by `_migrate_locked()`. Every `UNIQUE` / `PRIMARY KEY` constraint also has its automatic index.

| Index | On |
|---|---|
| `idx_devices_user`, `idx_devices_group` | `devices(user_id)`, `devices(group_id)` |
| `idx_category_domains_pattern` | `category_domains(pattern)` |
| `idx_schedule_windows_schedule` | `schedule_windows(schedule_id)` |
| `idx_schedule_overrides_expires` | `schedule_overrides(expires_at)` |
| `idx_device_bindings_device`, `idx_device_bindings_ip_active` | `device_bindings(device_id)`, `device_bindings(ipv4_address, active)` |
| `idx_network_events_observed`, `idx_network_events_device` | `network_events(observed_at DESC)`, `network_events(device_id)` |
| `idx_system_events_ts` | `system_events(ts DESC)` |
| `idx_access_log_ts` | `access_log(ts DESC)` |
| `idx_access_log_dedupe` | `access_log(username, domain, allowed, series_id, ts DESC)` |
| `idx_access_log_pending` | `access_log(approval_requested_at) WHERE approval_requested_at IS NOT NULL` |
| `idx_arp_stall_incidents_started` | `arp_stall_incidents(started_at DESC)` |
| `idx_admin_sessions_last_seen` | `admin_sessions(last_seen_at)` |
| `idx_yt_videos_channel` | `yt_videos(channel_id, published_at DESC)` |
| `idx_yt_requests_status` | `yt_requests(status, created_at DESC)` |
| `idx_yt_watch_events_ts` | `yt_watch_events(ts DESC)` |
| `idx_yt_watch_progress_recent` | `yt_watch_progress(user_id, updated_at DESC)` |
| `idx_yt_searches_user_day` | `yt_searches(user_id, quota_day, source)` |
| `idx_yt_search_items_seen` | `yt_search_items(last_seen_at)` |
| `idx_yt_api_calls_day` | `yt_api_calls(quota_day, purpose)` |
| `idx_adguard_allowlist_group` | `adguard_allowlist(allowlist_group_id)` (created by `_migrate_locked()`) |

## Appendix E: measured on 2026-10-08

The review above ran nothing. These figures come from a copy of a production database (344 MB; `category_domains` 1.62M rows, 1,306 of them manual; `access_log` 105K rows covering 30 days; `yt_videos` 74K rows) on the smoke-test VM, SQLite 3.45. They are medians of repeated runs on a warm cache, on a cloud disk slower than the production NVMe drive.

| What | Before | After Phase 0 |
|---|---|---|
| `matching.find_categories_for_hostname()`, any host (§4.3) | 557 ms | 0.3 ms |
| `init_db()` on an up-to-date database, under the write lock (§3.2.2) | 64 ms | 5.5 ms |
| One autocommit write (§3.4) | 4.0 ms (`synchronous=FULL`) | 0.012 ms (`NORMAL`) |
| `SELECT video_id FROM yt_videos WHERE everyone = 1` (§3.2.5) | 18 ms | under 0.1 ms |
| `yt_sync.prune()`'s `yt_videos` DELETE (§3.2.6) | 20 ms, every 5 minutes | under 0.1 ms, hourly |
| First start after the upgrade (three index builds and one `ANALYZE`) | n/a | 120 ms, once |

Where the measurements differ from the review's estimates:

- **`access_log` is small today.** It holds 30 days, so the 30-day retention DELETEs find nothing and return at once, and the Report's queries take 1 to 8 ms. `idx_access_log_reason_ts` and `idx_access_log_device_ts` save a few milliseconds per query now and cost a b-tree update on every log insert, which is still on the decision path. They are deferred to Phase 1, when logging is batched. Building `idx_access_log_reason_ts` took 7 s on a cold cache.
- **Counting every category's rows takes 41 ms** (a covering index scan), not seconds. `categories.domain_count` would need maintaining at eight write sites, and the controller compares that count with a threshold to choose a rule shape, so a drifted count would change enforcement. Not done; see internal #166.
- **A full rewrite of the largest list** (953K rows) holds the write lock for 2.8 s and grows the WAL by 144 MB. That is Phase 2's target.
- **The Go busy timeout works as written:** `PRAGMA busy_timeout` reads 5000 with `_busy_timeout=5000` in the DSN (`modernc.org/sqlite` v1.57.0), and 0 without it.

### Phase 1, measured on 2026-10-09

The real `sni_helper.py` in the proxy image, fed 226 requests that each log a row, against the same copy of the database. Reply time per request:

| Condition | Before (Phase 0) | After Phase 1 |
|---|---|---|
| Idle database | median 0.21 ms, max 0.34 ms | median 0.23 ms, max 1.0 ms |
| Another process holds the write lock for 3 s | max 2,832 ms | max 0.52 ms |
| Another process holds the write lock for 8 s (past `busy_timeout`) | max 5,427 ms, one row lost | max 0.48 ms, no row lost |

With the lock held, the rows waited in the writer's queue and were committed when it was released: 226 of 226 logged, nothing counted as dropped.

### Phase 2, measured on 2026-10-09

A second connection committed a tiny write every 10 ms while the largest category's list (953K rows) was synced on the same copy of the database. How long those commits waited:

| Sync | Before | After Phase 2 |
|---|---|---|
| List changed by 1% (9,531 rows out, 9,531 in) | longest 5,083 ms (past the 5 s busy timeout: the write fails); sync 6.5 s | longest 33 ms; sync 1.6 s, of which 1.4 s takes no write lock; WAL 3 MB |
| First sync of the whole list into an empty category | longest 8,154 ms | 191 short transactions; lock waits of 51 to 269 ms; sync 8 to 10 s |
| List unchanged | skipped by hash | skipped by hash |

- **A commit can still take seconds when it is the one that runs a checkpoint.** In the whole-list case one probe commit in some runs took about 5 s; with checkpoints turned off on the probing connection the longest wait was 51 to 269 ms. That is checkpoint I/O on the VM's slow disk, paid by whichever connection commits once the WAL passes 1,000 pages, not a wait for the write lock. The proxy no longer commits on its decision path (Phase 1).
- **Not done, after measuring:**
  - *`record_binding()` batching and debouncing.* A steady-state sighting costs 0.02 ms, so a 60-device snapshot holds the write lock for 1.2 ms every 30 s. Skipping "fresh" refreshes would also hide the confirmed sighting that `controller/move_verifier.py` waits for after it nudges a device (`last_confirmed_at > nudged_at`), which is part of MAC-spoof handling.
  - *nftables-manager's incremental `dns_unpinned` writes.* The table is empty on production, where DNS pinning is off.
- **`journal_size_limit` on production:** the WAL stays at 45 MB because the limit is 64 MB and a WAL is only ever cut back to the limit. It is working as set.

### Status on 2026-10-09

| Part of the plan (section 9) | Status |
|---|---|
| Correctness fixes | done |
| Phase 0, Phase 1, Phase 2 | done and in production; measurements above |
| Phase 3, compiled policy snapshot | deferred, internal #184 |
| Phase 4, numbered migrations | deferred, internal #185 |
| Phase 5, structure | deferred, internal #186 |

- **Why Phase 3 waits:** a proxy decision takes about 0.5 ms even while another writer holds the write lock, so the snapshot would change nothing noticeable at today's size. It is expected to be needed as devices, rules and request rates grow.
- **Phase 4** is a maintainability change, best done with the next schema change that has to move existing data. **Phase 5** depends on it.
- The epic (internal #166) is closed; each deferred issue lists the signs that it is time to pick it up.

# YouTube API key

How an admin gets a YouTube Data API key from Google Cloud, restricts it, and gives it to OptiGate, plus what the key costs and how OptiGate counts its use. It is the long form of the dashboard's own instructions page; read it when setting up the YouTube integration or when changing anything about the key, its check or the quota.

**Source:** `spa/src/pages/integrations/youtube/YouTubeKeyHelpPage.tsx` (and its `youtube.key_help.*` strings in `spa/src/i18n/locales/en/integrations.json`), `spa/src/pages/integrations/youtube/KeyForm.tsx`, `SetupCard.tsx`, `KeyAndSettingsCard.tsx`, `UsageCard.tsx`, `dashboard/services/youtube.py` (`set_api_key`, `clear_api_key`, `update_settings`, `usage`), `dashboard/webapi/youtube.py`, `common/yt_api.py`, `common/yt_policy.py` (settings keys), `controller/yt_sync.py` (`check_quota_alerts`, `_interval_seconds`), `common/backup.py`

**Related:** [YouTube integration](youtube.md) · [Watch page backend](../dashboard/watch-backend.md) · [JSON API](../dashboard/api.md) · [Security overview](../security/overview.md) · [Deployment](../server/deployment.md)

## At a glance

- The key is only needed once the optional YouTube integration is turned on; the integration can't be turned on without one (`youtube.enable.needs_key`).
- It is a plain **API key** (39 characters starting `AIza`), not an OAuth client or service account. OptiGate only reads public information and never signs in as anyone.
- It is free: no billing account is needed. Use a parent's Google account, not a child's supervised account.
- In the dashboard: the key form is on the setup card while the integration is off, and in the "API key and settings" card once it's on. The "How to get an API key" link opens `/app/integrations/youtube/api-key`, which shows these steps.
- Saving runs `PUT /api/v1/integrations/youtube/api-key` (`services/youtube.py` `set_api_key()`): a format check, then one `videos.list` request (1 unit) to check the key with Google.
- Stored encrypted in the `yt_api_key` setting (`common/stored_secrets.py`; read only through `yt_api.api_key()`), sent to Google only in the `X-goog-api-key` header, never returned by any dashboard response, and carried in a full backup only inside its passphrase-encrypted `secrets.enc` (a configuration-only backup doesn't contain it).
- **Playing a video never uses the key.** Approving, the catalogue sync, first-time video lookups and live searches do.
- Google's default allowance, and OptiGate's default limits: **100 searches a day** (counted on their own) and **10,000 units a day** for everything else, 1 unit per request. The day resets at midnight Pacific time.
- OptiGate stops live searches itself when its own search count reaches the daily allowance; it stops other requests only once Google refuses one for quota.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Change the Google Cloud steps or any instruction text | `spa/src/pages/integrations/youtube/YouTubeKeyHelpPage.tsx` and `youtube.key_help.*` in `spa/src/i18n/locales/en/integrations.json` | This doc (the page says it mirrors it); `YouTubeKeyHelpPage.test.tsx` |
| Change a Google link on the help page | `GOOGLE` in `YouTubeKeyHelpPage.tsx` (kept out of the translation file on purpose) | This doc; `YouTubeKeyHelpPage.test.tsx` ("opens Google in a new tab…") |
| Change the key format check | `_API_KEY` in `dashboard/services/youtube.py` | `youtube.api_key.invalid` in `spa/src/i18n/locales/en/server.json`; `step3.copy` text; `tests/test_api_youtube.py::test_a_malformed_key_is_refused_before_any_call` |
| Change how a new key is checked | `set_api_key()`, `KEY_CHECK_VIDEO_ID` in `dashboard/services/youtube.py` | `youtube.api_key.*` messages; `tests/test_api_youtube.py::test_a_rejected_key_is_not_kept`, `::test_a_good_key_is_saved` |
| Change how the key is sent or when requests are refused | `yt_api.call()`, `api_key()`, `is_configured()` | `tests/test_yt_api.py::test_the_key_travels_in_a_header_never_in_the_url`, `::test_no_key_raises_not_configured_without_any_request` |
| Change a request's cost or what counts as a search | `yt_api.COSTS`, `SEARCH_METHOD`, `units_used()`, `searches_used()` | [Quota counting](#quota-counting) below; `key_help.usage.allowance`; `youtube.usage.*` strings; `tests/test_yt_api.py::test_searches_have_their_own_allowance_separate_from_the_units` |
| Change the default allowance numbers or their ranges | `yt_policy.INT_SETTINGS` | This doc; `key_help.usage.allowance`; `tests/test_yt_policy.py::test_int_settings_default_and_clamp`, `tests/test_api_youtube.py::test_view_never_contains_the_key_and_reports_defaults` |
| Change the quota day or reset time | `yt_api.quota_day()`, `next_reset()`, `_pacific()` | `QUOTA_EXHAUSTED_MESSAGE`, `SEARCH_EXHAUSTED_MESSAGE`; `tests/test_yt_api.py::test_quota_day_is_the_pacific_date` |
| Change the quota warnings or the 90 % slowdown | `controller/yt_sync.py` `check_quota_alerts()`, `_interval_seconds()`, `SLOW_DOWN_PERCENT` | `tests/test_controller_yt_sync.py::test_quota_warnings_fire_once_each_per_day`, `::test_interval_slows_down_past_90_percent` |
| Change the usage card | `services/youtube.py` `usage()`; `UsageCard.tsx` | `YouTubeUsage` in `spa/src/api/endpoints/youtube.ts`; `tests/test_api_youtube.py::test_usage_sums_today_by_purpose_and_has_fourteen_days` |
| Stop backing up the key | `yt_api_key` in `common/backup.py` `SETTINGS_ALLOWLIST` and `ENCRYPTED_SETTINGS` (move it to `EXCLUDED_SETTINGS`) | `key_help.safe.backup` text and this doc; `tests/test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded` |

## What the key is used for

OptiGate asks YouTube for public data only: a channel's name, picture, banner and uploads, a video's title, length, description and whether it may be embedded, and search results.

| OptiGate does this | When | Purpose recorded (`yt_api_calls.purpose`) | Cost |
|---|---|---|---|
| Checks a newly saved key | When you choose Save key | `approval` | 1 unit |
| Looks up a channel or video you paste | When you approve or block it on Integrations > YouTube | `approval` | 1 unit per lookup |
| Fetches approved channels' new videos and refreshes old metadata | The catalogue sync, every `yt_sync_interval_hours` (default 3), or on "Sync now" | `sync` | 1 unit per playlist page or per 50 videos |
| Looks up a video nobody has opened before | The first time a kid opens it on the Watch page | `resolve` | 1 unit |
| Fetches a video's description, or a channel's banner, that isn't stored yet | The first time a kid opens it on the Watch page | `resolve` | 1 unit |
| Searches YouTube | When a kid searches YouTube from the Watch page and search is on for them | `search` | 1 search, on the separate allowance |

Playing a video costs nothing: the embedded player talks to YouTube with no key of OptiGate's. If the key is removed or the day's allowance runs out, approved and already-known videos keep playing; approving, syncing, first-time lookups and live searches stop until the key is back or the allowance resets. Kids' searches then come from saved results.

## Before you start

- Use a **parent's Google account**; any personal Google account works, a child's supervised account does not.
- The key is free. If Google Cloud offers a free trial or asks for billing details, you can skip it.
- Allow about ten minutes.
- These steps follow Google's own [instructions for API credentials](https://developers.google.com/youtube/registering_an_application), as checked when the help page was written (3 October 2026). If a menu label doesn't match what you see, Google may have renamed it; that page is the reference.

## Setup steps

### Step 1: create a project

A project is Google Cloud's container for the key and its allowance.

1. Open the [Google Cloud console](https://console.cloud.google.com/), sign in, and accept the terms of service if it's your first time.
2. Open the project picker at the top of the page and choose **New project**.
3. Name it something you'll recognise, such as `OptiGate`. Leave the organisation and location as they are.
4. Choose **Create**, wait for it to finish, then make sure the new project is the one selected in the project picker.

### Step 2: turn on the YouTube Data API

1. Open the [API Library](https://console.cloud.google.com/apis/library).
2. Search for **YouTube Data API v3** and open it.
3. Choose **Enable**.

Check that the project picker still shows your OptiGate project. Enabling the API in a different project is the most common reason a new key is rejected.

### Step 3: create the key

1. Open the [Credentials page](https://console.cloud.google.com/apis/credentials).
2. Choose **Create credentials**, then **API key**.
3. Copy the key: 39 characters starting with `AIza`. You can come back to this page and view it again later.

Don't choose **OAuth client ID** or **Service account**; OptiGate can't use those.

### Step 4: restrict the key

A new key can call any Google API the project has enabled. Limit it to YouTube, so a leaked key is of little use to anyone.

1. On the Credentials page, open the key.
2. Under **API restrictions**, choose **Restrict key** and tick only **YouTube Data API v3**.
3. Under **Application restrictions**, leave **None**. Only choose **IP addresses** if your home internet connection has a fixed public address: if the address changes, the key stops working until you update the restriction.
4. **Save.** Google says a change can take a few minutes to apply.

### Step 5: give the key to OptiGate

1. In the OptiGate dashboard, go to **Integrations > YouTube** (`/app/integrations/youtube`).
2. Paste the key into **YouTube API key** and choose **Save key**. While the integration is off the field is on the setup card, under "1. Add a YouTube API key"; once it's on, it's in the **API key and settings** card.
3. OptiGate checks the key with one small request and shows one of the messages below. "API key saved and checked" means the key is ready.
4. Choose **Turn on YouTube integration**, then switch it on for each person who should use it (the People card) and approve channels and videos. See [the integration doc](youtube.md) for what turning it on changes.

## Messages after saving

| Message (`code`) | Meaning | Saved? |
|---|---|---|
| "API key saved and checked." (`youtube.api_key.saved`) | Google accepted the key | Yes |
| "API key saved. YouTube couldn't be reached to check it; it's checked on first use." (`youtube.api_key.saved_unchecked`) | The check didn't get an answer from Google (no internet, a timeout, or today's quota already refused) | Yes, unchecked |
| "YouTube rejected that key (…). Check that the YouTube Data API v3 is enabled for it." (`youtube.api_key.rejected`) | Google answered with an HTTP error; its reason is in the brackets | No; the previous key, if any, is put back |
| "That doesn't look like a YouTube API key (they start with AIza and are 39 characters)." (`youtube.api_key.invalid`) | The pasted text isn't `AIza` plus 35 letters, digits, `-` or `_`; surrounding spaces are trimmed first | No, and nothing is sent to Google |

The check is `GET https://www.googleapis.com/youtube/v3/videos?part=id&id=<KEY_CHECK_VIDEO_ID>` (a long-lived public video), recorded in `yt_api_calls` with purpose `approval` like any other request.

## If the key is rejected

The message includes Google's reason. The usual causes:

| Cause | Fix |
|---|---|
| The YouTube Data API v3 isn't enabled in the key's project, or was enabled in a different project | Step 2, with the right project selected |
| The restriction was just changed and hasn't applied yet | Wait five minutes and save the key again |
| The API restriction names a different API | It must list **YouTube Data API v3** (step 4) |
| An IP address restriction doesn't match the home's current public address | Set Application restrictions back to **None** to test |

## Keeping the key safe

- OptiGate never shows the key again after it's saved; the YouTube page only says whether one is set (`api_key_set`). No dashboard page or API response contains it.
- OptiGate sends the key to Google in the `X-goog-api-key` request header, never in a web address, so it doesn't end up in a URL, a log line or an error message.
- A **full backup contains the key, encrypted** with that backup's passphrase (`common/backup.py` `ENCRYPTED_SETTINGS`), so a restore onto new hardware keeps working. A configuration-only backup doesn't contain it, and restoring one keeps the key the install already has. See [Backup secrets and encryption](../security/backup-encryption.md).
- Don't put the key in chat messages, email, screenshots or a source repository.

## Replacing or removing the key

- **Replace a key that may have leaked:** create a new key in Google Cloud and restrict it (steps 3 and 4), save it in OptiGate, then delete the old key in Google Cloud. A deleted key stops working at once.
- **Remove it from OptiGate:** choose **Remove key** (`DELETE /api/v1/integrations/youtube/api-key`, `clear_api_key()`). This does not turn the integration off: people stay switched on, youtube.com stays blocked for them, and approved, already-known videos keep playing. Approving, the sync, first-time video lookups (denied as `yt_resolution_failed`) and live searches stop until a key is added; "Sync now" refuses with `youtube.api_key.missing`.

## Cost and allowance

Google gives each project a free daily allowance. The defaults, which OptiGate also uses as its own limits:

| Allowance | Default | OptiGate setting (range) | "API key and settings" field |
|---|---|---|---|
| Searches | 100 a day, 1 each, counted on their own | `yt_search_quota_daily` (1–100,000) | Daily searches (Google's allowance) |
| Units, for every other request | 10,000 a day, 1 per request | `yt_quota_daily_limit` (100–1,000,000) | Daily units (Google's allowance) |

If Google has given the project a different allowance, enter the same numbers there. Google's current costs are in its [quota table](https://developers.google.com/youtube/v3/determine_quota_cost).

A household uses a small fraction of the units. Each sync run costs at least 2 units per approved channel (its regular-video and Shorts playlists, `controller/yt_sync.py` `sync_channel()`), plus 1 per 50 new videos and 1 per 50 videos whose metadata is refreshed (at most 200 per run). With the default 3-hour interval that is 8 runs a day, so 20 approved channels cost roughly 320 units a day before approvals and lookups.

Each person also has their own number of live searches a day (`users.yt_search_daily_limit`, 10 by default, 0–100, set on the People card), plus any "More today" extra for the current day only. A search answered from the 24-hour cache or from saved results costs nothing and doesn't count.

## Quota counting

`common/yt_api.py` counts exactly what OptiGate sent; Google's own count, on the YouTube Data API v3's Quotas tab in Google Cloud, is the one that decides refusals.

| Rule | Code |
|---|---|
| One `yt_api_calls` row per request: method, units, purpose, who (for searches), outcome | `call()`, `_record()` |
| `search.list` counts against the search allowance; `videos`, `channels` and `playlistItems` against the units | `COSTS`, `SEARCH_METHOD`, `units_used()`, `searches_used()` |
| A request that succeeded or got an HTTP error costs its price; one Google refused for quota, or one that never reached Google, costs 0 | `call()` |
| The day is the Pacific-time date (`America/Los_Angeles`; UTC-8 if the image has no time-zone data) and resets at midnight Pacific | `quota_day()`, `next_reset()` |
| Live search pauses for the household once OptiGate's own search count reaches `yt_search_quota_daily`, or when Google refuses a search for quota | `is_search_exhausted()` |
| Other requests stop only after Google refuses one for quota (`quotaExceeded` / `dailyLimitExceeded`): the day is marked in `yt_quota_exhausted_day` and nothing more is sent until the reset | `is_exhausted()`, `mark_exhausted()` |
| A search refusal marks only the search allowance (`yt_search_exhausted_day`), so the sync and lookups carry on | `mark_exhausted(search=True)` |
| Once units pass 90 % of `yt_quota_daily_limit`, the sync runs at most every 6 hours | `yt_sync._interval_seconds()` |

The units number in Settings never stops a request by itself; it sets the 90 % slowdown, the warning and the usage card's percentage.

## Checking usage

- **In OptiGate:** the **API usage** card on Integrations > YouTube (`GET /api/v1/integrations/youtube/usage`, `services/youtube.py` `usage()`) shows today's units and searches against their limits, units by purpose (searches, sync, approvals, lookups), the last 14 days, the next reset and the last failed request.
- **Events page:** a `yt_quota` entry once a day when the searches are used up and once when units pass 90 % (`yt_sync.check_quota_alerts()`), and a `yt_quota` error when Google refuses a request for quota (`mark_exhausted()`).
- **In Google Cloud:** open the YouTube Data API v3 from [Enabled APIs](https://console.cloud.google.com/apis/dashboard) and look at its **Quotas** tab.

## File map

| Scope | File | Role |
|---|---|---|
| frontend | `spa/src/pages/integrations/youtube/YouTubeKeyHelpPage.tsx`, `YouTubeKeyHelpPage.test.tsx` | The in-dashboard version of these instructions, at `/app/integrations/youtube/api-key` |
| frontend | `spa/src/i18n/locales/en/integrations.json` (`youtube.key_help.*`, `youtube.settings.*`, `youtube.usage.*`) | The instruction, key-form and usage-card text |
| frontend | `spa/src/pages/integrations/youtube/KeyForm.tsx`, `SetupCard.tsx`, `KeyAndSettingsCard.tsx`, `UsageCard.tsx` | Key field, allowance settings, usage card |
| frontend | `spa/src/api/endpoints/youtube.ts` | `setKey`, `clearKey`, `saveSettings`, `useYouTubeUsageQuery` |
| dashboard | `dashboard/services/youtube.py`, `dashboard/webapi/youtube.py` | `set_api_key()`, `clear_api_key()`, `update_settings()`, `usage()` and their routes |
| backend | `common/yt_api.py` | Every request to Google, the key header, quota counting |
| backend | `common/yt_policy.py` | Settings keys and their defaults and ranges |
| backend | `controller/yt_sync.py` | Quota warnings and the 90 % slowdown |
| database | `common/db.py` (`yt_api_calls`, `settings`), `common/backup.py` | Usage log; the key in backups |
| tests | `tests/test_api_youtube.py`, `tests/test_yt_api.py`, `tests/test_controller_yt_sync.py`, `tests/test_api_no_secrets.py` | Key saving, quota rules, warnings, no key in responses |

## Gotchas

- **A rejected key is never kept.** `set_api_key()` saves first, then restores the previous key (or deletes the setting) when Google answers with an HTTP error, so a typo can't replace a working key. Guarded by `tests/test_api_youtube.py::test_a_rejected_key_is_not_kept`.
- **A key saved while YouTube is unreachable is kept unchecked.** A bad key saved that way only shows up later, as failed approvals, `yt_resolution_failed` denials and the usage card's last problem. No guarding test.
- **The format check runs before anything is sent.** A pasted value that isn't a key never reaches Google. Guarded by `tests/test_api_youtube.py::test_a_malformed_key_is_refused_before_any_call`.
- **Removing the key doesn't turn the integration off.** Enforcement doesn't need the key, only lookups do; turn the integration off on the YouTube page to undo its effects. Guarded for the sync by `tests/test_controller_yt_sync.py::test_sync_once_does_nothing_without_a_key`.
- **OptiGate's own count enforces the search allowance; Google enforces the units.** Lowering "Daily searches" really limits searches; lowering "Daily units" only moves the warning and the slowdown. Guarded by `tests/test_yt_api.py::test_the_search_allowance_is_also_enforced_by_optigates_own_count` and `::test_quota_exceeded_marks_the_day_logs_one_event_and_stops_further_requests`.
- **The quota day is Pacific time, not the household's time zone.** Per-person search counts and "More today" grants also roll over at midnight Pacific. Guarded by `tests/test_yt_api.py::test_quota_day_is_the_pacific_date`.
- **The key travels only in a header and is never returned.** Never put it in a query string, where it would end up in logs and exception text, or in a GET response. Guarded by `tests/test_yt_api.py::test_the_key_travels_in_a_header_never_in_the_url` and `tests/test_api_no_secrets.py::test_no_parameterless_get_endpoint_returns_a_secret`.
- **Only a full backup carries the key, and only encrypted.** It must stay in `ENCRYPTED_SETTINGS`: moved to the plain allowlist it would land readable in every backup. Guarded by `tests/test_backup.py::test_every_credential_setting_declares_how_a_backup_protects_it` and `tests/test_api_settings.py::test_a_full_backup_holds_its_secrets_only_encrypted`.
- **The help page and this doc are kept in step by hand.** Nothing tests that the two agree; change both in the same commit.

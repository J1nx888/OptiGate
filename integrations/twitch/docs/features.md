# Twitch integration

What the optional Twitch integration does for a parent and a child, how a stream is decided, and where each part lives. It is built (internal #152 steps B1 to B9). Read it before changing anything in `integrations/twitch/` or `spa/src/integrations/twitch/`; the reasons behind each choice are in the design record.

**Source:** the server side in `integrations/twitch/` (one module per part, below), the dashboard and Watch page screens in `spa/src/integrations/twitch/`. Shared code finds both folders and never names Twitch ([integration folders](../../../docs/architecture/integration-folders.md)).

**Related:** [Application setup](setup.md) · [Its tables](schema.md) · [YouTube integration](../../../docs/features/youtube.md) (the same shared layer)

## At a glance

- **Off by default.** While the household switch is off, or on for nobody, nothing on the network differs from an install without the folder (internal #172's standing test covers it).
- A parent **approves channels**, for everyone, a person, a group or a device. A switched-on child watches an approved channel's **live stream**, and the **past broadcasts** a parent approved one by one (internal #332), on OptiGate's Watch page (`https://optigate.home/watch`), in Twitch's embedded player. No clips, highlights, uploads, chat or other channels.
- twitch.tv is **denied in DNS** for a switched-on person's devices. The player's host `player.twitch.tv` is the only Twitch host decrypted, and only on bump devices, so the proxy can check each stream request.
- **Every stream is checked** before it plays and again every minute while it plays: Twitch's content classification labels against the person's allowed labels, and the stream's category against the household block list. A refused stream says why, and the child can ask for that one stream.
- **Kid search** is off per person until a parent switches it on: results show the channel's name and picture, and "More about this channel" opens its About text and offline banner.
- **Fails closed:** if OptiGate can't read a channel's live state (no credentials, Twitch unreachable, state older than 5 minutes), the stream doesn't play.
- Needs a Twitch application's Client ID and secret, pasted on the admin page ([setup](setup.md)).

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| What can play, and why not | `decision.py` `StreamPolicy.decide()` (the eight checks) | `reasons.ts` and `watch.reason.*` in `text.json`; `report.py`; `test_twitch_decision.py` |
| What the proxy allows on the player host | `proxy.py` `classify()`, `decide()` | `report.py` `BLOCK_PAGE_TEXTS`; `test_twitch_proxy.py` |
| Which hosts DNS denies | `registry.py` `Embed.site_hosts`, `blocking_hosts` | `test_twitch_dns.py` (pins the DNS policy's rules) |
| Which categories block Twitch | `registry.py` `owned_domains`, `playback_hosts`; `common/integration_categories.py`; `admin.set_categories()` | `test_twitch_categories.py` |
| How often live state is read, how old it may be | `config.py` `TwitchConfig` | `live.py`; `test_twitch_live.py` |
| The admin page | `admin.py` (service), `webapi.py` (routes); `TwitchPage.tsx` and a file for each part of the page | `api.ts`; `text.json` top-level keys; `test_twitch_admin.py`, `TwitchPage.test.tsx` |
| The Watch page's tab | `kids.py`, `broadcast_kids.py`, `watch.py`; `TwitchSection.tsx`, `TwitchPlayerDialog.tsx`, `twitchPlayer.ts` | `watchApi.ts`; `watch.*` in `text.json`; `test_twitch_watch.py`, `TwitchSection.test.tsx` |
| Kid search | `search.py`; `TwitchSearch.tsx` | `watch.search.*` in `text.json`; `test_twitch_search.py` |
| The embed script copy | `player_script.py` `PlayerScript` | `test_twitch_watch.py` |
| What a backup carries | `backup.py` | `test_twitch_folder.py` |
| A table or column | `schema.sql`, `migrate.py` for a column added later | [schema.md](schema.md); `test_twitch_folder.py` `TABLES` |
| Activity's words | `report.py` | `report.*` in `text.json` |

## The parts

| Module | What it is |
|---|---|
| `registry.py` | The registry entry: key `twitch`, the per-person switch in `integration_people`, the embed host and the hosts DNS denies |
| `config.py` | Setting keys and the bounded numbers (poll interval, state age, alert); `BLOCKED`, the household block list (`common/curated_tables.BlockList` over `tw_blocked`) |
| `labels.py` | `stored_labels()` (a stored JSON list of label ids) and `allowed_labels()` (a person's labels plus the channel's standing exceptions) |
| `schema.sql`, `migrate.py` | The `tw_*` tables ([schema.md](schema.md)) |
| `helix.py` | Twitch's API client: app access token (stored encrypted, bound to the Client ID), the per-minute bucket, every call logged in `tw_api_calls` |
| `live.py` | The live poll (`LivePoll`) and its reader (`LiveState`); daily refreshes of label names and channel names; the refused-stream summary and alert |
| `broadcasts.py` | Each approved channel's newest 100 past broadcasts, read daily after the poll (`BroadcastList`) |
| `controller.py` | Runs the poll in the controller every 10 s tick, a round each `tw_poll_seconds` |
| `decision.py` | The stream decision, one function for the proxy, the Watch page and the admin preview |
| `proxy.py` | The proxy's check for the player host |
| `admin.py`, `webapi.py` | Integrations > Twitch (`/api/v1/integrations/twitch/...`) |
| `broadcast_admin.py` | Past broadcasts on the admin page: the lists, asking Twitch on the spot, approving and removing in bulk, the blocked-category warning |
| `kids.py`, `watch.py`, `search.py` | The Watch page's Twitch API (`/watch/api/v1/twitch/...`) |
| `wont_play.py` | Which past broadcasts didn't start for whom (`WontPlayMarks`) |
| `broadcast_kids.py` | Past broadcasts on the Watch page: a channel's list, one broadcast's decision while it plays, the "wouldn't play" report |
| `player_script.py` | OptiGate's own copy of Twitch's embed script, kept by the dashboard's `services/vendor_copy.py` `VendorCopy` like YouTube's |
| `report.py` | Activity reasons and block-page words |
| `backup.py` | What a backup carries and why the rest is left out |

## The stream decision

`decision.StreamPolicy.decide(device, channel_id)`, in order; the first that fails is the reason:

| # | Check | Reason if it fails |
|---|---|---|
| 1 | Twitch is on for the household and the device's person (a device with no person is never switched on) | not managed: allowed with no further checks |
| 2 | Twitch isn't blocked for the device right now by a schedule, category or domain rule | `tw_blocked_now` |
| 3 | The channel isn't on the household block list | `tw_blocked_by_parent` |
| 4 | The channel is approved for everyone, the person, the device's group or the device | `tw_not_approved` |
| 5 | The live poll's answer exists and is younger than `tw_state_max_age_seconds` | `tw_state_unknown` |
| 6 | The channel is live | `tw_not_live` |
| 7 | The category isn't blocked, or a stream exception names it | `tw_category_blocked` |
| 8 | Every label is allowed for the person, or lifted on this channel by a standing exception, or for this stream by a stream exception | `tw_label_refused` |

A stream with **no category** passes check 7 and is marked "no category set" wherever a parent or child sees it. The proxy skips check 2 (it has no time-zone data); DNS denies the player host to a device Twitch is blocked for right now.

**A past broadcast**: `decision.StreamPolicy.decide_broadcast(device, video_id)` runs checks 1 to 4 for the broadcast's channel, then:

| # | Check | Reason if it fails |
|---|---|---|
| 5 | The broadcast is approved | `tw_broadcast_not_approved` |
| 6 | Twitch still listed it at the last read | `tw_broadcast_gone` |

Allowed is `tw_broadcast_approved`. Live state, category and labels aren't checked: Twitch gives none for a past broadcast, and the parent's approval stands in for them. A broadcast OptiGate doesn't know (a highlight, an upload, any id it never read) is refused as not approved.

**Labels** are allowed per person (the child's row in the page's Children tab). No row means refused, so every label starts refused, including one Twitch adds later. A **standing exception** (set by a parent on the approved channel) lifts named labels for one person on one channel. A **stream exception** comes only from answering a child's request: this person, this stream, exactly the labels and category that refused it; it ends with the stream. A blocked channel is never lifted.

## On the network

- **DNS** (`registry.py`, no Twitch-specific DNS code): for a switched-on person's devices, `twitch.tv`, `www.twitch.tv`, `m.twitch.tv`, `embed.twitch.tv` (the all-in-one embed, which carries chat), `clips.twitch.tv` and chat's `irc-ws.chat.twitch.tv` and `irc.chat.twitch.tv` are denied. Video, playlist and picture hosts are never named, so the player works.
- **Proxy** (`proxy.py`): `player.twitch.tv` is decrypted only while someone is switched on, only for bump devices. For a person not switched on it is allowed and unlogged (Twitch players on other sites keep working). For a switched-on person, only two shapes are allowed: the embed page with exactly one channel, or exactly one past broadcast (`video=`, digits only), and one parent (the Watch page's host). Each needs a Watch-page Referer and passes only if the stream or broadcast decision allows it. Everything else on that host is refused (`tw_blocked_shape`), including `time=`, collections, a channel and a video together, and Twitch's own script.
- **Device without SSL-Bump:** Twitch is blocked there for a switched-on person; the child's row on the admin page says so, and "See why" names the device.

## The Watch page

The Twitch tab (`TwitchSection.tsx`) appears beside YouTube's when Twitch is on for the viewer.

- **Your Twitch channels:** the approved channels, live and playable first. Each shows picture, name, Live or Offline, the stream title and category ("No category" if none). A playable one has **Watch**; a refused live one says why ("This stream has labels you can't watch: ..."), and one refused for a label or a blocked category has **Ask a parent**.
- **The player** (`TwitchPlayerDialog.tsx`) loads OptiGate's copy of Twitch's script (`/watch/api/v1/twitch/player.js`) so the page's script policy stays `'self'`. While Twitch is off the route answers 404 and fetches nothing. Picture addresses from Twitch's API are kept only on `static-cdn.jtvnw.net` (`pictures.checked()`). It asks for the channel's decision every `poll_seconds` and removes the player with the reason when it turns to a deny. It checks `getChannel()` on ready, play, playing and each poll: a player showing another channel (a raid, or `setChannel` from dev tools) is **closed**, not switched back, and reported (`tw_unapproved_play`).
- **Past broadcasts**: **Past broadcasts** on each channel's row opens its list under it, newest first: picture, title, date and length, the categories its stream played in the order played ("Played: Minecraft, Just Chatting", from `tw_stream_categories`, step 7; no line when none were seen) and the streamer's description, cut to three lines with **More**. An approved one has **Watch**; one not approved yet says "Not approved yet." and has **Ask a parent** (step 5: a `tw_requests` row of kind `broadcast`, what the parent sees copied from OptiGate's own rows, with the categories and labels seen in its stream). Each one that can be asked for also has a tick box: **Ask a parent for N** sends the ticked ones as one request, up to 10 at a time (step 8: `POST .../requests/broadcasts`, one row each sharing a `batch_id`; each counts toward the 20 waiting; ones approved or asked for meanwhile are left out, the rest are recorded all or nothing). A waiting request says so, and one a parent declined can be asked for again. An approved one the channel's own refusal stops (blocked by a parent, say) says why, and can't be asked for. One Twitch no longer has, or that wouldn't play, isn't listed.
- **A past broadcast's player** (`BroadcastPlayerDialog` in `TwitchPlayerDialog.tsx`, `twitchBroadcastPlayer`) opens `video=<id>`. It asks for the broadcast's decision every `poll_seconds`, as for live. Three more checks, because Twitch's player moves on by itself after a broadcast (capture C12): on `ENDED` the player is taken away before "Up Next" plays anything ("The broadcast has ended."); `getVideo()` showing another video closes it and reports it (`tw_unapproved_play`, path `/?video=<id>`); and one whose player fires no event at all within 20 seconds (`ready` included: a subscriber-only one fires none, capture C13) is taken away, said to be for subscribers only, most likely, and reported (`POST .../broadcasts/<id>/wont-play`). The report adds a `tw_broadcast_wont_play` mark for this child (`wont_play.py`), which hides it from their list only and shows "wouldn't play" on the parent's rows until a parent approves it again. Watch events for a broadcast carry its `video_id` and no stream or category.
- The page's address never changes, so it carries nothing about the child.
- **Search** (when on for the viewer): a box above the list, searches left today, today's searches as buttons (running one again doesn't use up a search; Twitch is asked again), results with name and picture ("Streaming with no category set" where it applies), never playable. "More about this channel" opens the channel's About text (plain text, at most 300 characters, so a link in it can't be followed) and its offline banner (only from Twitch's picture host `static-cdn.jtvnw.net`), read in one extra call for the shown results; if that call fails, the results show without them. "Ask for this channel", or "On your list" for one already approved.
- **My Twitch requests:** the viewer's requests; a waiting one can be cancelled, an answered one dismissed.

## Kid search

`search.py`, `POST /watch/api/v1/twitch/search`:

- Off per person (`tw_people.search_enabled`), switched on by a parent in the page's Children tab, enforced on the server.
- Daily cap per person, default 10, or "No cap"; "More today" adds searches for the household's day only. Counted from the household's midnight. Twitch has no daily quota, so the cap is guidance.
- Household guard for everyone, "No cap" included: 20 searches a minute, and none while Twitch's bucket has fewer than 100 points left, so the live poll always has room.
- Twitch's channel search, then one call for the 20 results' labels and categories. Left out: blocked channels, channels the labels call didn't answer for, live channels in a blocked category or with a label the person is refused. If the labels call fails, nothing is shown. An offline channel's labels don't leave it out (nothing of it can play until it is approved and each stream passes).
- Every search is logged (`tw_searches`, and Activity as "Twitch search" with the text typed; the same words again within five minutes are one Activity row).
- A channel request copies the name, picture and login from what search showed (`tw_search_items`), never from the request.

## The admin page (Integrations > Twitch)

`TwitchPage.tsx` fills in the layout every integration's page shares ([pages.md](../../../docs/frontend/pages.md#all-integrations-and-the-shared-page-layout)).

**Add a channel** (`AddForm.tsx`): by name or twitch.tv link, for the people chosen, or blocked for everyone. The form says a streamer can draw chat into the video picture (design C9).

**Waiting**

- **Requests** (`Requests.tsx`, `BatchRequest.tsx`): channel, stream and past-broadcast requests in one list, each saying what kind it is; the note for the child, and blocking a channel, are under More. The channel's name opens it on twitch.tv in a new tab, as the approved channels do (a request made before the login was kept shows plain text). A stream request shows what refused it and that the exception covers that stream only; once the stream has ended, "Allow this stream" becomes a note. A past-broadcast request shows the broadcast as the past-broadcast lists do (its title opens it on twitch.tv; the categories and labels seen; a blocked-category warning) and **Approve broadcast**, which approves it for everyone who has the channel, asking first about a blocked category (`decide_request` action `approve_broadcast`, `confirm_blocked`). One Twitch no longer has can only be declined. Past broadcasts a child asked for together are one card (step 8): the channel, then each broadcast with a tick box (all ticked; one Twitch no longer has can't be), its title link, date, length and what was seen in it. **Approve ticked** approves the ticked ones and declines the rest (asking first about a blocked category); **Decline all** declines them all; the note goes with each answer, in one transaction (`broadcast_admin.decide_batch`, `POST .../requests/batches/<batch_id>/decision`). Approving a broadcast from the parent's lists answers every request waiting for it too. Previously declined requests are shown. Waiting broadcast requests count in the dashboard's Twitch requests number.
- **Allowed streams** (`AllowedStreams.tsx`): stream exceptions still running, which can be withdrawn.

**Channels**

- **Approved channels** (`Channels.tsx`, `ChannelRow.tsx`): each says who it is for, how many of its past broadcasts are approved (`approved_broadcasts`), and whether it is on air. Behind Change: who it is for, what is on now, past broadcasts, the refused streams of the last 7 days with the alert, standing label exceptions, Remove and Block.
- **Past broadcasts** (`BroadcastsDialog.tsx`, `BroadcastTable.tsx`): from a channel's Change, its newest past broadcasts, approved or not. Opening it asks Twitch for the newest (purpose `approval`). A checkbox on each row and Select all; **Approve selected** and **Remove approval** act on every ticked row. An approval is for everyone who has the channel. Each row shows the description (two lines; the whole text on hover), the date (household time), length, the categories and labels OptiGate saw its stream in while it was live (the live poll records every category per stream since step 7) ("Category not known" when nothing was), "wouldn't play", and a warning for a blocked category; approving such a row asks first and names it. No pictures: the dashboard loads no images from Twitch, so the title opens the broadcast on twitch.tv instead.
- **Past broadcasts not approved yet** (`BroadcastsPage.tsx`, `/integrations/twitch/broadcasts`, linked from the list of channels): every approved channel's broadcasts not approved yet, from the daily read, filtered by channel and age (7 days, 30 days, everything; it opens on 30). **Refresh now** asks Twitch for every channel.
- **Blocked for everyone** (`BlockedList.tsx`, `CategorySearch.tsx`), folded: channels, and categories by search (a search Twitch didn't answer says why). Blocking a channel declines its waiting requests.

**Children** (`Children.tsx`): the switch for each child, which labels they may watch, search on or off, the daily cap, "More today", and which of their devices aren't ready.

**Setup** (`Setup.tsx`)

- **What it does**, and Turn on or Turn off as the last row. Turning on needs the app details.
- **Twitch app details:** save, replace, test or remove the Client ID and secret, a link to the setup instructions page (`TwitchSetupHelpPage.tsx`, the same steps as [setup.md](setup.md)), and the last problem reaching Twitch. It says "Saved, and working" only when the last request with the pair in use worked (`credentials_check`): a check, a live check or an approval. An earlier or rejected pair never counts.
- **Alert for refused streams:** default 3 streams in 7 days, 0 turns it off.
- **Categories that block the Watch page:** the household's content categories that carry Twitch's entries, all ticked by default. An unticked one (Social Media, say) stops blocking Twitch's own entries for switched-on people's devices, so the Watch page plays; the category named for Twitch, everything else in the unticked one, and everyone else are unaffected. Unticking asks the parent to agree first and names who it applies to; ticking again doesn't ask (`CategoryScopeRow.tsx`, `common/integration_categories.py`, design "Categories that block it").

The sidebar marks Integrations > Twitch while requests wait (`webapi.pending_requests()`).

## Telling the parent

- **Summary:** each approved channel's streams that carried a refused label or a blocked category, counted per stream whether or not anyone watched (`tw_stream_flags`, pruned after 30 days).
- **Alert:** when a channel reaches the threshold, one alert on the Events page and the channel marked on the Twitch page, once per window (`tw_alerts`).
- **Report:** every proxy decision, the self-check's closings and every search, with the channel, and the labels or category that refused it. A past broadcast's row has the channel, its title and, when its stream showed a blocked category while it was live, that category: an approved one plays anyway, so the parent can see what was watched (`broadcasts.blocked_categories`).

## Turning it off

The household switch off drops the DNS rules and stashes the player host's domain row, so nothing differs from an install without the folder. Approvals, label settings, block lists, people's settings and the credentials are kept and apply again when it is turned back on. A person switched off is not affected in any way.

## Known limits

- A child who uses dev tools on a laptop to stop the page's checks keeps a stream that later turns mature until the player reloads (the proxy checked it when it started; the video isn't decrypted). Narrowed by the Chrome policy that disables dev tools on kids' laptops.
- A streamer can draw chat into the video picture; OptiGate can't remove it.
- Labels are set by streamers and can be wrong.
- A past broadcast whose player takes longer than 20 seconds to load (a very slow connection) is hidden from that child as "wouldn't play" until a parent approves it again. Waiting for the child to tap Play doesn't count.
- Whether DNS alone stops the Twitch apps is checked on a real tablet before rollout (V4).

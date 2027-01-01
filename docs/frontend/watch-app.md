# Watch app

The kid-facing Watch page (`/watch`): a small React app, built from the same `spa/` project as the admin SPA, where a person switched to the Curated YouTube stage browses and plays approved videos, searches, and asks a parent for more. Read this before changing anything under `spa/src/watch/`; the backend it talks to is described in [../dashboard/watch-backend.md](../dashboard/watch-backend.md).

**Source:** `spa/watch.html`, `spa/src/watch/`, `spa/src/i18n/locales/en/watch.json`, `spa/src/test/renderWatch.tsx`, `spa/e2e/watch.spec.ts`; served by `dashboard/watch_page.py`; e2e data from `seed_watch()` in `dashboard/e2e_server.py`
**Related:** [overview.md](overview.md), [components.md](components.md), [../dashboard/watch-backend.md](../dashboard/watch-backend.md), [../features/youtube.md](../features/youtube.md), [pages.md](pages.md)

## At a glance

- Second Vite entry: `spa/watch.html` → `spa/src/watch/main.tsx` → `WatchApp`. Built into `spa/dist/watch.html` plus hashed chunks under `/app/assets/`; served at `GET /watch` by `dashboard/watch_page.py`.
- No router, no admin session, no admin API: it only calls `/watch/api/v1/…` through its own Axios instance `watchApi`, which sends `X-OptiGate-Watch: 1` on every request. The server identifies the viewer by source IP and serves content only to a Curated, bump-enabled device whose YouTube isn't blocked right now.
- Shares with the admin SPA only the MUI `theme`, the i18n setup (`spa/src/i18n/kidsPages.ts`: `common`, `kids`, `watch`, `server`, not the admin namespaces), `ApiError` and the `Notice` type. It has its own `QueryClient` (`retry: 1`, `refetchOnWindowFocus: false`) and its own toast (`Snackbar`).
- Plays videos in YouTube's embedded player on `https://www.youtube-nocookie.com`, loading the IFrame API from OptiGate's own copy at `/watch/yt/iframe_api.js`. The player reports play, pause, end, a 30 s progress beat, and `unapproved` when it ever shows a video other than the one opened (and switches back).
- Videos carry the viewer's resume position, watched flag and favorite flag; the player starts where the viewer left off.
- The page's CSP (`WATCH_CSP`) allows images from `i.ytimg.com` and `yt3.ggpht.com` and frames only from `www.youtube-nocookie.com`; the page sends `Referrer-Policy: origin` and `<meta name="referrer" content="origin">` so the player gets the page's origin as its Referer.
- Every visible string is in `spa/src/i18n/locales/en/watch.json`; server message codes (`watch.*` and others) come from `server.json` through `useWatchServerText()`.
- Coverage threshold 70 % lines / 60 % branches on `src/watch/**`; e2e in `spa/e2e/watch.spec.ts` with a stubbed IFrame API.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add or change a Watch API call | `watchApi` / `watchActions` / a hook in `spa/src/watch/api.ts` | the route in `dashboard/watch_page.py` and `dashboard/services/youtube_watch.py`; any new `code` in `server.json`; `WatchApp.test.tsx` handlers; [../dashboard/watch-backend.md](../dashboard/watch-backend.md) |
| Change what the home page shows | `Home` in `spa/src/watch/YouTubeSection.tsx` | `watch.json` `home.*`; `WatchApp.test.tsx` |
| Change channel pages | `ChannelView`, `ChannelHeader` in `YouTubeSection.tsx` | `watch.json` `channel.*`; `WatchApp.test.tsx` |
| Change search (my videos or YouTube) | `WatchHome` (form), `CatalogResults` in `YouTubeSection.tsx`, `YouTubeResults.tsx` | `watch.json` `search.*`; backend search budget ([../dashboard/watch-backend.md](../dashboard/watch-backend.md)) |
| Change the player or the events it reports | `spa/src/watch/PlayerDialog.tsx`, `spa/src/watch/player.ts` (`runPlayer`), `spa/src/watch/youtubePlayer.ts` | `PlayerDialog.test.tsx`, `player.test.ts`, `youtubePlayer.test.ts`; `EVENTS` in `dashboard/services/youtube_watch.py`; the e2e stub in `seed_watch()` |
| Change the embed host or player parameters | `EMBED_HOST`, `playerVars` in `youtubePlayer.ts` | `WATCH_CSP` `frame-src` in `dashboard/watch_page.py`; the proxy's embed check ([../features/youtube.md](../features/youtube.md)) |
| Load images from another host | — | `img-src` in `WATCH_CSP` (`dashboard/watch_page.py`) |
| Change "My requests" | `spa/src/watch/RequestsCard.tsx` (`RequestsPage`) | `watch.json` `requests.*`; `WatchApp.test.tsx` |
| Change Manage (take things off the page) | `spa/src/watch/ManagePanel.tsx`, the hide button in `ChannelView` | `watch.json` `manage.*`; `WatchApp.test.tsx` |
| Change video tiles | `spa/src/watch/VideoCard.tsx`, `PlayableCard.tsx` | `WatchApp.test.tsx` |
| Change the "not ready" explanations | `YouTubeSection` in `YouTubeSection.tsx`, `watch.json` `not_ready.*`; the order is the server's (`watch_viewer.availability()`) | `WatchApp.test.tsx` › "explains why nothing plays" |
| Change the page's headers | `_harden()` / `WATCH_CSP` in `dashboard/watch_page.py` | `tests/test_watch_api.py::test_watch_page_has_its_own_csp_and_referrer_policy`, [../security/overview.md](../security/overview.md) |
| Change the e2e data | `seed_watch()` in `dashboard/e2e_server.py` | `spa/e2e/watch.spec.ts`, `spa/e2e/youtube.spec.ts` |

## Entry, serving and identity

| Piece | Detail |
|---|---|
| `spa/watch.html` | `<title>OptiGate Watch</title>`, `<meta name="referrer" content="origin">`, favicon from `/static/icons/`, `#root`, `<noscript>` text, module script `/src/watch/main.tsx` |
| `spa/src/watch/main.tsx` | Imports `@/i18n/kidsPages`; creates a `QueryClient` (`retry: 1`, `refetchOnWindowFocus: false`); renders `QueryClientProvider` → `ThemeProvider` (shared `theme`) → `CssBaseline` → a full-height `Box` on `background.paper` → `WatchApp` under `StrictMode` |
| Vite | Input `watch` in `spa/vite.config.ts`; in development open `http://127.0.0.1:5173/app/watch.html` (Vite proxies `/watch/api` and `/watch/yt` to Flask) |
| `GET /watch` | `watch_page.watch_page()` sends `dist/watch.html` with `Cache-Control: no-store`, or a plain 503 when the build lacks it |
| Assets | Hashed JS/CSS under `/app/assets/`, served by `dashboard/spa_host.py` |
| `GET /watch/yt/<name>` | OptiGate's stored copies of `iframe_api.js` and `www-widgetapi.js` (`dashboard/services/youtube_assets.py`), so a Curated device never loads YouTube's script host |
| `/watch/api/v1/…` | The JSON API; writes need `Content-Type: application/json` and `X-OptiGate-Watch: 1`, else 403 `watch.bad_request` |
| Identity | No login: `youtube_watch.resolve_viewer(conn, request.remote_addr)` resolves the device from its IP binding, then its person. `/me` always answers (so the page can explain itself); every other read and write needs a Curated viewer |

Details of viewer resolution, the search budget and every endpoint: [../dashboard/watch-backend.md](../dashboard/watch-backend.md).

## App structure

```text
WatchApp                      GET /me
 ├─ pending → VideoGridSkeleton;  error → "can't be reached"
 ├─ h1 "Hi, <name>" (or "Watch");  origin_ok false → info alert linking watch_url
 └─ Sections: each entry of SECTIONS (sections.ts) whose key is in me.integrations;
    one fills the page, more get a tab each ("What to watch"); none → not_ready.no_sections
    └─ YouTubeSection (YouTubeSection.tsx), given me.integrations.youtube
        ├─ availability.reason = unknown | not_curated | needs_bump | blocked_now → warning alert only
        └─ WatchHome
      search form (role="search") · "My requests" button · "Manage"/"Done" button
      body = showRequests            → RequestsPage
           | query, mode 'youtube'   → YouTubeResults   (POST /youtube-search)
           | query, mode 'mine'      → CatalogResults   (GET /catalog/search, paged)
           | channel                 → ChannelView      (GET /channels/<id>, paged)
           | otherwise               → Home (GET /catalog; its long tabs are HomeVideos,
                                       GET /catalog/videos/<recent|shorts>, paged),
                                       or ManagePanel while managing
      PlayerDialog (when a video is playing) · Snackbar toast (5 s)
```

Arriving from the Kids Dashboard's "New for you": `/watch#channel=<id>` opens that channel and `/watch#video=<id>` plays that video, once `Home` has the catalogue and only when the id is among the person's own approved channels or directly approved videos (`useArrival` in `YouTubeSection.tsx`). The hash is read once and removed, so a reload or the back button does not open it again. Any other hash is ignored.

A section's availability comes from the server (`me.integrations`, `dashboard/services/watch_viewer.py` `availability()`), which checks, in order: device unknown → `unknown`; not switched on for the person → `not_curated`; not bump-enabled → `needs_bump`; blocked right now → `blocked_now` with `blocked_by` (`schedule`, `category` or `domain`, and the blocking schedule or category name). `YouTubeSection` words it from `watch.json` `not_ready.*`.

A section is a `WatchSection` (`sections.ts`): its registry `key`, a `Label` component for its tab, and a `Section` component given `{ me, availability }`. Another integration's section comes from its folder's `watch.ts` (`WATCH_FOLDERS`, [integration folders](../architecture/integration-folders.md)) and follows YouTube's in `SECTIONS`; the shell never names one.

`WatchHome` state:

| State | Type | Meaning |
|---|---|---|
| `playing` | `Video \| null` | The video open in `PlayerDialog` |
| `channel` | `Channel \| null` | The channel being browsed |
| `mode` | `'mine' \| 'youtube'` | Where the search box searches; the toggle only appears when `me.search.enabled` |
| `draft`, `query` | `string` | The text being typed, and the submitted search (max 100 characters, the server's limit) |
| `toast` | `string \| null` | Snackbar text (a translated server notice or error) |
| `managing` | `boolean` | Manage mode (home: `ManagePanel`; channel: per-tile Hide) |
| `showRequests` | `boolean` | "My requests" page |
| `homeSort`, `homeTab` | `'newest' \| 'oldest'`, `HomeTab` | Kept here so they survive a visit to a channel or a search |
| `youtube` | mutation | The live YouTube search (`watchActions.youtubeSearch`); errors become a toast |

Search behavior:

- Submitting closes any channel, Manage mode and "My requests", then shows results; "Back to my videos" clears the query.
- In YouTube mode a chip shows "N YouTube searches left today" (`remaining_today`, from the latest search response, else from `/me`), and the searches already made today (`search.today`) are chips that run the search again; the server answers those from its saved copy without using up a search.
- The "My requests" button reads "My requests (N waiting)" while requests are pending. Manage shows only at home or inside a channel.

Home (`Home`, data from `useCatalogQuery(sort)`):

- Channels as chips (opening a `ChannelView`); a "still fetching" alert while a newly approved channel has no videos yet (`syncing`).
- Up to five lists as tabs (`HomeTab`): `recent` ("All videos", whichever sort), `shorts` (only when `me.include_shorts`), `approved` (directly approved videos, sorted client-side), `favorites`, `history` (most recently watched first, whatever the sort). `recent` and `shorts` can be thousands of videos long: `HomeVideos` loads them a page at a time (`useHomeVideosQuery`), and their tab labels count from the catalog's `counts`. Empty lists are dropped; with one list left there are no tabs and the list keeps its heading.
- A sort toggle when there is more than one video to order; "Nothing to watch yet" when nothing is approved; a hint pointing at Manage when the viewer removed everything.

Channel (`ChannelView`): a header with the channel's banner (YouTube's crop suffix appended to `banner_url`) and icon, both decorative; newest/oldest sort (starts again from the first page); Videos, Shorts and Favorites tabs as on the home page, each shown only when it has something (counts and the channel's favorites from `useChannelSummaryQuery`, keyed under the catalog so a changed favorite or a hidden video fetches it again; no tabs when only one list has anything); videos load a page at a time as the viewer scrolls (`useChannelQuery`); while managing, each tile offers Hide (`watchActions.remove({ kind: 'video' })`, then the tile is taken out of every loaded list in place); an empty channel says whether it has no videos or hasn't been fetched yet (`synced`). When the channel's live streams are off for the viewer (`live_off`), `LiveStreamsNote.tsx` says so and offers "Check for live streams" (`watchActions.liveCheck`, only on a tap: it costs quota), then lists what is on air or coming up with "Ask to watch" (a `video` request) and "Ask for all live streams" (a `live` request); out of looks or quota, it shows the server's message.

Long lists (a channel, the home page's `recent` and `shorts`, "My videos" search) are `PagedVideos` over a TanStack `useInfiniteQuery`: 48 videos a page, drawn by `VirtualVideoGrid` (only the rows near the screen, window scrolling), which asks for the next page two rows before the end comes on screen and also offers a "Show more" button, a "Loading more" row and a clear end. A video seen on two pages (the list changed between requests) is shown once.

After the player closes, `refreshLoadedVideo()` waits 1.5 s for the player's last report, asks `GET /videos/<id>` for that one video's resume position, watched mark and favorite, and changes its tile in every loaded paged list in place (`changeLoadedVideo()`); only the catalog (the short lists) is fetched again.

## Components and modules

All in `spa/src/watch/`.

| File | Exports | Purpose |
|---|---|---|
| `main.tsx` | — | Entry and providers (above) |
| `WatchApp.tsx` | `WatchApp` (internal `Sections`) | The shell: greeting, address check, one section per integration (`sections` prop for tests) |
| `sections.ts` | `SECTIONS`, `WatchSection`, `WatchSectionProps` | The Watch page's sections, one per integration |
| `YouTubeSection.tsx` | `YouTubeSection`, `YouTubeLabel` (internal `WatchHome`, `Home`, `HomeVideos`, `ChannelView`, `ChannelHeader`, `CatalogResults`, `useArrival`) | YouTube's section and its views |
| `api.ts` | `watchApi`, `watchKeys`, query hooks, `changeLoadedVideo`, `refreshLoadedVideo`, `watchActions`, types | The Watch API client ([API client](#api-client)) |
| `PagedVideos.tsx` | `PagedVideos` | A list that loads a page at a time: placeholders while the first page loads, the given `empty` content when there is nothing, then `VirtualVideoGrid` over the loaded pages (each video once) |
| `VirtualVideoGrid.tsx` | `VirtualVideoGrid` | A grid that can be thousands of videos long: `@tanstack/react-virtual`'s `useWindowVirtualizer` draws only the rows near the screen (2/3/4 columns, `useColumns()` from `columns.ts`), loads more as the end comes near, offers "Show more", and announces how many videos are shown; uses `usePageOffsetTop` from `spa/src/hooks/` |
| `PlayerDialog.tsx` | `PlayerDialog` | One video in YouTube's embedded player inside a dialog ([Player](#player)) |
| `player.ts` | `WatchPlayer`, `PlayerKind`, `PlayerCallbacks`, `PlayerItem`, `PlayerState`, `PlayerEvent`, `runPlayer`, `PROGRESS_MS` | The player interface every section's player implements, and the one way a player is run |
| `youtubePlayer.ts` | `youtubePlayer` (YouTube's `PlayerKind`), `loadYouTubeApi`, `EMBED_HOST`, `API_SCRIPT`, `PLAYER_STATE`, `YT*` types, `resetYouTubeApiForTests` | The IFrame API loader, the small typed subset of `YT.Player` used, and YouTube's player |
| `VideoCard.tsx` | `VideoCard`, `CardVideo`, `PlayButton` | A video tile: thumbnail (decorative), progress bar (full once watched, else resume/duration, or half when the length is unknown), title, channel and duration, "Carries on from m:ss", posted date; an optional favorite star (`aria-pressed`); `actions` replace tap-to-play for search results |
| `PlayableCard.tsx` | `PlayableCard` | A `VideoCard` that plays on tap and toggles the favorite (`watchActions.setFavorite`), showing the new state at once and changing that tile in every loaded list (`changeLoadedVideo()`) |
| `VideoGrid.tsx` | `VideoGrid` | A section with an optional `h2` and a 2/3/4-column grid |
| `columns.ts` | `GRID_COLUMNS`, `columnsTemplate`, `useColumns` | The one set of column steps (2/3/4 at xs/sm/md) every video grid and the skeleton use |
| `VideoDescription.tsx` | `VideoDescription`, `DescriptionButton` | The video's description under the player (plain text; only http(s) addresses become links, opened in a new tab); a "Description ↓" button in the dialog's actions scrolls to it. Neither renders when there is no description |
| `YouTubeResults.tsx` | `YouTubeResults` | Live/cached/saved YouTube search results: a "saved results" notice (worded by `search.reason`), best/newest/oldest sort, Watch for approved results, otherwise "Ask to watch" and "Ask for this channel" (disabled once asked) |
| `RequestsCard.tsx` | `RequestsPage` | "My requests": each request's title, kind ("Live stream" for a stream, "All live streams" for a `live` request), status chip ("Missed: the stream has passed" when `expired`) and parent's note; Cancel a pending one, Dismiss an answered one, "Dismiss all answered" when more than one is answered |
| `ManagePanel.tsx` | `ManagePanel` | Manage mode at home: remove a channel or a directly approved video from the viewer's own page, and put removed ones back; changes nothing for anyone else |
| `SortSelect.tsx` | `SortSelect` | Toggle buttons over `options` (default newest/oldest; search results add "Best match") |
| `Loading.tsx` | `VideoGridSkeleton`, `ListSkeleton` | Grey placeholder tiles/rows with a `role="status"` text ("Loading…" or a given label) |
| `icons.tsx` | `RequestsIcon`, `ManageIcon`, `StarIcon`, `StarOutlineIcon`, `DoneIcon` | Inline Material Design SVG paths through MUI `SvgIcon` (no icon package in this app); decorative |
| `useWatchServerText.ts` | `useWatchServerText` | Translates a server message ([i18n](#i18n)) with `serverMessageText()` from `spa/src/i18n/serverMessage.ts`, as the admin SPA's `useServerText()` does, without the household zone |
| `sort.ts` | `VideoSort`, `sortByDate()` | Client-side date sort; undated videos last; `best` keeps the given order |
| `format.ts` | `formatPosted()`, `formatDuration()` | "Oct 3, 2026" (`Intl.DateTimeFormat`, `dateStyle: 'medium'`) and "4:05" / "1:02:03"; `null` when unknown |
| `links.ts` | `TextPart`, `linkParts()` | Splits text into plain parts and http(s) links; anything that doesn't parse as an http(s) URL stays text; trailing sentence punctuation is not part of a link |

## API client

`spa/src/watch/api.ts` creates `watchApi = pageClient('/watch/api/v1', 'X-OptiGate-Watch')` (`spa/src/api/client.ts`, shared with the Kids Dashboard's `kidsApi`): 30 s timeout, `X-OptiGate-Watch: 1` on every request, every failure an `ApiError`. There is no CSRF token and no 401 handling.

### Reads

| Hook | Request | Key | Notes |
|---|---|---|---|
| `useMeQuery()` | `GET /me` | `watchKeys.me` | Always answers |
| `useCatalogQuery(sort = 'newest')` | `GET /catalog?sort=` | `[...watchKeys.catalog, sort]` | Keeps the previous data while a new sort loads |
| `useChannelQuery(channelId, list, sort)` | `GET /channels/<id>?list=&page=&sort=` | `watchKeys.channel(id, list, sort)` | Infinite query (`useVideoPagesQuery`): pages start at 0, `getNextPageParam` = `next_page` |
| `useChannelSummaryQuery(channelId, sort)` | `GET /channels/<id>/summary?sort=` | `watchKeys.channelSummary(id, sort)` (under `watchKeys.catalog`) | The channel page's tab counts and favorites |
| `useHomeVideosQuery(list, sort, enabled)` | `GET /catalog/videos/<recent\|shorts>?page=&sort=` | `watchKeys.homeVideos(list, sort)` | Infinite query; the home page's long tabs |
| `useCatalogSearchQuery(q, sort)` | `GET /catalog/search?q=&page=&sort=` | `watchKeys.catalogSearch(q, sort)` | Infinite query, only while `q` isn't blank |
| `useRequestsQuery()` | `GET /requests` | `watchKeys.requests` | Answers `{ items: KidRequest[] }` |
| `useDescriptionQuery(videoId)` | `GET /videos/<id>/description` | `watchKeys.description(id)` | `staleTime` 1 h, no retry; `''` when there is none |
| `restrictedModeSeen(videoId)` | `GET /videos/<id>/problem` | none (a plain call) | After the player fails: `true` when the server saw Restricted Mode on this device. Asks again once after `problemRetryMs` (2 s; `setProblemRetryForTests()`); any error is `false` |

`PAGED_LIST_KEYS` (`['watch', 'channel']`, `['watch', 'home-videos']`, `['watch', 'catalog-search']`) are the prefixes of the paged lists. They can be thousands of videos long, so they are never fetched again when one video changes: `changeLoadedVideo(queryClient, videoId, change)` rewrites that video in every loaded page (`change` returning `null` takes it out) and refetches only `watchKeys.catalog`; `refreshLoadedVideo()` feeds it the server's answer from `GET /videos/<id>`.

### Writes (`watchActions`)

| Function | Request | Answer |
|---|---|---|
| `youtubeSearch(q)` | `POST /youtube-search` `{ q }` | `SearchResponse` |
| `request({ kind, target_id })` | `POST /requests` | the `Notice` (201) |
| `cancelRequest(id)` | `POST /requests/<id>/cancel` `{}` | `Notice` |
| `dismissRequest(id)` | `POST /requests/<id>/dismiss` `{}` | `Notice` |
| `dismissAnswered()` | `POST /requests/dismiss-answered` `{}` | `Notice` |
| `setFavorite(videoId, favorite)` | `POST /favorites` `{ video_id, favorite }` | `{ favorite }` |
| `remove({ kind, target_id })` | `POST /removed` | `Notice` |
| `putBack({ kind, target_id })` | `POST /removed/restore` | `Notice` |
| `event(videoId, event, position)` | `POST /events` `{ video_id, event, position }` via `fetch` with `keepalive: true` and the Watch header | nothing; errors are swallowed (best-effort history) |

Writes are plain `useMutation`s in the components. Requests, Manage and Hide toast the translated notice (or error) and invalidate what changed: `watchKeys.requests` after asking, cancelling or dismissing, every `['watch']` query after Manage or Hide. The favorite star updates silently and changes the tile in place (`changeLoadedVideo()`).

### Types

| Type | Shape |
|---|---|
| `Me` | `watch_url`, `origin_ok`, `known`; when known: `name`, `stage`, `bump_ok`, `blocked_now`, `blocked_by: { kind: 'schedule' \| 'category' \| 'domain', name } \| null`, `include_shorts`, `search: SearchState` |
| `SearchState` | `enabled`, `daily_limit`, `remaining_today`, `live_available`, `reason: SearchUnavailableReason \| null`, `retention_days`, `today?: string[]` |
| `SearchUnavailableReason` | `'disabled' \| 'daily_limit' \| 'not_configured' \| 'quota_exhausted'` |
| `Video` | `video_id`, `title`, `channel_id`, `channel_title`, `thumbnail_url`, `published_at`, `duration_seconds`, `is_short`, and per viewer `resume_seconds?`, `watched?`, `favorite?` |
| `Channel` | `channel_id`, `title`, `thumbnail_url` |
| `Catalog` | `channels`, `recent`, `shorts`, `counts?: { recent, shorts }`, `approved_videos`, `favorites?`, `history?`, `syncing?`, `removed: { channels, videos }` |
| `VideoPage` | `videos`, `next_page: number \| null` |
| `ChannelPage` | `VideoPage` plus `channel` (+ `synced?`, `banner_url?`) |
| `HomeList`, `DateSort` | `'recent' \| 'shorts'`, `'newest' \| 'oldest'` |
| `SearchResult` | `video_id`, `title`, `channel_id`, `channel_title`, `thumbnail_url`, `published_at`, `resume_seconds?`, `watched?`, `approved`, `requested`, `channel_requested` |
| `SearchResponse` | `source: SearchSource`, `results`, `search: SearchState` |
| `SearchSource` | `'live' \| 'cache' \| 'saved'` |
| `KidRequest` | `id`, `kind: 'video' \| 'channel'`, `target_id`, `title`, `channel_title`, `thumbnail_url`, `status: RequestStatus`, `parent_note`, `created_at`, `decided_at` |
| `RequestStatus` | `'pending' \| 'approved' \| 'declined'` |
| `RemovableKind` | `'video' \| 'channel'` |

## Player

`runPlayer(kind, mount, item, report, onFailed, options?)` (`spa/src/watch/player.ts`) runs one item in any service's player. A `PlayerKind` has `load()` (its script, once) and `create(mount, item, callbacks)`, which returns a `WatchPlayer`: `shownId()`, `currentTime()`, `show(id)`, `destroy()`. The player calls back `onState(player, 'playing' | 'paused' | 'ended' | 'other')` and `onError()`. `runPlayer`:

- loads the script, then makes the player unless it was stopped meanwhile; a script failure or a player error calls `onFailed`;
- on every state change, if `shownId()` is not the item opened, reports `unapproved` for the shown id (with no position) and calls `show()` with the approved one;
- with `options.onClosed`, for a service whose player can change what it shows by itself, it closes instead: anything else shown, or nothing once it has played (reported as `''`; before that its script may not know yet), destroys the player, stops reporting and calls `onClosed`;
- returns the clean-up, which also has `check()`: the same check on demand, for a page that checks on a timer too; it does nothing before the player's first state;
- `playing` reports `play` and starts a 30 s `progress` interval (`PROGRESS_MS`); `paused` / `ended` stop it and report `pause` / `end`. These reports carry `currentTime()` as the position;
- on `pagehide`, and when stopped while playing, reports `pause`; stopping destroys the player.

`youtubePlayer` (`spa/src/watch/youtubePlayer.ts`) is YouTube's: `load()` is `loadYouTubeApi()`, and `create()` makes `new YT.Player(mount, { host: EMBED_HOST, videoId, width: '100%', height: '100%', playerVars: { rel: 0, playsinline: 1, enablejsapi: 1, origin: window.location.origin, start? } })`, mapping `YT.PlayerState` `PLAYING` / `PAUSED` / `ENDED` to the states above and `getVideoData().video_id` to `shownId()`.

`loadYouTubeApi()` resolves at once when `window.YT.Player` already exists. Otherwise it creates one shared promise: it chains any existing `window.onYouTubeIframeAPIReady`, appends `<script src="/watch/yt/iframe_api.js" async>` (`API_SCRIPT`), resolves when YouTube calls back, rejects if the callback comes without a `Player`, and on a script error forgets the promise so a later call can retry.

`PlayerDialog({ video, onClose, below?, actions? })`:

- A dialog titled with the video title, full screen at 600 px wide or less; the player box is 16:9, or 9:16 for a Short (`is_short === 1`), at most 75 % of the viewport height. A skeleton and "Loading the video…" sit under it until YouTube draws the iframe; a load or player error shows "This video can't play right now." It then asks `restrictedModeSeen(videoId)` (`GET /videos/<id>/problem`, once more after 2 s on a no); a yes swaps the text for `player.restricted_mode`, "YouTube's Restricted Mode is turned on for this device…". That check is its own effect, keyed on the failure: the message replaces the player's box, which ends the player's effect.
- The player is run in an effect once the host element exists: `runPlayer(youtubePlayer, mount, { id: videoId, start }, watchActions.event, …)`. `start` is `floor(video.resume_seconds)` when positive, so the video carries on where the viewer left it. Cleanup stops it and removes its element.
- The host element is held in state through a callback ref, because the dialog content mounts in a portal after the first effect has run; the effect depends only on that element and `videoId`, so a refetched list with a new resume position doesn't rebuild a playing player.

`WatchHome` passes `VideoDescription` as `below` and `DescriptionButton` as `actions`. What the proxy and the backend do with the events (history, resume, Activity flag for `unapproved`) is in [../dashboard/watch-backend.md](../dashboard/watch-backend.md) and [../features/youtube.md](../features/youtube.md).

## i18n

- Namespace `watch` (`spa/src/i18n/locales/en/watch.json`): `title`, `hello`, `loading`, `errors.*`, `origin.*`, `not_ready.*` (incl. `blocked_by.schedule|category|domain` and `no_sections`), `sections.*` (the tab list's label and each section's name), `search.*` (incl. plural `left_*`), `home.*`, `channel.*`, `video.*`, `player.*`, `requests.*` (incl. plural `jump_waiting_*`), `manage.*`, `sort.*`. It is in both `spa/src/i18n/index.ts` (which types every key) and `kidsPages.ts`.
- `useWatchServerText()` translates a server `code` from the shared `server` namespace through `looseT()`, falling back to the trimmed English text, with `params`. Unlike the admin `useServerText()`, it never calls `GET /api/v1/meta` (a kid's device can't) and does no time-zone formatting (the Watch API sends no timestamps in params).
- Dates in tiles use `formatPosted(published_at, i18n.language)`; durations use `formatDuration()`.

## Loading and empty states

| Situation | What shows |
|---|---|
| `/me` loading | `VideoGridSkeleton` (status text "Loading…", eight grey tiles) |
| `/me` failed | "OptiGate can't be reached right now…" |
| Not ready | The matching `not_ready` sentence, nothing else |
| Home, channel or "my videos" search loading | `VideoGridSkeleton` (label "Loading <channel>…" or "Searching…" where it applies) |
| YouTube search running | `VideoGridSkeleton` labelled "Searching…" |
| "My requests" loading | `ListSkeleton` |
| Player loading | Skeleton with "Loading the video…" under the iframe |
| Player failed | "This video can't play right now.", or the Restricted Mode sentence when `/videos/<id>/problem` says so |
| Description loading | Three skeleton lines with a "Loading…" status |
| Nothing approved | "Nothing to watch yet. Search for something and ask a parent!" |
| Channel being fetched | "OptiGate is still fetching …" (home `syncing`, or channel `synced: false`) |
| No search results | "Nothing found." |
| A list failed | "Something went wrong. Try again." |

## Tests

| File | Covers |
|---|---|
| `spa/src/watch/WatchApp.test.tsx` | The whole app against MSW handlers for `/watch/api/v1/*` (YouTube's player script is mocked so it never loads): a tab per section when there are several (with a made-up second section) and only the sections the server reports, not-ready explanations, unreachable, canonical-address link, catalogue and tabs, "My requests" (cancel, dismiss), today's searches, Manage (remove, put back, hide inside a channel), channel paging, sort and banner, placeholders, description links, progress bars, favorites and history, my-videos search, YouTube search hidden when off, saved results and asking |
| `spa/src/watch/VirtualVideoGrid.test.tsx` | The virtual grid: rows of two on a narrow screen and the announced count, asking for more as the end nears or from the button, no second request while one is loading, and where a long list ends |
| `spa/src/watch/PlayerDialog.test.tsx` | A fake `window.YT.Player`: nocookie host and `rel: 0`, play/pause/end reports, undoing a switch to another video, pause on close, player and script failures, the Restricted Mode message (asked again once, kept usual on an error), resume position |
| `spa/src/watch/player.test.ts` | `runPlayer()` over a made-up service's player: play, progress and end, undoing a switch, closing instead with `onClosed` (also for a player showing nothing once playing), `check()` on demand, pause on stop and `pagehide`, script failure, no player when stopped before the script loads |
| `spa/src/watch/youtubePlayer.test.ts` | `loadYouTubeApi()`: one script, immediate resolve when loaded, reject without a `Player`, retry after a script error |
| `spa/src/watch/format.test.ts`, `links.test.ts` | `formatDuration`, `formatPosted`; `linkParts` |
| `spa/e2e/watch.spec.ts` | Without an admin session: the greeting, the canonical-address link (`127.0.0.1` isn't the canonical address), axe, playing an approved video, scrolling a 150-video back catalogue to its end (desktop and phone), a YouTube search answered with saved results, asking to watch, and the request waiting on "My requests" |
| `spa/e2e/youtube.spec.ts` › "a kid request from the Watch page can be declined with a note" | A request created through the Watch API (with the header), declined from the admin page |
| `tests/test_watch_api.py` | The backend: viewer rules, header rule, catalogue, search, requests, events, page headers |

`seed_watch()` in `dashboard/e2e_server.py` (enabled by `E2E_SEED=…,watch` in `spa/playwright.config.ts`) turns the household switch on and creates a Curated person whose bump-enabled device is bound to `127.0.0.1` (the Playwright client), one approved channel with two videos, a Short and a 150-video back catalogue (several pages), one saved search result, an API key, today's quota and search allowance marked used up, and a stub IFrame API stored as both `/watch/yt/` scripts, so an e2e run plays, searches and asks without reaching YouTube.

## Gotchas

- **Never use admin-only code in the Watch app.** `useServerText()`, `useHouseholdZone()`, `useMetaQuery()` and every `api/endpoints/*` hook call `/api/v1`, which a kid's device can't reach; `AppLink` and router links need a router the app doesn't have; `useConfirm()` and `pushNotice()` need the `ConfirmDialog` and `Notifier` that only the admin `App` mounts (a confirm would never resolve). Use `watchApi`, `useWatchServerText()` and the local `Snackbar`.
- **Every Watch write needs JSON and `X-OptiGate-Watch: 1`.** `watchApi` sends the header on every request and `watchActions.event` adds it to its `fetch`; any other client is refused with 403. No CORS preflight is ever answered, so another site can't send it. Guard: `tests/test_watch_api.py::test_writes_need_the_watch_header_and_json`.
- **The page must hand the player its origin as the Referer.** Both the `<meta name="referrer" content="origin">` in `spa/watch.html` and the server's `Referrer-Policy: origin` are required: the proxy's embed check and YouTube's own check reject an embed without it. Guard: `tests/test_watch_api.py::test_watch_page_has_its_own_csp_and_referrer_policy`.
- **The player embeds only from `www.youtube-nocookie.com`.** `WATCH_CSP` allows frames from that host alone, and the proxy's embed rules expect it; changing `EMBED_HOST` means changing both. Guard: `spa/src/watch/PlayerDialog.test.tsx` › "embeds from the nocookie host without related videos from other channels".
- **The IFrame API script is OptiGate's copy, never YouTube's URL.** A Curated device doesn't reach YouTube's script host, and `script-src 'self'` would block it anyway. Guard: `spa/src/watch/player.test.ts` › "adds the script once and resolves when YouTube calls back".
- **The player watches itself.** Any state change showing a video id other than the opened one is reported as `unapproved` and switched back; keep that check first in `onStateChange`. Guard: `PlayerDialog.test.tsx` › "reports and undoes a switch to a different video".
- **The player's host is a callback ref in state, not `useRef`.** The dialog content mounts in a portal after the component's first effect, so a plain ref is still `null` there and the player would never load.
- **The player effect must not depend on `start`.** Lists refetch with new resume positions while a video plays; rebuilding the player would restart it. The `react-hooks/exhaustive-deps` disable comment on that effect marks the omission on purpose; no test covers it (`PlayerDialog.test.tsx` › "carries on from where the viewer left the video" checks only the start position).
- **A new paged list must join `PAGED_LIST_KEYS`.** Paged lists are changed in place, never fetched again, when one video changes (a favorite, Hide, the player closing). A list missing from `PAGED_LIST_KEYS` in `spa/src/watch/api.ts` keeps stale tiles until the page reloads.
- **The tile refresh waits 1.5 s after the player closes.** Earlier, the player's last progress report may not have arrived and the tile would show a stale resume position.
- **A virtual list needs to know where it starts on the page.** `VirtualVideoGrid` (and `DataTable`'s `virtual` mode) scroll with the window, so they measure their own offset with `usePageOffsetTop()`, which re-measures when anything above them changes height. Guard: `spa/src/watch/VirtualVideoGrid.test.tsx`.
- **Only http(s) text in a description becomes a link.** `linkParts()` parses each candidate with `new URL` and keeps any other scheme as text; links open in a new tab, where OptiGate's filtering applies as for any site. Guard: `spa/src/watch/links.test.ts` › "never links another scheme or a broken address".
- **The app paints on `background.paper`.** The theme's secondary text meets WCAG AA contrast only on the paper surface. Guard: `expectNoA11yViolations()` in `spa/e2e/watch.spec.ts`.
- **Both e2e projects share one database.** The spec doesn't cancel its request (the other project may be looking at it) and tolerates finding it already asked.

import {
  type InfiniteData,
  type QueryClient,
  useInfiniteQuery,
  useQuery,
} from '@tanstack/react-query';

import { pageClient } from '@/api/client';
import type { Notice } from '@/api/types';

import type { PlayerEvent } from './player';

/** The Watch app's own client (dashboard/watch_page.py refuses writes
 *  without X-OptiGate-Watch). */
export const watchApi = pageClient('/watch/api/v1', 'X-OptiGate-Watch');

export type SearchUnavailableReason =
  'disabled' | 'daily_limit' | 'not_configured' | 'quota_exhausted';

export interface SearchState {
  enabled: boolean;
  daily_limit: number;
  remaining_today: number;
  live_available: boolean;
  reason: SearchUnavailableReason | null;
  retention_days: number;
  /** What the viewer already searched YouTube for today, newest first.
   *  Opening one again is answered from the saved copy and costs nothing. */
  today?: string[];
}

export interface Me {
  watch_url: string;
  origin_ok: boolean;
  known: boolean;
  name?: string;
  stage?: string | null;
  bump_ok?: boolean;
  /** YouTube is blocked right now by a schedule, category or domain rule. */
  blocked_now?: boolean;
  /** What is blocking it, so the page can say why. */
  blocked_by?: { kind: 'schedule' | 'category' | 'domain'; name: string } | null;
  include_shorts?: boolean;
  search?: SearchState;
  /** Per integration on the Watch page: whether its section plays here, else why. */
  integrations: Record<string, SectionAvailability>;
}

export interface SectionAvailability {
  available: boolean;
  reason: 'unknown' | 'not_curated' | 'needs_bump' | 'blocked_now' | null;
  blocked_by: { kind: 'schedule' | 'category' | 'domain'; name: string } | null;
}

export interface Video {
  video_id: string;
  title: string;
  channel_id: string;
  channel_title: string | null;
  thumbnail_url: string | null;
  published_at: string | null;
  duration_seconds: number | null;
  is_short: number | null;
  /** A live stream: on air, scheduled, or the recording of a past one (internal #171). */
  live_state?: LiveState | null;
  /** When the stream started, or is scheduled to. */
  live_starts_at?: string | null;
  /** Where the viewer left this video, to carry on from (0 = from the start). */
  resume_seconds?: number;
  /** The viewer watched it to the end. */
  watched?: boolean;
  /** It is one of the viewer's own favorites. */
  favorite?: boolean;
}

export type LiveState = 'live' | 'upcoming' | 'ended';

export interface Channel {
  channel_id: string;
  title: string;
  thumbnail_url: string | null;
}

export type RemovableKind = 'video' | 'channel';

export interface Catalog {
  channels: Channel[];
  /** Streams on air now. */
  live?: Video[];
  recent: Video[];
  shorts: Video[];
  approved_videos: Video[];
  /** How many videos each paged home list holds in all. */
  counts?: { recent: number; shorts: number };
  /** The viewer's own favorites, and what they watched (most recent first). */
  favorites?: Video[];
  history?: Video[];
  /** One of the viewer's channels hasn't had its videos fetched yet. */
  syncing?: boolean;
  /** What the viewer took off their own page and could put back. */
  removed: { channels: Channel[]; videos: Video[] };
}

/** One page of a list that loads more as the viewer scrolls (internal #154). */
export interface VideoPage {
  videos: Video[];
  /** null at the end of the list. */
  next_page: number | null;
}

export interface ChannelPage extends VideoPage {
  /** `synced` false: its videos haven't been fetched from YouTube yet.
   *  `live_off`: its live streams are off for the viewer, who can look for
   *  them and ask (internal #310); `live_requested`: they already asked. */
  channel: Channel & {
    synced?: boolean;
    banner_url?: string | null;
    live_off?: boolean;
    live_requested?: boolean;
  };
  /** Its streams on air or coming up; on the first page only. */
  live?: Video[];
}

/** A channel page's tabs: how long each list is, and the viewer's
 *  favorites from the channel. */
export interface ChannelSummary {
  counts: Record<ChannelList, number>;
  favorites: Video[];
}

export type HomeList = 'recent' | 'shorts';
export type ChannelList = 'videos' | 'shorts';
export type DateSort = 'newest' | 'oldest';

export interface SearchResult {
  video_id: string;
  title: string;
  channel_id: string;
  channel_title: string | null;
  thumbnail_url: string | null;
  published_at: string | null;
  live_state?: LiveState | null;
  live_starts_at?: string | null;
  resume_seconds?: number;
  watched?: boolean;
  approved: boolean;
  requested: boolean;
  channel_requested: boolean;
}

export type SearchSource = 'live' | 'cache' | 'saved';

export interface SearchResponse {
  source: SearchSource;
  results: SearchResult[];
  search: SearchState;
}

/** A stream found by "Check for live streams" (internal #310). */
export interface LiveStream extends Video {
  requested: boolean;
  approved: boolean;
}

export interface LiveCheck {
  streams: LiveStream[];
  /** All live streams from the channel were asked for already. */
  live_requested: boolean;
}

export type RequestStatus = 'pending' | 'approved' | 'declined';

/** 'live': all live streams from a channel (internal #310). */
export type RequestKind = 'video' | 'channel' | 'live';

export interface KidRequest {
  id: number;
  kind: RequestKind;
  target_id: string;
  title: string;
  channel_title: string | null;
  thumbnail_url: string | null;
  status: RequestStatus;
  parent_note: string | null;
  created_at: string;
  decided_at: string | null;
  /** A stream asked for while on air or coming up. */
  live_state?: 'live' | 'upcoming' | null;
  live_starts_at?: string | null;
  /** Nobody answered before the upcoming stream had passed. */
  expired?: boolean;
}

export const watchKeys = {
  me: ['watch', 'me'] as const,
  catalog: ['watch', 'catalog'] as const,
  channel: (channelId: string, list: ChannelList, sort: string) =>
    ['watch', 'channel', channelId, list, sort] as const,
  // Under the catalog's key, so a changed favorite fetches it again too.
  channelSummary: (channelId: string, sort: string) =>
    ['watch', 'catalog', 'channel', channelId, sort] as const,
  homeVideos: (list: HomeList, sort: string) => ['watch', 'home-videos', list, sort] as const,
  catalogSearch: (q: string, sort: string) => ['watch', 'catalog-search', q, sort] as const,
  requests: ['watch', 'requests'] as const,
  description: (videoId: string) => ['watch', 'description', videoId] as const,
};

/** Key prefixes of the lists that load a page at a time. They can be
 *  thousands of videos long, so they are changed in place, never fetched
 *  again, when one video changes. */
const PAGED_LIST_KEYS = [
  ['watch', 'channel'],
  ['watch', 'home-videos'],
  ['watch', 'catalog-search'],
] as const;

/** Change one video in every paged list already loaded; `change`
 *  returning null takes it out. The catalog (the short lists: favorites,
 *  history, approved) is fetched again, which is one small request. */
export async function changeLoadedVideo(
  queryClient: QueryClient,
  videoId: string,
  change: (video: Video) => Video | null,
): Promise<void> {
  const changePage = <T extends VideoPage>(page: T): T => ({
    ...page,
    videos: page.videos.flatMap((video) => {
      const next = video.video_id === videoId ? change(video) : video;
      return next ? [next] : [];
    }),
  });

  for (const queryKey of PAGED_LIST_KEYS) {
    queryClient.setQueriesData<InfiniteData<VideoPage>>({ queryKey }, (data) =>
      data ? { ...data, pages: data.pages.map(changePage) } : data,
    );
  }

  await queryClient.invalidateQueries({ queryKey: watchKeys.catalog });
}

/** Where the viewer left one video, straight from the server. */
interface VideoProgress {
  resume_seconds: number;
  watched: boolean;
  favorite: boolean;
}

// The proxy logs a video's rows just after answering, so its row can land
// after the player has already failed: a "no" is asked once more.
let problemRetryMs = 2000;

/** Tests only: how long restrictedModeSeen() waits before asking again. */
export function setProblemRetryForTests(ms: number): void {
  problemRetryMs = ms;
}

/** Whether YouTube's Restricted Mode is why the player failed (internal #336): the
 *  proxy saw this device open a video through Restricted Mode's address.
 *  Any error counts as no, so the page keeps its usual message. */
export async function restrictedModeSeen(videoId: string): Promise<boolean> {
  const url = `/videos/${encodeURIComponent(videoId)}/problem`;
  for (let attempt = 0; attempt < 2; attempt += 1) {
    if (attempt > 0) await new Promise((resolve) => setTimeout(resolve, problemRetryMs));
    try {
      if ((await watchApi.get<{ restricted_mode: boolean }>(url)).data.restricted_mode) return true;
    } catch {
      return false;
    }
  }
  return false;
}

/** After the player closes: bring one video's tile up to date everywhere. */
export async function refreshLoadedVideo(queryClient: QueryClient, videoId: string): Promise<void> {
  const { resume_seconds, watched, favorite } = (
    await watchApi.get<VideoProgress>(`/videos/${encodeURIComponent(videoId)}`)
  ).data;

  await changeLoadedVideo(queryClient, videoId, (video) => ({
    ...video,
    resume_seconds,
    watched,
    favorite,
  }));
}

export function useMeQuery() {
  return useQuery({
    queryKey: watchKeys.me,
    queryFn: async () => (await watchApi.get<Me>('/me')).data,
  });
}

/** `watchKeys.catalog` is the prefix of every sort's key, so invalidating
 *  it refreshes whichever one is shown. */
export function useCatalogQuery(sort: 'newest' | 'oldest' = 'newest') {
  return useQuery({
    queryKey: [...watchKeys.catalog, sort],
    queryFn: async () => (await watchApi.get<Catalog>('/catalog', { params: { sort } })).data,
    placeholderData: (previous) => previous,
  });
}

/** A list of videos fetched a page at a time; `fetchNextPage` adds the next. */
function useVideoPagesQuery<T extends VideoPage>(
  queryKey: readonly unknown[],
  url: string,
  params: Record<string, string>,
  enabled = true,
) {
  return useInfiniteQuery({
    queryKey,
    queryFn: async ({ pageParam }) =>
      (await watchApi.get<T>(url, { params: { ...params, page: pageParam } })).data,
    initialPageParam: 0,
    getNextPageParam: (last) => last.next_page,
    enabled,
  });
}

export function useChannelQuery(channelId: string, list: ChannelList, sort: DateSort) {
  return useVideoPagesQuery<ChannelPage>(
    watchKeys.channel(channelId, list, sort),
    `/channels/${encodeURIComponent(channelId)}`,
    { list, sort },
  );
}

export function useChannelSummaryQuery(channelId: string, sort: DateSort) {
  return useQuery({
    queryKey: watchKeys.channelSummary(channelId, sort),
    queryFn: async () =>
      (
        await watchApi.get<ChannelSummary>(`/channels/${encodeURIComponent(channelId)}/summary`, {
          params: { sort },
        })
      ).data,
    placeholderData: (previous) => previous,
  });
}

/** The videos, or the Shorts, from every one of the viewer's channels. */
export function useHomeVideosQuery(list: HomeList, sort: DateSort, enabled: boolean) {
  return useVideoPagesQuery<VideoPage>(
    watchKeys.homeVideos(list, sort),
    `/catalog/videos/${list}`,
    { sort },
    enabled,
  );
}

export function useCatalogSearchQuery(q: string, sort: DateSort) {
  return useVideoPagesQuery<VideoPage>(
    watchKeys.catalogSearch(q, sort),
    '/catalog/search',
    { q, sort },
    q.trim() !== '',
  );
}

/** The video's own description ('' when it has none or it couldn't be fetched). */
export function useDescriptionQuery(videoId: string) {
  return useQuery({
    queryKey: watchKeys.description(videoId),
    queryFn: async () =>
      (
        await watchApi.get<{ description: string }>(
          `/videos/${encodeURIComponent(videoId)}/description`,
        )
      ).data.description,
    staleTime: 60 * 60 * 1000,
    retry: false,
  });
}

export function useRequestsQuery() {
  return useQuery({
    queryKey: watchKeys.requests,
    queryFn: async () => (await watchApi.get<{ items: KidRequest[] }>('/requests')).data.items,
  });
}

export const watchActions = {
  youtubeSearch: async (q: string) =>
    (await watchApi.post<SearchResponse>('/youtube-search', { q })).data,
  request: async (input: { kind: RequestKind; target_id: string }) =>
    (await watchApi.post<{ notice: Notice }>('/requests', input)).data.notice,
  /** Look for a channel's live streams on air or coming up (internal #310). */
  liveCheck: async (channelId: string) =>
    (await watchApi.post<LiveCheck>(`/channels/${encodeURIComponent(channelId)}/live-check`, {}))
      .data,
  setFavorite: async (videoId: string, favorite: boolean) =>
    (await watchApi.post<{ favorite: boolean }>('/favorites', { video_id: videoId, favorite }))
      .data,
  /** Take back a request a parent hasn't answered yet. */
  cancelRequest: async (id: number) =>
    (await watchApi.post<{ notice: Notice }>(`/requests/${id}/cancel`, {})).data.notice,
  /** Hide an answered request from the viewer's own list. */
  dismissRequest: async (id: number) =>
    (await watchApi.post<{ notice: Notice }>(`/requests/${id}/dismiss`, {})).data.notice,
  dismissAnswered: async () =>
    (await watchApi.post<{ notice: Notice }>('/requests/dismiss-answered', {})).data.notice,
  /** Take one of the viewer's own channels or approved videos off their page. */
  remove: async (input: { kind: RemovableKind; target_id: string }) =>
    (await watchApi.post<{ notice: Notice }>('/removed', input)).data.notice,
  putBack: async (input: { kind: RemovableKind; target_id: string }) =>
    (await watchApi.post<{ notice: Notice }>('/removed/restore', input)).data.notice,
  /** Fire-and-forget; `keepalive` lets it finish while the page closes. */
  event: async (videoId: string, event: PlayerEvent, position: number | null): Promise<void> => {
    try {
      await fetch('/watch/api/v1/events', {
        method: 'POST',
        keepalive: true,
        headers: { 'Content-Type': 'application/json', 'X-OptiGate-Watch': '1' },
        body: JSON.stringify({ video_id: videoId, event, position }),
      });
    } catch {
      // Watch history is best-effort; the proxy's own logging is the record.
    }
  },
};

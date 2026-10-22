import {
  type InfiniteData,
  type QueryClient,
  useInfiniteQuery,
  useQuery,
} from '@tanstack/react-query';
import axios from 'axios';

import { ApiError } from '@/api/errors';
import type { Notice } from '@/api/types';

/** The Watch app's own client: no admin session, no CSRF token. Every
 *  request carries X-OptiGate-Watch (dashboard/watch_page.py refuses
 *  writes without it). */
export const watchApi = axios.create({
  baseURL: '/watch/api/v1',
  timeout: 30_000,
  headers: { Accept: 'application/json', 'X-OptiGate-Watch': '1' },
});

watchApi.interceptors.response.use(
  (response) => response,
  (error: unknown) => Promise.reject(ApiError.from(error)),
);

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
  /** `synced` false: its videos haven't been fetched from YouTube yet. */
  channel: Channel & { synced?: boolean; banner_url?: string | null };
  /** Its streams on air or coming up; on the first page only. */
  live?: Video[];
}

export type HomeList = 'recent' | 'shorts';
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

export type RequestStatus = 'pending' | 'approved' | 'declined';

export interface KidRequest {
  id: number;
  kind: 'video' | 'channel';
  target_id: string;
  title: string;
  channel_title: string | null;
  thumbnail_url: string | null;
  status: RequestStatus;
  parent_note: string | null;
  created_at: string;
  decided_at: string | null;
}

export type WatchEvent = 'play' | 'pause' | 'end' | 'progress' | 'unapproved';

export const watchKeys = {
  me: ['watch', 'me'] as const,
  catalog: ['watch', 'catalog'] as const,
  channel: (channelId: string, sort: string) => ['watch', 'channel', channelId, sort] as const,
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

export function useChannelQuery(channelId: string, sort: DateSort) {
  return useVideoPagesQuery<ChannelPage>(
    watchKeys.channel(channelId, sort),
    `/channels/${encodeURIComponent(channelId)}`,
    { sort },
  );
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
  request: async (input: { kind: 'video' | 'channel'; target_id: string }) =>
    (await watchApi.post<{ notice: Notice }>('/requests', input)).data.notice,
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
  event: async (videoId: string, event: WatchEvent, position: number | null): Promise<void> => {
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

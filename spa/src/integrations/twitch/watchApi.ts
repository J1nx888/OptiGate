import { useQuery } from '@tanstack/react-query';

import type { ApiError } from '@/api/errors';
import type { Notice } from '@/api/types';
import type { PlayerEvent } from '@/watch/player';
import { watchApi } from '@/watch/api';

/** The Watch page's Twitch API (integrations/twitch/watch.py), through the
 *  Watch app's own client: no admin session. */

export interface TwitchWatchChannel {
  channel_id: string;
  login: string;
  display_name: string;
  picture_url: string | null;
  /** null: OptiGate doesn't know right now. */
  live: boolean | null;
  title: string | null;
  category_name: string | null;
  /** Live with no category. */
  no_category: boolean;
  playable: boolean;
  /** Why it can't play (the stream decision's reason); null when it can. */
  reason: string | null;
  /** The names of the labels that refuse it. */
  labels: string[];
  /** The blocked category that refuses it. */
  category: string | null;
  /** A parent can be asked for this stream. */
  can_ask: boolean;
  /** The viewer's request for this stream, if any. */
  asked: 'pending' | 'approved' | 'declined' | null;
}

export interface TwitchChannels {
  channels: TwitchWatchChannel[];
  /** How often the page asks again. */
  poll_seconds: number;
}

/** One of an approved channel's past broadcasts (internal #332). */
export interface TwitchWatchBroadcast {
  video_id: string;
  channel_id: string;
  title: string;
  /** The streamer's description; null when none (step 7). */
  description: string | null;
  /** The categories its stream was seen in, in the order played; [] when
   *  OptiGate saw none (step 7). */
  categories: string[];
  created_at: string;
  duration_s: number | null;
  thumbnail_url: string | null;
  /** A parent approved it (for everyone who has the channel). */
  approved: boolean;
  playable: boolean;
  /** Why it can't play (the broadcast decision's reason); null when it can. */
  reason: string | null;
  /** Not approved yet, so a parent can be asked for it (step 5). */
  can_ask: boolean;
  /** The viewer's latest request for it, if any. */
  asked: 'pending' | 'approved' | 'declined' | null;
}

export interface TwitchKidRequest {
  id: number;
  kind: 'channel' | 'stream' | 'broadcast';
  target_id: string;
  title: string;
  channel_id: string | null;
  channel_title: string | null;
  thumbnail_url: string | null;
  labels: string[];
  category_name: string | null;
  status: 'pending' | 'approved' | 'declined';
  parent_note: string | null;
  created_at: string;
  decided_at: string | null;
}

/** What the search box can do now (search.py state()). */
export interface TwitchSearchState {
  enabled: boolean;
  /** null: "No cap". */
  cap: number | null;
  bonus_today: number;
  used_today: number;
  /** null when there is no cap. */
  remaining_today: number | null;
  reason: 'disabled' | 'daily_limit' | null;
  /** What the viewer searched for today, newest first. Running one
   *  again doesn't use up a search. */
  today: string[];
}

/** A search result: the channel's name and picture only (design "Search"). */
export interface TwitchSearchResult {
  channel_id: string;
  login: string;
  display_name: string;
  picture_url: string | null;
  /** Live with no category set. */
  no_category: boolean;
  /** Already approved for the viewer: the result links to it instead. */
  approved: boolean;
  /** The viewer's request for this channel, if any. */
  asked: 'pending' | 'approved' | 'declined' | null;
  /** The channel's About text, plain, as the streamer wrote it. */
  about: string | null;
  /** The channel's offline banner, from Twitch's own picture host. */
  banner_url: string | null;
}

export interface TwitchSearchResponse {
  results: TwitchSearchResult[];
  search: TwitchSearchState;
}

const base = '/twitch';
const enc = encodeURIComponent;

export const twitchWatchKeys = {
  channels: ['watch', 'twitch', 'channels'] as const,
  channel: (id: string) => ['watch', 'twitch', 'channel', id] as const,
  broadcasts: (channelId: string) => ['watch', 'twitch', 'broadcasts', channelId] as const,
  broadcast: (id: string) => ['watch', 'twitch', 'broadcast', id] as const,
  requests: ['watch', 'twitch', 'requests'] as const,
  search: ['watch', 'twitch', 'search'] as const,
};

export function useTwitchChannelsQuery() {
  return useQuery({
    queryKey: twitchWatchKeys.channels,
    queryFn: async () => (await watchApi.get<TwitchChannels>(`${base}/channels`)).data,
    // Live state changes on its own: keep the list current.
    refetchInterval: (query) => (query.state.data?.poll_seconds ?? 0) * 1000 || false,
  });
}

/** One channel's decision, asked again every `pollSeconds` while it plays. */
export function useTwitchChannelPoll(channelId: string, pollSeconds: number) {
  return useQuery({
    queryKey: twitchWatchKeys.channel(channelId),
    queryFn: async () =>
      (await watchApi.get<TwitchWatchChannel>(`${base}/channels/${enc(channelId)}`)).data,
    refetchInterval: pollSeconds * 1000,
    refetchIntervalInBackground: true,
    // Each opening starts from a fresh answer, never an earlier deny.
    gcTime: 0,
    // Once more on a hiccup; a channel no longer approved is final.
    retry: (failures, error) => failures < 1 && (error as ApiError).status !== 404,
  });
}

/** A channel's past broadcasts, once its list is opened. */
export function useTwitchBroadcastsQuery(channelId: string) {
  return useQuery({
    queryKey: twitchWatchKeys.broadcasts(channelId),
    queryFn: async () =>
      (
        await watchApi.get<{ broadcasts: TwitchWatchBroadcast[] }>(
          `${base}/channels/${enc(channelId)}/broadcasts`,
        )
      ).data.broadcasts,
  });
}

/** One past broadcast's decision, asked again every `pollSeconds` while it
 *  plays (as useTwitchChannelPoll). */
export function useTwitchBroadcastPoll(videoId: string, pollSeconds: number) {
  return useQuery({
    queryKey: twitchWatchKeys.broadcast(videoId),
    queryFn: async () =>
      (await watchApi.get<TwitchWatchBroadcast>(`${base}/broadcasts/${enc(videoId)}`)).data,
    refetchInterval: pollSeconds * 1000,
    refetchIntervalInBackground: true,
    gcTime: 0,
    retry: (failures, error) => failures < 1 && (error as ApiError).status !== 404,
  });
}

export function useTwitchRequestsQuery() {
  return useQuery({
    queryKey: twitchWatchKeys.requests,
    queryFn: async () =>
      (await watchApi.get<{ items: TwitchKidRequest[] }>(`${base}/requests`)).data.items,
  });
}

export function useTwitchSearchQuery() {
  return useQuery({
    queryKey: twitchWatchKeys.search,
    queryFn: async () =>
      (await watchApi.get<{ search: TwitchSearchState }>(`${base}/search`)).data.search,
  });
}

export const twitchWatchActions = {
  ask: async (channelId: string) =>
    (
      await watchApi.post<{ notice: Notice }>(`${base}/requests`, {
        kind: 'stream',
        channel_id: channelId,
      })
    ).data.notice,
  /** A channel search showed: the server copies its name and picture
   *  from what search stored. */
  askChannel: async (channelId: string) =>
    (
      await watchApi.post<{ notice: Notice }>(`${base}/requests`, {
        kind: 'channel',
        channel_id: channelId,
      })
    ).data.notice,
  /** One past broadcast a parent hasn't approved: the server copies what
   *  the parent sees from its own rows. */
  askBroadcast: async (videoId: string) =>
    (
      await watchApi.post<{ notice: Notice }>(`${base}/requests`, {
        kind: 'broadcast',
        video_id: videoId,
      })
    ).data.notice,
  /** Several past broadcasts of one channel as one request (internal #332
   *  step 8): the parent answers them on one card. */
  askBroadcasts: async (videoIds: string[]) =>
    (
      await watchApi.post<{ notice: Notice }>(`${base}/requests/broadcasts`, {
        video_ids: videoIds,
      })
    ).data.notice,
  search: async (q: string) =>
    (await watchApi.post<TwitchSearchResponse>(`${base}/search`, { q })).data,
  cancelRequest: async (id: number) =>
    (await watchApi.post<{ notice: Notice }>(`${base}/requests/${id}/cancel`, {})).data.notice,
  dismissRequest: async (id: number) =>
    (await watchApi.post<{ notice: Notice }>(`${base}/requests/${id}/dismiss`, {})).data.notice,
  dismissAnswered: async () =>
    (await watchApi.post<{ notice: Notice }>(`${base}/requests/dismiss-answered`, {})).data.notice,
  /** The player never started this past broadcast: it may be for
   *  subscribers only. Best-effort, like the watch log. */
  wontPlay: async (videoId: string): Promise<void> => {
    try {
      await watchApi.post(`${base}/broadcasts/${enc(videoId)}/wont-play`, {});
    } catch {
      // The child is told either way; a parent sees it on the next try.
    }
  },
  /** Fire-and-forget, like YouTube's; `shown` is the login (or, for a past
   *  broadcast, `videoId`, the video id) the player showed instead (an
   *  'unapproved' event). */
  event: async (
    channelId: string,
    event: PlayerEvent,
    position: number | null,
    shown?: string,
    videoId?: string,
  ): Promise<void> => {
    try {
      await fetch(`/watch/api/v1${base}/events`, {
        method: 'POST',
        keepalive: true,
        headers: { 'Content-Type': 'application/json', 'X-OptiGate-Watch': '1' },
        body: JSON.stringify({
          channel_id: channelId,
          ...(videoId ? { video_id: videoId } : {}),
          event,
          position,
          // '' is a player that showed nothing.
          ...(shown ? { shown } : {}),
        }),
      });
    } catch {
      // The watch log is best-effort; the proxy's own logging is the record.
    }
  },
};

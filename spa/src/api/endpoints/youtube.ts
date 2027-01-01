import { useQuery } from '@tanstack/react-query';

import { api, LONG_TIMEOUT_MS } from '../client';
import type { AccessSelection, NoticeResponse } from '../types';
import type {
  ApiCallProblem,
  BlockingCategory,
  CredentialCheck,
  CuratedDevice,
  PreviousDeclines,
} from './curated';
import type { PatternJson } from './users';

/** One of a person's devices. Not bump-eligible means the Watch page
 *  can't play there, and YouTube is blocked on it for a switched-on person. */
export type YouTubeDevice = CuratedDevice;

export interface YouTubePerson {
  id: number;
  display_name: string;
  /** The integration is switched on for this person. */
  enabled: boolean;
  include_shorts: boolean;
  search_enabled: boolean;
  search_daily_limit: number;
  searches_today: number;
  /** Extra live searches a parent granted for today only. */
  search_bonus_today: number;
  devices: YouTubeDevice[];
}

export interface YouTubeChannel {
  channel_id: string;
  title: string;
  handle: string | null;
  thumbnail_url: string | null;
  video_count: number;
  last_synced_at: string | null;
  sync_error: string | null;
  /** Shorts from this channel may be shown (to people with Shorts included). */
  include_shorts: boolean;
  /** Regular videos from this channel may be shown (false = Shorts only). */
  include_videos: boolean;
  /** Live streams from this channel are on for someone (internal #171). */
  include_live: boolean;
  /** Who its live streams are on for; nobody = off (internal #310). */
  live_access: AccessSelection;
  /** The channel's older videos: still loading, all loaded, or stopped at the limit. */
  older_videos: 'loading' | 'complete' | 'limit';
  access: AccessSelection;
}

export type ChannelContent = 'videos' | 'both' | 'shorts';

export interface YouTubeVideo {
  video_id: string;
  title: string;
  channel_title: string | null;
  thumbnail_url: string | null;
  is_short: number | null;
  embeddable: boolean;
  access: AccessSelection;
}

export interface YouTubeRequest {
  id: number;
  /** 'live': all live streams from the channel in target_id (internal #310). */
  kind: 'video' | 'channel' | 'live';
  target_id: string;
  title: string;
  channel_id: string | null;
  channel_title: string | null;
  thumbnail_url: string | null;
  status: 'pending' | 'approved' | 'declined';
  parent_note: string | null;
  created_at: string;
  decided_at: string | null;
  requester: { user_id: number | null; device_id: number | null; name: string };
  /** Declined in the last month: the thing asked for (`item`) and, for a
   *  video, its channel. null when there is nothing. */
  previous?: PreviousDeclines | null;
  /** A stream asked for while on air or coming up, and when it starts. */
  live_state: 'live' | 'upcoming' | null;
  live_starts_at: string | null;
  /** An upcoming stream's request nobody answered lapsed. */
  expired: boolean;
}

/** An approval no switched-on person has on their Watch page any more. */
export interface YouTubeUnwatched {
  kind: 'video' | 'channel';
  target_id: string;
  title: string;
  channel_id: string | null;
  channel_title: string | null;
  since: string | null;
  /** Whole days nobody has had it. */
  days: number;
  /** It was kept before and is being raised again (30 days later). */
  reminder: boolean;
  /** Names of the people who took it off their own Watch page. */
  removed_by: string[];
}

/** A channel or video on the household block list. */
export interface YouTubeBlocked {
  kind: 'video' | 'channel';
  target_id: string;
  title: string;
  channel_id: string | null;
  channel_title: string | null;
  created_at: string | null;
}

export interface YouTubeSettings {
  quota_daily_limit: number;
  search_quota_daily: number;
  sync_interval_hours: number;
  search_retention_days: number;
  channel_video_limit: number;
}

export type YouTubeSettingName = keyof YouTubeSettings;

export interface YouTubeView {
  /** The household switch: off by default; nothing is enforced while off. */
  enabled: boolean;
  api_key_set: boolean;
  key_check: CredentialCheck;
  watch_url: string;
  settings: YouTubeSettings;
  setting_limits: Record<YouTubeSettingName, { min: number; max: number }>;
  people: YouTubePerson[];
  /** The categories that carry YouTube's domains; an unticked one doesn't block the Watch page for switched-on
   *  people. */
  categories: BlockingCategory[];
  channels: YouTubeChannel[];
  videos: YouTubeVideo[];
  requests: YouTubeRequest[];
  unwatched: YouTubeUnwatched[];
  blocked: YouTubeBlocked[];
  sync: { last_sync_at: string | null; last_error: string | null };
  required_domains: (PatternJson & { id: number; mode: string; note: string | null })[];
}

export type YouTubePurpose = 'search' | 'approval' | 'sync' | 'resolve';

export interface YouTubeUsage {
  quota_day: string;
  units_used: number;
  daily_limit: number;
  percent: number;
  exhausted: boolean;
  /** Searches are counted on their own daily allowance. */
  searches_used: number;
  search_limit: number;
  search_exhausted: boolean;
  next_reset_at: string;
  by_purpose: Record<YouTubePurpose, number>;
  history: ({ day: string } & Record<YouTubePurpose, number>)[];
  last_error: ApiCallProblem | null;
}

export interface PersonInput {
  userId: number;
  enabled: boolean;
  include_shorts: boolean;
  search_enabled: boolean;
  search_daily_limit: number;
}

export const youtubeKeys = {
  view: ['integrations', 'youtube'] as const,
  usage: ['integrations', 'youtube', 'usage'] as const,
};

export function useYouTubeQuery() {
  return useQuery({
    queryKey: youtubeKeys.view,
    queryFn: async () => (await api.get<YouTubeView>('/integrations/youtube')).data,
  });
}

export function useYouTubeUsageQuery() {
  return useQuery({
    queryKey: youtubeKeys.usage,
    queryFn: async () => (await api.get<YouTubeUsage>('/integrations/youtube/usage')).data,
  });
}

const base = '/integrations/youtube';
const enc = encodeURIComponent;

export const youtubeApi = {
  setCategories: async (unticked: number[]) =>
    (await api.put<NoticeResponse>(`${base}/categories`, { unticked })).data,
  // These two reach YouTube server-side (one lookup each).
  setKey: async (apiKey: string) =>
    (
      await api.put<NoticeResponse>(
        `${base}/api-key`,
        { api_key: apiKey },
        { timeout: LONG_TIMEOUT_MS },
      )
    ).data,
  clearKey: async () => (await api.delete<NoticeResponse>(`${base}/api-key`)).data,
  saveSettings: async (settings: YouTubeSettings) =>
    (await api.put<NoticeResponse>(`${base}/settings`, settings)).data,
  savePerson: async ({ userId, ...body }: PersonInput) =>
    (await api.put<NoticeResponse>(`${base}/people/${userId}`, body)).data,
  setEnabled: async (enabled: boolean) =>
    (await api.put<NoticeResponse>(`${base}/enabled`, { enabled })).data,
  /** Give a person more live searches for today only (grants add up). */
  addSearchBonus: async ({ userId, extra }: { userId: number; extra: number }) =>
    (await api.post<NoticeResponse>(`${base}/people/${userId}/search-bonus`, { extra })).data,
  /** What an approved channel covers: its videos, its Shorts, or both. */
  setChannelContent: async ({ id, content }: { id: string; content: ChannelContent }) =>
    (await api.put<NoticeResponse>(`${base}/channels/${enc(id)}/content`, { content })).data,
  /** Who a channel's live streams are on for; nobody turns them off. */
  setChannelLive: async ({ id, access }: { id: string; access: AccessSelection }) =>
    (await api.put<NoticeResponse>(`${base}/channels/${enc(id)}/live`, { access })).data,
  /** From a person's page: a channel's live streams on or off for them by name. */
  setPersonLive: async ({ userId, id, on }: { userId: number; id: string; on: boolean }) =>
    (await api.put<NoticeResponse>(`${base}/people/${userId}/live/${enc(id)}`, { on })).data,
  /** Keep an approval nobody has; it is listed again in 30 days. */
  keepUnwatched: async (input: { kind: 'video' | 'channel'; target_id: string }) =>
    (await api.post<NoticeResponse>(`${base}/unwatched/keep`, input)).data,
  /** Put a channel or video (a link or an ID) on the block list. */
  block: async (input: { kind: 'video' | 'channel'; target: string }) =>
    (await api.post<NoticeResponse>(`${base}/blocked`, input, { timeout: LONG_TIMEOUT_MS })).data,
  unblock: async ({ kind, target_id }: { kind: 'video' | 'channel'; target_id: string }) =>
    (await api.delete<NoticeResponse>(`${base}/blocked/${kind}/${enc(target_id)}`)).data,
  /** Remove several approvals at once, or all of them (`all: true`). */
  removeApprovals: async (input: { channel_ids?: string[]; video_ids?: string[]; all?: boolean }) =>
    (await api.post<NoticeResponse>(`${base}/approvals/remove`, input)).data,
  addChannel: async (input: {
    channel: string;
    access: AccessSelection;
    /** What the channel covers; left out, a channel already approved keeps its setting. */
    content?: ChannelContent;
  }) =>
    (await api.post<NoticeResponse>(`${base}/channels`, input, { timeout: LONG_TIMEOUT_MS })).data,
  addVideo: async (input: { video: string; access: AccessSelection }) =>
    (await api.post<NoticeResponse>(`${base}/videos`, input, { timeout: LONG_TIMEOUT_MS })).data,
  setAccess: async ({
    kind,
    id,
    access,
  }: {
    kind: 'channels' | 'videos';
    id: string;
    access: AccessSelection;
  }) => (await api.put<NoticeResponse>(`${base}/${kind}/${enc(id)}/access`, { access })).data,
  remove: async ({ kind, id }: { kind: 'channels' | 'videos'; id: string }) =>
    (await api.delete<NoticeResponse>(`${base}/${kind}/${enc(id)}`)).data,
  decide: async ({
    requestId,
    action,
    note,
    content,
    access,
  }: {
    requestId: number;
    action: 'approve_video' | 'approve_channel' | 'approve_live' | 'decline';
    note?: string;
    /** For approve_channel: what the channel covers. */
    content?: ChannelContent;
    /** Who the approval is for; left out, the person (or device) who asked. */
    access?: AccessSelection;
  }) =>
    (
      await api.post<NoticeResponse>(
        `${base}/requests/${requestId}/decision`,
        {
          action,
          note: note ?? '',
          ...(content ? { content } : {}),
          ...(access ? { access } : {}),
        },
        { timeout: LONG_TIMEOUT_MS },
      )
    ).data,
  // The API guard requires a JSON body on every write, even an empty one.
  syncNow: async () => (await api.post<NoticeResponse>(`${base}/sync`, {})).data,
};

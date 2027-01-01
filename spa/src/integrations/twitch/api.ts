import { keepPreviousData, useQuery } from '@tanstack/react-query';

import { api, LONG_TIMEOUT_MS } from '@/api/client';
import type { CredentialCheck, CuratedDevice, PreviousDeclines } from '@/api/endpoints/curated';
import type { AccessSelection, NoticeResponse } from '@/api/types';

/** Integrations > Twitch API (integrations/twitch/webapi.py). */

export interface TwitchLabel {
  id: string;
  name: string;
}

export interface TwitchPerson {
  id: number;
  display_name: string;
  /** The integration is switched on for this person. */
  enabled: boolean;
  /** The mature labels this person may watch; every other one is refused. */
  labels: string[];
  search_enabled: boolean;
  /** Searches a day; null is "No cap". */
  search_cap: number | null;
  searches_today: number;
  /** Extra searches a parent granted for today only. */
  search_bonus_today: number;
  devices: CuratedDevice[];
}

export interface TwitchLive {
  live: boolean;
  title: string | null;
  category_id: string | null;
  category_name: string | null;
  labels: string[];
  /** Streaming with no category: the category block list can't apply. */
  no_category: boolean;
  checked_at: string | null;
}

export interface TwitchLabelException {
  user_id: number;
  name: string;
  labels: string[];
}

export interface TwitchChannel {
  channel_id: string;
  login: string;
  display_name: string;
  picture_url: string | null;
  access: AccessSelection;
  /** Its past broadcasts approved, that Twitch still has. */
  approved_broadcasts: number;
  /** OptiGate's last live check; null before the first. */
  live: TwitchLive | null;
  /** Standing exceptions: labels one person may watch on this channel. */
  label_exceptions: TwitchLabelException[];
  /** Refused streams in the alert window. */
  flags: { streams: number; days: number; labels: string[]; categories: string[] } | null;
  /** The refused streams passed the alert's threshold. */
  alert: boolean;
}

export interface TwitchRequest {
  id: number;
  /** A channel to approve, one stream to allow, or one past broadcast to
   *  approve (internal #332). */
  kind: 'channel' | 'stream' | 'broadcast';
  target_id: string;
  title: string;
  channel_id: string | null;
  channel_title: string | null;
  thumbnail_url: string | null;
  /** The channel's login, for its twitch.tv link; null on a request made
   *  before it was kept. */
  login: string | null;
  /** A stream request: the labels and category that refused it. A
   *  broadcast request: what OptiGate saw in its stream while it was live. */
  labels: string[];
  category_id: string | null;
  category_name: string | null;
  status: 'pending' | 'approved' | 'declined';
  parent_note: string | null;
  created_at: string;
  decided_at: string | null;
  requester: { user_id: number | null; device_id: number | null; name: string };
  previous?: PreviousDeclines | null;
  /** A stream request's stream is still on, so it can be allowed. */
  stream_live: boolean;
  /** A broadcast request: the broadcast as the past-broadcast lists show
   *  it; null once Twitch no longer has it. */
  broadcast: TwitchBroadcast | null;
  /** Shared by past broadcasts a child asked for together, answered on
   *  one card (internal #332 step 8); null on a single ask. */
  batch_id: string | null;
}

export interface TwitchBlocked {
  kind: 'channel' | 'category';
  target_id: string;
  title: string;
  created_at: string | null;
}

/** A one-stream exception whose stream is still on. */
export interface TwitchException {
  id: number;
  channel_id: string;
  channel_title: string | null;
  stream_id: string;
  stream_title: string | null;
  labels: string[];
  category_id: string | null;
  category_name: string | null;
  who: string;
  created_at: string;
}

export interface TwitchSettings {
  /** Separate refused streams that raise the alert; 0 is off. */
  alert_streams: number;
  alert_days: number;
}

export type TwitchSettingName = keyof TwitchSettings;

export interface TwitchView {
  enabled: boolean;
  /** Only whether they are there: the values never leave the server. */
  credentials_set: boolean;
  credentials_check: CredentialCheck;
  watch_url: string;
  settings: TwitchSettings;
  setting_limits: Record<TwitchSettingName, { min: number; max: number }>;
  labels: TwitchLabel[];
  people: TwitchPerson[];
  channels: TwitchChannel[];
  requests: TwitchRequest[];
  blocked: TwitchBlocked[];
  exceptions: TwitchException[];
  /** OptiGate's categories that carry Twitch's own sites, by name. */
  categories: TwitchBlockingCategory[];
  last_error: { ts: string; method: string; purpose: string; outcome: string } | null;
}

/** One of OptiGate's categories (not Twitch's) that carries Twitch's
 *  own sites; `blocks` is false once a parent unticks it. */
export interface TwitchBlockingCategory {
  id: number;
  name: string;
  blocks: boolean;
}

export interface TwitchCategory {
  id: string;
  name: string;
  blocked: boolean;
}

/** A category OptiGate saw a past broadcast's stream in while it was live. */
export interface TwitchBroadcastCategory {
  id: string;
  name: string;
  /** On the household block list now. */
  blocked: boolean;
}

/** One past broadcast of an approved channel (internal #332). */
export interface TwitchBroadcast {
  video_id: string;
  channel_id: string;
  channel_title: string;
  title: string;
  /** The streamer's description; null when none (step 7). */
  description: string | null;
  created_at: string;
  duration_s: number | null;
  thumbnail_url: string | null;
  /** The broadcast on twitch.tv, for the parent to watch first. */
  url: string;
  approved: boolean;
  approved_at: string | null;
  approved_by: string | null;
  /** The Watch page found it wouldn't start (subscribers only). */
  wont_play: boolean;
  /** Anything was seen of its stream; false is "category not known". */
  category_known: boolean;
  categories: TwitchBroadcastCategory[];
  labels: string[];
}

export interface TwitchBroadcastList {
  broadcasts: TwitchBroadcast[];
  /** When the least recently read channel was read; null if one never was. */
  read_at: string | null;
}

export interface TwitchWaitingBroadcasts extends TwitchBroadcastList {
  channels: { channel_id: string; display_name: string }[];
}

/** The bulk view's age filter; null is everything. */
export type TwitchBroadcastAge = 7 | 30 | null;

export const twitchKeys = {
  view: ['integrations', 'twitch'] as const,
  categories: (q: string) => ['integrations', 'twitch', 'categories', q] as const,
  broadcasts: ['integrations', 'twitch', 'broadcasts'] as const,
  channelBroadcasts: (id: string) =>
    ['integrations', 'twitch', 'broadcasts', 'channel', id] as const,
  waitingBroadcasts: (channelId: string, days: TwitchBroadcastAge) =>
    ['integrations', 'twitch', 'broadcasts', 'waiting', channelId, days] as const,
};

const base = '/integrations/twitch';
const enc = encodeURIComponent;

export function useTwitchQuery() {
  return useQuery({
    queryKey: twitchKeys.view,
    queryFn: async () => (await api.get<TwitchView>(base)).data,
  });
}

/** Twitch's categories matching `q`; nothing is asked until something is typed. */
export function useCategorySearch(q: string) {
  return useQuery({
    queryKey: twitchKeys.categories(q),
    queryFn: async () =>
      (await api.get<{ categories: TwitchCategory[] }>(`${base}/categories`, { params: { q } }))
        .data,
    enabled: q.trim().length > 0,
  });
}

/** One approved channel's past broadcasts, as last read. */
export function useChannelBroadcasts(channelId: string) {
  return useQuery({
    queryKey: twitchKeys.channelBroadcasts(channelId),
    queryFn: async () =>
      (await api.get<TwitchBroadcastList>(`${base}/channels/${enc(channelId)}/broadcasts`)).data,
  });
}

/** Every approved channel's past broadcasts not approved yet; '' is every channel. */
export function useWaitingBroadcasts(channelId: string, days: TwitchBroadcastAge) {
  return useQuery({
    queryKey: twitchKeys.waitingBroadcasts(channelId, days),
    queryFn: async () =>
      (
        await api.get<TwitchWaitingBroadcasts>(`${base}/broadcasts`, {
          params: { channel_id: channelId || undefined, days: days ?? 'all' },
        })
      ).data,
    // The filters stay on screen while another choice loads.
    placeholderData: keepPreviousData,
  });
}

export const twitchApi = {
  // These reach Twitch server-side. The pair travels in the body only.
  setCredentials: async (input: { client_id: string; client_secret: string }) =>
    (await api.put<NoticeResponse>(`${base}/credentials`, input, { timeout: LONG_TIMEOUT_MS }))
      .data,
  // The API guard requires a JSON body on every write, even an empty one.
  testCredentials: async () =>
    (await api.post<NoticeResponse>(`${base}/credentials/test`, {}, { timeout: LONG_TIMEOUT_MS }))
      .data,
  removeCredentials: async () => (await api.delete<NoticeResponse>(`${base}/credentials`)).data,
  saveSettings: async (settings: TwitchSettings) =>
    (await api.put<NoticeResponse>(`${base}/settings`, settings)).data,
  /** The ids of the categories that stop blocking Twitch on the Watch page. */
  setCategories: async (unticked: number[]) =>
    (await api.put<NoticeResponse>(`${base}/categories`, { unticked })).data,
  setEnabled: async (enabled: boolean) =>
    (await api.put<NoticeResponse>(`${base}/enabled`, { enabled })).data,
  savePerson: async ({
    userId,
    ...body
  }: {
    userId: number;
    enabled: boolean;
    search_enabled: boolean;
    search_cap: number | null;
  }) => (await api.put<NoticeResponse>(`${base}/people/${userId}`, body)).data,
  setPersonLabels: async ({ userId, labels }: { userId: number; labels: string[] }) =>
    (await api.put<NoticeResponse>(`${base}/people/${userId}/labels`, { labels })).data,
  addSearchBonus: async ({ userId, extra }: { userId: number; extra: number }) =>
    (await api.post<NoticeResponse>(`${base}/people/${userId}/search-bonus`, { extra })).data,
  addChannel: async (input: { channel: string; access: AccessSelection }) =>
    (await api.post<NoticeResponse>(`${base}/channels`, input, { timeout: LONG_TIMEOUT_MS })).data,
  setAccess: async ({ id, access }: { id: string; access: AccessSelection }) =>
    (await api.put<NoticeResponse>(`${base}/channels/${enc(id)}/access`, { access })).data,
  setLabelExceptions: async ({
    id,
    userId,
    labels,
  }: {
    id: string;
    userId: number;
    labels: string[];
  }) =>
    (
      await api.put<NoticeResponse>(`${base}/channels/${enc(id)}/exceptions/${userId}`, {
        labels,
      })
    ).data,
  removeChannel: async (id: string) =>
    (await api.delete<NoticeResponse>(`${base}/channels/${enc(id)}`)).data,
  /** A channel by what was pasted (`channel`) or by its id (`channel_id`). */
  blockChannel: async (input: { channel?: string; channel_id?: string }) =>
    (
      await api.post<NoticeResponse>(
        `${base}/blocked`,
        { kind: 'channel', ...input },
        { timeout: LONG_TIMEOUT_MS },
      )
    ).data,
  blockCategory: async (input: { category_id: string; name: string }) =>
    (
      await api.post<NoticeResponse>(
        `${base}/blocked`,
        { kind: 'category', ...input },
        { timeout: LONG_TIMEOUT_MS },
      )
    ).data,
  unblock: async ({ kind, target_id }: { kind: string; target_id: string }) =>
    (await api.delete<NoticeResponse>(`${base}/blocked/${kind}/${enc(target_id)}`)).data,
  decide: async ({
    requestId,
    action,
    note,
    confirmBlocked,
  }: {
    requestId: number;
    action: 'approve_channel' | 'allow_stream' | 'approve_broadcast' | 'decline';
    note?: string;
    /** A broadcast request: approve it although its stream showed a
     *  blocked category. */
    confirmBlocked?: boolean;
  }) =>
    (
      await api.post<NoticeResponse>(
        `${base}/requests/${requestId}/decision`,
        { action, note: note ?? '', confirm_blocked: confirmBlocked ?? false },
        { timeout: LONG_TIMEOUT_MS },
      )
    ).data,
  /** Past broadcasts asked for together: the ticked ones (`videoIds`)
   *  approved, the rest declined; none ticked declines them all. */
  decideBatch: async ({
    batchId,
    videoIds,
    note,
    confirmBlocked,
  }: {
    batchId: string;
    videoIds: string[];
    note?: string;
    confirmBlocked?: boolean;
  }) =>
    (
      await api.post<NoticeResponse>(
        `${base}/requests/batches/${enc(batchId)}/decision`,
        { video_ids: videoIds, note: note ?? '', confirm_blocked: confirmBlocked ?? false },
        { timeout: LONG_TIMEOUT_MS },
      )
    ).data,
  withdrawException: async (id: number) =>
    (await api.delete<NoticeResponse>(`${base}/exceptions/${id}`)).data,
  /** Ask Twitch now: one channel's newest past broadcasts, or every channel's. */
  refreshBroadcasts: async (channelId?: string) =>
    (
      await api.post<NoticeResponse>(
        `${base}/broadcasts/refresh`,
        { channel_id: channelId ?? '' },
        { timeout: LONG_TIMEOUT_MS },
      )
    ).data,
  /** `confirm_blocked`: the parent confirmed those that showed a blocked category. */
  approveBroadcasts: async (input: { video_ids: string[]; confirm_blocked: boolean }) =>
    (await api.post<NoticeResponse>(`${base}/broadcasts/approvals`, input)).data,
  removeBroadcastApprovals: async (videoIds: string[]) =>
    (
      await api.post<NoticeResponse>(`${base}/broadcasts/approvals/remove`, {
        video_ids: videoIds,
      })
    ).data,
};

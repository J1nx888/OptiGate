import { useInfiniteQuery, useQuery } from '@tanstack/react-query';

import { pageClient } from '@/api/client';

/** The Kids Dashboard's own client (dashboard/kids_page.py refuses a POST
 *  without X-OptiGate-Kids). */
export const kidsApi = pageClient('/kids/api/v1', 'X-OptiGate-Kids');

export type DeviceStatus = 'filtered' | 'not_filtered' | 'paused' | 'signing_in';

export type RulesKind = 'paused' | 'not_filtered' | 'lockout' | 'schedules' | 'none';

export interface ScheduleInEffect {
  name: string;
  /** The categories it blocks while it is active. */
  blocks: string[];
}

export interface RulesInEffect {
  kind: RulesKind;
  schedules: ScheduleInEffect[];
}

export interface NowAndNext {
  now: RulesInEffect;
  /** The holiday this device is on today (internal #276): every schedule uses
   *  its weekend day's hours. */
  holiday: { id: number; name: string; day_type: 'sat' | 'sun' } | null;
  /** A parent's "Shift mode now" is in effect. */
  shifted: boolean;
  /** When `now` stops applying (UTC), within a day; null when nothing
   *  changes, or when a pause has no end. */
  until: string | null;
  next: RulesInEffect | null;
}

export type ContentType = 'video' | 'streaming' | 'live' | 'chat' | 'games' | 'learning' | 'books';

export interface ServiceTile {
  key: string;
  name: string;
  content_type: ContentType;
  url: string;
  /** Leads to the service's own site, not to a page of OptiGate's. */
  external: boolean;
  blocked: { kind: 'schedule' | 'category' | 'domain' | 'off'; name: string } | null;
  /** Unseen "New for you" entries from this service (internal #224). */
  new: number;
  /** A number an integration folder's tile shows, worded by its text's
   *  `kids.tile.count`; absent for a service without one. */
  count?: number;
}

export interface KnownHome {
  known: true;
  person: string | null;
  device: { name: string; status: DeviceStatus; group: string | null };
  time_zone: string;
  rules: NowAndNext;
  tiles: ServiceTile[];
  /** Unseen "New for you" entries in all. */
  news_unseen: number;
  alerts: AlertsOffer;
}

/** Alerts on this device when a parent says yes (internal #265). */
export interface AlertsOffer {
  /** Alerts are on for the household and for this device's person. */
  offered: boolean;
  /** The box's VAPID public key, base64url; null when not offered. */
  public_key: string | null;
  /** The box holds a subscription for this device. */
  subscribed: boolean;
}

/** What a browser's PushSubscription.toJSON() gives, as the box stores it. */
export interface AlertsSubscription {
  endpoint: string;
  keys: { p256dh: string; auth: string };
  installed: boolean;
}

export type Home = KnownHome | { known: false };

export const kidsKeys = {
  home: ['kids', 'home'] as const,
  requests: ['kids', 'requests'] as const,
  news: ['kids', 'news'] as const,
};

/** Schedules change by the minute, so the screen asks again every minute
 *  and whenever it comes back into view. */
export function useHomeQuery() {
  return useQuery({
    queryKey: kidsKeys.home,
    queryFn: async () => (await kidsApi.get<Home>('/home')).data,
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
  });
}

/** "unknown": the safety filters could not be asked, so there is no answer. */
export type CheckVerdict =
  'allowed' | 'blocked' | 'blocked_now' | 'watch_page' | 'not_filtered' | 'unknown';

export type BlockedKind = 'domain' | 'category' | 'safety_filter' | 'paused' | 'needs_certificate';

export type BlockedNowKind = 'schedule' | 'lockout';

export interface CheckCause {
  kind: BlockedKind | BlockedNowKind;
  /** The category's name, or the schedule's. */
  name: string;
  /** What a schedule blocks. */
  category: string;
}

export interface CheckAnswer {
  host: string;
  verdict: CheckVerdict;
  cause: CheckCause | null;
  /** When a "blocked right now" ends (UTC), if it does within a day. */
  until: string | null;
  /** False while the DNS rules aren't being applied (interception off). */
  enforced: boolean;
  /** Whether the safety filters were asked too, not only the family's rules. */
  lists_checked: boolean;
  service?: string;
  url?: string;
  /** Whether the site can be asked for; null when it cannot. */
  ask: AskState | null;
  /** A YouTube video link, for a person with Curated YouTube: the video
   *  to ask for, or why it can't be. null otherwise. */
  youtube: LinkedVideoAnswer | null;
}

export interface LinkedVideo {
  video_id: string;
  title: string;
  channel_id: string;
  channel_title: string | null;
  thumbnail_url: string | null;
  approved: boolean;
  requested: boolean;
  channel_approved: boolean;
  channel_requested: boolean;
}

export interface LinkedVideoAnswer {
  video: LinkedVideo | null;
  problem: { code: string; text: string; params: Record<string, string | number> } | null;
}

export type YouTubeAskKind = 'video' | 'channel';

/** "can": a parent may be asked. "waiting": already asked. "declined": a
 *  parent said no within the last week. */
export type AskState = 'can' | 'waiting' | 'declined';

/** An integration folder's own refusal, worded by its text's
 *  `kids.recent` section: `detail` picks the line, `name` is empty when
 *  the folder has no name for what was refused. */
export interface IntegrationCause {
  kind: 'integration';
  integration: string;
  name: string;
  detail?: string;
}

export interface RecentBlock {
  id: number;
  site: string;
  show: string | null;
  cause:
    { kind: 'category' | 'domain' | 'show' | 'page' | 'schedule'; name: string } | IntegrationCause;
  /** null: a schedule blocks it, which cannot be asked around. */
  ask: AskState | null;
}

export interface KidRequest {
  id: number;
  site: string;
  show: string | null;
  state: 'waiting' | 'approved' | 'declined';
  asked_at: string | null;
  answered_at: string | null;
  /** An integration folder's own request, worded by its text's `kids`
   *  section; absent otherwise. */
  integration?: string;
}

export interface RequestsAnswer {
  recent: RecentBlock[];
  requests: KidRequest[];
  youtube_waiting: number;
  /** Requests waiting on the Watch page for each other section switched
   *  on for the viewer, by key; absent when there is none. */
  integration_waiting?: Record<string, number>;
}

export function useRequestsQuery() {
  return useQuery({
    queryKey: kidsKeys.requests,
    queryFn: async () => (await kidsApi.get<RequestsAnswer>('/requests')).data,
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
  });
}

/** Something a parent newly approved for this person (internal #224). The same
 *  shape for every service; only `service`, `kind` and `link` differ. */
export interface NewsItem {
  id: number;
  integration: string;
  service: string;
  kind: string;
  target_id: string;
  title: string;
  thumbnail_url: string | null;
  /** The parent's note, when it answered this person's own request. */
  note: string | null;
  created_at: string;
  seen: boolean;
  link: string | null;
  /** Leads to the service's own site. */
  external: boolean;
}

export function useNewsQuery() {
  return useQuery({
    queryKey: kidsKeys.news,
    queryFn: async () => (await kidsApi.get<{ items: NewsItem[] }>('/news')).data.items,
  });
}

/** One integration's list of what is approved for this person (internal #226). */
export interface ApprovedSection {
  integration: string;
  service: string;
  /** How many of each kind, hidden ones included, in the service's order. */
  counts: { kind: string; count: number }[];
  /** Where the service's tile leads. */
  url: string;
  external: boolean;
  blocked: ServiceTile['blocked'];
}

/** The same shape for every service. */
export interface ApprovedItem {
  integration: string;
  kind: string;
  target_id: string;
  title: string;
  thumbnail_url: string | null;
  /** Short flags the screen words: "shorts", "live". */
  notes: string[];
  /** Null for a hidden item: it is not on the service's page any more. */
  link: string | null;
  external: boolean;
  /** The child took it off their own list. */
  hidden: boolean;
}

interface ApprovedPage {
  items: ApprovedItem[];
  next_page: number | null;
}

export interface ApprovedTarget {
  integration: string;
  kind: string;
  target_id: string;
}

/** How a "New for you" entry and an approved item are matched. */
export function approvedKey(integration: string, kind: string, targetId: string): string {
  return `${integration}\u0000${kind}\u0000${targetId}`;
}

export const approvedKeys = {
  all: ['kids', 'approved'] as const,
  sections: ['kids', 'approved', 'sections'] as const,
  items: (integration: string, kind: string) => ['kids', 'approved', integration, kind] as const,
};

export function useApprovedQuery() {
  return useQuery({
    queryKey: approvedKeys.sections,
    queryFn: async () =>
      (await kidsApi.get<{ sections: ApprovedSection[] }>('/approved')).data.sections,
  });
}

/** One kind of one service's list, a page (48) at a time. */
export function useApprovedItemsQuery(integration: string, kind: string) {
  return useInfiniteQuery({
    queryKey: approvedKeys.items(integration, kind),
    queryFn: async ({ pageParam }) =>
      (
        await kidsApi.get<ApprovedPage>(
          `/approved/${encodeURIComponent(integration)}/${encodeURIComponent(kind)}`,
          { params: { page: pageParam } },
        )
      ).data,
    initialPageParam: 0,
    getNextPageParam: (last) => last.next_page,
  });
}

interface Asked {
  site: string;
  ask: AskState;
}

export const kidsActions = {
  check: async (site: string) => (await kidsApi.post<CheckAnswer>('/check', { site })).data,
  askSite: async (site: string) => (await kidsApi.post<Asked>('/requests', { site })).data,
  askYouTube: async ({ kind, targetId }: { kind: YouTubeAskKind; targetId: string }) => {
    await kidsApi.post('/youtube/requests', { kind, target_id: targetId });
  },
  askRecent: async (logId: number) =>
    (await kidsApi.post<Asked>('/requests', { log_id: logId })).data,
  newsSeen: async () => {
    await kidsApi.post('/news/seen', {});
  },
  newsClear: async () => {
    await kidsApi.post('/news/clear', {});
  },
  removeApproved: async (target: ApprovedTarget) => {
    await kidsApi.post('/approved/remove', target);
  },
  putBackApproved: async (target: ApprovedTarget) => {
    await kidsApi.post('/approved/put-back', target);
  },
  alertsOn: async (subscription: AlertsSubscription) => {
    await kidsApi.post('/alerts', subscription);
  },
  alertsOff: async (endpoint: string) => {
    await kidsApi.post('/alerts/remove', { endpoint });
  },
};

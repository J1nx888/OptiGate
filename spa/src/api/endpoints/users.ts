import { keepPreviousData, useQuery } from '@tanstack/react-query';

import { api, LONG_TIMEOUT_MS } from '../client';
import type { NoticeResponse, Paginated } from '../types';
import { del, post } from '../requests';
import type { SiteRow } from './domains';
import type { HolidayToday } from './holidays';
import type { ChildNow } from './home';
import type { Pause } from './pause';

/** A child in the list: Home's card, and their devices. */
export interface ListedChild extends ChildNow {
  device_count: number;
  online_count: number;
}

/** A person's SafeSearch: the household setting, or always on / always off on their devices. */
export type SafeSearchChoice = 'inherit' | 'on' | 'off';

export interface NewUser {
  username: string;
  display_name: string;
  password: string;
}

export type DayCode = 'mon' | 'tue' | 'wed' | 'thu' | 'fri' | 'sat' | 'sun';

export interface ScheduleWindow {
  days: DayCode[];
  start_time: string;
  end_time: string;
}

export interface ScheduleSummary {
  id: number;
  name: string;
  time_zone: string;
  lockout_all: boolean;
  is_fallback: boolean;
  is_global: boolean;
  category_count: number;
  windows: ScheduleWindow[];
}

/** How a schedule or category reaches a person, group or device. */
export type ScheduleVia =
  | { kind: 'everyone' }
  | { kind: 'assigned' }
  | { kind: 'device'; device_name: string }
  | { kind: 'person'; person_name: string }
  | { kind: 'group'; group_name: string };

export interface NamedRef {
  id: number;
  name: string;
}

/** A schedule as every page draws it (internal #256): who it is set for, and
 *  whether it is in effect right now, until when, and whether a "Shift
 *  mode now" holds it on. */
export interface ScheduleRow extends ScheduleSummary {
  targets: { everyone: boolean; users: NamedRef[]; groups: NamedRef[]; devices: NamedRef[] };
  on_now: boolean;
  /** The devices it is on for, when not for the whole child or group. */
  on_devices: string[];
  until: string | null;
  shifted: boolean;
  category_ids: number[];
}

/** A schedule that reaches a person, group or device, and how. */
export type ReachingSchedule = ScheduleRow & { via: ScheduleVia[] };

/** One reason a category is blocked for a person, group or device: at all
 *  times (`schedule_id` null) or during a schedule; a full-lockout
 *  schedule has no category. `note`: why it blocks less than it says. */
export interface BlockedCategoryRow {
  category: NamedRef | null;
  schedule_id: number | null;
  via: ScheduleVia[];
  now: boolean;
  until: string | null;
  note: 'empty' | null;
}

/** What is blocked for a person, group or device, and through what. */
export interface Blocking {
  schedules: ReachingSchedule[];
  blocked_categories: BlockedCategoryRow[];
  /** The holiday it is on today (internal #276), or null. */
  holiday: HolidayToday | null;
}

export interface CoverageGap {
  kind: 'user' | 'group' | 'device';
  id: number;
  label: string;
  gaps: { start: string; end: string }[];
}

export interface PatternJson {
  pattern: string;
  pattern_display: string;
  is_regex: boolean;
}

/** Home's card for a child, with what their own page adds. */
export interface ChildToday extends ChildNow {
  /** The schedule that follows the first one in `schedules`. */
  then: { name: string; lockout_all: boolean } | null;
  /** The apps used most today, on all their managed phones. */
  most_used: { label: string; minutes: number }[];
}

export interface ChildDevice {
  id: number;
  mac_address: string;
  label: string | null;
  ignored: boolean;
  /** Whose pause holds it, if any does. */
  pause: Pause | null;
  /** No internet until someone signs in on it. */
  pending: boolean;
  has_app: boolean;
  online: boolean;
  /** Null for one the box has never seen. */
  last_seen_at: string | null;
  /** Null without the app, or when its last reading is old. */
  battery_percent: number | null;
}

export interface UserDetail extends Blocking {
  user: { id: number; username: string; display_name: string };
  now: ChildToday;
  active_schedules: { id: number; name: string; lockout_all: boolean }[];
  schedule_gaps: CoverageGap[];
  active_override: { id: number; schedule_name: string; expires_at: string } | null;
  override_schedules: { id: number; name: string }[];
  safesearch: { choice: SafeSearchChoice; household_enabled: boolean };
  /** DNS-pinned connections' blocking on every device of theirs (internal #134 phase 2). */
  dns_pin_enforce: boolean;
  dns_pinning_checking: boolean;
  devices: ChildDevice[];
  shows: Show[];
  other_approved_shows: Show[];
  /** Their YouTube channels and whether live streams are on for them, and
   *  why; null while YouTube isn't on for them (internal #310). */
  youtube_live: PersonLiveChannel[] | null;
  /** Whether they may search YouTube, and how often a day; null likewise. */
  youtube_search: { on: boolean; daily_limit: number } | null;
}

/** Which of a person's sites: those that open for them and not for
 *  everyone, or everyone's. */
export type SitesOf = 'named' | 'everyone';

/** A site a person or group can open, and how it reaches them. */
export type TargetSite = SiteRow & { via: ScheduleVia[] };

/** The person or group a list of sites is of. */
export interface SitesTarget {
  kind: 'user' | 'group';
  id: number;
}

export interface PersonLiveChannel {
  channel_id: string;
  title: string;
  /** Why live streams are on: by name, for everyone, or through a device; null = off. */
  live: 'person' | 'everyone' | 'device' | null;
}

export interface Show {
  series_id: string;
  series_name: string;
}

export interface ShowInput {
  existing_series_id?: string;
  url?: string;
  name?: string;
}

export const userKeys = {
  all: ['users'] as const,
  list: () => [...userKeys.all, 'list'] as const,
  detail: (id: number) => [...userKeys.all, 'detail', id] as const,
  sites: ({ kind, id }: SitesTarget, who: SitesOf, page: number, perPage: number | undefined) =>
    [...userKeys.all, 'sites', kind, id, who, page, perPage] as const,
};

/** Often enough for "online" and today's phone time to be true. */
const REFRESH_MS = 60_000;

export function useChildrenQuery() {
  return useQuery({
    queryKey: userKeys.list(),
    queryFn: async () => (await api.get<{ items: ListedChild[] }>('/users')).data.items,
    refetchInterval: REFRESH_MS,
  });
}

export function useUserDetailQuery(id: number) {
  return useQuery({
    queryKey: userKeys.detail(id),
    queryFn: async () => (await api.get<UserDetail>(`/users/${id}`)).data,
    refetchInterval: REFRESH_MS,
  });
}

const sitesPath = ({ kind, id }: SitesTarget) => `/${kind}s/${String(id)}/domains`;

export function useTargetSitesQuery(
  target: SitesTarget,
  who: SitesOf,
  page: number,
  perPage: number | undefined,
) {
  return useQuery({
    queryKey: userKeys.sites(target, who, page, perPage),
    queryFn: async () =>
      (
        await api.get<Paginated<TargetSite>>(sitesPath(target), {
          params: { who, page, per_page: perPage },
        })
      ).data,
    placeholderData: keepPreviousData,
  });
}

export const usersApi = {
  create: (user: NewUser) => post('/users', user),
  remove: (id: number) => del(`/users/${String(id)}`),
  bulkPause: (ids: number[]) => post('/users/bulk-pause', { ids }),
  bulkResume: (ids: number[]) => post('/users/bulk-resume', { ids }),
  setPassword: async ({ id, password }: { id: number; password: string }) =>
    (await api.put<NoticeResponse>(`/users/${id}/password`, { password })).data,
  setDnsPinning: async ({ id, enforce }: { id: number; enforce: boolean }) =>
    (await api.put<NoticeResponse>(`/users/${String(id)}/dns-pinning`, { enforce })).data,
  setSafeSearch: async ({ id, safesearch }: { id: number; safesearch: SafeSearchChoice }) =>
    (await api.put<NoticeResponse>(`/users/${id}/safesearch`, { safesearch })).data,
  pause: (id: number) => post(`/users/${id}/pause`),
  resume: (id: number) => post(`/users/${id}/resume`),
  removeSite: ({ target, siteId }: { target: SitesTarget; siteId: number }) =>
    del(`${sitesPath(target)}/${String(siteId)}`),
  // A pasted URL triggers a Crunchyroll title lookup server-side.
  approveShow: async ({ id, show }: { id: number; show: ShowInput }) =>
    (await api.post<NoticeResponse>(`/users/${id}/shows`, show, { timeout: LONG_TIMEOUT_MS })).data,
  removeShow: async ({ id, seriesId }: { id: number; seriesId: string }) =>
    (await api.delete<NoticeResponse>(`/users/${id}/shows/${encodeURIComponent(seriesId)}`)).data,
};

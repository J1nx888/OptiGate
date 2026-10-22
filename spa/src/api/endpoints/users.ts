import { useQuery } from '@tanstack/react-query';

import type { DomainMode } from '@/components/badges';

import { api, LONG_TIMEOUT_MS } from '../client';
import type { NoticeResponse, Paginated } from '../types';

export interface UserRow {
  id: number;
  username: string;
  display_name: string;
  paused_at: string | null;
  domain_count: number;
  show_count: number;
}

export interface UsersResponse {
  items: UserRow[];
  cert_banner_dismissed: boolean;
}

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
  note: 'empty' | 'too_large' | null;
}

/** What is blocked for a person, group or device, and through what. */
export interface Blocking {
  schedules: ReachingSchedule[];
  blocked_categories: BlockedCategoryRow[];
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

export type AssignedDomain = PatternJson & { mode: DomainMode };

export interface UserDetail extends Blocking {
  user: Omit<UserRow, 'domain_count' | 'show_count'>;
  active_schedules: { id: number; name: string; lockout_all: boolean }[];
  schedule_gaps: CoverageGap[];
  active_override: { id: number; schedule_name: string; expires_at: string } | null;
  override_schedules: { id: number; name: string }[];
  pause: { pausable_device_count: number; paused_device_count: number };
  devices: {
    id: number;
    mac_address: string;
    label: string | null;
    ignored: boolean;
    paused: boolean;
  }[];
  global_domains: (AssignedDomain & { note: string | null })[];
  shows: Show[];
  other_approved_shows: Show[];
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
  domains: (id: number, page: number, perPage: number | undefined) =>
    [...userKeys.all, 'domains', id, page, perPage] as const,
};

export function useUsersQuery() {
  return useQuery({
    queryKey: userKeys.list(),
    queryFn: async () => (await api.get<UsersResponse>('/users')).data,
  });
}

export function useUserDetailQuery(id: number) {
  return useQuery({
    queryKey: userKeys.detail(id),
    queryFn: async () => (await api.get<UserDetail>(`/users/${id}`)).data,
  });
}

export const fetchUserDomains = async (id: number, page: number, perPage: number | undefined) =>
  (
    await api.get<Paginated<AssignedDomain>>(`/users/${String(id)}/domains`, {
      params: { page, per_page: perPage },
    })
  ).data;

const post = async (url: string, body: unknown = {}) =>
  (await api.post<NoticeResponse>(url, body)).data;

export const usersApi = {
  create: (user: NewUser) => post('/users', user),
  remove: async (id: number) => (await api.delete<NoticeResponse>(`/users/${id}`)).data,
  bulkDelete: (ids: number[]) => post('/users/bulk-delete', { ids }),
  bulkPause: (ids: number[]) => post('/users/bulk-pause', { ids }),
  bulkResume: (ids: number[]) => post('/users/bulk-resume', { ids }),
  dismissCertBanner: () => post('/users/cert-banner/dismiss'),
  setPassword: async ({ id, password }: { id: number; password: string }) =>
    (await api.put<NoticeResponse>(`/users/${id}/password`, { password })).data,
  pause: (id: number) => post(`/users/${id}/pause`),
  resume: (id: number) => post(`/users/${id}/resume`),
  // A pasted URL triggers a Crunchyroll title lookup server-side.
  approveShow: async ({ id, show }: { id: number; show: ShowInput }) =>
    (await api.post<NoticeResponse>(`/users/${id}/shows`, show, { timeout: LONG_TIMEOUT_MS })).data,
  removeShow: async ({ id, seriesId }: { id: number; seriesId: string }) =>
    (await api.delete<NoticeResponse>(`/users/${id}/shows/${encodeURIComponent(seriesId)}`)).data,
};

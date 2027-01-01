import { useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { AccessSelection, NoticeResponse } from '../types';
import { post } from '../requests';
import type { Scope } from './allowlist';
import type { PhoneAppLists } from './awayFromHome';
import type { CoverageGap, ScheduleSummary, ScheduleWindow } from './users';

export interface ActiveOverride {
  id: number;
  schedule_name: string;
  target_label: string;
  target_kind: 'user' | 'group' | 'device';
  expires_at: string;
}

export interface ScheduleListRow extends ScheduleSummary {
  applies_to: Scope;
}

export interface SchedulesResponse {
  items: ScheduleListRow[];
  household_time_zone: string;
  coverage_gaps: CoverageGap[];
  active_overrides: ActiveOverride[];
}

export interface ScheduleDetail {
  schedule: ScheduleSummary;
  access: AccessSelection;
  category_ids: number[];
  all_categories: ScheduleCategory[];
  coverage_gaps: CoverageGap[];
  /** Downtime on managed phones (internal #214 Phase 2 slice 4). */
  phone_apps: SchedulePhoneApps;
}

/** What a schedule's phone apps mean (internal #718): paused while it is on, or
 *  the only ones that work then besides calls. */
export const SCHEDULE_APP_MODE = { pause: 'pause', only: 'only' } as const;

export type ScheduleAppMode = (typeof SCHEDULE_APP_MODE)[keyof typeof SCHEDULE_APP_MODE];

export interface SchedulePhoneApps extends PhoneAppLists {
  mode: ScheduleAppMode;
}

export interface ScheduleCategory {
  id: number;
  name: string;
  /** Who the category blocks at all times, by its own access. */
  always: AlwaysBlocked;
}

export interface AlwaysBlocked {
  everyone: boolean;
  /** People, then groups, then devices; empty when for Everyone or no one. */
  names: string[];
}

/** A window row as the form edits it (days may be empty until picked). */
export interface WindowInput {
  days: ScheduleWindow['days'];
  start_time: string;
  end_time: string;
}

export interface NewSchedule {
  name: string;
  windows: WindowInput[];
  time_zone: string;
  lockout_all: boolean;
  is_fallback: boolean;
  /** Who it is for; left out, no one yet. */
  access?: AccessSelection;
}

export interface ScheduleUpdate extends NewSchedule {
  access: AccessSelection;
  /** null = leave the categories as they are (a full lockout hides them). */
  category_ids: number[] | null;
}

export type CreatedResponse = NoticeResponse & { id: number };

export const scheduleKeys = {
  all: ['schedules'] as const,
  list: () => [...scheduleKeys.all, 'list'] as const,
  detail: (id: number) => [...scheduleKeys.all, 'detail', id] as const,
};

export function useSchedulesQuery() {
  return useQuery({
    queryKey: scheduleKeys.list(),
    queryFn: async () => (await api.get<SchedulesResponse>('/schedules')).data,
  });
}

export function useScheduleQuery(id: number) {
  return useQuery({
    queryKey: scheduleKeys.detail(id),
    queryFn: async () => (await api.get<ScheduleDetail>(`/schedules/${String(id)}`)).data,
  });
}

export const schedulesApi = {
  create: (input: NewSchedule) => post<CreatedResponse>('/schedules', input),
  remove: async (id: number) => (await api.delete<NoticeResponse>(`/schedules/${String(id)}`)).data,
  copy: (id: number) => post<CreatedResponse>(`/schedules/${String(id)}/copy`, {}),
  bulkDelete: (ids: number[]) => post('/schedules/bulk-delete', { ids }),
  bulkAccess: ({ ids, access }: { ids: number[]; access: AccessSelection }) =>
    post('/schedules/bulk-access', { ids, access }),
  update: async ({ id, ...body }: ScheduleUpdate & { id: number }) =>
    (await api.put<NoticeResponse>(`/schedules/${String(id)}`, body)).data,
  setPhoneApps: async ({
    id,
    packages,
    mode,
  }: {
    id: number;
    packages: string[];
    mode: ScheduleAppMode;
  }) => (await api.put<NoticeResponse>(`/schedules/${String(id)}/apps`, { packages, mode })).data,
};

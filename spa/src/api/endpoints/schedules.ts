import { useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { AccessSelection, NoticeResponse } from '../types';
import type { CoverageGap, ScheduleSummary, ScheduleWindow } from './users';

export interface ActiveOverride {
  id: number;
  schedule_name: string;
  target_label: string;
  target_kind: 'user' | 'group' | 'device';
  expires_at: string;
}

export interface SchedulesResponse {
  items: ScheduleSummary[];
  household_time_zone: string;
  coverage_gaps: CoverageGap[];
  active_overrides: ActiveOverride[];
}

export interface ScheduleDetail {
  schedule: ScheduleSummary;
  access: AccessSelection;
  category_ids: number[];
  all_categories: ScheduleCategory[];
  max_scoped: number;
  coverage_gaps: CoverageGap[];
}

export interface ScheduleCategory {
  id: number;
  name: string;
  /** Over max_scoped domains: blocked by a schedule only while it is for
   *  Everyone, and refused on any other (internal #256). */
  over_threshold: boolean;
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

const post = async <T = NoticeResponse>(url: string, body: unknown) =>
  (await api.post<T>(url, body)).data;

export const schedulesApi = {
  create: (input: NewSchedule) => post<CreatedResponse>('/schedules', input),
  remove: async (id: number) => (await api.delete<NoticeResponse>(`/schedules/${String(id)}`)).data,
  copy: (id: number) => post<CreatedResponse>(`/schedules/${String(id)}/copy`, {}),
  bulkDelete: (ids: number[]) => post('/schedules/bulk-delete', { ids }),
  bulkAccess: ({ ids, access }: { ids: number[]; access: AccessSelection }) =>
    post('/schedules/bulk-access', { ids, access }),
  update: async ({ id, ...body }: ScheduleUpdate & { id: number }) =>
    (await api.put<NoticeResponse>(`/schedules/${String(id)}`, body)).data,
};

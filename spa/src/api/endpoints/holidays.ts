import { useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { AccessSelection, NoticeResponse } from '../types';
import { post } from '../requests';
import type { CreatedResponse } from './schedules';
import type { DayCode } from './users';

/** Which weekend day's windows every schedule uses on a holiday (internal #276). */
export type DayType = 'sat' | 'sun';

export interface HolidayDates {
  id: number;
  /** "YYYY-MM-DD", inclusive. */
  start: string;
  end: string;
  yearly: boolean;
  /** Against the household's today; a yearly range is never past. */
  status: 'current' | 'upcoming' | 'past';
}

export interface Holiday {
  id: number;
  name: string;
  day_type: DayType;
  access: AccessSelection;
  dates: HolidayDates[];
  active_today: boolean;
}

export interface HolidaysResponse {
  items: Holiday[];
  today: string;
  max_days: number;
}

export interface HolidayDetail {
  holiday: Holiday;
  today: string;
  max_days: number;
}

/** The holiday a person, group or device is on today, or null. */
export interface HolidayToday {
  id: number;
  name: string;
  day_type: DayType;
}

/** One date as the holiday's page previews it. */
export interface HolidayPreview {
  date: string;
  /** One of the holiday's dates: `day` is its day type. */
  covered: boolean;
  day: DayCode;
  schedules: { id: number; name: string; windows: { start_time: string; end_time: string }[] }[];
}

export interface HolidayInput {
  name: string;
  day_type: DayType;
  access: AccessSelection;
}

export interface DatesInput {
  start: string;
  end: string;
  yearly: boolean;
}

export const holidayKeys = {
  all: ['holidays'] as const,
  list: () => [...holidayKeys.all, 'list'] as const,
  detail: (id: number) => [...holidayKeys.all, 'detail', id] as const,
  preview: (id: number, date: string) => [...holidayKeys.all, 'preview', id, date] as const,
};

export function useHolidaysQuery() {
  return useQuery({
    queryKey: holidayKeys.list(),
    queryFn: async () => (await api.get<HolidaysResponse>('/holidays')).data,
  });
}

export function useHolidayQuery(id: number) {
  return useQuery({
    queryKey: holidayKeys.detail(id),
    queryFn: async () => (await api.get<HolidayDetail>(`/holidays/${String(id)}`)).data,
  });
}

export function useHolidayPreviewQuery(id: number, date: string) {
  return useQuery({
    queryKey: holidayKeys.preview(id, date),
    queryFn: async () =>
      (await api.get<HolidayPreview>(`/holidays/${String(id)}/preview`, { params: { date } })).data,
    enabled: date !== '',
  });
}

const path = (id: number) => `/holidays/${String(id)}`;

export const holidaysApi = {
  create: (input: HolidayInput) => post<CreatedResponse>('/holidays', input),
  update: async ({ id, ...body }: HolidayInput & { id: number }) =>
    (await api.put<NoticeResponse>(path(id), body)).data,
  remove: async (id: number) => (await api.delete<NoticeResponse>(path(id))).data,
  addDates: ({ id, ...body }: DatesInput & { id: number }) =>
    post<CreatedResponse>(`${path(id)}/dates`, body),
  /** No `until`: today only ("Snow Day today"). */
  startToday: ({ id, until }: { id: number; until?: string }) =>
    post<CreatedResponse>(`${path(id)}/today`, until ? { until } : {}),
  copyToNextYear: ({ id, datesId }: { id: number; datesId: number }) =>
    post<CreatedResponse>(`${path(id)}/dates/${String(datesId)}/next-year`, {}),
  removeDates: async ({ id, datesId }: { id: number; datesId: number }) =>
    (await api.delete<NoticeResponse>(`${path(id)}/dates/${String(datesId)}`)).data,
};

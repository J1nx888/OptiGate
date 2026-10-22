import { api } from '../client';
import type { NoticeResponse } from '../types';

export interface OverrideInput {
  schedule_id: number;
  /** "user:5" | "group:2" | "device:7" */
  target: string;
  duration_minutes?: number;
  until_time?: string;
  until_start?: boolean;
}

/** "Shift mode now" (Users, Groups and Schedules pages). */
export const overridesApi = {
  create: async (input: OverrideInput) =>
    (await api.post<NoticeResponse>('/schedule-overrides', input)).data,
  cancel: async (id: number) =>
    (await api.delete<NoticeResponse>(`/schedule-overrides/${id}`)).data,
};

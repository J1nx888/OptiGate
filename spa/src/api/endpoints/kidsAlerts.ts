import { useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { NoticeResponse } from '../types';
import { put } from '../requests';
import { deviceKeys } from './devices';
import { userKeys } from './users';

/** What the lock screen shows: the approved thing's name, or a fixed line. */
export type AlertText = 'title' | 'generic';

export interface AlertPerson {
  id: number;
  name: string;
  on: boolean;
  /** How many of their devices have alerts on. */
  devices_on: number;
}

/** Alerts on the children's devices (internal #265). */
export interface KidsAlertsView {
  enabled: boolean;
  text: AlertText;
  people: AlertPerson[];
}

export interface KidsAlertsInput {
  enabled: boolean;
  text: AlertText;
  /** Exactly who has alerts on. */
  people: number[];
}

/** One browser or installed app on a device that turned alerts on. */
export interface DeviceAlert {
  id: number;
  installed: boolean;
  created_at: string;
  last_sent_at: string | null;
}

export const kidsAlertKeys = {
  view: ['kids-alerts'] as const,
};

/** A change shows on Settings, the person pages and the device pages. */
export const KIDS_ALERTS_INVALIDATE = [kidsAlertKeys.view, deviceKeys.all, userKeys.all];

export function useKidsAlertsQuery() {
  return useQuery({
    queryKey: kidsAlertKeys.view,
    queryFn: async () => (await api.get<KidsAlertsView>('/settings/kids-alerts')).data,
  });
}

export const kidsAlertsApi = {
  save: (body: KidsAlertsInput) => put('/settings/kids-alerts', body),
  setPerson: ({ userId, on }: { userId: number; on: boolean }) =>
    put(`/users/${String(userId)}/kids-alerts`, { on }),
  remove: async ({ deviceId, id }: { deviceId: number; id: number }) =>
    (await api.delete<NoticeResponse>(`/devices/${String(deviceId)}/alerts/${String(id)}`)).data,
};

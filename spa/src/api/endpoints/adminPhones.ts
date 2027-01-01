import { useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { NoticeResponse } from '../types';

/** One admin phone (internal #247): it manages OptiGate over the tunnel. */
export interface AdminPhone {
  id: number;
  name: string;
  /** Its address inside the tunnel range. */
  address: string;
  created_at: string;
  last_handshake_at: string | null;
  /** Its tunnel connects from the home network right now. */
  at_home: boolean;
  last_sign_in_at: string | null;
}

/** What turning admin phones on needs; each must be true. */
export interface AdminPhonesReady {
  away_on: boolean;
  endpoint_set: boolean;
  alerts_set: boolean;
  dashboard_reachable: boolean;
}

export interface AdminPhonesView {
  enabled: boolean;
  ready: AdminPhonesReady;
  /** https://<box tunnel address>:8787, null while away from home is off. */
  address: string | null;
  phones: AdminPhone[];
}

/** A phone's configuration, shown once and never stored. */
export interface IssuedAdminPhone extends NoticeResponse {
  id: number;
  address: string;
  /** The bookmark: the dashboard on the box's tunnel address. */
  dashboard: string;
  config: string;
  /** The configuration as a QR code, an SVG data URI. */
  qr: string;
}

export const adminPhoneKeys = {
  view: ['admin-phones'] as const,
};

export const ADMIN_PHONES_INVALIDATE = [adminPhoneKeys.view];

export function useAdminPhonesQuery() {
  return useQuery({
    queryKey: adminPhoneKeys.view,
    queryFn: async () => (await api.get<AdminPhonesView>('/admin-phones')).data,
  });
}

const phonePath = (id: number) => `/admin-phones/${String(id)}`;

export const adminPhonesApi = {
  turnOn: async () => (await api.post<NoticeResponse>('/admin-phones/on', {})).data,
  turnOff: async () => (await api.post<NoticeResponse>('/admin-phones/off', {})).data,
  add: async (name: string) => (await api.post<IssuedAdminPhone>('/admin-phones', { name })).data,
  newQr: async (id: number) =>
    (await api.post<IssuedAdminPhone>(`${phonePath(id)}/new-qr`, {})).data,
  remove: async (id: number) => (await api.delete<NoticeResponse>(phonePath(id))).data,
  removeAll: async () => (await api.delete<NoticeResponse>('/admin-phones')).data,
};

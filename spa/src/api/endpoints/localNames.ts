import { useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { NoticeResponse } from '../types';

export interface LocalName {
  id: number;
  /** An exact host, or "*.<host>" for every name below that host. */
  name: string;
  /** An IPv4 address (an A answer) or a host name (an alias). */
  answer: string;
  note: string;
}

export interface LocalNamesResponse {
  items: LocalName[];
  /** OptiGate's own name (Settings → Troubleshooting), always answered with optigate_address. */
  optigate_hostname: string;
  /** The box's address from DASHBOARD_URL; null when DASHBOARD_URL isn't a plain IPv4 address. */
  optigate_address: string | null;
}

export interface NewLocalName {
  name: string;
  answer: string;
  note: string;
}

export const localNameKeys = {
  all: ['local-names'] as const,
};

export function useLocalNamesQuery() {
  return useQuery({
    queryKey: localNameKeys.all,
    queryFn: async () => (await api.get<LocalNamesResponse>('/local-names')).data,
  });
}

export const localNamesApi = {
  add: async (body: NewLocalName) => (await api.post<NoticeResponse>('/local-names', body)).data,
  remove: async (id: number) =>
    (await api.delete<NoticeResponse>(`/local-names/${String(id)}`)).data,
};

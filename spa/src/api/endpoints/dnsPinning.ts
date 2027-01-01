import { useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { NoticeResponse } from '../types';

/** A destination DNS-pinned connections' blocking never refuses (internal #134
 *  phase 2): an IPv4 network, or a bare address for a /32. */
export interface PinExpected {
  cidr: string;
  note: string;
  created_at: string | null;
}

export interface PinExpectedResponse {
  entries: PinExpected[];
  max_entries: number;
  /** Whether DNS-pinned connection checking is on (System > Health). */
  checking: boolean;
}

export interface NewPinExpected {
  cidr: string;
  note: string;
}

export const pinExpectedKeys = { all: ['dns-pinning', 'expected'] as const };

export function usePinExpectedQuery() {
  return useQuery({
    queryKey: pinExpectedKeys.all,
    queryFn: async () => (await api.get<PinExpectedResponse>('/dns-pinning/expected')).data,
  });
}

export const pinExpectedApi = {
  add: async (body: NewPinExpected) =>
    (await api.post<NoticeResponse>('/dns-pinning/expected', body)).data,
  remove: async (cidr: string) =>
    (await api.delete<NoticeResponse>('/dns-pinning/expected', { params: { cidr } })).data,
};

import { useQuery } from '@tanstack/react-query';

import { api } from '../client';

export interface EntityOption {
  id: number;
  label: string;
}

export interface EntityLookups {
  users: (EntityOption & { username: string })[];
  groups: (EntityOption & { ignored: boolean })[];
  devices: (EntityOption & { mac_address: string })[];
}

export type OriginKind =
  | 'user'
  | 'group'
  | 'device'
  | 'schedule'
  | 'category'
  | 'domain'
  | 'allowlist_group'
  | 'allowlist';

export interface Origin {
  kind: OriginKind;
  id: number;
  name: string;
}

export const lookupKeys = {
  entities: ['lookups', 'entities'] as const,
  timeZones: ['lookups', 'time-zones'] as const,
  origin: (from: string) => ['lookups', 'origin', from] as const,
};

/** Every mutation that creates/renames/deletes a user, group or device
 *  invalidates lookupKeys.entities. */
export function useEntityLookups() {
  return useQuery({
    queryKey: lookupKeys.entities,
    queryFn: async () => (await api.get<EntityLookups>('/lookups/entities')).data,
  });
}

export function useTimeZones() {
  return useQuery({
    queryKey: lookupKeys.timeZones,
    queryFn: async () => (await api.get<{ items: string[] }>('/lookups/time-zones')).data.items,
    staleTime: Infinity,
  });
}

export function useOrigin(from: string | null) {
  return useQuery({
    queryKey: lookupKeys.origin(from ?? ''),
    queryFn: async () =>
      (await api.get<Origin | null>('/lookups/origin', { params: { from } })).data,
    enabled: Boolean(from),
  });
}

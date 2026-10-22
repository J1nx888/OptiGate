import { useQuery } from '@tanstack/react-query';

import { useAuthStore } from '@/auth/authStore';

import { api } from '../client';

export interface Meta {
  household_time_zone: string;
  pending_approval_count: number;
  interception_down: boolean;
  /** Red parts of Health → Overview (the sidebar's "!"). */
  health_problems: number;
  /** Amber parts (worth a look). */
  health_warnings: number;
  /** Kids' YouTube requests waiting for a parent. */
  youtube_pending_requests: number;
  /** Which integrations are switched on, by key (internal #172). */
  integrations: Record<string, boolean>;
  /** Where an approved thing opens on its service, by integration and
   *  kind: a URL with {id} (internal #228). */
  admin_links: Record<string, Record<string, string>>;
}

export const metaKeys = { all: ['meta'] as const };

export function useMetaQuery() {
  const signedIn = useAuthStore((s) => s.status === 'signed_in');
  return useQuery({
    queryKey: metaKeys.all,
    queryFn: async () => (await api.get<Meta>('/meta')).data,
    // Not on the login page: it would only ever answer 401.
    enabled: signedIn,
    // Nav badges: the legacy chrome recomputed them on every page load.
    refetchInterval: 30_000,
  });
}

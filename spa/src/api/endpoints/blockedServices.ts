import { useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { AccessSelection, NoticeResponse } from '../types';

/** Why a service's rule isn't one of its category's domains (common/service_catalog.SKIP_REASONS). */
export const SERVICE_SKIP_REASONS = [
  'exception',
  'regex',
  'address',
  'dnstype',
  'denyallow',
  'custom_answer',
  'client',
  'modifier',
  'unsupported',
] as const;

export type ServiceSkipReason = (typeof SERVICE_SKIP_REASONS)[number];

/** The service list's groups, in the order the card's filter lists them; an unknown group shows its id. */
export const SERVICE_GROUPS = [
  'ai',
  'cdn',
  'dating',
  'gambling',
  'gaming',
  'hosting',
  'messenger',
  'privacy',
  'shopping',
  'social_network',
  'software',
  'streaming',
] as const;

export interface SkippedRule {
  rule: string;
  reason: ServiceSkipReason;
}

/** Another category that blocks some of a service's domains (it blocks someone), and how many. */
export interface CoveringCategory {
  id: number;
  name: string;
  count: number;
}

/** A service as the catalog lists it, or as its category remembers it once the catalog drops it. */
export interface ServiceInfo {
  id: string;
  name: string;
  group: string | null;
  /** False once the catalog no longer lists it: its category keeps its last domains. */
  listed: boolean;
  entry_count: number;
  skipped: SkippedRule[];
  /** Turning the service off doesn't unblock what these still block. */
  also_blocked_by: CoveringCategory[];
}

/** The service's category: who it blocks lives on that category's page. */
export interface ServiceCategory {
  id: number;
  name: string;
  enabled: boolean;
  access: AccessSelection;
  schedule_count: number;
}

export interface BlockedService extends ServiceInfo {
  category: ServiceCategory | null;
  /** A switched-on integration watched on the Watch page whose service this is: blocking the service blocks its
   *  Watch page too, unless it is unticked on the integration's page. */
  integration: { key: string; name: string; admin_path: string } | null;
}

/** GET /blocked-services (dashboard/services/blocked_services.BlockedServices.view). */
export interface BlockedServicesResponse {
  catalog: { source: string; updated_at: string | null; error: string | null };
  update_requested_at: string | null;
  items: BlockedService[];
}

export const blockedServiceKeys = {
  all: ['blocked-services'] as const,
  list: () => [...blockedServiceKeys.all, 'list'] as const,
};

export function useBlockedServicesQuery() {
  return useQuery({
    queryKey: blockedServiceKeys.list(),
    queryFn: async () => (await api.get<BlockedServicesResponse>('/blocked-services')).data,
  });
}

export const blockedServicesApi = {
  setEnabled: async ({ id, enabled }: { id: string; enabled: boolean }) =>
    (await api.patch<NoticeResponse>(`/blocked-services/${encodeURIComponent(id)}`, { enabled }))
      .data,
  updateNow: async () => (await api.post<NoticeResponse>('/blocked-services/update', {})).data,
};

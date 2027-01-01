import { useQuery } from '@tanstack/react-query';

import type { DomainMode } from '@/components/badges';

import { api, LONG_TIMEOUT_MS } from '../client';
import type { NoticeResponse } from '../types';
import type { CuratedDevice } from './curated';
import { type PatternJson, type Show, userKeys } from './users';

export interface CrunchyrollSeries extends Show {
  users: { id: number; name: string }[];
}

/** An approval no switched-on person still has on their list: the same
 *  shape for every integration's "Nobody is watching these" card. */
export interface UnwatchedApproval {
  kind: string;
  target_id: string;
  title: string;
  /** Whole days nobody has had it. */
  days: number;
  /** It was kept before and is being raised again (30 days later). */
  reminder: boolean;
  /** Names of the people who took it off their own list. */
  removed_by: string[];
}

export interface RequiredDomain extends PatternJson {
  id: number;
  mode: DomainMode;
  note: string | null;
}

export interface CrunchyrollPerson {
  id: number;
  display_name: string;
  /** The integration manages this person (their own switch, internal #172). */
  enabled: boolean;
  /** How many shows are approved for them. */
  shows: number;
  /** Crunchyroll is blocked on the ones that aren't `bump_eligible`
   *  while the integration is on. */
  devices: CuratedDevice[];
}

/** One of the parent's own site rules. */
export interface SiteRule {
  id: number;
  pattern: string;
  pattern_display: string;
  is_regex: boolean;
}

export interface CrunchyrollView {
  /** The household switch. Off: none of the integration's rows exist. */
  enabled: boolean;
  /** Settings from an earlier time it was on are waiting to come back. */
  has_stash: boolean;
  /** The parent's own rule for a Crunchyroll address, used there instead of the show check (internal #823). */
  rule_in_the_way: SiteRule | null;
  /** Household totals, shared devices included. */
  devices_decrypted: number;
  devices_blocked: string[];
  series: CrunchyrollSeries[];
  /** Shows nobody switched on still has on their Kids Dashboard list (internal #226). */
  unwatched: UnwatchedApproval[];
  known_series: Show[];
  users: CrunchyrollPerson[];
  required_domains: RequiredDomain[];
}

export interface ApprovalInput {
  user_ids: number[];
  existing_series_id?: string;
  url?: string;
  name?: string;
}

/** An integration as the first page lists it. */
export interface IntegrationSummary {
  /** Its registry key. */
  key: string;
  name: string;
  enabled: boolean;
  /** Names of the children it is on for; none while it is off. */
  people: string[];
  /** Children's requests that wait. */
  waiting: number;
}

export const integrationKeys = {
  overview: ['integrations', 'overview'] as const,
  crunchyroll: ['integrations', 'crunchyroll'] as const,
};

/** Changed by any Crunchyroll change, wherever it is made: the page lists
 *  every person's shows, and each person's page lists their own. */
export const CRUNCHYROLL_INVALIDATE = [integrationKeys.crunchyroll, userKeys.all];

export function useIntegrationsQuery() {
  return useQuery({
    queryKey: integrationKeys.overview,
    // An integration's own page may just have changed it.
    refetchOnMount: 'always',
    queryFn: async () =>
      (await api.get<{ items: IntegrationSummary[] }>('/integrations')).data.items,
  });
}

export function useCrunchyrollQuery() {
  return useQuery({
    queryKey: integrationKeys.crunchyroll,
    queryFn: async () => (await api.get<CrunchyrollView>('/integrations/crunchyroll')).data,
  });
}

const show = (seriesId: string) =>
  `/integrations/crunchyroll/shows/${encodeURIComponent(seriesId)}`;

export const crunchyrollApi = {
  setEnabled: async (enabled: boolean) =>
    (await api.put<NoticeResponse>('/integrations/crunchyroll/enabled', { enabled })).data,
  setPerson: async ({ userId, enabled }: { userId: number; enabled: boolean }) =>
    (await api.put<NoticeResponse>(`/integrations/crunchyroll/people/${userId}`, { enabled })).data,
  // A pasted URL triggers a Crunchyroll title lookup server-side.
  approve: async (input: ApprovalInput) =>
    (
      await api.post<NoticeResponse>('/integrations/crunchyroll/approvals', input, {
        timeout: LONG_TIMEOUT_MS,
      })
    ).data,
  removeAll: async (seriesId: string) => (await api.delete<NoticeResponse>(show(seriesId))).data,
  removeOne: async ({ seriesId, userId }: { seriesId: string; userId: number }) =>
    (await api.delete<NoticeResponse>(`${show(seriesId)}/users/${userId}`)).data,
  keepUnwatched: async (seriesId: string) =>
    (
      await api.post<NoticeResponse>('/integrations/crunchyroll/unwatched/keep', {
        target_id: seriesId,
      })
    ).data,
};

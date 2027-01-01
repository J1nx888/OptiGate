import { keepPreviousData, useQuery } from '@tanstack/react-query';

import type { DomainMode } from '@/components/badges';

import { api } from '../client';
import type { AccessSelection, NoticeResponse, Paginated } from '../types';
import { post } from '../requests';
import type { AllowlistMember, Scope } from './allowlist';
import type { PatternJson } from './users';

export interface DomainRow extends PatternJson {
  id: number;
  mode: DomainMode;
  is_global: boolean;
  note: string | null;
}

/** One row of Rules > Sites (services/sites.py): a site with a rule of its
 *  own, a site that is always allowed, or a group of those. */
export type SiteRow =
  | (DomainRow & { type: 'site'; applies_to: Scope; page_count: number })
  | (AllowlistMember & { type: 'always_allow'; applies_to: Scope })
  | {
      type: 'always_allow_group';
      id: number;
      name: string;
      site_count: number;
      applies_to: Scope;
      /** The sites in it that the search found. */
      found: string[];
    };

export interface TargetFilter {
  kind: 'user' | 'group' | 'device';
  id: number;
  label: string;
  target: string;
}

export interface DomainsResponse extends Paginated<SiteRow> {
  filter: TargetFilter | null;
  any_exist: boolean;
  /** Whether a site with a rule of its own is among them, on any page. */
  any_rules: boolean;
}

export interface DomainListParams {
  target: string;
  q: string;
  page: number;
  per_page: number | undefined;
  /** Without the always-allowed sites: changing several is for rules. */
  rulesOnly: boolean;
}

export interface DomainDetail {
  domain: DomainRow & { kind: string; protected: boolean };
  access: AccessSelection;
  paths: { id: number; pattern: string }[];
}

export interface NewDomain {
  pattern: string;
  is_regex: boolean;
  mode: DomainMode;
  note: string;
  access: AccessSelection;
}

export interface ApprovedPage {
  user_id: number;
  url: string;
  /** Sent once a parent agreed to what a site's first rule blocks. Without
   *  it, a site with no rule is refused (NO_RULE_YET). */
  new_rule: boolean;
}

export const NO_RULE_YET = 'domains.approve_page.no_rule';

export const domainKeys = {
  all: ['domains'] as const,
  list: (params: DomainListParams) => [...domainKeys.all, 'list', params] as const,
  detail: (id: number) => [...domainKeys.all, 'detail', id] as const,
};

export function useDomainsQuery(params: DomainListParams) {
  return useQuery({
    queryKey: domainKeys.list(params),
    queryFn: async () =>
      (
        await api.get<DomainsResponse>('/domains', {
          params: {
            target: params.target || undefined,
            q: params.q || undefined,
            page: params.page,
            per_page: params.per_page,
            only: params.rulesOnly ? 'rules' : undefined,
          },
        })
      ).data,
    placeholderData: keepPreviousData,
  });
}

export function useDomainQuery(id: number) {
  return useQuery({
    queryKey: domainKeys.detail(id),
    queryFn: () => domainsApi.detail(id),
  });
}

export const domainsApi = {
  detail: async (id: number) => (await api.get<DomainDetail>(`/domains/${id}`)).data,
  create: (domain: NewDomain) => post('/domains', domain),
  remove: async (id: number) => (await api.delete<NoticeResponse>(`/domains/${id}`)).data,
  bulkDelete: (ids: number[]) => post('/domains/bulk-delete', { ids }),
  bulkAccess: ({ ids, access }: { ids: number[]; access: AccessSelection }) =>
    post('/domains/bulk-access', { ids, access }),
  approvePage: (page: ApprovedPage) => post('/domains/approve-page', page),
  update: async ({ id, mode, note }: { id: number; mode: DomainMode; note: string }) =>
    (await api.patch<NoticeResponse>(`/domains/${id}`, { mode, note })).data,
  setAccess: async ({ id, access }: { id: number; access: AccessSelection }) =>
    (await api.put<NoticeResponse>(`/domains/${id}/access`, { access })).data,
  addPath: ({ id, path }: { id: number; path: string }) => post(`/domains/${id}/paths`, { path }),
  removePath: async (pathId: number) =>
    (await api.delete<NoticeResponse>(`/domain-paths/${pathId}`)).data,
};

import { keepPreviousData, useQuery } from '@tanstack/react-query';

import type { DomainMode } from '@/components/badges';

import { api } from '../client';
import type { AccessSelection, NoticeResponse, Paginated } from '../types';
import type { PatternJson } from './users';

export interface DomainRow extends PatternJson {
  id: number;
  mode: DomainMode;
  is_global: boolean;
  note: string | null;
}

export interface TargetFilter {
  kind: 'user' | 'group' | 'device';
  id: number;
  label: string;
  target: string;
}

export interface DomainsResponse extends Paginated<DomainRow> {
  filter: TargetFilter | null;
  any_domains_exist: boolean;
}

export interface DomainListParams {
  target: string;
  q: string;
  page: number;
  per_page: number | undefined;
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
          },
        })
      ).data,
    placeholderData: keepPreviousData,
  });
}

export function useDomainQuery(id: number) {
  return useQuery({
    queryKey: domainKeys.detail(id),
    queryFn: async () => (await api.get<DomainDetail>(`/domains/${id}`)).data,
  });
}

const post = async (url: string, body: unknown) => (await api.post<NoticeResponse>(url, body)).data;

export const domainsApi = {
  create: (domain: NewDomain) => post('/domains', domain),
  remove: async (id: number) => (await api.delete<NoticeResponse>(`/domains/${id}`)).data,
  bulkDelete: (ids: number[]) => post('/domains/bulk-delete', { ids }),
  bulkAccess: ({ ids, access }: { ids: number[]; access: AccessSelection }) =>
    post('/domains/bulk-access', { ids, access }),
  approvePage: (input: { user_id: number; url: string }) => post('/domains/approve-page', input),
  update: async ({ id, mode, note }: { id: number; mode: DomainMode; note: string }) =>
    (await api.patch<NoticeResponse>(`/domains/${id}`, { mode, note })).data,
  setAccess: async ({ id, access }: { id: number; access: AccessSelection }) =>
    (await api.put<NoticeResponse>(`/domains/${id}/access`, { access })).data,
  addPath: ({ id, path }: { id: number; path: string }) => post(`/domains/${id}/paths`, { path }),
  removePath: async (pathId: number) =>
    (await api.delete<NoticeResponse>(`/domain-paths/${pathId}`)).data,
};

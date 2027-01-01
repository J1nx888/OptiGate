import { keepPreviousData, useQuery } from '@tanstack/react-query';

import { api, LONG_TIMEOUT_MS } from '../client';
import type { AccessSelection, NoticeResponse, Paginated } from '../types';
import { post, put } from '../requests';
import type { Scope } from './allowlist';
import type { ServiceInfo } from './blockedServices';
import type { PatternJson, ScheduleRow } from './users';

export interface CategoryRow {
  id: number;
  name: string;
  domain_count: number;
  is_global: boolean;
  subscription_url: string | null;
  last_synced_at: string | null;
  /** A blocked service's category: its domains follow the service list. Null for an ordinary category. */
  service_id: string | null;
  /** False once its service is turned off (always true for an ordinary category). */
  service_enabled: boolean;
}

/** A category in the list: who it is always blocked for, and the schedules
 *  that block it for a while. */
export interface CategoryListRow extends CategoryRow {
  applies_to: Scope;
  schedules: { id: number; name: string; applies_to: Scope }[];
}

export interface CatalogItem {
  slug: string;
  label: string;
  url: string;
}

export interface CategoriesResponse {
  items: CategoryListRow[];
  max_scoped: number;
  catalog: CatalogItem[];
  show_region_specific: boolean;
}

export interface LookupMatch extends PatternJson {
  category: { id: number; name: string };
  overridden: boolean;
}

export interface LookupResponse {
  domain: string;
  results: LookupMatch[];
}

/** A schedule the category is not in, for the "Add to a schedule" picker. */
export interface OtherSchedule {
  id: number;
  name: string;
  lockout_all: boolean;
  is_fallback: boolean;
  is_global: boolean;
}

export interface CategoryDetail {
  category: Omit<CategoryRow, 'domain_count'>;
  /** A blocked service's category: its service, from the stored list. */
  service: ServiceInfo | null;
  domain_count: number;
  over_threshold: boolean;
  max_scoped: number;
  access: AccessSelection;
  /** The schedules it is blocked during; "on now" = for anyone. */
  schedules: ScheduleRow[];
  other_schedules: OtherSchedule[];
}

export interface CategoryDomainRow extends PatternJson {
  id: number;
  source: 'manual' | 'subscription';
}

export interface CategoryDomainParams {
  q: string;
  page: number;
  per_page: number | undefined;
}

export const categoryKeys = {
  all: ['categories'] as const,
  list: () => [...categoryKeys.all, 'list'] as const,
  lookup: (domain: string) => [...categoryKeys.all, 'lookup', domain] as const,
  detail: (id: number) => [...categoryKeys.all, 'detail', id] as const,
  domains: (id: number, params: CategoryDomainParams) =>
    [...categoryKeys.all, 'domains', id, params] as const,
};

export function useCategoriesQuery() {
  return useQuery({
    queryKey: categoryKeys.list(),
    queryFn: async () => (await api.get<CategoriesResponse>('/categories')).data,
  });
}

/** The cross-category lookup; off while `domain` is empty. */
export function useCategoryLookupQuery(domain: string) {
  return useQuery({
    queryKey: categoryKeys.lookup(domain),
    queryFn: async () =>
      (await api.get<LookupResponse>('/categories/lookup', { params: { domain } })).data,
    enabled: domain !== '',
  });
}

export function useCategoryQuery(id: number) {
  return useQuery({
    queryKey: categoryKeys.detail(id),
    queryFn: async () => (await api.get<CategoryDetail>(`/categories/${String(id)}`)).data,
  });
}

export function useCategoryDomainsQuery(id: number, params: CategoryDomainParams) {
  return useQuery({
    queryKey: categoryKeys.domains(id, params),
    queryFn: async () =>
      (
        await api.get<Paginated<CategoryDomainRow>>(`/categories/${String(id)}/domains`, {
          params: { q: params.q || undefined, page: params.page, per_page: params.per_page },
        })
      ).data,
    placeholderData: keepPreviousData,
  });
}

/** Anything that fetches a subscription waits on the source (20 s per
 *  list, server side), so those calls get the long timeout. */
export const categoriesApi = {
  create: (input: { name: string; subscription_url: string }) =>
    post('/categories', input, LONG_TIMEOUT_MS),
  remove: async (id: number) =>
    (await api.delete<NoticeResponse>(`/categories/${String(id)}`)).data,
  bulkDelete: (ids: number[]) => post('/categories/bulk-delete', { ids }),
  bulkAccess: ({ ids, access }: { ids: number[]; access: AccessSelection }) =>
    post('/categories/bulk-access', { ids, access }),
  bulkSync: (ids: number[]) => post('/categories/bulk-sync', { ids }, LONG_TIMEOUT_MS),
  syncAll: () => post('/categories/sync-all', {}, LONG_TIMEOUT_MS),
  setAccess: ({ id, access }: { id: number; access: AccessSelection }) =>
    put(`/categories/${String(id)}/access`, { access }),
  addDomain: ({ id, pattern, is_regex }: { id: number; pattern: string; is_regex: boolean }) =>
    post(`/categories/${String(id)}/domains`, { pattern, is_regex }),
  bulkAddDomains: ({ id, patterns }: { id: number; patterns: string }) =>
    post(`/categories/${String(id)}/domains/bulk`, { patterns }),
  removeDomain: async (domainId: number) =>
    (await api.delete<NoticeResponse>(`/category-domains/${String(domainId)}`)).data,
  sync: (id: number) => post(`/categories/${String(id)}/sync`, {}, LONG_TIMEOUT_MS),
  setSubscription: ({ id, subscription_url }: { id: number; subscription_url: string }) =>
    put(`/categories/${String(id)}/subscription`, { subscription_url }),
  /** One schedule link at a time; the schedule is otherwise untouched. */
  addToSchedule: ({ id, schedule_id }: { id: number; schedule_id: number }) =>
    post(`/categories/${String(id)}/schedules`, { schedule_id }),
  removeFromSchedule: async ({ id, schedule_id }: { id: number; schedule_id: number }) =>
    (await api.delete<NoticeResponse>(`/categories/${String(id)}/schedules/${String(schedule_id)}`))
      .data,
};

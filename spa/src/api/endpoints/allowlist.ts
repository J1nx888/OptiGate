import { useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { AccessSelection, NoticeResponse } from '../types';
import type { PatternJson } from './users';

/** Who an entry or group applies to, as names (services/allowlist.scope_json). */
export interface Scope {
  is_global: boolean;
  users: string[];
  groups: string[];
  devices: string[];
}

export interface AllowlistMember extends PatternJson {
  id: number;
  note: string | null;
}

export interface AllowlistOverview {
  groups: { id: number; name: string; scope: Scope; members: AllowlistMember[] }[];
  ungrouped: (AllowlistMember & { scope: Scope })[];
  group_names: string[];
}

export interface AllowlistEntryDetail {
  entry: AllowlistMember;
  group: { id: number; name: string } | null;
  all_groups: { id: number; name: string }[];
  access: AccessSelection;
}

export interface AllowlistGroupDetail {
  group: { id: number; name: string };
  access: AccessSelection;
  members: AllowlistMember[];
}

export interface NewAllowlistEntry {
  pattern: string;
  is_regex: boolean;
  note: string;
  group: string;
  access: AccessSelection;
}

export const allowlistKeys = {
  all: ['allowlist'] as const,
  overview: () => [...allowlistKeys.all, 'overview'] as const,
  entry: (id: number) => [...allowlistKeys.all, 'entry', id] as const,
  group: (id: number) => [...allowlistKeys.all, 'group', id] as const,
};

export function useAllowlistQuery() {
  return useQuery({
    queryKey: allowlistKeys.overview(),
    queryFn: async () => (await api.get<AllowlistOverview>('/allowlist')).data,
  });
}

export function useAllowlistEntryQuery(id: number) {
  return useQuery({
    queryKey: allowlistKeys.entry(id),
    queryFn: async () => (await api.get<AllowlistEntryDetail>(`/allowlist/${id}`)).data,
  });
}

export function useAllowlistGroupQuery(id: number) {
  return useQuery({
    queryKey: allowlistKeys.group(id),
    queryFn: async () => (await api.get<AllowlistGroupDetail>(`/allowlist-groups/${id}`)).data,
  });
}

const data = <T>(p: Promise<{ data: T }>) => p.then((r) => r.data);

export const allowlistApi = {
  create: (entry: NewAllowlistEntry) => data(api.post<NoticeResponse>('/allowlist', entry)),
  update: ({ id, ...body }: { id: number; pattern: string; is_regex: boolean; note: string }) =>
    data(api.patch<NoticeResponse>(`/allowlist/${id}`, body)),
  setAccess: ({ id, access }: { id: number; access: AccessSelection }) =>
    data(api.put<NoticeResponse>(`/allowlist/${id}/access`, { access })),
  putInGroup: ({ id, groupId }: { id: number; groupId: number }) =>
    data(api.put<NoticeResponse>(`/allowlist/${id}/group`, { group_id: groupId })),
  takeOutOfGroup: (id: number) => data(api.delete<NoticeResponse>(`/allowlist/${id}/group`)),
  remove: (id: number) => data(api.delete<NoticeResponse>(`/allowlist/${id}`)),
  renameGroup: ({ id, name }: { id: number; name: string }) =>
    data(api.patch<NoticeResponse>(`/allowlist-groups/${id}`, { name })),
  setGroupAccess: ({ id, access }: { id: number; access: AccessSelection }) =>
    data(api.put<NoticeResponse>(`/allowlist-groups/${id}/access`, { access })),
  removeGroup: (id: number) => data(api.delete<NoticeResponse>(`/allowlist-groups/${id}`)),
};

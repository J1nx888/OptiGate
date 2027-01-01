import { useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { AccessSelection, NoticeResponse } from '../types';
import type { PatternJson } from './users';

/** Who a rule applies to, as names (services/applies_to.py). */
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

export interface AllowlistGroupNames {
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
  groupNames: () => [...allowlistKeys.all, 'group-names'] as const,
  entry: (id: number) => [...allowlistKeys.all, 'entry', id] as const,
  group: (id: number) => [...allowlistKeys.all, 'group', id] as const,
};

/** The groups a new always-allowed site can go in. */
export function useAllowlistGroupNamesQuery() {
  return useQuery({
    queryKey: allowlistKeys.groupNames(),
    queryFn: async () => (await api.get<AllowlistGroupNames>('/allowlist')).data.group_names,
  });
}

export function useAllowlistEntryQuery(id: number) {
  return useQuery({
    queryKey: allowlistKeys.entry(id),
    queryFn: () => allowlistApi.detail(id),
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
  detail: (id: number) => data(api.get<AllowlistEntryDetail>(`/allowlist/${id}`)),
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

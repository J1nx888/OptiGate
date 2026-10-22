import { keepPreviousData, useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { NoticeResponse, Paginated } from '../types';
import type { AssignedDomain, Blocking } from './users';

export interface DeviceAssignment {
  kind: 'ignored' | 'user' | 'group' | 'none';
  id: number | null;
  label: string | null;
}

export interface DeviceRow {
  id: number;
  mac_address: string;
  label: string | null;
  manufacturer: string | null;
  current_hostname: string | null;
  current_ip: string | null;
  network_last_seen: string | null;
  binding_source: string | null;
  created_at: string | null;
  assignment: DeviceAssignment;
  ignored: boolean;
  group_ignored: boolean;
  effective_ignored: boolean;
  bump_enabled: boolean;
  bypass_login: boolean;
  group_bypass_login: boolean;
  paused_at: string | null;
  pending: boolean;
}

export type PendingDevice = DeviceRow & {
  login_attempts: { count: number; last_attempt: string | null } | null;
};

/** "" = Unassigned, "ignored", "user:<id>", "group:<id>". */
export interface AssignmentOption {
  id: string;
  kind: 'none' | 'ignored' | 'user' | 'group';
  label: string | null;
}

export interface SpoofRow {
  ipv4_address: string;
  mac_address: string;
  label: string | null;
  detected_at: string | null;
  last_seen_at: string | null;
}

export interface GroupRow {
  id: number;
  name: string;
  ignored: boolean;
  bypass_login: boolean;
}

export interface DevicesResponse extends Paginated<DeviceRow> {
  pending: PendingDevice[];
  spoof_quarantine: SpoofRow[];
  groups: GroupRow[];
  household_paused_at: string | null;
  any_devices_exist: boolean;
  assignment_options: AssignmentOption[];
}

export interface DeviceDetail extends Blocking {
  device: DeviceRow;
  assignment: string;
  assignment_options: AssignmentOption[];
}

export interface GroupMember {
  id: number;
  mac_address: string;
  label: string | null;
  ignored: boolean;
  bypass_login: boolean;
  paused_at: string | null;
}

export interface GroupDetail extends Blocking {
  group: GroupRow;
  active_schedules: { id: number; name: string; lockout_all: boolean }[];
  active_override: { id: number; schedule_name: string; expires_at: string } | null;
  override_schedules: { id: number; name: string }[];
  pause: { device_count: number; paused_count: number };
  members: GroupMember[];
  addable_devices: { id: number; label: string }[];
  global_domains: (AssignedDomain & { note: string | null })[];
}

export interface DeviceListParams {
  q: string;
  page: number;
  per_page: number | undefined;
}

export interface DeviceUpdate {
  label: string;
  assignment: string;
  bump_enabled: boolean;
  bypass_login: boolean;
}

export const deviceKeys = {
  all: ['devices'] as const,
  list: (params: DeviceListParams) => [...deviceKeys.all, 'list', params] as const,
  detail: (id: number) => [...deviceKeys.all, 'detail', id] as const,
  group: (id: number) => [...deviceKeys.all, 'group', id] as const,
  groupDomains: (id: number, page: number, perPage: number | undefined) =>
    [...deviceKeys.all, 'group-domains', id, page, perPage] as const,
};

export function useDevicesQuery(params: DeviceListParams) {
  return useQuery({
    queryKey: deviceKeys.list(params),
    queryFn: async () =>
      (
        await api.get<DevicesResponse>('/devices', {
          params: { q: params.q || undefined, page: params.page, per_page: params.per_page },
        })
      ).data,
    placeholderData: keepPreviousData,
  });
}

export function useDeviceQuery(id: number) {
  return useQuery({
    queryKey: deviceKeys.detail(id),
    queryFn: async () => (await api.get<DeviceDetail>(`/devices/${String(id)}`)).data,
  });
}

export function useGroupQuery(id: number) {
  return useQuery({
    queryKey: deviceKeys.group(id),
    queryFn: async () => (await api.get<GroupDetail>(`/groups/${String(id)}`)).data,
  });
}

export const fetchGroupDomains = async (id: number, page: number, perPage: number | undefined) =>
  (
    await api.get<Paginated<AssignedDomain>>(`/groups/${String(id)}/domains`, {
      params: { page, per_page: perPage },
    })
  ).data;

const post = async (url: string, body: unknown = {}) =>
  (await api.post<NoticeResponse>(url, body)).data;
const put = async (url: string, body: unknown) => (await api.put<NoticeResponse>(url, body)).data;
const del = async (url: string) => (await api.delete<NoticeResponse>(url)).data;
const one = (id: number, action: string) => post(`/devices/${String(id)}/${action}`);

export const devicesApi = {
  create: (input: { mac_address: string; label: string; assignment: string }) =>
    post('/devices', input),
  importCsv: async (file: File) => {
    const form = new FormData();
    form.append('csv_file', file);
    return (await api.post<NoticeResponse>('/devices/import', form)).data;
  },
  update: async ({ id, ...body }: DeviceUpdate & { id: number }) =>
    (await api.patch<NoticeResponse>(`/devices/${String(id)}`, body)).data,
  remove: (id: number) => del(`/devices/${String(id)}`),
  bypassLogin: (id: number) => one(id, 'bypass-login'),
  dismissPending: (id: number) => one(id, 'dismiss-pending'),
  pause: (id: number) => one(id, 'pause'),
  resume: (id: number) => one(id, 'resume'),
  pauseAll: () => post('/devices/pause-all'),
  resumeAll: () => post('/devices/resume-all'),
  bulkAssignGroup: ({ ids, group_id }: { ids: number[]; group_id: number }) =>
    post('/devices/bulk-assign-group', { ids, group_id }),
  bulkIgnore: ({ ids, ignored }: { ids: number[]; ignored: boolean }) =>
    post('/devices/bulk-ignore', { ids, ignored }),
  bulkPause: (ids: number[]) => post('/devices/bulk-pause', { ids }),
  bulkResume: (ids: number[]) => post('/devices/bulk-resume', { ids }),
  bulkDelete: (ids: number[]) => post('/devices/bulk-delete', { ids }),
  clearSpoof: (ip: string) => del(`/spoof-quarantine/${encodeURIComponent(ip)}`),
};

export const groupsApi = {
  create: (name: string) => post('/groups', { name }),
  remove: (id: number) => del(`/groups/${String(id)}`),
  addDevices: ({ id, device_ids }: { id: number; device_ids: number[] }) =>
    post(`/groups/${String(id)}/devices`, { device_ids }),
  removeDevice: ({ id, device_id }: { id: number; device_id: number }) =>
    del(`/groups/${String(id)}/devices/${String(device_id)}`),
  setBypassLogin: ({ id, enabled }: { id: number; enabled: boolean }) =>
    put(`/groups/${String(id)}/bypass-login`, { enabled }),
  setIgnored: ({ id, enabled }: { id: number; enabled: boolean }) =>
    put(`/groups/${String(id)}/ignored`, { enabled }),
  pause: (id: number) => post(`/groups/${String(id)}/pause`),
  resume: (id: number) => post(`/groups/${String(id)}/resume`),
};

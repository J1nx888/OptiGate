import { keepPreviousData, useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { NoticeResponse, Paginated } from '../types';
import { del, post, put } from '../requests';
import type { DeviceAway } from './awayFromHome';
import type { DeviceAlert } from './kidsAlerts';
import type { ChildNow } from './home';
import type { Pause, SharedPause } from './pause';
import type { Blocking } from './users';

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
  /** Seen within minutes, by the network or by the app's check-in. */
  online: boolean;
  last_seen_at: string | null;
  /** The OptiGate app manages it. */
  has_app: boolean;
  created_at: string | null;
  assignment: DeviceAssignment;
  ignored: boolean;
  group_ignored: boolean;
  effective_ignored: boolean;
  bump_enabled: boolean;
  bypass_login: boolean;
  group_bypass_login: boolean;
  /** DNS-pinned connections' blocking (internal #134 phase 2): the device's own
   *  switch, and its person's, which covers it too. */
  dns_pin_enforce: boolean;
  user_dns_pin_enforce: boolean;
  pause: Pause | null;
  pending: boolean;
  /** It lost its child or group, and nobody has said whose it is since. */
  needs_owner: boolean;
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

export interface ListedGroup extends GroupRow {
  device_count: number;
  /** Its own sites, not everyone's. */
  site_count: number;
  pause: SharedPause;
}

export interface DevicesResponse extends Paginated<DeviceRow> {
  pending: PendingDevice[];
  /** They lost their child or group, and nobody has said whose they are since. */
  without_owner: DeviceRow[];
  spoof_quarantine: SpoofRow[];
  groups: ListedGroup[];
  household_paused_at: string | null;
  any_devices_exist: boolean;
  assignment_options: AssignmentOption[];
}

export interface DeviceDetail extends Blocking {
  device: DeviceRow;
  /** What is in effect for it now, the one that says most first. */
  on_now: ChildNow['schedules'];
  assignment: string;
  assignment_options: AssignmentOption[];
  alerts: DeviceAlert[];
  /** Protection away from home (internal #214). */
  away: DeviceAway;
  /** Whether DNS-pinned connection checking is on, so blocking applies. */
  dns_pinning_checking: boolean;
}

export interface GroupDetail extends Blocking {
  group: GroupRow;
  /** What is in effect for it now, the one that says most first. */
  on_now: ChildNow['schedules'];
  active_override: { id: number; schedule_name: string; expires_at: string } | null;
  override_schedules: { id: number; name: string }[];
  pause: SharedPause;
  members: DeviceRow[];
  addable_devices: { id: number; label: string }[];
}

export interface DeviceListParams {
  q: string;
  /** "user:<id>", "groups", "none", or "" for everyone's. */
  owner: string;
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
};

export function useDevicesQuery(params: DeviceListParams) {
  return useQuery({
    queryKey: deviceKeys.list(params),
    queryFn: async () =>
      (
        await api.get<DevicesResponse>('/devices', {
          params: { ...params, q: params.q || undefined, owner: params.owner || undefined },
        })
      ).data,
    placeholderData: keepPreviousData,
  });
}

/** `watchMs` re-reads the device that often while something waits on it (a
 *  phone being set up), and only then; every view of the device sees the
 *  change. */
export function useDeviceQuery(id: number, watchMs?: number | false) {
  return useQuery({
    queryKey: deviceKeys.detail(id),
    queryFn: async () => (await api.get<DeviceDetail>(`/devices/${String(id)}`)).data,
    enabled: watchMs !== false,
    refetchInterval: watchMs ?? false,
  });
}

export function useGroupQuery(id: number) {
  return useQuery({
    queryKey: deviceKeys.group(id),
    queryFn: async () => (await api.get<GroupDetail>(`/groups/${String(id)}`)).data,
  });
}

const one = (id: number, action: string) => post(`/devices/${String(id)}/${action}`);

export const devicesApi = {
  create: (input: { mac_address: string; label: string; assignment: string }) =>
    post('/devices', input),
  /** What is left out stays as it is. */
  update: async ({ id, ...body }: Partial<DeviceUpdate> & { id: number }) =>
    (await api.patch<NoticeResponse>(`/devices/${String(id)}`, body)).data,
  remove: (id: number) => del(`/devices/${String(id)}`),
  setDnsPinning: async ({ id, enforce }: { id: number; enforce: boolean }) =>
    (await api.put<NoticeResponse>(`/devices/${String(id)}/dns-pinning`, { enforce })).data,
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

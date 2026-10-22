import { useQuery } from '@tanstack/react-query';

import { api, LONG_TIMEOUT_MS } from '../client';
import { ApiError } from '../errors';
import type { NoticeResponse } from '../types';

export interface CaCertInfo {
  subject?: string;
  expires?: string;
  fingerprint?: string;
}

export type StaleAssignment =
  { kind: 'none' } | { kind: 'ignored' } | { kind: 'user' | 'group'; id: number; label: string };

export interface StaleDevice {
  id: number;
  mac_address: string;
  label: string | null;
  assignment: StaleAssignment;
  network_last_seen: string | null;
}

export type BlockPageMode = 'terminate' | 'redirect';

export interface SettingsView {
  security: { admin_username: string; ca_cert: CaCertInfo | null };
  catalog: { show_region_specific_categories: boolean; last_synced_at: string | null };
  filtering: {
    adguard_url: string;
    adguard_configured: boolean;
    adguard_username: string;
    adguard_ui_url: string | null;
    safesearch_enabled: boolean;
    block_page_mode: BlockPageMode;
  };
  network: {
    local_network: string;
    network_sweep_enabled: boolean;
    network_sweep_interval_minutes: number;
    arp_stall_detector_enabled: boolean;
    snat_enabled: boolean;
    sweep_status: { last_run_at: string | null; host_count: number };
    interception_controller_is_up: boolean;
  };
  household: {
    household_time_zone: string;
    household_time_zone_unset: boolean;
    optigate_hostname_prefix: string;
  };
  devices: { device_stale_days: number | null; stale_devices: StaleDevice[] };
}

export interface RewriteStatus {
  live: boolean;
  status: string;
  host: string;
}

export interface NetworkInput {
  local_network: string;
  network_sweep_enabled: boolean;
  network_sweep_interval_minutes: number | string;
  arp_stall_detector_enabled: boolean;
  snat_enabled: boolean;
}

export interface FilteringInput {
  adguard_url: string;
  safesearch_enabled: boolean;
  block_page_mode: BlockPageMode;
}

export interface HouseholdInput {
  household_time_zone: string;
  optigate_hostname_prefix: string;
}

export type BackupKind = 'full' | 'config';

export interface BackupInput {
  kind: BackupKind;
  /** Asked again for every backup, on top of the session (internal #176). */
  admin_password: string;
  /** Encrypts a full backup's secrets; empty for configuration only. */
  passphrase: string;
}

/** One integration switch a restore would flip (internal #172). `person` is
 *  null for the household switch, a display name for one person's. */
export interface RestoreSwitchChange {
  integration: string;
  name: string;
  enabled: boolean;
  person: string | null;
}

/** Step one of a restore: what it will change, and the token that agrees to it. */
export interface RestorePreview {
  format_version: number;
  /** False for a backup from before switches were saved. */
  carries_switches: boolean;
  changes: RestoreSwitchChange[];
  token: string;
}

export interface RestoreInput {
  file: File;
  passphrase: string;
}

export interface BackupFile {
  blob: Blob;
  filename: string;
}

export const settingsKeys = {
  all: ['settings'] as const,
  view: ['settings', 'view'] as const,
  rewrite: ['settings', 'rewrite-status'] as const,
};

export function useSettingsQuery() {
  return useQuery({
    queryKey: settingsKeys.view,
    queryFn: async () => (await api.get<SettingsView>('/settings')).data,
  });
}

/** Its own request: it asks AdGuard live, so the page doesn't wait (D19-2). */
export function useRewriteStatusQuery() {
  return useQuery({
    queryKey: settingsKeys.rewrite,
    queryFn: async () => (await api.get<RewriteStatus>('/settings/optigate-rewrite-status')).data,
  });
}

const post = async (url: string, body: unknown = {}) =>
  (await api.post<NoticeResponse>(url, body)).data;
const put = async (url: string, body: unknown) => (await api.put<NoticeResponse>(url, body)).data;

const upload = async (url: string, files: Record<string, File | string>) => {
  const form = new FormData();
  for (const [name, file] of Object.entries(files)) form.append(name, file);
  // Axios sets the multipart boundary itself when given FormData.
  return (await api.post<NoticeResponse>(url, form, { timeout: LONG_TIMEOUT_MS })).data;
};

export const settingsApi = {
  // Up to ~6 s while sni-router applies a new password (internal #132).
  saveAdmin: async (body: { admin_username: string; admin_password: string }) =>
    (
      await api.put<NoticeResponse & { admin_username: string }>('/settings/admin', body, {
        timeout: LONG_TIMEOUT_MS,
      })
    ).data,
  regenerateCa: (body: { ca_org: string; ca_common_name: string }) =>
    post('/settings/ca-cert/regenerate', body),
  uploadCa: ({ cert, key }: { cert: File; key: File }) =>
    upload('/settings/ca-cert/upload', { ca_cert_file: cert, ca_key_file: key }),
  /** The backup zip itself. A POST: the passwords travel in the body. */
  downloadBackup: async (body: BackupInput): Promise<BackupFile> => {
    const response = await api.post<Blob>('/settings/backup', body, {
      responseType: 'blob',
      timeout: LONG_TIMEOUT_MS,
      // An error body arrives as a Blob too, so it is read here.
      validateStatus: () => true,
    });
    if (response.status !== 200) {
      let parsed: unknown = null;
      try {
        parsed = JSON.parse(await response.data.text());
      } catch {
        // Not JSON: fromBody reports an unexpected response.
      }
      throw ApiError.fromBody(response.status, parsed);
    }
    const disposition = String(response.headers['content-disposition'] ?? '');
    const name = /filename=([\w.-]+)/.exec(disposition)?.[1];
    return { blob: response.data, filename: name ?? 'optigate-backup.zip' };
  },
  /** Reads the backup (a full one needs its passphrase) and changes nothing. */
  previewRestore: async ({ file, passphrase }: RestoreInput): Promise<RestorePreview> => {
    const form = new FormData();
    form.append('backup_file', file);
    form.append('passphrase', passphrase);
    return (
      await api.post<RestorePreview>('/settings/backup/restore/preview', form, {
        timeout: LONG_TIMEOUT_MS,
      })
    ).data;
  },
  /** The same file again, with the token of the preview the admin agreed to. */
  restore: ({ file, passphrase, token }: RestoreInput & { token: string }) =>
    upload('/settings/backup/restore', { backup_file: file, passphrase, preview_token: token }),
  saveFiltering: (body: FilteringInput) => put('/settings/filtering', body),
  refreshAdguard: () => post('/settings/adguard/refresh'),
  refreshCatalog: async () =>
    (
      await api.post<NoticeResponse>(
        '/settings/category-catalog/refresh',
        {},
        { timeout: LONG_TIMEOUT_MS },
      )
    ).data,
  saveCatalog: (on: boolean) =>
    put('/settings/category-catalog', { show_region_specific_categories: on }),
  saveNetwork: (body: NetworkInput) => put('/settings/network', body),
  runSweep: () => post('/settings/network-sweep/run'),
  saveHousehold: (body: HouseholdInput) => put('/settings/household', body),
  saveStaleDays: (days: number | null) =>
    put('/settings/device-stale-days', { device_stale_days: days }),
  cleanupStale: () => post('/devices/cleanup-stale'),
  importDevices: (file: File) => upload('/devices/import', { csv_file: file }),
};

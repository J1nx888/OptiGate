import { useQuery } from '@tanstack/react-query';

import { api, LONG_TIMEOUT_MS } from '../client';
import { ApiError } from '../errors';
import type { NoticeResponse } from '../types';
import { post, put } from '../requests';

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

export interface SafeSearchEngine {
  id: string;
  label: string;
  enabled: boolean;
}

export type ResolverMode = 'forward' | 'recursive';
export type ResolverProtocol = 'Https' | 'Tls' | 'Udp' | 'Tcp' | 'Quic';

/** A provider the Resolver card offers by name (common/dns_resolver.py PRESETS). */
export interface ResolverPreset {
  id: string;
  forwarders: string[];
  protocol: ResolverProtocol;
}

export interface ResolverView {
  mode: ResolverMode;
  forwarders: string[];
  protocol: ResolverProtocol;
  dnssec_validation: boolean;
  /** The preset every saved forwarder belongs to; null for custom forwarders or none. */
  preset: string | null;
  presets: ResolverPreset[];
  /** The presets the DNS server asks, all at once, only when a lookup fails; empty for none. */
  backup: string[];
}

export interface ResolverInput {
  mode: ResolverMode;
  forwarders: string[];
  protocol: ResolverProtocol;
  dnssec_validation: boolean;
  backup: string[];
}

export interface Protections {
  aaaa_filter: boolean;
  rebinding: boolean;
  rebinding_allowed: string[];
}

export interface SettingsView {
  security: { admin_username: string; ca_cert: CaCertInfo | null };
  catalog: { show_region_specific_categories: boolean; last_synced_at: string | null };
  filtering: {
    safesearch_enabled: boolean;
    safesearch_engines: SafeSearchEngine[];
    /** Who has their own choice, the other way from the household's, by name. */
    safesearch_exceptions: string[];
    block_page_mode: BlockPageMode;
  };
  resolver: ResolverView;
  protections: Protections;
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

/** Whether OptiGate's own hostname answers devices (GET /settings/optigate-rewrite-status). */
export type RewriteState = 'live' | 'dns_down' | 'no_dashboard_url';

export interface RewriteStatus {
  status: RewriteState;
  host: string;
  address: string | null;
}

export interface NetworkInput {
  local_network: string;
  network_sweep_enabled: boolean;
  network_sweep_interval_minutes: number | string;
  arp_stall_detector_enabled: boolean;
  snat_enabled: boolean;
}

/** What is left out stays as it is. */
export interface FilteringInput {
  safesearch_enabled?: boolean;
  /** Sent only when the engine list could be shown. */
  safesearch_engines?: string[];
  block_page_mode?: BlockPageMode;
}

/** What is left out stays as it is, a zone nobody chose too (internal #463). */
export interface HouseholdInput {
  household_time_zone?: string;
  optigate_hostname_prefix?: string;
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

/** A phone the OptiGate app manages now, and whether the restore keeps its
 *  enrolment or cuts it off (internal #819). */
export interface RestorePhone {
  name: string;
  kept: boolean;
}

/** Step one of a restore: what it will change, and the token that agrees to it. */
export interface RestorePreview {
  format_version: number;
  /** False for a backup from before switches were saved. */
  carries_switches: boolean;
  changes: RestoreSwitchChange[];
  phones: RestorePhone[];
  /** Integrations the backup holds settings for that this install doesn't
   *  have, by name: left out, the rest restores. */
  skipped: string[];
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

/** Its own request (D19-2): the server reads the DNS App's status file for it. */
export function useRewriteStatusQuery() {
  return useQuery({
    queryKey: settingsKeys.rewrite,
    queryFn: async () => (await api.get<RewriteStatus>('/settings/optigate-rewrite-status')).data,
  });
}

const upload = async (url: string, files: Record<string, File | string>) => {
  const form = new FormData();
  for (const [name, file] of Object.entries(files)) form.append(name, file);
  // Axios sets the multipart boundary itself when given FormData.
  return (await api.post<NoticeResponse>(url, form, { timeout: LONG_TIMEOUT_MS })).data;
};

export const settingsApi = {
  saveAdmin: async (body: {
    admin_username: string;
    admin_password: string;
    current_password: string;
  }) => (await api.put<NoticeResponse & { admin_username: string }>('/settings/admin', body)).data,
  /** Asks for the admin password: every device trusts the CA. */
  regenerateCa: (body: { ca_org: string; ca_common_name: string; admin_password: string }) =>
    post('/settings/ca-cert/regenerate', body),
  uploadCa: ({ cert, key, adminPassword }: { cert: File; key: File; adminPassword: string }) =>
    upload('/settings/ca-cert/upload', {
      ca_cert_file: cert,
      ca_key_file: key,
      admin_password: adminPassword,
    }),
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
  /** The same file again, with the token of the preview the admin agreed to
   *  and the admin password, asked again (internal #463). */
  restore: ({
    file,
    passphrase,
    token,
    admin_password,
  }: RestoreInput & { token: string; admin_password: string }) =>
    upload('/settings/backup/restore', {
      backup_file: file,
      passphrase,
      preview_token: token,
      admin_password,
    }),
  saveFiltering: (body: FilteringInput) => put('/settings/filtering', body),
  saveResolver: (body: ResolverInput) => put('/settings/resolver', body),
  saveProtections: (body: Protections) => put('/settings/protections', body),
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
  /** What is left out stays as it is. */
  saveNetwork: (body: Partial<NetworkInput>) => put('/settings/network', body),
  runSweep: () => post('/settings/network-sweep/run'),
  saveHousehold: (body: HouseholdInput) => put('/settings/household', body),
  saveStaleDays: (days: number | null) =>
    put('/settings/device-stale-days', { device_stale_days: days }),
  cleanupStale: () => post('/devices/cleanup-stale'),
  importDevices: (file: File) => upload('/devices/import', { csv_file: file }),
};

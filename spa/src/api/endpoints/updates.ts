import { useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { NoticeResponse } from '../types';

/** The host's upgrade service's steps (upgrade/optigate_upgrade.py PHASES),
 *  and the dashboard's own 'queued' for a request not yet taken. */
export type UpgradePhase =
  | 'queued'
  | 'checking'
  | 'fetching'
  | 'verifying'
  | 'backing_up'
  | 'restoring'
  | 'installing'
  | 'done'
  | 'failed'
  | 'refused';

export interface InstalledRelease {
  /** null on a development checkout, which is upgraded by hand. */
  version: string | null;
  commit: string | null;
  repository: string;
}

export interface LatestRelease {
  version: string;
  published_at: string | null;
  /** Plain text from the release page; never shown as HTML. */
  notes: string;
  /** The release page on github.com, or empty. */
  url: string;
  /** The release carries an Android app for the household to sign. */
  has_apk: boolean;
}

export interface UpgradeJob {
  request_id: string;
  action: 'upgrade' | 'go_back';
  from_version: string | null;
  to_version: string | null;
  phase: UpgradePhase;
  detail: string;
  log_tail: string[];
  started_at: string | null;
  updated_at: string | null;
}

/** GET /updates (dashboard/services/updates.py Updates.view). */
export interface UpdatesView {
  enabled: boolean;
  service_installed: boolean;
  can_ask: boolean;
  installed: InstalledRelease | null;
  latest: LatestRelease | null;
  update_available: boolean;
  checked_at: string | null;
  check_error: string | null;
  job: UpgradeJob | null;
  busy: boolean;
  /** While the copy from before the last upgrade can be put back (7 days). */
  go_back: { to_version: string; from_version: string | null; taken_at: string } | null;
}

export const updateKeys = { all: ['updates'] as const };

const WHILE_BUSY_MS = 3_000;
const OTHERWISE_MS = 60_000;

/** Every 3 s while an upgrade runs: the dashboard restarts during it, and the
 *  card picks the step up again when it's back. */
export function useUpdatesQuery() {
  return useQuery({
    queryKey: updateKeys.all,
    queryFn: async () => (await api.get<UpdatesView>('/updates')).data,
    refetchInterval: (query) => (query.state.data?.busy ? WHILE_BUSY_MS : OTHERWISE_MS),
    refetchIntervalInBackground: true,
    retry: true,
  });
}

export const updatesApi = {
  setEnabled: async (enabled: boolean) =>
    (await api.put<NoticeResponse>('/updates/check', { enabled })).data,
  check: async () => (await api.post<NoticeResponse>('/updates/check', {})).data,
  upgrade: async ({ admin_password }: { admin_password: string }) =>
    (await api.post<NoticeResponse>('/updates/upgrade', { admin_password })).data,
  goBack: async ({ admin_password }: { admin_password: string }) =>
    (await api.post<NoticeResponse>('/updates/go-back', { admin_password })).data,
};

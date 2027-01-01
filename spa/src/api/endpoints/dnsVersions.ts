import { useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { NoticeResponse } from '../types';

/** The selection that runs the image's own Technitium (common/dns_versions.py BUNDLED). */
export const BUNDLED = 'bundled';

export type DnsVersionPhase =
  | 'queued'
  | 'building'
  | 'switching'
  | 'verifying'
  | 'switching_back'
  | 'done'
  | 'failed'
  | 'rolled_back';

/** How far a build on this box is trusted: OptiGate's own checksum or commits (known),
 *  the checksum recorded at the first download (recorded), that first download itself
 *  (first_use), or the commits GitHub's tags named (tags, a source build). */
export type DnsVersionTrust = 'known' | 'recorded' | 'first_use' | 'tags';

/** One Technitium release the controller lists (services/technitium_versions.py). */
export interface DnsVersionRow {
  version: string;
  bundled: boolean;
  running: boolean;
  /** technitium/versions.json vouches for its checksum and commits. */
  known: boolean;
  problem: 'tag_moved' | null;
  built: boolean;
  trust: DnsVersionTrust | null;
  source: 'archive' | 'source' | null;
  built_at: string | null;
}

export interface DnsVersionJob {
  version: string;
  target: string;
  phase: DnsVersionPhase;
  detail: string;
  /** The builder's last log lines (at most 40). */
  log_tail: string[];
  by: string;
  reason: 'request' | 'needs_build';
  started_at: string | null;
  updated_at: string | null;
}

export interface DnsVersionSwitch {
  version: string | null;
  state: 'switching' | 'running' | 'rolled_back' | 'failed' | 'needs_build';
  detail: string;
  at: string | null;
}

export interface DnsVersionsView {
  bundled_version: string | null;
  /** null until the controller has seen what Technitium's container runs. */
  running: {
    version: string;
    number: string | null;
    bundled_version: string | null;
    started_at: string | null;
  } | null;
  selected: string | null;
  previous: string | null;
  versions: DnsVersionRow[];
  checked_at: string | null;
  check_error: string | null;
  check_requested_at: string | null;
  job: DnsVersionJob | null;
  busy: boolean;
  last_switch: DnsVersionSwitch | null;
  controller_up: boolean;
}

export const dnsVersionKeys = {
  all: ['dns-versions'] as const,
};

/** Every 3 s while a switch runs, every minute otherwise. */
export function useDnsVersionsQuery() {
  return useQuery({
    queryKey: dnsVersionKeys.all,
    queryFn: async () => (await api.get<DnsVersionsView>('/dns/versions')).data,
    refetchInterval: (query) => (query.state.data?.busy ? 3_000 : 60_000),
  });
}

export const dnsVersionsApi = {
  /** fromSource: build it from Technitium's GitHub release tags instead of downloading it. */
  switchTo: async (version: string, fromSource: boolean) => {
    const body = { version, from_source: fromSource };
    return (await api.post<NoticeResponse>('/dns/versions/switch', body)).data;
  },
  check: async () => (await api.post<NoticeResponse>('/dns/versions/check', {})).data,
};

import { keepPreviousData, useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { Notice, NoticeResponse } from '../types';

export type ReportStatus = '' | 'blocked' | 'allowed';

export interface ReportTarget {
  kind: 'user' | 'group' | 'device';
  id: number;
  label: string;
  target: string;
}

export interface ReportFilters {
  target: ReportTarget | null;
  status: ReportStatus;
  days: number;
  show_routine: boolean;
  show_native_blocks: boolean;
  is_default: boolean;
  day_options: number[];
}

export interface ReportDay {
  date: string;
  allowed: number;
  blocked: number;
}

export interface ReportRow {
  id: number;
  ts: string;
  approval_requested_at: string | null;
  username: string;
  user_id: number | null;
  device_id: number | null;
  device_label: string | null;
  device_mac: string | null;
  ip_address: string | null;
  domain: string;
  path: string | null;
  series_id: string | null;
  series_name: string | null;
  /** The integration item `series_id` names, for its link (internal #228). */
  item: { integration: string; kind: string } | null;
  allowed: boolean;
  reason: string | null;
  /** Who decided it, in one of a few groups (`outcomes` in report.json). */
  outcome: string | null;
  /** The category or AdGuard list behind `outcome`, when there is one. */
  outcome_name: string | null;
  approvable: boolean;
  /** A child asked about this site on the Kids Dashboard without visiting it. */
  asked_from_kids: boolean;
}

export interface TrafficRule {
  rule: 'category' | 'site' | 'crunchyroll' | 'youtube';
  /** The category's name; null for the other kinds. */
  name: string | null;
  count: number;
}

/** How much ordinary traffic was unwanted, and how much the household's own
 *  rules stopped. Follows who and the period only. */
export interface ReportTraffic {
  /** When counting began; null until the first lookup is counted. */
  counted_from: string | null;
  /** `regular` is every lookup the household's own rules did not block. */
  unwanted: { count: number; regular: number; pct: number | null };
  own_rules: { count: number };
  daily: { date: string; unwanted: number; regular: number; own_rules: number }[];
  by_rule: TrafficRule[];
  top_unwanted: { domain: string; count: number }[];
  /** Hour of the day in the household's zone, 0 to 23. */
  hours: { hour: number; allowed: number; blocked: number }[];
}

export interface ReportResponse {
  filters: ReportFilters;
  resolver_error: string | null;
  totals: { total: number; allowed: number; blocked: number; blocked_pct: number };
  /** Rows each switch is keeping out of this view. */
  hidden: { routine: number; native_blocks: number };
  daily: ReportDay[];
  traffic: ReportTraffic;
  top_domains: { domain: string; count: number }[];
  rows: ReportRow[];
  row_limit: number;
  pending: ReportRow[];
}

/** The filter as it is in the URL (every value a string, '' = default). */
export interface ReportParams {
  target: string;
  user: string;
  status: string;
  days: string;
  show_routine: string;
  show_native_blocks: string;
}

export type ApproveScope = 'user' | 'device' | 'group' | 'global';

export interface ConfirmWiden {
  outcome: 'confirm_widen';
  host: string;
  parent: string;
  categories: string[];
  label: string;
  label_kind: 'everyone' | 'group' | 'name';
}

export type ApproveResult =
  | { outcome: 'approved'; notice: Notice }
  | { outcome: 'review_path'; domain_id: number; prefill_path: string }
  | ConfirmWiden
  | { outcome: 'in_allowlist_group'; group_id: number; notice: Notice };

export interface ApproveInput {
  log_id: number;
  scope: ApproveScope;
  widen_to?: string;
}

export const reportKeys = {
  all: ['report'] as const,
  view: (params: ReportParams) => [...reportKeys.all, params] as const,
};

export function useReportQuery(params: ReportParams) {
  return useQuery({
    queryKey: reportKeys.view(params),
    queryFn: async () =>
      (
        await api.get<ReportResponse>('/report', {
          // Only the params that are set, like the classic GET form.
          params: Object.fromEntries(Object.entries(params).filter(([, value]) => value !== '')),
        })
      ).data,
    placeholderData: keepPreviousData,
    refetchInterval: 30_000, // deliberate change D18-1
  });
}

export const reportApi = {
  approve: async (input: ApproveInput) =>
    (await api.post<ApproveResult>('/report/approve', input)).data,
  dismiss: async (logId: number) =>
    (await api.post<NoticeResponse>('/report/dismiss', { log_id: logId })).data,
};

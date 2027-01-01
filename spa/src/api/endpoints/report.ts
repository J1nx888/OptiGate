import { keepPreviousData, useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { ChartBar, Notice, NoticeResponse, PeriodUnit, TimePeriod } from '../types';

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
  /** The one window everything on the page counts. */
  period: TimePeriod;
  show_routine: boolean;
  show_native_blocks: boolean;
  is_default: boolean;
}

export interface ReportBar extends ChartBar {
  allowed: number;
  blocked: number;
}

/** Where the period reaches back past what is still kept. */
export interface ReportRetention {
  /** Routine lookups and blocks from filter lists are gone before this. */
  short_from: string;
  short_days: number;
  /** Nothing at all is kept before this; null when the period is newer. */
  kept_from: string | null;
  kept_days: number;
}

export interface ReportRow {
  id: number;
  ts: string;
  approval_requested_at: string | null;
  username: string;
  user_id: number | null;
  /** The person's name; null for a device with nobody, or a deleted person. */
  person: string | null;
  device_id: number | null;
  device_label: string | null;
  device_mac: string | null;
  ip_address: string | null;
  domain: string;
  path: string | null;
  series_id: string | null;
  series_name: string | null;
  /** The integration item `series_id` names, for its link (internal #228), with
   *  the integration's name. */
  item: { integration: string; kind: string; name: string } | null;
  allowed: boolean;
  reason: string | null;
  /** The category or filter list that blocked it, when one did. */
  blocked_by: { kind: 'category' | 'filter_list'; name: string } | null;
  approvable: boolean;
  /** A child asked about this site on the Kids Dashboard without visiting it. */
  asked_from_kids: boolean;
}

/** One site, person and result, as one row: the newest of its times. */
export interface ActivityRow extends ReportRow {
  /** Tells one row from another over the refreshes, in which its newest time changes. */
  key: string;
  times: number;
  /** On how many devices. */
  devices: number;
}

export interface TopSite {
  domain: string;
  times: number;
  blocked: number;
  /** Whether it opened for one of `who` too, or may have, counting lookups
   *  the other two numbers leave out. */
  may_open: boolean;
  /** People, and devices without one, the busiest first. */
  who: string[];
  /** The row to allow the whole site from, for the one person it was always
   *  blocked for; null when it isn't that simple. */
  allow: ReportRow | null;
}

export interface TrafficRule {
  rule: 'category' | 'site' | 'crunchyroll' | 'youtube';
  /** The category's name; null for the other kinds. */
  name: string | null;
  count: number;
}

/** How much ordinary traffic was unwanted, and how much the household's own
 *  rules stopped. Follows who and the period only, widened to the whole
 *  hours it touches (lookups are counted by the hour). */
export interface ReportTraffic {
  /** When counting began; null until the first lookup is counted. */
  counted_from: string | null;
  /** The start of the first hour counted, which can be before the period. */
  from: string;
  /** Never shorter than an hour. */
  unit: PeriodUnit;
  /** `regular` is every lookup the household's own rules did not block. */
  unwanted: { count: number; regular: number; pct: number | null };
  own_rules: { count: number };
  /** Every DNS lookup by outcome; the proxy's blocks are no lookups. */
  lookups: { count: number; allowed: number; unwanted: number; own_rules: number; system: number };
  /** The busiest devices; `device_id` is null for an address no device held. */
  devices: { device_id: number | null; name: string | null; lookups: number; blocked: number }[];
  bars: (ChartBar & {
    unwanted: number;
    regular: number;
    own_rules: number;
    lookups: number;
    blocked: number;
  })[];
  by_rule: TrafficRule[];
  top_unwanted: { domain: string; count: number }[];
  /** Hour of the day in the household's zone, 0 to 23. */
  hours: { hour: number; allowed: number; blocked: number }[];
}

export interface DnsName {
  name: string;
  count: number;
}

/** What only Technitium knows, for the whole household: it keeps `days` of
 *  statistics, so `from` can be later than the period's start (`partial`). */
export type DnsHousehold =
  | {
      available: true;
      from: string;
      partial: boolean;
      days: number;
      top_domains: DnsName[];
      top_blocked: DnsName[];
      cached_entries: number;
    }
  | { available: false; reason: 'too_old'; days: number }
  | { available: false; reason: 'not_configured' | 'unreachable' };

/** GET /report/dns-activity (internal #500), with the Report's own filters. */
export interface ReportDnsActivity {
  traffic: ReportTraffic;
  household: DnsHousehold;
}

export interface ReportResponse {
  filters: ReportFilters;
  resolver_error: string | null;
  totals: { total: number; allowed: number; blocked: number; blocked_pct: number };
  /** What each switch is keeping out of this view. */
  hidden: { routine: number; native_blocks: number };
  retention: ReportRetention | null;
  bars: ReportBar[];
  top_sites: TopSite[];
  /** The newest; `row_total` is how many there are. */
  rows: ActivityRow[];
  row_total: number;
}

/** GET /report/times: each time a row stands for, the newest first. */
export interface ReportTimes {
  items: ReportRow[];
  total: number;
}

/** The filter as it is in the URL (every value a string, '' = default). */
export interface ReportParams {
  target: string;
  user: string;
  status: string;
  range: string;
  from: string;
  to: string;
  /** The old period parameter, still read when there is no `range`. */
  days: string;
  show_routine: string;
  show_native_blocks: string;
}

export type ApproveScope = 'user' | 'device' | 'global';

export interface ConfirmWiden {
  outcome: 'confirm_widen';
  host: string;
  parent: string;
  categories: string[];
  label: string;
  label_kind: 'everyone' | 'name';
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
  times: (params: ReportParams, logId: number) =>
    [...reportKeys.all, 'times', params, logId] as const,
  /** Every period's DNS activity: what clearing the DNS cache refreshes. */
  dnsActivityAll: ['report', 'dns-activity'] as const,
  dnsActivity: (params: ReportParams) => [...reportKeys.dnsActivityAll, params] as const,
};

const REFRESH_MS = 30_000; // deliberate change D18-1

/** Only the params that are set, like the classic GET form. */
const setParams = (params: ReportParams) =>
  Object.fromEntries(Object.entries(params).filter(([, value]) => value !== ''));

/** A custom range has a fixed end; every other period ends now. */
const endsNow = (params: ReportParams) =>
  params.range !== 'custom' && params.from === '' && params.to === '';

export function useReportQuery(params: ReportParams) {
  return useQuery({
    queryKey: reportKeys.view(params),
    queryFn: async () =>
      (await api.get<ReportResponse>('/report', { params: setParams(params) })).data,
    placeholderData: keepPreviousData,
    refetchInterval: REFRESH_MS,
  });
}

export function useReportTimesQuery(params: ReportParams, logId: number) {
  return useQuery({
    queryKey: reportKeys.times(params, logId),
    queryFn: async () =>
      (
        await api.get<ReportTimes>('/report/times', {
          params: { ...setParams(params), log_id: logId },
        })
      ).data,
    placeholderData: keepPreviousData,
  });
}

/** Behind the scenes, refreshed on its own while its period ends now. */
export function useReportDnsActivityQuery(params: ReportParams) {
  return useQuery({
    queryKey: reportKeys.dnsActivity(params),
    queryFn: async () =>
      (await api.get<ReportDnsActivity>('/report/dns-activity', { params: setParams(params) }))
        .data,
    placeholderData: keepPreviousData,
    refetchInterval: endsNow(params) ? REFRESH_MS : false,
  });
}

export const reportApi = {
  clearDnsCache: async () => (await api.post<NoticeResponse>('/report/dns-cache/clear', {})).data,
  approve: async (input: ApproveInput) =>
    (await api.post<ApproveResult>('/report/approve', input)).data,
  dismiss: async (logId: number) =>
    (await api.post<NoticeResponse>('/report/dismiss', { log_id: logId })).data,
};

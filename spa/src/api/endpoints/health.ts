import { useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { NoticeResponse } from '../types';

/** GET /api/v1/health (the internal planning notes §3; dashboard/services/health.py). */

export type SubsystemMode = 'stopped' | 'running' | 'repair_only' | 'fail_open';
export type BadgeClass = 'allowed' | 'blocked' | 'pending' | 'mode-trusted';

export interface Subsystem {
  mode: SubsystemMode;
  stale: boolean;
  up: boolean;
  badge: BadgeClass;
  last_healthy_at: string | null;
}

export interface Interception {
  controller: Subsystem & {
    fail_open_reason: string | null;
    /** While fail_open: whether devices are still held to the last rules; null when not known. */
    still_intercepting: boolean | null;
    applied_generation: number;
    toggle_command: string;
  };
  nftables: Subsystem & { fail_reason: string | null; toggle_command: string };
  sni_router: Subsystem & {
    fail_reason: string | null;
    relay_problem: string | null;
    left_out_rules: string | null;
  };
}

/** Interception turned off from the dashboard (internal #142); null while on.
 *  `until` is null for an off that lasts until it's turned back on.
 *  `unreadable`: the stored setting can't be parsed (nothing else known). */
export interface InterceptionOff {
  at: string | null;
  until: string | null;
  by: string | null;
  unreadable: boolean;
}

export type InterceptionOffDuration = '15m' | '1h' | 'until_on';

export interface DnsPinningRow {
  device_id: number | null;
  device_name: string | null;
  device_ip: string;
  dst_ip: string;
  traffic: string;
  attempts: number;
  last_attempt: string | null;
  /** internal #134 phase 2: expected (an allow-listed destination), blocked (from a
   *  device that refuses them now) or recorded. */
  status: 'recorded' | 'blocked' | 'expected';
}

export interface DnsPinning {
  mode: 'off' | 'report';
  stale: boolean;
  total: number;
  /** Every stored finding by status, not just the rows shown. */
  counts: Record<DnsPinningRow['status'], number>;
  /** Device addresses that refuse them now. */
  blocking_devices: number;
  shown_limit: number;
  status: {
    at: string | null;
    learner_alive: boolean;
    addresses: number | null;
    replies: number | null;
    snapshot_error: string | null;
  } | null;
  rows: DnsPinningRow[];
}

/** The DNS server card (services/dns_health.py): Technitium, the OptiGate
 *  DNS App's status.json, and whether the newest policy is in force. */
export type DnsState =
  | 'running'
  | 'not_running'
  | 'unreachable'
  | 'status_missing'
  | 'status_stale'
  | 'policy_error'
  | 'no_policy'
  | 'policy_pending'
  | 'token_missing'
  | 'skipped_regex'
  | 'events_dropped';

export interface DnsCounters {
  queries: number;
  blocked: number;
  nodata: number;
  nxdomain: number;
  servfail: number;
  /** A filter list's REFUSED answers; absent from a DNS App older than rule options. */
  refused?: number;
  local: number;
  rewritten: number;
  bypassed: number;
  aaaa_filtered: number;
  rebinding_blocked: number;
  backup_answered: number;
  backup_failed: number;
}

export interface DnsHealth {
  state: DnsState;
  /** The dashboard can read Technitium's API token file. */
  configured: boolean;
  /** null: not asked (no readable token). */
  technitium_reachable: boolean | null;
  status: 'fresh' | 'stale' | 'missing';
  at: string | null;
  started_at: string | null;
  plugin_version: string | null;
  policy_version: string | null;
  /** null when no policy was written yet or the status isn't fresh. */
  policy_applied: boolean | null;
  policy_error: string | null;
  counters: Partial<DnsCounters> | null;
  /** At most 20; skipped_regex_count has them all. */
  skipped_regex: string[];
  skipped_regex_count: number;
  events_dropped: number;
  /** The Technitium release that runs and the last switch; null until the controller has reported. */
  technitium: DnsTechnitium | null;
  /** The Overview's tone for the card's state. */
  tone: Tone;
  /** The controller's Technitium-trouble alert (common/technitium_alert.py), while it is raised;
   *  the DNS server card shows it. */
  alert: DnsAlert | null;
}

export interface DnsAlert {
  problem: string;
  message: string;
  since: string;
}

/** System > Health, DNS server's version line (common/dns_versions.py VersionStatus.health_json). */
export interface DnsTechnitium {
  version: string | null;
  bundled: boolean;
  bundled_version: string | null;
  last_switch: {
    version: string | null;
    state: 'switching' | 'running' | 'rolled_back' | 'failed' | 'needs_build';
    detail: string;
    at: string | null;
  } | null;
}

export interface ArpStallIncident {
  target_ip: string;
  target_mac: string;
  device_label: string | null;
  note: string | null;
  stalled_sent_count: number;
  resumed_sent_count: number | null;
  started_at: string | null;
  ended_at: string | null;
  /** False when a controller restart closed it: its end was never seen. */
  end_seen: boolean;
}

export interface Nic {
  available: boolean;
  interface: string | null;
  rps_enabled: boolean | null;
  rx_missed_errors: number | null;
  rx_dropped: number | null;
  baseline_set_at: string | null;
  rx_missed_errors_since_baseline: number | null;
  rx_dropped_since_baseline: number | null;
  counters_reset_since_baseline: boolean;
  interface_changed_since_baseline: boolean;
  rx_packets: number | null;
  rx_packets_since_baseline: number | null;
  /** Missed + dropped as a share of packets received, since the last
   *  counter reset (when it recorded a packet count) or over the NIC's
   *  lifetime; null when no NIC is visible. */
  loss: NicLoss | null;
}

/** One second of live network-card monitoring (internal #148). */
export interface NicLiveSecond {
  at: string;
  packets: number;
  lost: number;
}

/** Live network-card loss monitoring (services/nic_live.py): on for an
 *  hour at most; samples kept 24 hours whether it's on or off. */
export interface NicLive {
  on: boolean;
  minutes_left: number;
  until: string | null;
  started_at: string | null;
  duration_seconds: number;
  /** Seconds stored, and how many of them lost packets. */
  total: number;
  lossy_total: number;
  /** The newest half hour of seconds, oldest first. */
  chart: NicLiveSecond[];
  /** Every stored second with losses, newest first (at most 500). */
  lossy: (NicLiveSecond & { flagged: boolean })[];
}

export interface NicLoss {
  lost: number;
  packets: number;
  /** 0..1, null when nothing was received. */
  rate: number | null;
  basis: 'since_reset' | 'lifetime';
}

export interface DiagnosticMessage {
  message: string;
  critical: boolean;
}

export type Tone = 'ok' | 'warn' | 'bad' | 'off';

export type AreaKey =
  | 'filtering'
  | 'dns'
  | 'dns_pinning'
  | 'arp_stalls'
  | 'report_log'
  | 'category_lists'
  | 'nic'
  | 'nic_live'
  | 'poller'
  | 'device'
  | 'ipv6'
  | 'tuning'
  | 'safety_checker';

/** One part of the Health tab (services/health.health_summary): ok =
 *  green, warn = worth a look, bad = needs fixing, off = not set up. */
export interface AreaStatus {
  area: AreaKey;
  tone: Tone;
  /** health:overview.states.<area>.<state> */
  state: string;
  count: number;
  /** What is affected: devices, settings, subsystems (shown as a list). */
  items: string[];
  /** Extra values for the state's wording (e.g. a loss rate). */
  params: Record<string, string | boolean>;
  page: 'interception' | 'host';
  /** The #hash that names it. */
  anchor: string;
}

/** How the checker stands: `stopped` when this box should have it. */
export type SafetyCheckerState = 'running' | 'stopped' | 'left_out';

export interface HealthView {
  summary: AreaStatus[];
  stale_after_seconds: number;
  sni_router_stale_after_seconds: number;
  interception: Interception | null;
  dns: DnsHealth;
  interception_off: InterceptionOff | null;
  sni_router_extras: {
    live_stats: { squid_backend: number; direct_backend: number } | null;
    stats_url: string;
  };
  dns_pinning: DnsPinning;
  arp_stalls: { detector_enabled: boolean; incidents: ArpStallIncident[] };
  /** Activity rows the proxy's log writers dropped (a full queue). */
  report_log: { dropped: number; last_dropped_at: string | null };
  /** The categories that download their list (internal #356): `empty` hold no
   *  downloaded domain; `download_requested_at` is a restore's request the
   *  controller hasn't answered yet. */
  category_lists: {
    subscriptions: number;
    empty: string[];
    download_requested_at: string | null;
  };
  nic: Nic;
  nic_live: NicLive;
  diagnostic_poller: {
    state: 'running' | 'stale' | 'not_installed';
    age_seconds: number | null;
    last_heartbeat: string | null;
    interface: string | null;
  };
  device_performance: {
    state: 'ok' | 'warning' | 'stale' | 'not_installed';
    checked_at: string | null;
    warnings: DiagnosticMessage[];
    rows: { what: string; value: string; warn: boolean }[];
  };
  ipv6: {
    state: 'clear' | 'notice' | 'exposed' | 'stale' | 'not_installed';
    age_seconds: number | null;
    iface: string | null;
    checked_at: string | null;
    findings: DiagnosticMessage[];
    rows: {
      source: string;
      mac: string;
      offers: string;
      last_seen: string | null;
      critical: boolean;
    }[];
    asked: { at: string | null; ok: boolean; result: string } | null;
  };
  host_tuning: {
    state: 'ok' | 'drift' | 'stale' | 'not_installed';
    checked_at: string | null;
    checks: {
      name: string;
      expected: string;
      actual: string;
      ok: boolean;
      critical: boolean;
      effect: string | null;
    }[];
    bad_count: number;
  };
  /** Safety scanning's optional checker, and the phones scanned that would use it. */
  safety_checker: { state: SafetyCheckerState; phones: string[] };
  thresholds: { temp_warn_margin_c: number; disk_warn_percent: number };
}

/** How each part stands, and whether filtering is turned off for the whole house. */
export type HealthSummaryView = Pick<HealthView, 'summary' | 'interception_off'>;

/** The filtering layer's cards. */
export type HealthInterceptionView = Pick<
  HealthView,
  | 'stale_after_seconds'
  | 'sni_router_stale_after_seconds'
  | 'interception'
  | 'dns'
  | 'interception_off'
  | 'sni_router_extras'
  | 'dns_pinning'
  | 'arp_stalls'
  | 'report_log'
  | 'category_lists'
>;

/** The box's own cards. */
export type HealthHostView = Pick<
  HealthView,
  | 'nic'
  | 'nic_live'
  | 'diagnostic_poller'
  | 'device_performance'
  | 'ipv6'
  | 'host_tuning'
  | 'safety_checker'
  | 'thresholds'
>;

interface HealthPageViews {
  overview: HealthSummaryView;
  interception: HealthInterceptionView;
  host: HealthHostView;
}

export type HealthPageName = keyof HealthPageViews;

export const healthKeys = {
  /** Every Health page's query: what a change on any of them refreshes. */
  view: ['health'] as const,
  page: (name: HealthPageName) => ['health', name] as const,
};

/** One part of Health's answers (GET /health?page=…, internal #463): it polls, so
 *  the page asks only for what it shows. */
export function useHealthQuery<P extends HealthPageName>(page: P) {
  return useQuery({
    queryKey: healthKeys.page(page),
    queryFn: async () => (await api.get<HealthPageViews[P]>('/health', { params: { page } })).data,
    // D11-1: a live page (classic: "reload to see the latest"); every 5 s
    // while live network-card monitoring is on (internal #148).
    refetchInterval: (query) => {
      const data: HealthPageViews[HealthPageName] | undefined = query.state.data;
      return data && 'nic_live' in data && data.nic_live.on ? 5_000 : 15_000;
    },
  });
}

export const setDnsPinningMode = async (mode: 'off' | 'report') =>
  (await api.post<NoticeResponse>('/health/dns-pinning', { mode })).data;

export const setNicLive = async (on: boolean) =>
  (await api.post<NoticeResponse>('/health/nic-live', { on })).data;

export const resetNicBaseline = async () =>
  (await api.post<NoticeResponse>('/health/nic-baseline', {})).data;

export const turnInterceptionOff = async (body: {
  duration: InterceptionOffDuration;
  admin_password: string;
}) => (await api.post<NoticeResponse>('/health/interception/off', body)).data;

export const turnInterceptionOn = async () =>
  (await api.post<NoticeResponse>('/health/interception/on', {})).data;

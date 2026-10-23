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
    applied_generation: number;
    toggle_command: string;
  };
  nftables: Subsystem & { fail_reason: string | null; toggle_command: string };
  sni_router: Subsystem & { fail_reason: string | null; relay_problem: string | null };
}

export interface DnsPinningRow {
  device_id: number | null;
  device_name: string | null;
  device_ip: string;
  dst_ip: string;
  traffic: string;
  attempts: number;
  last_attempt: string | null;
}

export interface DnsPinning {
  mode: 'off' | 'report';
  stale: boolean;
  total: number;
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
  | 'dns_pinning'
  | 'arp_stalls'
  | 'report_log'
  | 'nic'
  | 'poller'
  | 'device'
  | 'ipv6'
  | 'tuning';

/** One part of Health → Overview (services/health.health_summary): ok =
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
  params: Record<string, string>;
  page: 'interception' | 'host';
  /** The detail card's id on that page. */
  anchor: string;
}

export interface HealthView {
  summary: AreaStatus[];
  stale_after_seconds: number;
  sni_router_stale_after_seconds: number;
  interception: Interception | null;
  sni_router_extras: {
    login_problem: string | null;
    live_stats: { squid_backend: number; direct_backend: number } | null;
    stats_url: string;
  };
  dns_pinning: DnsPinning;
  arp_stalls: { detector_enabled: boolean; incidents: ArpStallIncident[] };
  /** Report rows the proxy's log writers dropped (a full queue). */
  report_log: { dropped: number; last_dropped_at: string | null };
  nic: Nic;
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
  thresholds: { temp_warn_margin_c: number; disk_warn_percent: number };
}

export const healthKeys = { view: ['health'] as const };

export function useHealthQuery() {
  return useQuery({
    queryKey: healthKeys.view,
    queryFn: async () => (await api.get<HealthView>('/health')).data,
    refetchInterval: 15_000, // D11-1: a live page (classic: "reload to see the latest")
  });
}

export const setDnsPinningMode = async (mode: 'off' | 'report') =>
  (await api.post<NoticeResponse>('/health/dns-pinning', { mode })).data;

export const resetNicBaseline = async () =>
  (await api.post<NoticeResponse>('/health/nic-baseline', {})).data;

import { useQuery } from '@tanstack/react-query';

import { useAuthStore } from '@/auth/authStore';

import { api } from '../client';
import type { SafetyReason, SafetyState } from './awayFromHome';
import type { InterceptionOff } from './health';

/** A protected device that hasn't checked in (internal #214). */
export interface AwayNotSeen {
  device_id: number;
  label: string;
}

/** A managed phone that stopped checking in while its VPN stayed connected. */
export interface CheckinsStopped {
  device_id: number;
  label: string;
  /** When the box last heard a check-in from it. */
  last_check_in: string;
}

export interface Meta {
  household_time_zone: string;
  pending_approval_count: number;
  interception_down: boolean;
  /** Interception turned off from the dashboard, for every page's banner. */
  interception_off: InterceptionOff | null;
  /** Protected devices that are Not seen, by name (internal #214). */
  away_not_seen: AwayNotSeen[];
  /** Managed phones that stopped checking in while their VPN stayed connected. */
  checkins_stopped: CheckinsStopped[];
  /** Signed in from an admin phone that is away from home now (internal #247). */
  remote: boolean;
  /** Red parts of System > Health (the sidebar's "!"). */
  health_problems: number;
  /** Amber parts (worth a look). */
  health_warnings: number;
  /** How many things on Home wait for a parent (internal #771). */
  needs_parent: number;
  /** A newer OptiGate release than this box runs, or null (internal #749). */
  update_available: string | null;
  /** Managed phones where safety scanning can't fully work (internal #534). */
  safety_alerts: SafetyAlert[];
  /** Managed phones with new safety alerts nobody opened yet (internal #534 slice 2e). */
  safety_findings: SafetyFindingsWaiting[];
  /** Kids' YouTube requests waiting for a parent. */
  youtube_pending_requests: number;
  /** The same for each integration folder, by key (spa/src/integrations). */
  integration_requests: Record<string, number>;
  /** Which integrations are switched on, by key (internal #172). */
  integrations: Record<string, boolean>;
  /** Where an approved thing opens on its service, by integration and
   *  kind: a URL with {id} (internal #228). */
  admin_links: Record<string, Record<string, string>>;
}

/** A managed phone whose safety scanning is on but can't fully work, as its last check-in said. */
export interface SafetyAlert {
  device_id: number;
  label: string;
  state: SafetyState | null;
  reasons: SafetyReason[];
}

export const metaKeys = { all: ['meta'] as const };

export function useMetaQuery() {
  const signedIn = useAuthStore((s) => s.status === 'signed_in');
  return useQuery({
    queryKey: metaKeys.all,
    queryFn: async () => (await api.get<Meta>('/meta')).data,
    // Not on the login page: it would only ever answer 401.
    enabled: signedIn,
    // Nav badges: the legacy chrome recomputed them on every page load.
    refetchInterval: 30_000,
  });
}

/** A phone with new safety alerts, for every page's banner. */
export interface SafetyFindingsWaiting {
  device_id: number;
  /** The child whose phone it is, if any. */
  user_id: number | null;
  label: string;
  /** How many are new and unopened. */
  new: number;
}

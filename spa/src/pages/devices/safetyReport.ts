import type { ManagedHeartbeat } from '@/api/endpoints/awayFromHome';

import type { SafetyReport, UnsentAlerts } from './PhoneSafety';

/** Alerts normally arrive within minutes, so a shorter wait says nothing. */
const UNSENT_AFTER_MS = 60 * 60 * 1000;

/** What a phone's last check-in said about safety scanning; null before its first. */
export function safetyReport(heartbeat: ManagedHeartbeat | null): SafetyReport | null {
  if (!heartbeat) return null;
  return {
    state: heartbeat.safety_state ?? null,
    reasons: heartbeat.safety_reasons ?? [],
    found:
      heartbeat.safety_waiting == null
        ? null
        : {
            waiting: heartbeat.safety_waiting,
            oldestFoundMs: heartbeat.safety_oldest_found_ms ?? null,
            vanished: heartbeat.safety_vanished ?? 0,
            checked: heartbeat.safety_checked ?? 0,
          },
    models: heartbeat.safety_models ?? [],
    reads: heartbeat.safety_reads ?? [],
    setup:
      heartbeat.safety_setup_total == null
        ? null
        : {
            total: heartbeat.safety_setup_total,
            left: heartbeat.safety_setup_left ?? 0,
            waiting: heartbeat.safety_setup_waiting ?? null,
          },
    unsent: unsentAlerts(heartbeat),
  };
}

/** The age is by the phone's own clock, when it checked in. */
function unsentAlerts(heartbeat: ManagedHeartbeat): UnsentAlerts | null {
  const count = heartbeat.safety_unsent ?? 0;
  const sinceMs = heartbeat.safety_unsent_since_ms ?? null;
  if (count === 0 || sinceMs === null) return null;
  return heartbeat.phone_time_ms - sinceMs > UNSENT_AFTER_MS ? { count, sinceMs } : null;
}

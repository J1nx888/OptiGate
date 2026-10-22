import type { DeviceRow } from '@/api/endpoints/devices';

export type DeviceStatus = 'paused' | 'pending' | 'none' | 'authenticated';

/** The roster's Status column, as the classic template decides it: paused
 *  (unless effectively ignored), then awaiting login, then nothing for an
 *  ignored or bypassing device, else authenticated. */
export function deviceStatus(d: DeviceRow): DeviceStatus {
  if (d.paused_at && !d.effective_ignored) return 'paused';
  if (d.pending) return 'pending';
  if (d.effective_ignored || d.bypass_login || d.group_bypass_login) return 'none';
  return 'authenticated';
}

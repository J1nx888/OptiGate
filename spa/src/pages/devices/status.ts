import type { DeviceRow, GroupRow } from '@/api/endpoints/devices';
import type { Pause, SharedPause } from '@/api/endpoints/pause';

/** What is out of the ordinary about a device, else null. */
export type DeviceException =
  'not_filtered' | 'waiting' | 'paused' | 'paused_with_child' | 'paused_with_house';

const PAUSED: Record<Pause['by'], DeviceException> = {
  device: 'paused',
  person: 'paused_with_child',
  house: 'paused_with_house',
};

/** A pause does nothing to a device that isn't filtered (internal #77), so that
 *  comes first. */
export function deviceException(
  device: Pick<DeviceRow, 'effective_ignored' | 'pause' | 'pending'>,
): DeviceException | null {
  if (device.effective_ignored) return 'not_filtered';
  if (device.pause) return PAUSED[device.pause.by];
  return device.pending ? 'waiting' : null;
}

/** Only a filtered group with a filtered device in it can be paused. */
export const groupIsPausable = (group: Pick<GroupRow, 'ignored'>, pause: SharedPause) =>
  !group.ignored && pause.device_count > 0;

/** The same for a group, which is paused once all its devices are. */
export function groupException(
  group: Pick<GroupRow, 'ignored'>,
  pause: SharedPause,
): DeviceException | null {
  if (group.ignored) return 'not_filtered';
  return pause.by && PAUSED[pause.by];
}

/** The "Seen via" cell: device_bindings.source. 'adguard' kept its name when
 *  DNS moved from AdGuard to Technitium and means "seen in DNS lookups". */
export function seenVia(source: string | null, dnsLabel: string): string | null {
  return source === 'adguard' ? dnsLabel : source;
}

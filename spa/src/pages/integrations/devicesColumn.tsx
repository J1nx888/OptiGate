import type { Column } from '@/components/DataTable';

import { type DeviceReadiness, DevicesReady } from './DevicesReady';

/** The People cards' Devices column: how many of a switched-on person's
 *  devices the integration works on, and the names of the ones it won't.
 *  The same column for every integration that needs SSL-Bump (internal #227);
 *  it sorts by how many won't work. */
export function devicesColumn<T>(
  header: string,
  readiness: (row: T) => DeviceReadiness,
  blockedText: (devices: string) => string,
): Column<T> {
  return {
    id: 'devices',
    header,
    cell: (row) => <DevicesReady {...readiness(row)} blockedText={blockedText} />,
    sortKind: 'num',
    sortValue: (row) => {
      const r = readiness(row);
      return r.enabled ? r.blocked.length : null;
    },
  };
}

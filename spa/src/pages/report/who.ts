import type { ReportRow } from '@/api/endpoints/report';

/** Who a row is about: the person, else the device, else its address. */
export function whoOf(row: ReportRow): string {
  return row.person ?? row.device_label ?? row.device_mac ?? row.ip_address ?? row.username;
}

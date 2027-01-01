import type { ReportRow } from '@/api/endpoints/report';

/** Whose approval a row's own Approve button gives: its person's, or, for a
 *  device with no person, that device's (internal #463); null with neither. */
export function ownScope(row: ReportRow): 'user' | 'device' | null {
  if (row.user_id !== null) return 'user';
  return row.device_id !== null ? 'device' : null;
}

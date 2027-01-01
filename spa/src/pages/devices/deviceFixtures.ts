import type { AssignmentOption, DeviceRow } from '@/api/endpoints/devices';

/** A signed-in device of no one's, online, for the tests of these pages. */
export const device = (id: number, over: Partial<DeviceRow> = {}): DeviceRow => ({
  id,
  mac_address: `aa:bb:cc:dd:ee:0${String(id)}`,
  label: null,
  manufacturer: null,
  current_hostname: null,
  current_ip: null,
  network_last_seen: null,
  binding_source: null,
  online: true,
  last_seen_at: null,
  has_app: false,
  created_at: '2026-10-01T10:00:00Z',
  assignment: { kind: 'none', id: null, label: null },
  ignored: false,
  group_ignored: false,
  effective_ignored: false,
  bump_enabled: false,
  bypass_login: false,
  group_bypass_login: false,
  dns_pin_enforce: false,
  user_dns_pin_enforce: false,
  pause: null,
  pending: false,
  needs_owner: false,
  ...over,
});

export const OPTIONS: AssignmentOption[] = [
  { id: '', kind: 'none', label: null },
  { id: 'ignored', kind: 'ignored', label: null },
  { id: 'user:5', kind: 'user', label: 'Ava' },
  { id: 'group:2', kind: 'group', label: 'TVs' },
];

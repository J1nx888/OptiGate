import type { ManagedHeartbeat, ManagedPhone, ProtectedDevice } from '@/api/endpoints/awayFromHome';

/** A made-up managed phone, for the tests. */
export function peer(over: Partial<ProtectedDevice> = {}): ProtectedDevice {
  return {
    device_id: 1,
    label: "Alex's phone",
    mac_address: 'aa:bb:cc:dd:ee:01',
    address: '10.214.0.2',
    status: 'connected',
    status_changed_at: '2026-11-03T12:00:00Z',
    last_handshake_at: '2026-11-03T12:00:00Z',
    at_home: false,
    alerted_at: null,
    protection: 'on',
    acknowledged_at: null,
    ...over,
  };
}

export const HEARTBEAT: ManagedHeartbeat = {
  always_on: true,
  lockdown: true,
  policy_version: 1,
  app_version: '1.0.0',
  battery_percent: 80,
  battery_unrestricted: true,
  phone_time_ms: 0,
  uptime_seconds: 3600,
};

export function managedPhone(over: Partial<ManagedPhone> = {}): ManagedPhone {
  return {
    app_version: '1.0.0',
    heartbeat: HEARTBEAT,
    heartbeat_at: '2026-11-03T12:00:00Z',
    protection: 'on',
    recovery_set_at: '2026-11-03T11:00:00Z',
    parent_code: true,
    enrolled_at: '2026-11-03T11:00:00Z',
    removal_requested_at: null,
    protection_alert_open: false,
    hold: null,
    screen_time_off_until: null,
    apps: null,
    bedtime: null,
    limits: null,
    ...over,
  };
}

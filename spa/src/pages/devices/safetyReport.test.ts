import { describe, expect, it } from 'vitest';

import type { ManagedHeartbeat } from '@/api/endpoints/awayFromHome';

import { safetyReport } from './safetyReport';

const MINUTE_MS = 60 * 1000;
const NOW_MS = Date.UTC(2026, 11, 24, 15);

const heartbeat = (safety: Partial<ManagedHeartbeat>): ManagedHeartbeat => ({
  always_on: true,
  lockdown: true,
  policy_version: 1,
  app_version: '1.0.0',
  battery_percent: 80,
  battery_unrestricted: true,
  phone_time_ms: NOW_MS,
  uptime_seconds: 60,
  ...safety,
});

describe('safetyReport: alerts waiting on the phone (internal #819)', () => {
  it('reports those that have waited over an hour', () => {
    const sinceMs = NOW_MS - 61 * MINUTE_MS;

    expect(
      safetyReport(heartbeat({ safety_unsent: 2, safety_unsent_since_ms: sinceMs }))?.unsent,
    ).toEqual({ count: 2, sinceMs });
  });

  it.each([
    ['a short wait', { safety_unsent: 2, safety_unsent_since_ms: NOW_MS - 59 * MINUTE_MS }],
    ['none waiting', { safety_unsent: 0, safety_unsent_since_ms: null }],
    ['an app that does not say', {}],
  ])('says nothing for %s', (_case, safety) => {
    expect(safetyReport(heartbeat(safety))?.unsent).toBeNull();
  });
});

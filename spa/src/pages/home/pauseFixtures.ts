import type { Pause, SharedPause } from '@/api/endpoints/pause';

/** Pauses for the tests of the pages that show them. */
const PAUSED_AT = '2026-10-01T12:00:00Z';

export const notPaused = (devices = 1, paused = 0): SharedPause => ({
  by: null,
  since: null,
  device_count: devices,
  paused_count: paused,
});

export const pausedBy = (by: Pause['by'], devices = 1, since = PAUSED_AT): SharedPause => ({
  by,
  since,
  device_count: devices,
  paused_count: devices,
});

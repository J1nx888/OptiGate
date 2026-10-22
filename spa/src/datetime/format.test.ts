import { describe, expect, it } from 'vitest';

import { elapsedSeconds, formatTimestamp, splitTimestamp } from './format';

describe('formatTimestamp', () => {
  it('shows a UTC value in the household zone with its abbreviation', () => {
    expect(formatTimestamp('2026-09-24T20:00:00Z', 'America/New_York')).toBe(
      '09/24/2026, 4:00 PM EDT',
    );
  });
  it('can include seconds', () => {
    expect(formatTimestamp('2026-09-24T20:00:05Z', 'UTC', { seconds: true })).toBe(
      '09/24/2026, 8:00:05 PM UTC',
    );
  });
  it('returns an empty string for null and passes unparseable values through', () => {
    expect(formatTimestamp(null, 'UTC')).toBe('');
    expect(formatTimestamp('garbage', 'UTC')).toBe('garbage');
  });
});

describe('splitTimestamp', () => {
  it('buckets by the local calendar day, not UTC', () => {
    expect(splitTimestamp('2026-09-25T01:30:00Z', 'America/New_York')).toEqual({
      date: '09/24/2026',
      time: '9:30:00 PM',
    });
  });
});

describe('elapsedSeconds', () => {
  it('is null while still running', () => {
    expect(elapsedSeconds('2026-09-24T20:00:00Z', null)).toBeNull();
  });
  it('counts whole seconds', () => {
    expect(elapsedSeconds('2026-09-24T20:00:00Z', '2026-09-24T20:04:12Z')).toBe(252);
  });
});

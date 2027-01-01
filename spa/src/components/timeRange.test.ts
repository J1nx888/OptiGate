import { DateTime } from 'luxon';
import { describe, expect, it } from 'vitest';

import type { TimePeriod } from '@/api/types';

import { CUSTOM_RANGE, periodChoiceOf, periodProblem, periodSearch } from './timeRange';

const ZONE = 'America/New_York';
// 3:20 PM in New York.
const NOW = DateTime.fromISO('2026-10-10T15:20', { zone: ZONE });

const period: TimePeriod = {
  range: '7d',
  start: '2026-10-03T19:20:00Z',
  end: '2026-10-10T19:20:00Z',
  from: '2026-10-03T15:20',
  to: '2026-10-10T15:20',
  unit: 'day',
  error: null,
  presets: ['1h', '24h', '3d', '7d', '14d', '30d'],
  default: '7d',
  max_custom_days: 90,
};

const custom = (from: string, to: string) => ({ range: CUSTOM_RANGE, from, to });

describe('periodSearch', () => {
  it('leaves the default preset out of the URL', () => {
    expect(periodSearch(periodChoiceOf(period), period)).toEqual({ range: '', from: '', to: '' });
  });
  it('sends another preset without the custom fields', () => {
    expect(periodSearch({ range: '24h', from: 'x', to: 'y' }, period)).toEqual({
      range: '24h',
      from: '',
      to: '',
    });
  });
  it('sends a custom range with its start and end', () => {
    const choice = custom('2026-10-09T09:00', '2026-10-09T15:00');
    expect(periodSearch(choice, period)).toEqual(choice);
  });
});

describe('periodProblem', () => {
  const problem = (from: string, to: string) => periodProblem(custom(from, to), period, ZONE, NOW);

  it('has nothing to say about a preset', () => {
    expect(periodProblem({ range: '1h', from: '', to: '' }, period, ZONE, NOW)).toBeNull();
  });
  it('accepts a range in the past, and one whose end is still to come', () => {
    expect(problem('2026-10-09T09:00', '2026-10-09T15:00')).toBeNull();
    expect(problem('2026-10-10T09:00', '2026-10-11T09:00')).toBeNull();
  });
  it('needs both ends', () => {
    expect(problem('', '2026-10-09T15:00')).toBe('missing');
  });
  it('refuses a start in the future', () => {
    expect(problem('2026-10-10T16:00', '2026-10-10T17:00')).toBe('future');
  });
  it('refuses an end before the start', () => {
    expect(problem('2026-10-09T15:00', '2026-10-09T09:00')).toBe('order');
  });
  it('refuses a range longer than the server allows', () => {
    expect(problem('2026-06-01T00:00', '2026-10-01T00:00')).toBe('too_long');
    expect(problem('2026-07-12T15:20', '2026-10-10T15:20')).toBeNull();
  });
});

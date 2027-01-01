import { renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { AlertGroup } from './AlertGroup';
import { textAlert } from './alertFixtures';
import { useAlertTimes } from './useAlertTimes';

vi.mock('@/datetime/useHouseholdZone', () => ({ useHouseholdZone: () => 'America/New_York' }));

const NOW = Date.parse('2026-12-22T21:00:00Z');

const said = (...found: string[]) => {
  const [group] = AlertGroup.of(found.map((found_at, id) => textAlert({ id, found_at })));
  if (!group) throw new Error('no group');
  return renderHook(() => useAlertTimes(NOW)).result.current.of(group);
};

describe('useAlertTimes', () => {
  it('gives one time, or the span of several', () => {
    expect(said('2026-12-22T18:15:00Z')).toBe('today 1:15 PM');
    expect(said('2026-12-22T18:15:00Z', '2026-12-20T23:40:00Z')).toBe(
      'Sunday 6:40 PM to today 1:15 PM',
    );
  });

  it('says the day once', () => {
    expect(said('2026-12-22T18:15:00Z', '2026-12-22T14:00:00Z')).toBe('today 9:00 AM to 1:15 PM');
  });

  it('starts with a capital on its own', () => {
    const { alone } = renderHook(() => useAlertTimes(NOW)).result.current;

    expect(alone(textAlert({ found_at: '2026-12-22T01:02:00Z' }))).toBe('Yesterday 8:02 PM');
  });
});

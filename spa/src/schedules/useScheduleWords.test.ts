import { renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { ScheduleSummary } from '@/api/endpoints/users';

import { useScheduleWords } from './useScheduleWords';

const ZONE = 'America/New_York';

const homework: ScheduleSummary = {
  id: 5,
  name: 'Homework',
  time_zone: ZONE,
  lockout_all: false,
  is_fallback: false,
  is_global: false,
  category_count: 2,
  windows: [
    { days: ['mon', 'tue', 'wed', 'thu', 'fri'], start_time: '16:00', end_time: '18:00' },
    { days: ['sun'], start_time: '00:00', end_time: '00:00' },
  ],
};

const said = (over: Partial<ScheduleSummary> = {}, categories?: string[]) => {
  const { result } = renderHook(() => useScheduleWords(ZONE));
  return result.current({ ...homework, ...over }, categories);
};

describe('what a schedule does, in words', () => {
  const when = 'Mon to Fri, 4:00 PM to 6:00 PM; Sun, all day.';

  it('counts the categories, or names them when they are given', () => {
    expect(said()).toBe(`${when} Blocks 2 categories.`);
    expect(said({}, ['Games', 'Social media'])).toBe(`${when} Blocks Games, Social media.`);
    expect(said({ category_count: 0 }, [])).toBe(`${when} Blocks no categories.`);
  });

  it('says no internet rather than the categories it keeps, its zone and its last resort', () => {
    expect(said({ lockout_all: true, is_fallback: true, time_zone: 'UTC' }, ['Games'])).toBe(
      `${when} Times are in UTC. No internet. Used only when no other schedule is on.`,
    );
  });
});

import { describe, expect, it } from 'vitest';

import { formatDays, gapLabel, windowLabel } from './windowLabel';

describe('formatDays (legacy test_format_days cases)', () => {
  it.each([
    [['mon', 'tue', 'wed', 'thu', 'fri'], 'Mon–Fri'],
    [['sat', 'sun'], 'Sat, Sun'],
    [['mon', 'wed', 'thu', 'fri', 'sun'], 'Mon, Wed–Fri, Sun'],
    [['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'], 'Every day'],
    [['sun', 'mon'], 'Mon, Sun'],
  ])('%j → %s', (days, label) => {
    expect(formatDays(days, 'Every day')).toBe(label);
  });
});

describe('windowLabel', () => {
  it('shows the times, or "all day" when start equals end', () => {
    expect(
      windowLabel(
        { days: ['mon', 'tue'], start_time: '15:00', end_time: '20:30' },
        'Every day',
        'all day',
      ),
    ).toBe('Mon, Tue 3:00 PM–8:30 PM');
    expect(
      windowLabel(
        { days: ['sat'], start_time: '00:00', end_time: '00:00' },
        'Every day',
        'all day',
      ),
    ).toBe('Sat all day');
  });
});

describe('gapLabel (port of schedule_coverage.describe)', () => {
  const zone = 'America/New_York';
  it('same day', () => {
    expect(gapLabel('2026-09-29T00:00:00Z', '2026-09-29T00:30:00Z', zone)).toBe(
      'Mon 8:00 PM–8:30 PM',
    );
  });
  it('ending at the next midnight', () => {
    expect(gapLabel('2026-09-29T02:00:00Z', '2026-09-29T04:00:00Z', zone)).toBe(
      'Mon 10:00 PM–12:00 AM',
    );
  });
  it('crossing into another day', () => {
    expect(gapLabel('2026-09-29T02:00:00Z', '2026-09-29T11:00:00Z', zone)).toBe(
      'Mon 10:00 PM–Tue 7:00 AM',
    );
  });
});

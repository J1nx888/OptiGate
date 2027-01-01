import { DateTime, Settings } from 'luxon';
import { afterEach, describe, expect, it } from 'vitest';

import {
  differentDays,
  elapsedSeconds,
  formatBarStart,
  formatClock,
  formatHour,
  formatPlayTime,
  formatSpan,
  formatTimestamp,
  formatRecent,
  formatUntil,
} from './format';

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

describe('elapsedSeconds', () => {
  it('is null while still running', () => {
    expect(elapsedSeconds('2026-09-24T20:00:00Z', null)).toBeNull();
  });
  it('counts whole seconds', () => {
    expect(elapsedSeconds('2026-09-24T20:00:00Z', '2026-09-24T20:04:12Z')).toBe(252);
  });
});

describe('formatBarStart', () => {
  const zone = 'America/New_York';
  it('shows a day bar as its local day', () => {
    // 02:00 UTC on the 10th is still the 9th in New York.
    expect(formatBarStart('2026-10-10T02:00:00Z', 'day', zone)).toBe('10/09');
  });
  it('shows an hour bar as its local hour, with the day when asked', () => {
    expect(formatBarStart('2026-10-09T19:00:00Z', 'hour', zone)).toBe('3 PM');
    expect(formatBarStart('2026-10-09T19:00:00Z', 'hour', zone, true)).toBe('10/09 3 PM');
  });
  it('shows a 5-minute bar to the minute', () => {
    expect(formatBarStart('2026-10-09T19:05:00Z', '5min', zone)).toBe('3:05 PM');
  });
});

describe('differentDays', () => {
  it('compares local days, not UTC ones', () => {
    expect(differentDays('2026-10-09T13:00:00Z', '2026-10-10T02:00:00Z', 'America/New_York')).toBe(
      false,
    );
    expect(differentDays('2026-10-09T13:00:00Z', '2026-10-10T05:00:00Z', 'America/New_York')).toBe(
      true,
    );
  });
});

describe('formatSpan', () => {
  it('leaves out the end date on the same day', () => {
    expect(formatSpan('2026-10-09T13:00:00Z', '2026-10-09T19:00:00Z', 'America/New_York')).toBe(
      '10/09/2026, 9:00 AM – 3:00 PM EDT',
    );
  });
  it('keeps both dates across days', () => {
    expect(formatSpan('2026-10-09T13:00:00Z', '2026-10-11T19:00:00Z', 'America/New_York')).toBe(
      '10/09/2026, 9:00 AM – 10/11/2026, 3:00 PM EDT',
    );
  });
});

describe('formatPlayTime', () => {
  it('counts minutes and seconds into a video, and hours once it is that long', () => {
    expect(formatPlayTime(0)).toBe('0:00');
    expect(formatPlayTime(12_400)).toBe('0:12');
    expect(formatPlayTime(245_000)).toBe('4:05');
    expect(formatPlayTime(3_723_000)).toBe('1:02:03');
  });
});

describe('wall-clock times on the spring-forward day (internal #463)', () => {
  const zone = Settings.defaultZone;
  const now = Settings.now;
  afterEach(() => {
    Settings.defaultZone = zone;
    Settings.now = now;
  });

  it('keep the hour the clock skips', () => {
    Settings.defaultZone = 'America/New_York';
    Settings.now = () => Date.parse('2027-03-14T16:00:00Z');

    expect(formatClock('02:30')).toBe('2:30 AM');
    expect(formatHour(2)).toBe('2 AM');
  });
});

describe('formatUntil', () => {
  const now = DateTime.fromISO('2026-10-06T20:00:00Z');
  const until = (iso: string) => formatUntil(iso, 'America/New_York', now);

  it('names the day only when it is not today in the household zone', () => {
    expect(until('2026-10-06T22:00:00Z')).toBe('6:00 PM');
    expect(until('2026-10-07T03:30:00Z')).toBe('11:30 PM');
    expect(until('2026-10-07T11:00:00Z')).toBe('Wed 7:00 AM');
  });
});

describe('formatRecent', () => {
  const zone = 'America/New_York';
  // Tuesday, 4:00 PM in New York.
  const now = DateTime.fromISO('2026-12-22T21:00:00Z');
  const recent = (iso: string, at = now) => formatRecent(iso, zone, at);

  it('says today, yesterday, a weekday, then the date', () => {
    expect(recent('2026-12-22T18:15:00Z')).toBe('today 1:15 PM');
    expect(recent('2026-12-22T01:02:00Z')).toBe('yesterday 8:02 PM');
    expect(recent('2026-12-20T23:40:00Z')).toBe('Sunday 6:40 PM');
    expect(recent('2026-12-16T23:40:00Z')).toBe('Wednesday 6:40 PM');
    expect(recent('2026-12-15T23:40:00Z')).toBe('Dec 15, 6:40 PM');
  });

  it("changes day at the household's midnight, not UTC's", () => {
    expect(recent('2026-12-22T05:00:00Z')).toBe('today 12:00 AM');
    expect(recent('2026-12-22T04:59:00Z')).toBe('yesterday 11:59 PM');

    const justAfter = DateTime.fromISO('2026-12-22T05:01:00Z');
    expect(recent('2026-12-22T04:59:00Z', justAfter)).toBe('yesterday 11:59 PM');
    expect(recent('2026-12-21T04:59:00Z', justAfter)).toBe('Sunday 11:59 PM');
  });

  it.each([
    ['spring', '2027-03-14T17:00:00Z', '2027-03-14T04:30:00Z', '2027-03-08T05:10:00Z', 'Monday'],
    ['autumn', '2026-11-01T18:00:00Z', '2026-11-01T03:30:00Z', '2026-10-26T04:10:00Z', 'Monday'],
  ])('counts whole days over the %s clock change', (_name, at, before, week, weekday) => {
    const day = DateTime.fromISO(at);

    expect(recent(before, day)).toBe('yesterday 11:30 PM');
    expect(recent(week, day)).toBe(`${weekday} 12:10 AM`);
  });

  it('gives the date to one from a clock that is ahead', () => {
    expect(recent('2026-12-23T18:15:00Z')).toBe('Dec 23, 1:15 PM');
  });
});

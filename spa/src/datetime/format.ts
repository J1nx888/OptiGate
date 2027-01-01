import { DateTime, type DateTimeFormatOptions, Duration } from 'luxon';

import type { PeriodUnit } from '@/api/types';

// Dates and times follow the browser's locale (datetime/locale.ts, set as
// Luxon's default in i18n/init.ts): "10/02/2026, 4:00 PM EDT" in en-US.
const DATE: DateTimeFormatOptions = { year: 'numeric', month: '2-digit', day: '2-digit' };
const TIME: DateTimeFormatOptions = { hour: 'numeric', minute: '2-digit' };
const TIME_SECONDS: DateTimeFormatOptions = { ...TIME, second: '2-digit' };
const MS_PER_SECOND = 1000;

/** Intl puts a narrow no-break space before AM/PM; a plain space reads the
 *  same and keeps copied text and tests simple. */
function tidy(text: string): string {
  return text.replace(/\s/g, ' '); // \s includes U+202F and U+00A0
}

/** "10/02/2026, 4:00 PM EDT" in `zone`; '' for null/empty; the raw value
 *  for anything unparseable (never hide data -- legacy local_ts policy). */
export function formatTimestamp(
  iso: string | null | undefined,
  zone: string,
  options: { seconds?: boolean } = {},
): string {
  if (!iso) return '';
  const dt = DateTime.fromISO(iso, { zone: 'utc' });
  if (!dt.isValid) return iso;
  return tidy(
    dt.setZone(zone).toLocaleString({
      ...DATE,
      ...(options.seconds ? TIME_SECONDS : TIME),
      timeZoneName: 'short',
    }),
  );
}

/** A calendar day ("2026-10-13") with its year: "Oct 13, 2026" in en-US. */
export function formatDay(isoDate: string): string {
  return tidy(DateTime.fromISO(isoDate).toLocaleString(DateTime.DATE_MED));
}

/** A calendar day without its year, for one that repeats: "Dec 21" in en-US. */
export function formatDayOfYear(isoDate: string): string {
  return tidy(DateTime.fromISO(isoDate).toLocaleString({ month: 'short', day: 'numeric' }));
}

/** Wall-clock times are read in UTC, which has no daylight-saving gap: on
 *  the spring-forward day the browser's own zone has no 2:30 AM, and Luxon
 *  moved it to 3:30 (internal #463). */
const WALL_CLOCK = { zone: 'utc' } as const;

/** A wall-clock "HH:MM" (schedule windows) in the locale: "6:00 PM". */
export function formatClock(hhmm: string): string {
  const dt = DateTime.fromFormat(hhmm, 'HH:mm', WALL_CLOCK);
  return dt.isValid ? tidy(dt.toLocaleString(TIME)) : hhmm;
}

/** A place in a video, from its start: "0:12", "4:05", "1:02:03". */
export function formatPlayTime(ms: number): string {
  const position = Duration.fromMillis(Math.max(0, Math.floor(ms / MS_PER_SECOND) * MS_PER_SECOND));
  return position.toFormat(position.as('hours') >= 1 ? 'h:mm:ss' : 'm:ss');
}

/** An hour of the day (0 to 23) in the locale: "6 PM". */
export function formatHour(hour: number): string {
  return tidy(DateTime.fromObject({ hour }, WALL_CLOCK).toLocaleString({ hour: 'numeric' }));
}

/** A chart bar's start in `zone`, as short as its unit allows: "10/09"
 *  for a day, "3 PM" for an hour, "3:05 PM" for 5 minutes. `withDate` adds
 *  the day to an hour or 5 minutes, for a chart that spans several days. */
export function formatBarStart(
  startIso: string,
  unit: PeriodUnit,
  zone: string,
  withDate = false,
): string {
  const dt = DateTime.fromISO(startIso, { zone: 'utc' }).setZone(zone);
  const day = dt.toLocaleString({ month: '2-digit', day: '2-digit' });
  if (unit === 'day') return tidy(day);
  const time = dt.toLocaleString(unit === 'hour' ? { hour: 'numeric' } : TIME);
  return tidy(withDate ? `${day} ${time}` : time);
}

/** Whether two moments fall on different days in `zone`. */
export function differentDays(firstIso: string, secondIso: string, zone: string): boolean {
  const first = DateTime.fromISO(firstIso, { zone: 'utc' }).setZone(zone);
  const second = DateTime.fromISO(secondIso, { zone: 'utc' }).setZone(zone);
  return !first.hasSame(second, 'day');
}

/** A stretch of time in `zone`, the end's date left out when it is the
 *  start's: "10/09/2026, 9:00 AM – 3:00 PM EDT". */
export function formatSpan(startIso: string, endIso: string, zone: string): string {
  const start = DateTime.fromISO(startIso, { zone: 'utc' }).setZone(zone);
  const end = DateTime.fromISO(endIso, { zone: 'utc' }).setZone(zone);
  const endParts: DateTimeFormatOptions = start.hasSame(end, 'day')
    ? { ...TIME, timeZoneName: 'short' }
    : { ...DATE, ...TIME, timeZoneName: 'short' };
  return tidy(`${start.toLocaleString({ ...DATE, ...TIME })} – ${end.toLocaleString(endParts)}`);
}

/** A moment's wall-clock time in `zone`, in the locale. */
export function formatTimeIn(value: DateTime): string {
  return tidy(value.toLocaleString(TIME));
}

/** The zone's current abbreviation ("EDT"), for column headers like
 *  "Time (EDT)". */
export function zoneAbbreviation(zone: string, at: DateTime = DateTime.utc()): string {
  return at.setZone(zone).toFormat('ZZZZ');
}

/** Seconds between two timestamps as "4m 12s" / "12s" (arp stall
 *  incidents); `null` end means still running. */
export function elapsedSeconds(startIso: string, endIso: string | null): number | null {
  if (!endIso) return null;
  const start = DateTime.fromISO(startIso, { zone: 'utc' });
  const end = DateTime.fromISO(endIso, { zone: 'utc' });
  return Math.max(0, Math.floor(end.diff(start, 'seconds').seconds));
}

const WEEK_DAYS = 7;

/** When something happened lately, as it is said inside a sentence: "today
 *  1:15 PM", "yesterday 8:02 PM", "Sunday 6:40 PM" within the last 6 days,
 *  then "Dec 12, 6:40 PM". */
export function formatRecent(iso: string, zone: string, now: DateTime = DateTime.utc()): string {
  const then = DateTime.fromISO(iso, { zone: 'utc' }).setZone(zone);
  const today = now.setZone(zone);
  const daysAgo = today.startOf('day').diff(then.startOf('day'), 'days').days;

  if (daysAgo === 0 || daysAgo === 1) {
    const day = then.toRelativeCalendar({ base: today, unit: 'days' }) ?? '';
    return tidy(`${day} ${then.toLocaleString(TIME)}`);
  }
  const named = daysAgo > 1 && daysAgo < WEEK_DAYS;
  return tidy(
    then.toLocaleString(
      named ? { weekday: 'long', ...TIME } : { month: 'short', day: 'numeric', ...TIME },
    ),
  );
}

/** When something ends: "6:00 PM" today, "Tue 7:00 AM" on another day. */
export function formatUntil(iso: string, zone: string, now: DateTime = DateTime.utc()): string {
  const end = DateTime.fromISO(iso, { zone: 'utc' }).setZone(zone);
  const today = end.hasSame(now.setZone(zone), 'day');
  return tidy(end.toLocaleString(today ? TIME : { weekday: 'short', ...TIME }));
}

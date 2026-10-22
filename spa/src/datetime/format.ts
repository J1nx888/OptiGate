import { DateTime, type DateTimeFormatOptions } from 'luxon';

// Dates and times follow the browser's locale (datetime/locale.ts, set as
// Luxon's default in i18n/index.ts): "10/02/2026, 4:00 PM EDT" in en-US.
const DATE: DateTimeFormatOptions = { year: 'numeric', month: '2-digit', day: '2-digit' };
const TIME: DateTimeFormatOptions = { hour: 'numeric', minute: '2-digit' };
const TIME_SECONDS: DateTimeFormatOptions = { ...TIME, second: '2-digit' };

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

/** Date and time parts separately, for the Report's two-line cell. */
export function splitTimestamp(iso: string, zone: string): { date: string; time: string } {
  const dt = DateTime.fromISO(iso, { zone: 'utc' }).setZone(zone);
  return { date: tidy(dt.toLocaleString(DATE)), time: tidy(dt.toLocaleString(TIME_SECONDS)) };
}

/** A calendar day ("2026-09-30") as month and day only: "09/30" in en-US. */
export function formatMonthDay(isoDate: string): string {
  return tidy(DateTime.fromISO(isoDate).toLocaleString({ month: '2-digit', day: '2-digit' }));
}

/** A wall-clock "HH:MM" (schedule windows) in the locale: "6:00 PM". */
export function formatClock(hhmm: string): string {
  const dt = DateTime.fromFormat(hhmm, 'HH:mm');
  return dt.isValid ? tidy(dt.toLocaleString(TIME)) : hhmm;
}

/** An hour of the day (0 to 23) in the locale: "6 PM". */
export function formatHour(hour: number): string {
  return tidy(DateTime.fromObject({ hour }).toLocaleString({ hour: 'numeric' }));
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

/** Current wall-clock time in a zone, for things like "tomorrow if already
 *  past" hints. */
export function nowIn(zone: string): DateTime {
  return DateTime.now().setZone(zone);
}

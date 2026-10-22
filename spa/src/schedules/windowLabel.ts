import { DateTime, Info } from 'luxon';

import type { ScheduleWindow } from '@/api/endpoints/users';
import { formatClock, formatTimeIn } from '@/datetime/format';

const ORDER = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'] as const;

/** "Mon–Thu", "Sat, Sun", "Every day": runs of three or more days collapse
 *  to a range (port of dashboard._format_days, in the UI language). */
export function formatDays(days: readonly string[], everyDay: string): string {
  const chosen = new Set(days);
  if (ORDER.every((d) => chosen.has(d))) return everyDay;
  const names = Info.weekdays('short'); // Monday first, in the UI locale
  const runs: number[][] = [];
  let run: number[] = [];
  ORDER.forEach((code, index) => {
    if (chosen.has(code)) run.push(index);
    else if (run.length) {
      runs.push(run);
      run = [];
    }
  });
  if (run.length) runs.push(run);
  return runs
    .flatMap((r) =>
      r.length >= 3
        ? [`${names[r[0] ?? 0] ?? ''}–${names[r[r.length - 1] ?? 0] ?? ''}`]
        : r.map((i) => names[i] ?? ''),
    )
    .join(', ');
}

/** "Mon–Thu 3:00 PM–8:30 PM" (times in the browser's locale), or "Sat all
 *  day" when start equals end. */
export function windowLabel(w: ScheduleWindow, everyDay: string, allDay: string): string {
  const days = formatDays(w.days, everyDay);
  return w.start_time === w.end_time
    ? `${days} ${allDay}`
    : `${days} ${formatClock(w.start_time)}–${formatClock(w.end_time)}`;
}

/** One coverage gap in `zone`: "Tue 8:00 PM–8:30 PM"; a gap crossing into
 *  another day names both days, except one ending at the next midnight
 *  ("Tue 10:00 PM–12:00 AM") (port of schedule_coverage.describe; times in
 *  the browser's locale). */
export function gapLabel(startIso: string, endIso: string, zone: string): string {
  const a = DateTime.fromISO(startIso, { zone: 'utc' }).setZone(zone);
  const b = DateTime.fromISO(endIso, { zone: 'utc' }).setZone(zone);
  const start = `${a.toFormat('ccc')} ${formatTimeIn(a)}`;
  const endsAtMidnight = b.hour === 0 && b.minute === 0 && a.plus({ days: 1 }).hasSame(b, 'day');
  if (a.hasSame(b, 'day') || endsAtMidnight) return `${start}–${formatTimeIn(b)}`;
  return `${start}–${b.toFormat('ccc')} ${formatTimeIn(b)}`;
}

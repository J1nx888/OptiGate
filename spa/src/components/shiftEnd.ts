import { DateTime } from 'luxon';

import type { OverrideInput } from '@/api/endpoints/overrides';

const LONGEST_MINUTES = 1440;

/** The next midnight in the household's zone: the server reads an end time
 *  as the next time the clock shows it. */
const END_OF_DAY = '00:00';

/** When a schedule someone is put on for now ends: after some minutes, or
 *  when the clock shows a time. The form shows either one both ways. */
export class ShiftEnd {
  private constructor(
    /** What the Minutes box holds; empty for a clock time. */
    readonly minutes: string,
    private readonly time: string | null,
  ) {}

  static after(minutes: string): ShiftEnd {
    return new ShiftEnd(minutes, null);
  }

  static at(time: string): ShiftEnd {
    return new ShiftEnd('', time);
  }

  /** What the clock box holds ("17:20"); empty while the minutes make no sense. */
  clock(nowMs: number, zone: string): string {
    if (this.time !== null) return this.time;
    const minutes = Number(this.minutes);
    if (!(minutes >= 1 && minutes <= LONGEST_MINUTES)) return '';
    return DateTime.fromMillis(nowMs, { zone }).plus({ minutes }).toFormat('HH:mm');
  }

  matches(other: ShiftEnd): boolean {
    return this.minutes === other.minutes && this.time === other.time;
  }

  /** Minutes go as minutes: a clock time that passed while the form was open
   *  would mean tomorrow. */
  input(): Pick<OverrideInput, 'duration_minutes' | 'until_time'> {
    return this.time === null
      ? { duration_minutes: Number(this.minutes) }
      : { until_time: this.time };
  }
}

/** "rest of day" ends at midnight; it used to send 24 hours (internal #463). */
export const QUICK_ENDS = [
  { key: '30m', end: ShiftEnd.after('30') },
  { key: '1h', end: ShiftEnd.after('60') },
  { key: '2h', end: ShiftEnd.after('120') },
  { key: '4h', end: ShiftEnd.after('240') },
  { key: 'rest_of_day', end: ShiftEnd.at(END_OF_DAY) },
] as const;

export const DEFAULT_END = ShiftEnd.after('120');

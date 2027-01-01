import { DateTime, Duration } from 'luxon';

const UNITS = ['days', 'hours', 'minutes'] as const;

/** How long ago something was, in its largest whole unit: "4 minutes",
 *  "3 hours", "2 days". */
export function timeSince(iso: string, asOf: number): string {
  const passed = DateTime.fromMillis(asOf).diff(DateTime.fromISO(iso));
  const unit = UNITS.find((each) => passed.as(each) >= 1) ?? 'minutes';
  const whole = Math.max(1, Math.floor(passed.as(unit)));
  return Duration.fromObject({ [unit]: whole }).toHuman();
}

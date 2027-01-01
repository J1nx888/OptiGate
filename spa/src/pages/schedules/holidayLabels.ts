import { useTranslation } from 'react-i18next';

import type { DayType, Holiday, HolidayDates } from '@/api/endpoints/holidays';
import { useEntityLookups } from '@/api/endpoints/lookups';
import { formatDay, formatDayOfYear } from '@/datetime/format';

/** The "Behaves like" choices, school-night Sunday first. */
export const DAY_TYPES: DayType[] = ['sun', 'sat'];

/** When an upcoming range next starts, as "YYYY-MM-DD": a yearly one later
 *  this year, or next year once this year's start has gone by. */
export function nextStart(dates: HolidayDates, today: string): string {
  if (!dates.yearly) return dates.start;
  const year = Number(today.slice(0, 4));
  const monthDay = dates.start.slice(4);
  return `${String(monthDay > today.slice(4) ? year : year + 1)}${monthDay}`;
}

/** The range a holiday list shows: the one on today, else the next to
 *  come, else none. */
export function shownDates(holiday: Holiday, today: string): HolidayDates | undefined {
  const current = holiday.dates.find((d) => d.status === 'current');
  if (current) return current;
  return holiday.dates
    .filter((d) => d.status === 'upcoming')
    .sort((a, b) => nextStart(a, today).localeCompare(nextStart(b, today)))[0];
}

/** "Dec 21, 2026 to Jan 1, 2027", "Oct 13, 2026", or "Dec 24 to Dec 26,
 *  every year"; and who a holiday is for, by name. */
export function useHolidayLabels() {
  const { t } = useTranslation('schedules');
  const lookups = useEntityLookups().data;
  const range = (d: HolidayDates) => {
    const day = d.yearly ? formatDayOfYear : formatDay;
    const text =
      d.start === d.end
        ? day(d.start)
        : t('holidays.range', { start: day(d.start), end: day(d.end) });
    return d.yearly ? `${text}, ${t('holidays.every_year')}` : text;
  };
  const forLabel = (holiday: Holiday) => {
    const { access } = holiday;
    if (access.is_global) return t('holidays.everyone');
    const names = (options: { id: number; label: string }[] | undefined, ids: number[]) =>
      ids.map((id) => options?.find((o) => o.id === id)?.label ?? `#${String(id)}`);
    return [
      ...names(lookups?.users, access.user_ids),
      ...names(lookups?.groups, access.group_ids),
      ...names(lookups?.devices, access.device_ids),
    ].join(', ');
  };
  return { range, forLabel };
}

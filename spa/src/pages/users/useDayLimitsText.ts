import { useTranslation } from 'react-i18next';

import { useDurationText } from '@/pages/home/useDurationText';
import { formatDays, WEEKDAY_CODES } from '@/schedules/windowLabel';

/** Phone time for the week as a parent says it, Monday first: "Mon to Fri
 *  2 h, Sat, Sun 4 h"; null is a day without a limit. */
export function useDayLimitsText() {
  const { t } = useTranslation(['users', 'schedules']);
  const duration = useDurationText();
  const amount = (minutes: number | null) =>
    minutes === null ? t('apps.whole.no_limit') : duration(minutes);
  return (days: (number | null)[]): string => {
    const amounts = [...new Set(days)];
    const [every] = amounts;
    if (amounts.length === 1) {
      return every == null
        ? t('apps.whole.no_limit_any')
        : t('apps.whole.every_day', { time: amount(every) });
    }
    return amounts
      .map((minutes) =>
        t('apps.whole.on_days', {
          days: formatDays(
            WEEKDAY_CODES.filter((_day, index) => days[index] === minutes),
            t('schedules:every_day'),
            t('schedules:words.through'),
          ),
          time: amount(minutes),
        }),
      )
      .join('; ');
  };
}

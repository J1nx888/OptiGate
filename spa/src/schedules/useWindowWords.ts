import { useTranslation } from 'react-i18next';

import type { ScheduleWindow } from '@/api/endpoints/users';
import { formatClock } from '@/datetime/format';

import { formatDays } from './windowLabel';

/** A time window as a sentence says it: "Mon to Fri, 8:00 AM to 3:00 PM".
 *  Where space is short, `windowLabel` says it with dashes. */
export function useWindowWords() {
  const { t } = useTranslation('schedules');
  return (w: ScheduleWindow) => {
    const days = formatDays(w.days, t('every_day'), t('words.through'));
    return w.start_time === w.end_time
      ? t('words.all_day', { days })
      : t('words.window', {
          days,
          start: formatClock(w.start_time),
          end: formatClock(w.end_time),
        });
  };
}

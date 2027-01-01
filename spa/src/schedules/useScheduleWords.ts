import { useTranslation } from 'react-i18next';

import type { ScheduleSummary } from '@/api/endpoints/users';

import { useWindowWords } from './useWindowWords';

/** "Every day, 9:00 PM to 6:30 AM. No internet." With `categories`, it
 *  names what the schedule blocks, and without them it counts. */
export function useScheduleWords(householdZone: string) {
  const { t } = useTranslation('schedules');
  const windowWords = useWindowWords();
  const blocks = (s: ScheduleSummary, categories: string[]) =>
    categories.length
      ? t('words.blocks_names', { names: categories.join(', ') })
      : t('words.blocks', { count: s.category_count });
  return (s: ScheduleSummary, categories: string[] = []) =>
    [
      t('words.when', { windows: s.windows.map(windowWords).join('; ') }),
      s.time_zone !== householdZone && t('words.zone', { zone: s.time_zone }),
      s.lockout_all ? t('words.no_internet') : blocks(s, categories),
      s.is_fallback && t('words.fallback'),
    ]
      .filter(Boolean)
      .join(' ');
}

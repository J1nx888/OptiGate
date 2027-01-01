import { useTranslation } from 'react-i18next';

const MINUTES_IN_HOUR = 60;

/** Whole minutes as a parent says them: "45 min", "2 h", "1 h 20 min". */
export function useDurationText() {
  const { t } = useTranslation('home');
  return (total: number): string => {
    const hours = Math.floor(total / MINUTES_IN_HOUR);
    const minutes = total % MINUTES_IN_HOUR;
    if (hours === 0) return t('duration.minutes', { minutes });
    return minutes === 0
      ? t('duration.hours', { hours })
      : t('duration.hours_minutes', { hours, minutes });
  };
}

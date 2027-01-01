import { DateTime } from 'luxon';
import { useTranslation } from 'react-i18next';

import type { SafetyFinding } from '@/api/endpoints/awayFromHome';
import { differentDays, formatRecent, formatTimeIn } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

import type { AlertGroup } from './AlertGroup';

/** When alerts were found, as a parent would say it. */
export function useAlertTimes(asOf: number) {
  const { t } = useTranslation('away');
  const zone = useHouseholdZone();
  const said = (alert: SafetyFinding) =>
    formatRecent(alert.found_at, zone, DateTime.fromMillis(asOf));

  return {
    /** On its own, as on a button: "Today 1:15 PM". */
    alone: (alert: SafetyFinding) => {
      const text = said(alert);
      return text.charAt(0).toLocaleUpperCase() + text.slice(1);
    },
    /** Inside a line: "Sunday 6:40 PM to today 1:15 PM". */
    of: ({ oldest, newest }: AlertGroup) => {
      const from = said(oldest);
      const to = differentDays(oldest.found_at, newest.found_at, zone)
        ? said(newest)
        : formatTimeIn(DateTime.fromISO(newest.found_at).setZone(zone));
      return oldest.found_at === newest.found_at ? from : t('safety.alerts.span', { from, to });
    },
  };
}

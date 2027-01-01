import { DateTime } from 'luxon';
import { useTranslation } from 'react-i18next';

import { formatRecent } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

/** "Last seen yesterday 7:10 PM". */
export function useLastSeen(asOf: number) {
  const { t } = useTranslation('users');
  const zone = useHouseholdZone();
  return (at: string) =>
    t('child.last_seen', { at: formatRecent(at, zone, DateTime.fromMillis(asOf)) });
}

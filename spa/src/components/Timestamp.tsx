import { useTranslation } from 'react-i18next';

import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

interface TimestampProps {
  value: string | null | undefined;
  seconds?: boolean;
  /** Shown when value is empty, e.g. t('common:status.never'). */
  empty?: string;
}

export function Timestamp({ value, seconds = false, empty }: TimestampProps) {
  const { t } = useTranslation();
  const zone = useHouseholdZone();
  if (!value) return <>{empty ?? t('status.none')}</>;
  return <time dateTime={value}>{formatTimestamp(value, zone, { seconds })}</time>;
}

import { useTranslation } from 'react-i18next';

import type { DeviceRow } from '@/api/endpoints/devices';
import { useLastSeen } from '@/pages/users/useLastSeen';

/** "Online", "Last seen yesterday 7:10 PM" or "Never seen". */
export function useSeen(asOf: number) {
  const { t } = useTranslation('users');
  const lastSeen = useLastSeen(asOf);
  return ({ online, last_seen_at: at }: DeviceRow) => {
    if (online) return t('child.online');
    return at ? lastSeen(at) : t('devices.never_seen');
  };
}

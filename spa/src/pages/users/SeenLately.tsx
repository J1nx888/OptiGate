import { useTranslation } from 'react-i18next';

import type { ChildDevice } from '@/api/endpoints/users';
import { StatusChip } from '@/components/badges';
import { Hint } from '@/components/SectionCard';

import { useLastSeen } from './useLastSeen';

/** Online while any of these devices is, else when the last of them was
 *  seen; nothing for devices never seen. */
export function SeenLately({ devices, asOf }: { devices: ChildDevice[]; asOf: number }) {
  const { t } = useTranslation('users');
  const lastSeen = useLastSeen(asOf);
  if (devices.some((device) => device.online)) {
    return <StatusChip tone="allowed" label={t('child.online')} />;
  }
  const latest = devices
    .map((device) => device.last_seen_at ?? '')
    .toSorted()
    .at(-1);
  return latest ? <Hint>{lastSeen(latest)}</Hint> : null;
}

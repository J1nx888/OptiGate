import { useTranslation } from 'react-i18next';

import type { DeviceRow } from '@/api/endpoints/devices';

import { sentences } from './sentences';
import { useSeen } from './useSeen';

/** Whose it is, what it is and when it was last there. A device nobody named
 *  shows its address too: two of one maker look the same otherwise. */
export function DeviceFacts({ device, asOf }: { device: DeviceRow; asOf: number }) {
  const { t } = useTranslation('devices');
  return sentences([
    device.assignment.label ?? t('whose.nobody'),
    device.has_app && t('list.has_app'),
    device.label === null && device.mac_address,
    useSeen(asOf)(device),
  ]);
}

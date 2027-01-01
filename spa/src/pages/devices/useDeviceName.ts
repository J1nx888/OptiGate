import { useTranslation } from 'react-i18next';

import type { DeviceRow } from '@/api/endpoints/devices';

/** What to call a device: its name, else what it calls itself on the
 *  network, else who made it. */
export function useDeviceName() {
  const { t } = useTranslation('devices');
  return ({
    label,
    current_hostname: hostname,
    manufacturer: maker,
  }: Pick<DeviceRow, 'label' | 'current_hostname' | 'manufacturer'>) =>
    label ?? hostname ?? (maker ? t('unnamed_made_by', { maker }) : t('unnamed'));
}

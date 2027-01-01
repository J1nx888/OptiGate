import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router';

import { type DeviceRow, devicesApi } from '@/api/endpoints/devices';
import type { Deletion } from '@/hooks/useAskToDelete';
import { useActionMutation } from '@/hooks/useActionMutation';

import { DEVICE_INVALIDATE } from './shared';
import { useDeviceName } from './useDeviceName';

/** Deletes the device and goes back to the list. */
export function useDeleteDevice(device: DeviceRow): Deletion {
  const { t } = useTranslation('devices');
  const navigate = useNavigate();
  const name = useDeviceName()(device);
  const remove = useActionMutation({
    mutationFn: devicesApi.remove,
    invalidate: DEVICE_INVALIDATE,
    onSuccess: () => navigate('/devices'),
  });
  return {
    title: t('about.delete'),
    hint: t('about.delete_hint'),
    question: t('about.delete_confirm', { name }),
    busy: remove.isPending,
    onDelete: () => {
      remove.mutate(device.id);
    },
  };
}

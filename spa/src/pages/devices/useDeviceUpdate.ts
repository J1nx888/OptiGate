import { type DeviceDetail, devicesApi, type DeviceUpdate } from '@/api/endpoints/devices';
import { useActionMutation } from '@/hooks/useActionMutation';

import { DEVICE_INVALIDATE } from './shared';

/** Changes some of a device's settings; the others stay as they are. */
export function useDeviceUpdate({ device }: DeviceDetail) {
  const update = useActionMutation({
    mutationFn: devicesApi.update,
    invalidate: DEVICE_INVALIDATE,
  });
  return {
    busy: update.isPending,
    save: (change: Partial<DeviceUpdate>) => {
      update.mutate({ id: device.id, ...change });
    },
  };
}

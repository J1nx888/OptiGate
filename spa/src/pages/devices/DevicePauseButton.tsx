import { type DeviceRow, devicesApi } from '@/api/endpoints/devices';
import { useActionMutation } from '@/hooks/useActionMutation';
import { PauseResumeButton } from '@/pages/home/PauseResumeButton';

import { DEVICE_INVALIDATE } from './shared';
import type { DeviceException } from './status';

/** Pauses one device's internet until a parent resumes it. Not there when it
 *  would do nothing: the device isn't filtered (internal #77), has no internet yet,
 *  or is held by its child's pause or the whole house's. */
export function DevicePauseButton({
  device,
  name,
  exception,
  primary,
}: {
  device: Pick<DeviceRow, 'id' | 'has_app'>;
  name: string;
  exception: DeviceException | null;
  primary?: boolean;
}) {
  const pause = useActionMutation({ mutationFn: devicesApi.pause, invalidate: DEVICE_INVALIDATE });
  const resume = useActionMutation({
    mutationFn: devicesApi.resume,
    invalidate: DEVICE_INVALIDATE,
  });
  if (exception !== null && exception !== 'paused') return null;
  return (
    <PauseResumeButton
      name={name}
      paused={exception === 'paused'}
      busy={pause.isPending || resume.isPending}
      onPause={() => {
        pause.mutate(device.id);
      }}
      onResume={() => {
        resume.mutate(device.id);
      }}
      primary={primary}
      internetOnly={device.has_app}
    />
  );
}

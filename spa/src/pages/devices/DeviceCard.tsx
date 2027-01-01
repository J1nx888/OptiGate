import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import type { DeviceDetail, DeviceRow } from '@/api/endpoints/devices';
import { Hint } from '@/components/SectionCard';
import { RightNow } from '@/pages/home/RightNow';
import { withFrom } from '@/schedules/links';

import { DeviceFacts } from './DeviceFacts';
import { DevicePauseButton } from './DevicePauseButton';
import { deviceException } from './status';
import { TopCard } from './TopCard';
import { useDeleteDevice } from './useDeleteDevice';
import { useDeviceName } from './useDeviceName';

/** The top of a device's page. */
export function DeviceCard({ data, asOf }: { data: DeviceDetail; asOf: number }) {
  const { t } = useTranslation('devices');
  const { device, on_now: schedules } = data;
  const name = useDeviceName()(device);
  const exception = deviceException(device);
  const now = () => {
    if (exception === 'not_filtered' || exception === 'waiting') {
      return <Hint>{t(`now.${exception}`)}</Hint>;
    }
    return <RightNow child={{ pause: device.pause, schedules }} owner={device.assignment.label} />;
  };
  return (
    <TopCard
      name={name}
      exception={exception}
      needsOwner={device.needs_owner}
      deletion={useDeleteDevice(device)}
      facts={<DeviceFacts device={device} asOf={asOf} />}
      actions={
        <>
          <DevicePauseButton device={device} name={name} exception={exception} primary />
          <OpenOwner device={device} />
        </>
      }
    >
      {device.needs_owner && <Hint>{t('needs_owner.hint')}</Hint>}
      {now()}
    </TopCard>
  );
}

/** To the page of the child or group it belongs to. */
function OpenOwner({ device }: { device: DeviceRow }) {
  const { t } = useTranslation('devices');
  const { kind, id, label } = device.assignment;
  if (id === null || (kind !== 'user' && kind !== 'group')) return null;
  return (
    <Button
      size="small"
      variant="outlined"
      component={RouterLink}
      to={withFrom(`/${kind}s/${String(id)}`, `device:${String(device.id)}`)}
    >
      {t(`open_owner.${kind}`, { name: label ?? '' })}
    </Button>
  );
}

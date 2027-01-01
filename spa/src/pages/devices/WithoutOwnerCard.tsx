import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { type AssignmentOption, type DeviceRow, devicesApi } from '@/api/endpoints/devices';
import { AppLink } from '@/components/AppLink';
import { ListRow, ListRows } from '@/components/rows/ListRow';
import { SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';

import { AssignmentPicker } from './AssignmentPicker';
import { DevicePauseButton } from './DevicePauseButton';
import { DEVICE_INVALIDATE } from './shared';
import { deviceException } from './status';
import { useDeviceName } from './useDeviceName';

/** Devices that lost their child or group, until a parent says whose they are. */
export function WithoutOwnerCard({
  devices,
  options,
}: {
  devices: DeviceRow[];
  options: AssignmentOption[];
}) {
  const { t } = useTranslation('devices');
  const owners = options.filter((option) => option.kind !== 'ignored');
  return (
    <SectionCard title={t('needs_owner.title')} highlight>
      <ListRows label={t('needs_owner.title')}>
        {devices.map((device) => (
          <WithoutOwner key={device.id} device={device} owners={owners} />
        ))}
      </ListRows>
    </SectionCard>
  );
}

function WithoutOwner({ device, owners }: { device: DeviceRow; owners: AssignmentOption[] }) {
  const { t } = useTranslation('devices');
  const [whose, setWhose] = useState<string | null>(null);
  const name = useDeviceName()(device);
  const assign = useActionMutation({
    mutationFn: devicesApi.update,
    invalidate: DEVICE_INVALIDATE,
  });
  return (
    <ListRow
      hint={t(device.pause ? 'needs_owner.paused' : 'needs_owner.online')}
      actions={
        <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1 }}>
          <AssignmentPicker options={owners} value={whose} onChange={setWhose} />
          <Button
            variant="contained"
            size="small"
            aria-label={t('new.save_aria', { name })}
            disabled={whose === null || assign.isPending}
            sx={{ alignSelf: 'flex-start' }}
            onClick={() => {
              if (whose !== null) assign.mutate({ id: device.id, assignment: whose });
            }}
          >
            {t('new.save')}
          </Button>
          {device.pause && (
            <DevicePauseButton device={device} name={name} exception={deviceException(device)} />
          )}
        </Stack>
      }
    >
      <AppLink to={`/devices/${String(device.id)}`}>{name}</AppLink>
    </ListRow>
  );
}

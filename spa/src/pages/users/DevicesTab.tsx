import Button from '@mui/material/Button';
import Collapse from '@mui/material/Collapse';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import type { ChildDevice, UserDetail } from '@/api/endpoints/users';
import { AddToggle } from '@/components/AddToggle';
import { StatusChip } from '@/components/badges';
import { Hint, SectionCard } from '@/components/SectionCard';
import { ListRow, ListRows } from '@/components/rows/ListRow';
import { DevicePauseButton } from '@/pages/devices/DevicePauseButton';
import { NameWithChip } from '@/pages/devices/NameWithChip';
import { deviceException } from '@/pages/devices/status';

import { AddDevice } from './AddDevice';
import { useLastSeen } from './useLastSeen';

/** This child's devices, ignored ones included. */
export function DevicesTab({
  user,
  devices,
  asOf,
}: {
  user: UserDetail['user'];
  devices: ChildDevice[];
  asOf: number;
}) {
  const { t } = useTranslation('users');
  const [adding, setAdding] = useState(false);
  const name = user.display_name;
  return (
    <SectionCard title={t('devices.title', { name })}>
      {devices.length > 0 ? (
        <ListRows label={t('devices.title', { name })}>
          {devices.map((device) => (
            <DeviceRow key={device.id} device={device} userId={user.id} asOf={asOf} />
          ))}
        </ListRows>
      ) : (
        <Hint>{t('devices.empty')}</Hint>
      )}
      <div>
        <AddToggle
          label={t('devices.add')}
          adding={adding}
          variant="outlined"
          onChange={setAdding}
        />
      </div>
      <Collapse in={adding} unmountOnExit>
        <AddDevice
          user={user}
          theirs={devices.map((device) => device.id)}
          onAdded={() => {
            setAdding(false);
          }}
        />
      </Collapse>
    </SectionCard>
  );
}

function DeviceRow({
  device,
  userId,
  asOf,
}: {
  device: ChildDevice;
  userId: number;
  asOf: number;
}) {
  const { t } = useTranslation(['users', 'common']);
  const name = device.label ?? device.mac_address;
  const exception = deviceException({ ...device, effective_ignored: device.ignored });
  return (
    <ListRow
      hint={<DeviceFacts device={device} asOf={asOf} />}
      actions={
        <>
          <DevicePauseButton device={device} name={name} exception={exception} />
          <Button
            size="small"
            component={RouterLink}
            to={`/devices/${String(device.id)}?from=user:${String(userId)}`}
            aria-label={t('devices.open_aria', { name })}
          >
            {t('devices.open')}
          </Button>
        </>
      }
    >
      <NameWithChip exception={exception}>
        <span>{name}</span>
        {device.online && <StatusChip tone="allowed" label={t('child.online')} />}
      </NameWithChip>
    </ListRow>
  );
}

function DeviceFacts({ device, asOf }: { device: ChildDevice; asOf: number }) {
  const { t } = useTranslation('users');
  const lastSeen = useLastSeen(asOf);
  const { battery_percent: battery, last_seen_at: seenAt } = device;
  const app = battery === null ? t('devices.has_app') : t('devices.has_app_battery', { battery });
  const seen = seenAt ? lastSeen(seenAt) : t('devices.never_seen');
  return [device.has_app && app, !device.online && seen].filter(Boolean).join('. ');
}

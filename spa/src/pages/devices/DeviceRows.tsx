import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import type { DeviceRow } from '@/api/endpoints/devices';
import { ListRow, ListRows } from '@/components/rows/ListRow';

import { DeviceFacts } from './DeviceFacts';
import { DevicePauseButton } from './DevicePauseButton';
import { NameWithChip } from './NameWithChip';
import { deviceException } from './status';
import { useDeviceName } from './useDeviceName';

/** The devices that are ticked, and how one is ticked. */
export interface Ticks {
  ids: ReadonlySet<number>;
  onTick: (id: number, on: boolean) => void;
}

/** The household's devices, one line each. `ticks` while several are being
 *  selected. */
export function DeviceRows({
  devices,
  asOf,
  ticks,
}: {
  devices: DeviceRow[];
  asOf: number;
  ticks: Ticks | null;
}) {
  const { t } = useTranslation('devices');
  return (
    <ListRows label={t('list.aria')}>
      {devices.map((device) => (
        <Row key={device.id} device={device} asOf={asOf} ticks={ticks} />
      ))}
    </ListRows>
  );
}

function Row({ device, asOf, ticks }: { device: DeviceRow; asOf: number; ticks: Ticks | null }) {
  const { t } = useTranslation('devices');
  const name = useDeviceName()(device);
  const exception = deviceException(device);
  return (
    <ListRow
      hint={<DeviceFacts device={device} asOf={asOf} />}
      actions={
        <>
          <DevicePauseButton device={device} name={name} exception={exception} />
          <Button
            size="small"
            component={RouterLink}
            to={`/devices/${String(device.id)}`}
            aria-label={t('list.open_aria', { name })}
          >
            {t('list.open')}
          </Button>
        </>
      }
    >
      <NameWithChip exception={exception} needsOwner={device.needs_owner}>
        {ticks && (
          <Checkbox
            size="small"
            sx={{ p: 0.5 }}
            checked={ticks.ids.has(device.id)}
            slotProps={{ input: { 'aria-label': t('list.select_aria', { name }) } }}
            onChange={(e) => {
              ticks.onTick(device.id, e.target.checked);
            }}
          />
        )}
        <span>{name}</span>
      </NameWithChip>
    </ListRow>
  );
}

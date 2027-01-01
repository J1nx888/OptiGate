import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { Trans, useTranslation } from 'react-i18next';

import type { DeviceDetail } from '@/api/endpoints/devices';
import { AppLink } from '@/components/AppLink';
import { Hint } from '@/components/SectionCard';
import { useConfirm } from '@/hooks/useConfirm';
import { ChangeRow } from '@/components/rows/ChangeRow';

import { useDeviceName } from './useDeviceName';
import { useDeviceUpdate } from './useDeviceUpdate';

/** Whether OptiGate filters the device at all. */
export function FilteringRow({ data }: { data: DeviceDetail }) {
  const { t } = useTranslation('devices');
  const confirm = useConfirm();
  const { busy, save } = useDeviceUpdate(data);
  const { device } = data;
  const name = useDeviceName()(device);
  const group = { name: device.assignment.label ?? '' };
  const stop = async () => {
    const ok = await confirm({
      body: t('filtering.confirm', { name }),
      confirmLabel: t('whose.ignored'),
    });
    if (ok) save({ assignment: 'ignored' });
  };

  if (device.group_ignored) {
    return (
      <ChangeRow title={t('filtering.title')} state={t('filtering.off_by_group', group)}>
        <Hint>
          <Trans
            t={t}
            i18nKey="filtering.group_hint"
            values={group}
            components={{ a: <AppLink to={`/groups/${String(device.assignment.id)}`} /> }}
          />
        </Hint>
      </ChangeRow>
    );
  }
  return (
    <ChangeRow
      title={t('filtering.title')}
      state={t(device.ignored ? 'exception.not_filtered' : 'filtering.on')}
    >
      <Stack spacing={1} sx={{ alignItems: 'flex-start' }}>
        <Hint>{t(device.ignored ? 'filtering.again_hint' : 'filtering.stop_hint')}</Hint>
        {device.ignored ? (
          <Button
            variant="contained"
            size="small"
            disabled={busy}
            onClick={() => {
              save({ assignment: '' });
            }}
          >
            {t('filtering.again')}
          </Button>
        ) : (
          <Button
            variant="outlined"
            color="error"
            size="small"
            disabled={busy}
            onClick={() => void stop()}
          >
            {t('whose.ignored')}
          </Button>
        )}
      </Stack>
    </ChangeRow>
  );
}

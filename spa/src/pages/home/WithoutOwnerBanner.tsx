import Alert from '@mui/material/Alert';
import AlertTitle from '@mui/material/AlertTitle';
import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import type { DeviceRow } from '@/api/endpoints/devices';
import { useDeviceName } from '@/pages/devices/useDeviceName';

/** The devices that lost their child or group, and which of them are paused. */
export function WithoutOwnerBanner({ devices }: { devices: DeviceRow[] }) {
  const { t } = useTranslation('home');
  const nameOf = useDeviceName();
  if (devices.length === 0) return null;
  const names = devices.map((device) =>
    device.pause ? t('system.no_owner_paused', { name: nameOf(device) }) : nameOf(device),
  );
  return (
    <Alert
      severity="warning"
      action={
        <Button component={RouterLink} to="/devices" color="inherit" size="small">
          {t('system.no_owner_open')}
        </Button>
      }
    >
      <AlertTitle>{t('system.no_owner', { count: devices.length })}</AlertTitle>
      {names.join(', ')}
    </Alert>
  );
}

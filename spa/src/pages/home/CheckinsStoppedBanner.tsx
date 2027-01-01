import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import { useMetaQuery } from '@/api/endpoints/meta';
import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { phonePath } from '@/pages/devices/sections';

/** On Home while a managed phone's VPN is connected but it stopped
 *  checking in (controller/managed_checkins.py), one per phone, by name:
 *  the parents' push names none. From /meta, which refreshes every 30
 *  seconds. */
export function CheckinsStoppedBanner() {
  const { t } = useTranslation('nav');
  const zone = useHouseholdZone();
  const phones = useMetaQuery().data?.checkins_stopped ?? [];
  if (phones.length === 0) return null;
  return (
    <Stack spacing={1}>
      {phones.map((phone) => (
        <Alert
          key={phone.device_id}
          severity="warning"
          action={
            <Button
              component={RouterLink}
              to={phonePath(phone.device_id, 'connection')}
              color="inherit"
              size="small"
            >
              {t('checkins_stopped.open', { label: phone.label })}
            </Button>
          }
        >
          {t('checkins_stopped.text', {
            label: phone.label,
            time: formatTimestamp(phone.last_check_in, zone),
          })}
        </Alert>
      ))}
    </Stack>
  );
}

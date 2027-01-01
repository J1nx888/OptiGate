import Alert from '@mui/material/Alert';
import Stack from '@mui/material/Stack';
import { DateTime } from 'luxon';
import { useTranslation } from 'react-i18next';

import { AppLink } from '@/components/AppLink';
import { formatTimeIn } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

/** The person's phones where a parent turned bedtime and downtime off on
 *  the phone itself (internal #214): the schedules shown as on don't run there. */
export function PhonesScreenTimeOff({
  phones,
}: {
  phones: { device_id: number; label: string; until: string }[];
}) {
  const { t } = useTranslation('users');
  const zone = useHouseholdZone();
  if (phones.length === 0) return null;

  return (
    <Stack spacing={1} sx={{ mb: 2 }}>
      {phones.map((phone) => (
        <Alert
          key={phone.device_id}
          severity="info"
          action={
            <AppLink to={`/devices/${String(phone.device_id)}`}>
              {t('screen_time_off.open')}
            </AppLink>
          }
        >
          {t('screen_time_off.on', {
            device: phone.label,
            at: formatTimeIn(DateTime.fromISO(phone.until, { zone: 'utc' }).setZone(zone)),
          })}
        </Alert>
      ))}
    </Stack>
  );
}

import Typography from '@mui/material/Typography';
import { DateTime } from 'luxon';
import { useTranslation } from 'react-i18next';

import type { ChildNow } from '@/api/endpoints/home';
import { formatTimeIn } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

/** A child's phones that a schedule shown as on doesn't hold: a parent
 *  turned bedtime and downtime off on the phone itself. */
export function BedtimeOff({ phones }: { phones: ChildNow['phones_screen_time_off'] }) {
  const { t } = useTranslation('home');
  const zone = useHouseholdZone();
  return phones.map(({ device_id: id, label, until }) => (
    <Typography key={id} variant="body2">
      {t('children.bedtime_off', {
        device: label,
        at: formatTimeIn(DateTime.fromISO(until, { zone: 'utc' }).setZone(zone)),
      })}
    </Typography>
  ));
}

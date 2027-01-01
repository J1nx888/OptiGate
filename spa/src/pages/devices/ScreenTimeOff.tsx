import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import { DateTime } from 'luxon';
import { useTranslation } from 'react-i18next';

import { AWAY_INVALIDATE, awayApi } from '@/api/endpoints/awayFromHome';
import { formatTimeIn } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { useActionMutation } from '@/hooks/useActionMutation';

/** Bedtime and downtime turned off on the phone itself with the parent
 *  code (internal #214): its internet and apps run as if neither were on until
 *  then. A parent can turn them back on early. */
export function ScreenTimeOffNotice({
  deviceId,
  until,
}: {
  deviceId: number;
  until: string | null;
}) {
  const { t } = useTranslation('away');
  const zone = useHouseholdZone();
  const end = useActionMutation({
    mutationFn: awayApi.endScreenTimeOff,
    invalidate: AWAY_INVALIDATE,
  });
  if (until === null) return null;

  return (
    <Alert
      severity="info"
      action={
        <Button
          color="inherit"
          size="small"
          disabled={end.isPending}
          onClick={() => {
            end.mutate(deviceId);
          }}
        >
          {t('screen_time_off.end')}
        </Button>
      }
    >
      {t('screen_time_off.on', {
        at: formatTimeIn(DateTime.fromISO(until, { zone: 'utc' }).setZone(zone)),
      })}
    </Alert>
  );
}

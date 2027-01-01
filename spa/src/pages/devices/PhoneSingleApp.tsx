import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

import { AWAY_INVALIDATE, type ManagedSingleApp, awayApi } from '@/api/endpoints/awayFromHome';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';

/** Single-app mode that is on (internal #716): the phone's owner pinned it to one
 *  app before handing it to someone younger. Here a parent sees it and ends
 *  it; the phone does at its next check-in and locks its screen. Ending it
 *  only gives the phone back, so it works from away too. */
export function PhoneSingleAppAlert({
  deviceId,
  active,
}: {
  deviceId: number;
  active: NonNullable<ManagedSingleApp['active']>;
}) {
  const { t } = useTranslation('away');
  const end = useActionMutation({
    mutationFn: awayApi.endSingleApp,
    invalidate: AWAY_INVALIDATE,
  });

  return (
    <Alert
      severity="info"
      action={
        !active.end_requested && (
          <Button
            color="inherit"
            size="small"
            disabled={end.isPending}
            onClick={() => {
              end.mutate(deviceId);
            }}
          >
            {t('single_app.end')}
          </Button>
        )
      }
    >
      {t('single_app.on_since')} <Timestamp value={active.since} />
      {'. '}
      {t('single_app.only', { app: active.app })}
      {active.end_requested && ` ${t('single_app.end_waiting')}`}
    </Alert>
  );
}

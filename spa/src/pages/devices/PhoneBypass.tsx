import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import { AWAY_INVALIDATE, type ManagedBypass, awayApi } from '@/api/endpoints/awayFromHome';
import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';

/** The emergency bypass that is on: a parent turned OptiGate's filtering off
 *  on the phone itself while the box was down. Here a parent sees it and ends
 *  it early; the phone turns filtering back on at its next check-in. Ending it
 *  only adds protection, so it works from away too. */
export function PhoneBypassAlert({
  deviceId,
  active,
}: {
  deviceId: number;
  active: NonNullable<ManagedBypass['active']>;
}) {
  const { t } = useTranslation('away');
  const restore = useActionMutation({
    mutationFn: awayApi.restoreFiltering,
    invalidate: AWAY_INVALIDATE,
  });

  return (
    <Alert
      severity="error"
      action={
        !active.restore_requested && (
          <Button
            color="inherit"
            size="small"
            disabled={restore.isPending}
            onClick={() => {
              restore.mutate(deviceId);
            }}
          >
            {t('bypass.restore')}
          </Button>
        )
      }
    >
      {t('bypass.on_since')} <Timestamp value={active.since} />
      {', '}
      {active.until ? (
        <>
          {t('bypass.until')} <Timestamp value={active.until} />
        </>
      ) : (
        t('bypass.until_back')
      )}
      {'. '}
      {t(`bypass.code.${active.code}`)}
      {active.restore_requested && ` ${t('bypass.restore_waiting')}`}
    </Alert>
  );
}

/** How the emergency bypass works, and the last few that ended. */
export function PhoneBypassSection({ bypass }: { bypass: ManagedBypass }) {
  const { t } = useTranslation('away');
  if (bypass.active && bypass.recent.length === 0) return null;

  return (
    <Stack spacing={1}>
      <Typography variant="subtitle1" component="h3">
        {t('bypass.title')}
      </Typography>
      {!bypass.active && <Hint>{t('bypass.off')}</Hint>}
      {bypass.recent.length > 0 && (
        <>
          <Typography variant="body2" component="h4">
            {t('bypass.recent')}
          </Typography>
          <Box component="ul" sx={{ m: 0, pl: 3 }}>
            {bypass.recent.map((item) => (
              <Typography component="li" variant="body2" key={item.since}>
                <Timestamp value={item.since} /> {t('bypass.to')} <Timestamp value={item.ended} />
                {', '}
                {t(`bypass.code.${item.code}`)}
                {', '}
                {t(`bypass.ending.${item.ending}`)}
              </Typography>
            ))}
          </Box>
        </>
      )}
    </Stack>
  );
}

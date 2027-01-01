import Alert from '@mui/material/Alert';
import type { AlertColor } from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import CircularProgress from '@mui/material/CircularProgress';
import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';

import { AWAY_INVALIDATE, awayApi, type CheckInState } from '@/api/endpoints/awayFromHome';
import { useDeviceQuery } from '@/api/endpoints/devices';
import { useActionMutation } from '@/hooks/useActionMutation';

/** How often the page asks whether the phone has checked in. */
const CHECK_IN_POLL_MS = 3_000;

const SEVERITY: Record<CheckInState, AlertColor> = {
  waiting: 'info',
  answered: 'success',
  not_reporting: 'warning',
  unreachable: 'warning',
};

/** Check in now: asks the phone for a fresh report. The box says how it
 *  went; the page reads the device again until the box has an answer. */
export function PhoneCheckIn({
  deviceId,
  state,
}: {
  deviceId: number;
  state: CheckInState | null;
}) {
  const { t } = useTranslation('devices');
  const waiting = state === 'waiting';
  useDeviceQuery(deviceId, waiting && CHECK_IN_POLL_MS);
  const ask = useActionMutation({ mutationFn: awayApi.checkIn, invalidate: AWAY_INVALIDATE });

  return (
    <Stack spacing={1} sx={{ mt: 1.5 }}>
      <Box>
        <Button
          variant="outlined"
          disabled={waiting || ask.isPending}
          onClick={() => {
            ask.mutate(deviceId);
          }}
        >
          {t('phone.check_in.button')}
        </Button>
      </Box>
      {state && (
        <Alert
          severity={SEVERITY[state]}
          icon={waiting ? <CircularProgress size={20} aria-hidden /> : undefined}
        >
          {t(`phone.check_in.${state}`)}
        </Alert>
      )}
    </Stack>
  );
}

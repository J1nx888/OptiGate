import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

import { AWAY_INVALIDATE, awayApi } from '@/api/endpoints/awayFromHome';
import { AtHomeOnlyNote } from '@/components/AtHomeOnly';
import { StatusChip } from '@/components/badges';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

/** USB debugging on a managed phone for one hour (internal #549). Opening it is
 *  at home only; the phone locks it again on its own when the hour is up. */
export function PhoneDebuggingCard({
  deviceId,
  name,
  until,
  reported,
  remote,
}: {
  deviceId: number;
  name: string;
  /** The end of the open window, or null. */
  until: string | null;
  /** Whether the phone said debugging is open at its last check-in; null before it said. */
  reported: boolean | null;
  remote: boolean;
}) {
  const { t } = useTranslation('away');
  const confirm = useConfirm();
  const setDebugging = useActionMutation({
    mutationFn: awayApi.setDebugging,
    invalidate: AWAY_INVALIDATE,
  });
  const busy = setDebugging.isPending || remote;

  const turnOn = async () => {
    const ok = await confirm({
      title: t('debugging.on_confirm.title', { name }),
      body: t('debugging.on_confirm.body'),
      confirmLabel: t('debugging.turn_on'),
    });
    if (ok) setDebugging.mutate({ deviceId, on: true });
  };

  return (
    <SectionCard
      title={t('debugging.title')}
      actions={until && <StatusChip tone="pending" label={t('debugging.on_chip')} />}
    >
      <AtHomeOnlyNote />
      {until ? (
        <>
          <Alert severity="warning">
            {t('debugging.on_until')} <Timestamp value={until} />
          </Alert>
          {reported !== null && (
            <Hint>{t(reported ? 'debugging.phone_open' : 'debugging.phone_locked')}</Hint>
          )}
        </>
      ) : (
        <>
          <Hint>{t('debugging.off')}</Hint>
          {reported === true && <Alert severity="error">{t('debugging.still_open')}</Alert>}
        </>
      )}
      <Box>
        {until ? (
          <Button
            variant="outlined"
            color="error"
            disabled={busy}
            onClick={() => {
              setDebugging.mutate({ deviceId, on: false });
            }}
          >
            {t('debugging.turn_off')}
          </Button>
        ) : (
          <Button variant="outlined" disabled={busy} onClick={() => void turnOn()}>
            {t('debugging.turn_on')}
          </Button>
        )}
      </Box>
    </SectionCard>
  );
}

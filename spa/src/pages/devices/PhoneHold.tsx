import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';

import {
  AWAY_INVALIDATE,
  awayApi,
  type HoldLevel,
  type ManagedHold,
} from '@/api/endpoints/awayFromHome';
import { StatusChip } from '@/components/badges';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

/** Pause or lock a managed phone on demand (internal #449, #448): paused, only
 *  the apps bedtime leaves work; locked, only calls. It lasts until a
 *  parent ends it and works from away, like answering a request. */
export function PhoneHoldCard({
  deviceId,
  name,
  hold,
}: {
  deviceId: number;
  name: string;
  hold: ManagedHold | null;
}) {
  const { t } = useTranslation('away');
  const confirm = useConfirm();
  const setHold = useActionMutation({ mutationFn: awayApi.setHold, invalidate: AWAY_INVALIDATE });
  const level = hold?.level ?? null;

  const ask = async (next: HoldLevel) => {
    const ok = await confirm({
      title: t(`hold.${next}_confirm.title`, { name }),
      body: t(`hold.${next}_confirm.body`),
      confirmLabel: t(`hold.${next}`),
    });
    if (ok) setHold.mutate({ deviceId, hold: next });
  };
  const holdButton = (next: HoldLevel) => (
    <Button
      color={next === 'lock' ? 'error' : 'warning'}
      variant={level === null ? 'contained' : 'outlined'}
      disabled={setHold.isPending}
      onClick={() => void ask(next)}
    >
      {t(level === null ? `hold.${next}` : `hold.${next}_instead`)}
    </Button>
  );

  return (
    <SectionCard
      title={t('hold.title')}
      actions={
        level && (
          <StatusChip
            tone={level === 'lock' ? 'blocked' : 'pending'}
            label={t(`hold.${level}_chip`)}
          />
        )
      }
    >
      {hold ? (
        <Alert severity={hold.level === 'lock' ? 'error' : 'warning'}>
          {t(`hold.${hold.level}_on`, { name })} <Timestamp value={hold.since} />
        </Alert>
      ) : (
        <Hint>{t('hold.hint')}</Hint>
      )}
      <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1 }}>
        {level !== 'pause' && holdButton('pause')}
        {level !== 'lock' && holdButton('lock')}
        {level !== null && (
          <Button
            variant="contained"
            disabled={setHold.isPending}
            onClick={() => {
              setHold.mutate({ deviceId, hold: null });
            }}
          >
            {t(level === 'lock' ? 'hold.end_lock' : 'hold.end_pause')}
          </Button>
        )}
      </Stack>
    </SectionCard>
  );
}

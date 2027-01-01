import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

import { AWAY_INVALIDATE, awayApi } from '@/api/endpoints/awayFromHome';
import { useRemote } from '@/auth/useRemote';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

/** Takes the OptiGate app's control off a phone. It lifts every
 *  restriction, so only from the home network (internal #247). */
export function RemoveManagement({
  deviceId,
  requested,
}: {
  deviceId: number;
  /** Asked already; the phone hasn't done it yet. */
  requested: boolean;
}) {
  const { t } = useTranslation('away');
  const confirm = useConfirm();
  const remote = useRemote();
  const remove = useActionMutation({
    mutationFn: awayApi.removeManagement,
    invalidate: AWAY_INVALIDATE,
  });

  const ask = async () => {
    const ok = await confirm({
      title: t('managed.remove_confirm.title'),
      body: t('managed.remove_confirm.body'),
      points: [t('managed.remove_confirm.point_1'), t('managed.remove_confirm.point_2')],
      confirmLabel: t('managed.remove_confirm.confirm'),
    });
    if (ok) remove.mutate(deviceId);
  };

  return (
    <Box>
      <Button
        color="error"
        disabled={remove.isPending || remote || requested}
        onClick={() => void ask()}
      >
        {t('managed.remove')}
      </Button>
    </Box>
  );
}

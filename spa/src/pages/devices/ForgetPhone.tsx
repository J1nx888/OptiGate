import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

import { AWAY_INVALIDATE, awayApi } from '@/api/endpoints/awayFromHome';
import { useRemote } from '@/auth/useRemote';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

/** Drops a phone that can't answer any more, a lost or wiped one (internal #819).
 *  One still in use loses its internet, so only from the home network. */
export function ForgetPhone({ deviceId, name }: { deviceId: number; name: string }) {
  const { t } = useTranslation('away');
  const confirm = useConfirm();
  const remote = useRemote();
  const forget = useActionMutation({
    mutationFn: awayApi.forgetPhone,
    invalidate: AWAY_INVALIDATE,
  });

  const ask = async () => {
    const ok = await confirm({
      title: t('managed.forget_confirm.title', { name }),
      body: t('managed.forget_confirm.body'),
      points: [
        t('managed.forget_confirm.point_1'),
        t('managed.forget_confirm.point_2'),
        t('managed.forget_confirm.point_3'),
      ],
      confirmLabel: t('managed.forget_confirm.confirm'),
    });
    if (ok) forget.mutate(deviceId);
  };

  return (
    <Box>
      <Button color="error" disabled={forget.isPending || remote} onClick={() => void ask()}>
        {t('managed.forget')}
      </Button>
      <Hint>{t('managed.forget_hint')}</Hint>
    </Box>
  );
}

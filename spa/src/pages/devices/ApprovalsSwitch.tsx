import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

import { AWAY_INVALIDATE, awayApi } from '@/api/endpoints/awayFromHome';
import { useRemote } from '@/auth/useRemote';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

/** Install approvals for a person's managed phones, on or off; at home only. */
export function ApprovalsSwitch({
  deviceId,
  person,
  on,
}: {
  deviceId: number;
  person: string;
  on: boolean;
}) {
  const { t } = useTranslation('away');
  const confirm = useConfirm();
  const remote = useRemote();
  const turn = useActionMutation({
    mutationFn: awayApi.setApprovals,
    invalidate: AWAY_INVALIDATE,
  });
  const askOff = async () => {
    const ok = await confirm({
      title: t('apps.off_confirm.title', { name: person }),
      body: t('apps.off_confirm.body'),
      confirmLabel: t('apps.turn_off'),
    });
    if (ok) turn.mutate({ deviceId, on: false });
  };
  return (
    <>
      <Hint>{t(on ? 'apps.on' : 'apps.off', { name: person })}</Hint>
      <Box>
        <Button
          {...(on && { color: 'error' as const })}
          disabled={turn.isPending || remote}
          onClick={() => {
            if (on) void askOff();
            else turn.mutate({ deviceId, on: true });
          }}
        >
          {t(on ? 'apps.turn_off' : 'apps.turn_on')}
        </Button>
      </Box>
    </>
  );
}

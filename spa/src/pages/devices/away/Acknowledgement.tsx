import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

import { AWAY_INVALIDATE, awayApi, type ProtectedDevice } from '@/api/endpoints/awayFromHome';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';

/** Takes a Not seen device out of every page's banner until it connects again. */
export function Acknowledgement({ peer, name }: { peer: ProtectedDevice; name: string }) {
  const { t } = useTranslation('away');
  const acknowledge = useActionMutation({
    mutationFn: awayApi.acknowledge,
    invalidate: AWAY_INVALIDATE,
  });
  if (peer.status !== 'not_seen') return null;
  if (peer.acknowledged_at !== null) {
    return <Hint component="span">{t('devices.acknowledged')}</Hint>;
  }
  return (
    <Button
      size="small"
      aria-label={t('devices.acknowledge_for', { name })}
      disabled={acknowledge.isPending}
      onClick={() => {
        acknowledge.mutate(peer.device_id);
      }}
    >
      {t('devices.acknowledge')}
    </Button>
  );
}

import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import type { ManagedPhone, ProtectedDevice } from '@/api/endpoints/awayFromHome';
import { SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { PhoneCheckIn } from './PhoneCheckIn';
import { PeerStatusChip, PeerStatusHint, PeerWhere } from './away/PeerStatus';

/** How a managed phone is doing, at the top of its page; the full report is
 *  in Phone and connection. */
export function PhoneStatusCard({
  peer,
  on,
  managed,
}: {
  peer: ProtectedDevice;
  /** Protection away from home is on for the household. */
  on: boolean;
  managed: ManagedPhone;
}) {
  const { t } = useTranslation('devices');
  const heartbeat = managed.heartbeat;

  return (
    <SectionCard
      title={t('phone.status')}
      actions={<PeerStatusChip status={peer.status} on={on} />}
    >
      <PeerStatusHint status={peer.status} on={on} />
      <Stack spacing={0.5}>
        {on && (
          <>
            <Typography>{t(`phone.protection.${managed.protection ?? 'no_report'}`)}</Typography>
            <Typography>
              <PeerWhere peer={peer} />
            </Typography>
          </>
        )}
        {heartbeat && (
          <Typography>{t('phone.battery', { percent: heartbeat.battery_percent })}</Typography>
        )}
        <Typography>
          {t('phone.last_report')}{' '}
          <Timestamp value={managed.heartbeat_at} empty={t('detail.never')} />
        </Typography>
      </Stack>
      {on && <PhoneCheckIn deviceId={peer.device_id} state={managed.check_in ?? null} />}
    </SectionCard>
  );
}

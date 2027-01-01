import Alert from '@mui/material/Alert';
import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';

import type { ManagedPhone } from '@/api/endpoints/awayFromHome';
import { RefusedUpdate } from '@/components/RefusedUpdate';

import { PhoneBypassAlert } from './PhoneBypass';
import { PhoneSingleAppAlert } from './PhoneSingleApp';
import { ScreenTimeOffNotice } from './ScreenTimeOff';

/** What a parent must not miss about a managed phone, above everything
 *  else on its page; nothing while all is well. */
export function PhoneNotices({ deviceId, managed }: { deviceId: number; managed: ManagedPhone }) {
  const { t } = useTranslation('away');
  const { heartbeat, bypass, single_app: singleApp } = managed;
  const unprotected = managed.protection === 'off';

  return (
    <Stack spacing={1} sx={{ mb: 2, '&:empty': { display: 'none' } }}>
      {managed.protection_alert_open && (
        <Alert severity="error">{t('managed.protection_alert')}</Alert>
      )}
      {unprotected && !managed.protection_alert_open && (
        <Alert severity="error">{t('managed.protection_lost')}</Alert>
      )}
      {bypass?.active && <PhoneBypassAlert deviceId={deviceId} active={bypass.active} />}
      {singleApp?.active && <PhoneSingleAppAlert deviceId={deviceId} active={singleApp.active} />}
      {managed.removal_requested_at && (
        <Alert severity="info">{t('managed.removal_waiting')}</Alert>
      )}
      <ScreenTimeOffNotice deviceId={deviceId} until={managed.screen_time_off_until} />
      {heartbeat?.update_refused_version && heartbeat.update_refused_reason && (
        <RefusedUpdate
          name={t('managed.this_phone')}
          update={{
            version: heartbeat.update_refused_version,
            reason: heartbeat.update_refused_reason,
          }}
        />
      )}
    </Stack>
  );
}

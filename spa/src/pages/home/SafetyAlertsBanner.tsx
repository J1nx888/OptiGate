import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import { awayApi } from '@/api/endpoints/awayFromHome';
import { type SafetyAlert, useMetaQuery } from '@/api/endpoints/meta';
import { useActionMutation } from '@/hooks/useActionMutation';
import { phonePath } from '@/pages/devices/sections';

function AlertFor({ alert }: { alert: SafetyAlert }) {
  const { t } = useTranslation('nav');
  const acknowledge = useActionMutation({ mutationFn: awayApi.acknowledgeSafety });
  const partial = alert.state !== 'no_permission';
  return (
    <Alert
      severity={partial ? 'warning' : 'error'}
      action={
        <Stack direction="row" spacing={1}>
          <Button
            component={RouterLink}
            to={phonePath(alert.device_id, 'safety')}
            color="inherit"
            size="small"
          >
            {t('safety_alerts.open', { label: alert.label })}
          </Button>
          <Button
            color="inherit"
            size="small"
            aria-label={t('safety_alerts.acknowledge_for', { label: alert.label })}
            disabled={acknowledge.isPending}
            onClick={() => {
              acknowledge.mutate(alert.device_id);
            }}
          >
            {t('safety_alerts.acknowledge')}
          </Button>
        </Stack>
      }
    >
      {partial
        ? t('safety_alerts.degraded', { label: alert.label })
        : t('safety_alerts.no_permission', { label: alert.label })}
    </Alert>
  );
}

/** On Home while a phone's safety scanning is on but can't fully
 *  work (internal #534): all-files access switched off, or no access at all.
 *  Acknowledge hides it for a day. From /meta, which refreshes every 30
 *  seconds. */
export function SafetyAlertsBanner() {
  const alerts = useMetaQuery().data?.safety_alerts ?? [];
  if (alerts.length === 0) return null;
  return (
    <Stack spacing={1}>
      {alerts.map((alert) => (
        <AlertFor key={alert.device_id} alert={alert} />
      ))}
    </Stack>
  );
}

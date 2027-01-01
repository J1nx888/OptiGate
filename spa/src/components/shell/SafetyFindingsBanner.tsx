import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import { useMetaQuery } from '@/api/endpoints/meta';
import { alertsPath } from '@/pages/alerts/alertsPath';

/** On every page while a phone has new safety alerts nobody opened yet
 *  (internal #534 slice 2e, owner 2026-11-28): opening one, or marking it,
 *  clears it. Text only, like the alerts themselves. From
 *  /meta, which refreshes every 30 seconds. */
export function SafetyFindingsBanner() {
  const { t } = useTranslation('nav');
  const phones = useMetaQuery().data?.safety_findings ?? [];
  if (phones.length === 0) return null;
  return (
    <Stack spacing={1} sx={{ mb: 2 }}>
      {phones.map((phone) => (
        <Alert
          key={phone.device_id}
          severity="error"
          action={
            <Button
              component={RouterLink}
              to={alertsPath(phone.user_id)}
              color="inherit"
              size="small"
            >
              {t('safety_findings.open', { label: phone.label })}
            </Button>
          }
        >
          {t('safety_findings.text', { count: phone.new, label: phone.label })}
        </Alert>
      ))}
    </Stack>
  );
}

import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import { AWAY_PATH } from '@/api/endpoints/awayFromHome';
import { useMetaQuery } from '@/api/endpoints/meta';

/** On Home while a protected device is Not seen (internal #214), by name:
 *  the parents' ntfy alert names no device, so this is where they find out
 *  which. From /meta, which refreshes every 30 seconds. */
export function AwayNotSeenBanner() {
  const { t, i18n } = useTranslation('nav');
  const devices = useMetaQuery().data?.away_not_seen ?? [];
  if (devices.length === 0) return null;

  const names = new Intl.ListFormat(i18n.language, { style: 'long', type: 'conjunction' }).format(
    devices.map((device) => device.label),
  );

  return (
    <Alert
      severity="warning"

      action={
        <Button component={RouterLink} to={AWAY_PATH} color="inherit" size="small">
          {t('away_not_seen.open')}
        </Button>
      }
    >
      {t('away_not_seen.text', { count: devices.length, names })}
    </Alert>
  );
}

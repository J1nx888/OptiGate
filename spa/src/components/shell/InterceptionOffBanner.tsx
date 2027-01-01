import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import { useMetaQuery } from '@/api/endpoints/meta';
import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { healthPath, WHOLE_HOUSE } from '@/pages/system/sections';

/** On every page while interception is turned off from the dashboard
 *  (internal #142), so a forgotten off can't go unnoticed. From /meta, which
 *  refreshes every 30 seconds. */
export function InterceptionOffBanner() {
  const { t } = useTranslation('nav');
  const zone = useHouseholdZone();
  const off = useMetaQuery().data?.interception_off;
  if (!off) return null;
  return (
    <Alert
      severity="warning"
      sx={{ mb: 2 }}
      action={
        <Button component={RouterLink} to={healthPath(WHOLE_HOUSE)} color="inherit" size="small">
          {t('interception_off.open')}
        </Button>
      }
    >
      {off.until
        ? t('interception_off.until', { until: formatTimestamp(off.until, zone) })
        : t('interception_off.until_on')}
    </Alert>
  );
}

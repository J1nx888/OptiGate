import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import { useMetaQuery } from '@/api/endpoints/meta';
import { settingPath } from '@/pages/system/sections';

/** On Home while a newer OptiGate release is out (internal #749), until it's
 *  installed or the check is turned off. From /meta. */
export function UpdateAvailableBanner() {
  const { t } = useTranslation('nav');
  const version = useMetaQuery().data?.update_available;
  if (!version) return null;
  return (
    <Alert
      severity="info"

      action={
        <Button component={RouterLink} to={settingPath('updates')} color="inherit" size="small">
          {t('update_available.open')}
        </Button>
      }
    >
      {t('update_available.text', { version })}
    </Alert>
  );
}

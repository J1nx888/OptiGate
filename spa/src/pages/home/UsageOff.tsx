import Alert from '@mui/material/Alert';
import { useTranslation } from 'react-i18next';

import { AppLink } from '@/components/AppLink';
import { phonePath } from '@/pages/devices/sections';

/** A phone that may not count app time, which acts as if any limit is used
 *  up, and where to fix it. */
export function UsageOff({ phone }: { phone: { id: number; name: string } }) {
  const { t } = useTranslation('users');
  return (
    <Alert severity="warning">
      {t('apps.usage_off', { phone: phone.name })}{' '}
      <AppLink to={phonePath(phone.id, 'screen-time')}>{t('apps.usage_fix')}</AppLink>
    </Alert>
  );
}

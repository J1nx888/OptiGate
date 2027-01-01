import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import { useMetaQuery } from '@/api/endpoints/meta';
import { Hint, SectionCard } from '@/components/SectionCard';
import { alertsPath } from '@/pages/alerts/alertsPath';

import { ListRow, ListRows } from '@/components/rows/ListRow';

/** The safety alerts nobody opened yet, by phone. Never what they say:
 *  that is read on the Alerts page, where opening one is recorded. */
export function AlertsCard() {
  const { t } = useTranslation('home');
  const phones = useMetaQuery().data?.safety_findings ?? [];
  if (phones.length === 0) return null;
  const count = phones.reduce((sum, phone) => sum + phone.new, 0);
  return (
    <SectionCard title={t('alerts.title', { count })} highlight>
      <ListRows label={t('alerts.aria')}>
        {phones.map((phone) => (
          <ListRow
            key={phone.device_id}
            actions={
              <Button
                component={RouterLink}
                to={alertsPath(phone.user_id)}
                size="small"
                variant="contained"
                aria-label={t('alerts.review_aria', { label: phone.label })}
              >
                {t('alerts.review')}
              </Button>
            }
          >
            {t('alerts.on_phone', { count: phone.new, label: phone.label })}
          </ListRow>
        ))}
      </ListRows>
      <Hint>{t('alerts.recorded')}</Hint>
    </SectionCard>
  );
}

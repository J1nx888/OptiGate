import Card from '@mui/material/Card';
import CardContent from '@mui/material/CardContent';
import { useTranslation } from 'react-i18next';

import { useAwayQuery } from '@/api/endpoints/awayFromHome';
import { BackLink } from '@/components/BackLink';
import { AwayTab } from '@/pages/devices/away/AwayTab';
import { sentences } from '@/pages/devices/sentences';

import { IntegrationTitle } from '../layout/IntegrationTitle';

/** Protection away from home as an integration of its own (internal #771). Devices
 *  has the same parts as one of its tabs. */
export function AwayFromHomePage() {
  const { t } = useTranslation('integrations');
  const setup = useAwayQuery().data?.setup;
  const on = sentences([t('page.on'), t('away-from-home.page.summary')]);
  const state = setup?.enabled ? on : t('away-from-home.page.off');
  return (
    <>
      <BackLink listPath="/integrations" listLabel={t('page.all')} />
      <Card sx={{ mb: 2 }}>
        <CardContent sx={{ '&:last-child': { pb: 2 } }}>
          <IntegrationTitle name={t('away-from-home.title')} state={setup ? state : ''} />
        </CardContent>
      </Card>
      <AwayTab />
    </>
  );
}

import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import { type IntegrationSummary, useIntegrationsQuery } from '@/api/endpoints/integrations';
import { StatusChip } from '@/components/badges';
import { QueryState } from '@/components/QueryState';
import { SectionCard } from '@/components/SectionCard';
import { sentences } from '@/pages/devices/sentences';
import { ListRow, ListRows } from '@/components/rows/ListRow';

import { useNameList } from './layout/useNameList';
import { useIntegrationSummary } from './useIntegrationSummary';

/** Every integration: what it does, who it is on for and what waits. */
export function IntegrationsPage() {
  const { t } = useTranslation('integrations');
  const query = useIntegrationsQuery();
  return (
    <SectionCard title={t('overview.title')}>
      <QueryState query={query}>
        {(items) => (
          <ListRows label={t('overview.title')}>
            {items.map((item) => (
              <IntegrationRow key={item.key} integration={item} />
            ))}
          </ListRows>
        )}
      </QueryState>
    </SectionCard>
  );
}

function IntegrationRow({ integration }: { integration: IntegrationSummary }) {
  const { t } = useTranslation('integrations');
  const summary = useIntegrationSummary();
  const list = useNameList();
  const { key, name, enabled, people, waiting } = integration;
  return (
    <ListRow
      hint={sentences([summary(key), people.length > 0 && t('page.for', { names: list(people) })])}
      actions={
        <>
          {waiting > 0 && (
            <StatusChip tone="pending" label={t('overview.waiting', { count: waiting })} />
          )}
          <StatusChip
            tone={enabled ? 'allowed' : 'neutral'}
            label={t(enabled ? 'overview.on' : 'overview.off')}
          />
          <Button
            size="small"
            variant="outlined"
            component={RouterLink}
            to={`/integrations/${key}`}
            aria-label={t('overview.open_named', { name })}
          >
            {t('overview.open')}
          </Button>
        </>
      }
    >
      {name}
    </ListRow>
  );
}

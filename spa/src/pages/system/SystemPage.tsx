import Typography from '@mui/material/Typography';
import { visuallyHidden } from '@mui/utils';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { useMetaQuery } from '@/api/endpoints/meta';
import { PageTabs } from '@/components/PageTabs';
import { EventsTab } from '@/pages/events/EventsTab';
import { HealthTab } from '@/pages/health/HealthTab';
import { SettingsTab } from '@/pages/settings/SettingsTab';

import { SYSTEM_TABS, type SystemTab } from './sections';

const CONTENT: Record<SystemTab, ReactNode> = {
  health: <HealthTab />,
  settings: <SettingsTab />,
  events: <EventsTab />,
};

/** The box itself (internal #771): how it does, how it is set up, and what it
 *  noticed. */
export function SystemPage() {
  const { t } = useTranslation('nav');
  const meta = useMetaQuery().data;
  const toLookAt = meta ? meta.health_problems + meta.health_warnings : 0;
  return (
    <>
      {/* The top bar shows it. */}
      <Typography component="h1" sx={visuallyHidden}>
        {t('system')}
      </Typography>
      <PageTabs
        label={t('system')}
        tabs={SYSTEM_TABS.map((tab) => ({
          id: tab,
          label: t(tab),
          count: tab === 'health' ? toLookAt : undefined,
          content: CONTENT[tab],
        }))}
      />
    </>
  );
}

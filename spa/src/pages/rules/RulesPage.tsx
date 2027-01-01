import Typography from '@mui/material/Typography';
import { visuallyHidden } from '@mui/utils';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { PageTabs } from '@/components/PageTabs';
import { CategoriesTab } from '@/pages/categories/CategoriesTab';
import { SitesTab } from '@/pages/domains/SitesTab';
import { SchedulesTab } from '@/pages/schedules/SchedulesTab';
import { FiltersTab } from '@/pages/settings/FiltersTab';

import { CanTheyOpenIt } from './checker/CanTheyOpenIt';
import { RULES_SECTIONS, RULES_TABS, type RulesTab } from './sections';

const CONTENT: Record<RulesTab, ReactNode> = {
  schedules: <SchedulesTab />,
  categories: <CategoriesTab />,
  sites: <SitesTab />,
  filters: <FiltersTab />,
};

/** Everything that blocks or allows, in one place (internal #771). */
export function RulesPage() {
  const { t } = useTranslation('nav');
  return (
    <>
      {/* The top bar shows it. */}
      <Typography component="h1" sx={visuallyHidden}>
        {t('rules')}
      </Typography>
      <CanTheyOpenIt />
      <PageTabs
        label={t('rules')}
        tabs={RULES_TABS.map((tab) => ({
          id: tab,
          label: t(tab),
          anchors: [...RULES_SECTIONS[tab]],
          content: CONTENT[tab],
        }))}
      />
    </>
  );
}

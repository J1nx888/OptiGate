import { useTranslation } from 'react-i18next';

import { type SettingsView, useSettingsQuery } from '@/api/endpoints/settings';
import { CheckName } from '@/components/CheckName';
import { QueryState } from '@/components/QueryState';
import { Hint } from '@/components/SectionCard';
import { RuleFold } from '@/pages/rules/RuleFold';

import { BlockedSiteCard } from './BlockedSiteCard';
import { CustomRulesCard } from './CustomRulesCard';
import { FilterListsCard } from './FilterListsCard';
import { ProtectionsCard } from './ProtectionsCard';
import { ResolverCard } from './ResolverCard';
import { SafeSearchCard } from './SafeSearchCard';

const safeSearchKey = ({ filtering }: SettingsView) =>
  JSON.stringify([filtering.safesearch_enabled, filtering.safesearch_engines]);

/** The Rules page's Filters: what applies to the whole house, each part
 *  folded with how it stands. */
export function FiltersTab() {
  const { t } = useTranslation('settings');
  const query = useSettingsQuery();
  return (
    <>
      <Hint sx={{ mb: 2 }}>{t('pages.filtering')}</Hint>
      <QueryState query={query}>
        {(data) => (
          // A part starts again when its own values are saved, so it shows
          // what the server stored, and keeps what someone types in it until
          // then (internal #463).
          <>
            <SafeSearchCard key={safeSearchKey(data)} data={data} />
            <FilterListsCard />
            <CustomRulesCard />
            <BlockedSiteCard key={data.filtering.block_page_mode} data={data} />
            <ResolverCard key={JSON.stringify(data.resolver)} data={data} />
            <ProtectionsCard key={JSON.stringify(data.protections)} data={data} />
            <RuleFold
              section="check-a-name"
              title={t('check_name.title')}
              summary={t('check_name.state')}
            >
              <Hint>{t('check_name.summary')}</Hint>
              <CheckName start={null} />
            </RuleFold>
          </>
        )}
      </QueryState>
    </>
  );
}

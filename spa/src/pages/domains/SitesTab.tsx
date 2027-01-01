import Link from '@mui/material/Link';
import Stack from '@mui/material/Stack';
import { useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';

import {
  domainsApi,
  type DomainsResponse,
  type TargetFilter,
  useDomainsQuery,
} from '@/api/endpoints/domains';
import { AppLink } from '@/components/AppLink';
import { EntityPicker } from '@/components/EntityPicker';
import { PaginationBar } from '@/components/PaginationBar';
import { QueryState } from '@/components/QueryState';
import { SearchBox } from '@/components/SearchBox';
import { Hint } from '@/components/SectionCard';
import { useTargetOptions } from '@/components/useTargetOptions';
import type { SeveralActions } from '@/pages/rules/ChangeSeveral';
import { RuleList } from '@/pages/rules/RuleList';
import { RuleListCard } from '@/pages/rules/RuleListCard';

import { AddSiteForm } from './AddSiteForm';
import { ApprovePageCard } from './ApprovePageCard';
import { DOMAIN_INVALIDATE } from './shared';
import { ownerOf, useDomainFilter } from './useDomainFilter';
import { useSiteRow } from './useSiteRow';

/** The Rules page's Sites: every site with a rule of its own and every
 *  site that is always allowed, in one list. */
export function SitesTab() {
  const { t } = useTranslation('domains');
  const [changing, setChanging] = useState(false);
  const { params, target, setTarget } = useDomainFilter();
  const list = useDomainsQuery({
    target,
    q: params.q,
    page: params.page,
    per_page: params.perPage,
    rulesOnly: changing,
  });
  const filter = list.data?.filter ?? null;
  // The rows shown can still be the last person's: a new site is for the one
  // picked now.
  const owner = list.isPlaceholderData ? ownerOf(target) : filter;
  return (
    <>
      <QueryState query={list}>
        {(data) => (
          <RuleListCard
            title={t('list.title', { count: data.page.total })}
            addLabel={t('add.title')}
            addForm={(close) => <AddSiteForm owner={owner} onAdded={close} />}
          >
            {changing && <Hint>{t('list.changing_hint')}</Hint>}
            <SiteList
              // Keyed so the ticked rows go when the search, person or page changes.
              key={`${target}|${params.q}|${String(params.page)}|${String(params.perPage)}`}
              data={data}
              q={params.q}
              target={target}
              onSearch={(q) => {
                params.update({ q });
              }}
              onTarget={setTarget}
              changing={changing}
              onChanging={setChanging}
            />
            {data.page.total > Math.min(...data.page.per_page_options) && (
              <PaginationBar info={data.page} onChange={params.update} />
            )}
          </RuleListCard>
        )}
      </QueryState>
      {filter?.kind === 'user' && <ApprovePageCard userId={filter.id} userName={filter.label} />}
      {/* What DNS-pinned connections' blocking never refuses (internal #134). */}
      <Hint>
        {t('advanced.link')}{' '}
        <AppLink to="/domains/advanced">{t('advanced.expected_title')}</AppLink>
      </Hint>
    </>
  );
}

const SEVERAL: SeveralActions = {
  variant: 'allow',
  downloadHref: '/domains/export.csv',
  remove: domainsApi.bulkDelete,
  setAccess: domainsApi.bulkAccess,
  invalidate: DOMAIN_INVALIDATE,
};

function SiteList({
  data,
  q,
  target,
  onSearch,
  onTarget,
  changing,
  onChanging,
}: {
  data: DomainsResponse;
  q: string;
  target: string;
  onSearch: (q: string) => void;
  onTarget: (target: string) => void;
  changing: boolean;
  onChanging: (changing: boolean) => void;
}) {
  const { t } = useTranslation('domains');
  const siteRow = useSiteRow();
  // The rows from before "Change several" stay until the new ones arrive.
  const items = changing ? data.items.filter((row) => row.type === 'site') : data.items;
  return (
    <RuleList
      tableId="domainsTable"
      label={t('list.aria')}
      nameHeader={t('list.name')}
      rows={items.map(siteRow)}
      emptyText={q ? t('list.no_match', { q }) : t('list.empty')}
      find={
        <Stack spacing={1} sx={{ flex: 1, minWidth: { sm: 320 } }}>
          <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1 }}>
            {data.any_exist && (
              <SearchBox initial={q} placeholder={t('list.search')} onSearch={onSearch} />
            )}
            <PersonPicker target={target} onChange={onTarget} />
          </Stack>
          {data.filter && (
            <Showing
              filter={data.filter}
              onAll={() => {
                onTarget('');
              }}
            />
          )}
        </Stack>
      }
      canChange={data.any_rules}
      changing={changing}
      onChanging={onChanging}
      actions={SEVERAL}
    />
  );
}

/** Whose sites the list shows. */
function PersonPicker({
  target,
  onChange,
}: {
  target: string;
  onChange: (target: string) => void;
}) {
  const { t } = useTranslation('domains');
  const { options, loading } = useTargetOptions(t('filter.all'));
  return (
    <div style={{ width: 260 }}>
      <EntityPicker
        label={t('filter.label')}
        placeholder={t('filter.placeholder')}
        emptyText={t('filter.empty')}
        options={options}
        loading={loading}
        value={target}
        onChange={(next) => {
          onChange(next ?? '');
        }}
      />
    </div>
  );
}

function Showing({ filter, onAll }: { filter: TargetFilter; onAll: () => void }) {
  const { t } = useTranslation('domains');
  return (
    <Hint>
      <Trans
        t={t}
        i18nKey="filter.showing"
        values={{ name: filter.label }}
        components={{
          strong: <strong />,
          a: (
            <Link
              component="button"
              type="button"
              onClick={onAll}
              sx={{ verticalAlign: 'baseline' }}
            />
          ),
        }}
      />
    </Hint>
  );
}

import Button from '@mui/material/Button';
import Collapse from '@mui/material/Collapse';
import Link from '@mui/material/Link';
import Stack from '@mui/material/Stack';
import type { UseQueryResult } from '@tanstack/react-query';
import { useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import {
  type DomainRow,
  domainsApi,
  type DomainsResponse,
  type TargetFilter,
  useDomainsQuery,
} from '@/api/endpoints/domains';
import { useEntityLookups } from '@/api/endpoints/lookups';
import type { AccessSelection } from '@/api/types';
import { AccessSelector } from '@/components/AccessSelector';
import { EMPTY_ACCESS } from '@/components/accessSelection';
import { ModeChip } from '@/components/badges';
import { BulkToolbar } from '@/components/BulkToolbar';
import { type Column, DataTable } from '@/components/DataTable';
import { DownloadButton } from '@/components/DownloadButton';
import { EntityPicker, type PickerOption } from '@/components/EntityPicker';
import { PaginationBar } from '@/components/PaginationBar';
import { PatternText } from '@/components/PatternText';
import { QueryState } from '@/components/QueryState';
import { SearchBox } from '@/components/SearchBox';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import type { ListParams } from '@/hooks/useListParams';

import { AddDomainCard, ApprovePageCard } from './AddDomainCards';
import { AlwaysAllowCard } from './AlwaysAllowCard';
import { DOMAIN_INVALIDATE } from './shared';
import { useDomainFilter } from './useDomainFilter';

/** Curated per-site rules and Global Always Allow (legacy /domains,
 *  the internal planning notes). */
export function DomainsPage() {
  const { params, target, setTarget } = useDomainFilter();
  const list = useDomainsQuery({
    target,
    q: params.q,
    page: params.page,
    per_page: params.perPage,
  });
  const filter = list.data?.filter ?? null;
  return (
    <>
      <DomainFilterCard target={target} filter={filter} onChange={setTarget} />
      <QueryState query={list}>
        {(data) => (
          // Keyed so the checked rows and the access panel reset whenever
          // the filter, search or page changes.
          <DomainListCard
            key={`${target}|${params.q}|${String(params.page)}|${String(params.perPage)}`}
            data={data}
            query={list}
            params={params}
          />
        )}
      </QueryState>
      <AddDomainCard key={filter?.target ?? ''} filter={filter} />
      {filter?.kind === 'user' && <ApprovePageCard userId={filter.id} userName={filter.label} />}
      <AlwaysAllowCard />
    </>
  );
}

function DomainFilterCard({
  target,
  filter,
  onChange,
}: {
  target: string;
  filter: TargetFilter | null;
  onChange: (target: string) => void;
}) {
  const { t } = useTranslation('domains');
  const lookups = useEntityLookups();
  const kind = (k: 'user' | 'group' | 'device', label: string) =>
    t('filter.option', { label, kind: t(`filter.kinds.${k}`) });
  const options: PickerOption<string>[] = [
    { id: '', label: t('filter.all') },
    ...(lookups.data?.users ?? []).map((u) => ({
      id: `user:${String(u.id)}`,
      label: kind('user', u.label),
    })),
    ...(lookups.data?.groups ?? []).map((g) => ({
      id: `group:${String(g.id)}`,
      label: kind('group', g.label),
    })),
    ...(lookups.data?.devices ?? []).map((d) => ({
      id: `device:${String(d.id)}`,
      label: kind('device', d.label),
    })),
  ];
  return (
    <SectionCard title={t('filter.title')}>
      <div style={{ maxWidth: 360 }}>
        <EntityPicker
          label={t('filter.label')}
          placeholder={t('filter.placeholder')}
          emptyText={t('filter.empty')}
          options={options}
          loading={lookups.isPending}
          value={target}
          onChange={(next) => {
            onChange(next ?? '');
          }}
        />
      </div>
      {filter && (
        <Hint>
          <Trans
            t={t}
            i18nKey={`filter.showing_${filter.kind}`}
            values={{ name: filter.label }}
            components={{
              strong: <strong />,
              a: (
                <Link
                  component="button"
                  type="button"
                  onClick={() => {
                    onChange('');
                  }}
                  sx={{ verticalAlign: 'baseline' }}
                />
              ),
            }}
          />
        </Hint>
      )}
    </SectionCard>
  );
}

function DomainListCard({
  data,
  query,
  params,
}: {
  data: DomainsResponse;
  query: UseQueryResult<DomainsResponse>;
  params: ListParams;
}) {
  const { t } = useTranslation(['domains', 'common']);
  const confirm = useConfirm();
  const [selected, setSelected] = useState<Set<number | string>>(new Set());
  const [panelOpen, setPanelOpen] = useState(false);
  const [bulkAccess, setBulkAccess] = useState<AccessSelection>(EMPTY_ACCESS);
  const ids = [...selected].map(Number);
  const clear = () => {
    setSelected(new Set());
  };
  const removeOne = useActionMutation({
    mutationFn: domainsApi.remove,
    invalidate: DOMAIN_INVALIDATE,
  });
  const bulkDelete = useActionMutation({
    mutationFn: domainsApi.bulkDelete,
    invalidate: DOMAIN_INVALIDATE,
    onSuccess: clear,
  });
  const applyAccess = useActionMutation({
    mutationFn: domainsApi.bulkAccess,
    invalidate: DOMAIN_INVALIDATE,
    onSuccess: clear,
  });
  // The panel closes on its own once nothing is checked (classic behavior).
  const showPanel = panelOpen && ids.length > 0;

  const columns: Column<DomainRow>[] = [
    {
      id: 'pattern',
      header: t('list.columns.pattern'),
      cell: (d) => <PatternText display={d.pattern_display} isRegex={d.is_regex} />,
      sortKind: 'text',
      sortValue: (d) => d.pattern_display,
    },
    {
      id: 'mode',
      header: t('list.columns.mode'),
      cell: (d) => <ModeChip mode={d.mode} />,
      sortKind: 'text',
      sortValue: (d) => d.mode,
    },
    {
      id: 'access',
      header: t('list.columns.access'),
      cell: (d) => (d.is_global ? t('list.everyone') : t('list.scoped')),
      sortKind: 'text',
      sortValue: (d) => (d.is_global ? 0 : 1),
    },
    {
      id: 'note',
      header: t('list.columns.note'),
      cell: (d) => d.note ?? '',
      sortKind: 'text',
      sortValue: (d) => d.note,
    },
    {
      id: 'actions',
      header: '',
      cell: (d) => (
        <Stack direction="row" spacing={1}>
          <Button size="small" component={RouterLink} to={`/domains/${String(d.id)}`}>
            {t('common:actions.manage')}
          </Button>
          <Button
            size="small"
            color="error"
            onClick={async () => {
              const ok = await confirm({
                body: t('list.confirm_delete'),
                confirmLabel: t('common:actions.delete'),
              });
              if (ok) removeOne.mutate(d.id);
            }}
          >
            {t('common:actions.delete')}
          </Button>
        </Stack>
      ),
    },
  ];

  return (
    <SectionCard title={t('list.title', { count: data.page.total })}>
      <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap', alignItems: 'center' }}>
        <ModeChip mode="splice" />
        <Hint component="span">{t('list.legend_splice')}</Hint>
        <ModeChip mode="bump" />
        <Hint component="span">{t('list.legend_bump')}</Hint>
        <ModeChip mode="trusted" />
        <Hint component="span">{t('list.legend_trusted')}</Hint>
      </Stack>
      {data.items.length > 0 && (
        <>
          <BulkToolbar
            leading={<DownloadButton href="/domains/export.csv" label={t('list.download')} />}
            countText={
              ids.length ? t('list.selected', { count: ids.length }) : t('list.selection_hint')
            }
          >
            <Button
              size="small"
              color="error"
              disabled={!ids.length || bulkDelete.isPending}
              onClick={async () => {
                const ok = await confirm({
                  body: t('list.confirm_bulk_delete'),
                  confirmLabel: t('common:actions.delete'),
                });
                if (ok) bulkDelete.mutate(ids);
              }}
            >
              {t('common:actions.delete')}
            </Button>
            <Button
              size="small"
              disabled={!ids.length}
              aria-expanded={showPanel}
              onClick={() => {
                setPanelOpen(!showPanel);
              }}
            >
              {t('list.manage_access')}
            </Button>
          </BulkToolbar>
          <Collapse in={showPanel} unmountOnExit>
            <Stack spacing={1.5} sx={{ mb: 1 }}>
              <Hint>{t('list.bulk_access_hint')}</Hint>
              <AccessSelector variant="allow" value={bulkAccess} onChange={setBulkAccess} />
              <div>
                <Button
                  variant="contained"
                  size="small"
                  disabled={applyAccess.isPending}
                  onClick={() => {
                    applyAccess.mutate({ ids, access: bulkAccess });
                  }}
                >
                  {t('list.bulk_access_apply')}
                </Button>
              </div>
            </Stack>
          </Collapse>
        </>
      )}
      {data.any_domains_exist && (
        <>
          <SearchBox
            initial={params.q}
            placeholder={t('list.search')}
            onSearch={(q) => {
              params.update({ q });
            }}
          />
          {params.q && <Hint>{t('list.search_hint', { q: params.q })}</Hint>}
          {/* Like the classic page: no paging controls while the list fits
              the smallest page size. */}
          {data.page.total > Math.min(...data.page.per_page_options) && (
            <PaginationBar info={data.page} params={params} />
          )}
        </>
      )}
      <DataTable
        tableId="domainsTable"
        ariaLabel={t('list.aria')}
        columns={columns}
        rows={data.items}
        getRowId={(d) => d.id}
        selectable
        selected={selected}
        onSelectedChange={setSelected}
        emptyText={params.q ? t('list.no_match', { q: params.q }) : t('list.empty')}
      />
      {data.page.total_pages > 1 && <PaginationBar info={data.page} params={params} />}
      {query.isFetching && <Hint>{t('common:status.loading')}</Hint>}
    </SectionCard>
  );
}

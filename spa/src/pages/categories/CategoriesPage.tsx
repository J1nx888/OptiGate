import Button from '@mui/material/Button';
import CircularProgress from '@mui/material/CircularProgress';
import Collapse from '@mui/material/Collapse';
import Link from '@mui/material/Link';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import {
  categoriesApi,
  type CategoriesResponse,
  type CategoryRow,
  useCategoriesQuery,
  useCategoryLookupQuery,
} from '@/api/endpoints/categories';
import type { AccessSelection } from '@/api/types';
import { AccessSelector } from '@/components/AccessSelector';
import { EMPTY_ACCESS } from '@/components/accessSelection';
import { AppLink } from '@/components/AppLink';
import { StatusChip } from '@/components/badges';
import { BulkToolbar } from '@/components/BulkToolbar';
import { BusyButton } from '@/components/BusyButton';
import { type Column, DataTable } from '@/components/DataTable';
import { DownloadButton } from '@/components/DownloadButton';
import { EntityPicker } from '@/components/EntityPicker';
import { RhfTextField } from '@/components/form/RhfTextField';
import { PatternText } from '@/components/PatternText';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { useListParams } from '@/hooks/useListParams';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

import { CATEGORY_INVALIDATE, RICH } from './shared';

/** Block lists and who they block (legacy /categories, the internal planning notes). */
export function CategoriesPage() {
  const list = useCategoriesQuery();
  return (
    <QueryState query={list}>
      {(data) => (
        <>
          <CategoryListCard data={data} />
          <AddCategoryCard data={data} />
          <LookupCard />
          {data.items.some((c) => c.subscription_url) && <RefreshCard />}
        </>
      )}
    </QueryState>
  );
}

function CategoryListCard({ data }: { data: CategoriesResponse }) {
  const { t } = useTranslation(['categories', 'common']);
  const confirm = useConfirm();
  const [selected, setSelected] = useState<Set<number | string>>(new Set());
  const [panelOpen, setPanelOpen] = useState(false);
  const [bulkAccess, setBulkAccess] = useState<AccessSelection>(EMPTY_ACCESS);
  const [nameFilter, setNameFilter] = useState('');
  const ids = [...selected].map(Number);
  const clear = () => {
    setSelected(new Set());
  };
  const removeOne = useActionMutation({
    mutationFn: categoriesApi.remove,
    invalidate: CATEGORY_INVALIDATE,
  });
  const bulkDelete = useActionMutation({
    mutationFn: categoriesApi.bulkDelete,
    invalidate: CATEGORY_INVALIDATE,
    onSuccess: clear,
  });
  const bulkSync = useActionMutation({
    mutationFn: categoriesApi.bulkSync,
    invalidate: CATEGORY_INVALIDATE,
  });
  const applyAccess = useActionMutation({
    mutationFn: categoriesApi.bulkAccess,
    invalidate: CATEGORY_INVALIDATE,
    onSuccess: clear,
  });
  // The panel closes on its own once nothing is checked (classic behavior).
  const showPanel = panelOpen && ids.length > 0;
  const max = data.max_scoped;

  const columns: Column<CategoryRow>[] = [
    {
      id: 'name',
      header: t('list.columns.name'),
      cell: (c) => c.name,
      sortKind: 'text',
      sortValue: (c) => c.name,
      filterValue: (c) => c.name,
    },
    {
      id: 'domains',
      header: t('list.columns.domains'),
      cell: (c) => (
        <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
          <span>{c.domain_count}</span>
          {c.domain_count > max && (
            <StatusChip
              tone="blocked"
              label={t('list.everyone_only')}
              title={t('list.everyone_only_title', { max })}
            />
          )}
        </Stack>
      ),
      sortKind: 'num',
      sortValue: (c) => c.domain_count,
    },
    {
      id: 'blocked_for',
      header: t('list.columns.blocked_for'),
      cell: (c) => (c.is_global ? t('list.everyone') : t('list.scoped')),
      sortKind: 'text',
      sortValue: (c) => (c.is_global ? 0 : 1),
    },
    {
      id: 'last_synced',
      header: t('list.columns.last_synced'),
      cell: (c) => (
        <Timestamp
          value={c.last_synced_at}
          empty={c.subscription_url ? t('common:status.never') : t('list.manual_only')}
        />
      ),
      sortKind: 'date',
      sortValue: (c) => c.last_synced_at,
    },
    {
      id: 'actions',
      header: '',
      cell: (c) => (
        <Stack direction="row" spacing={1}>
          <Button size="small" component={RouterLink} to={`/categories/${String(c.id)}`}>
            {t('common:actions.manage')}
          </Button>
          <BusyButton
            size="small"
            color="error"
            busy={removeOne.isPending && removeOne.variables === c.id}
            busyLabel={t('list.deleting')}
            onClick={async () => {
              const ok = await confirm({
                body: t('list.confirm_delete'),
                confirmLabel: t('common:actions.delete'),
              });
              if (ok) removeOne.mutate(c.id);
            }}
          >
            {t('common:actions.delete')}
          </BusyButton>
        </Stack>
      ),
    },
  ];

  return (
    <SectionCard title={t('list.title', { count: data.items.length })}>
      <Hint>
        <Trans t={t} i18nKey="list.hint" components={{ a: <AppLink to="/domains" /> }} />
      </Hint>
      {data.items.length > 0 && (
        <>
          <BulkToolbar
            leading={<DownloadButton href="/categories/export.csv" label={t('list.download')} />}
            countText={
              ids.length ? t('list.selected', { count: ids.length }) : t('list.selection_hint')
            }
          >
            <Button
              size="small"
              disabled={!ids.length || bulkSync.isPending}
              startIcon={bulkSync.isPending ? <CircularProgress size={14} /> : undefined}
              onClick={() => {
                bulkSync.mutate(ids);
              }}
            >
              {bulkSync.isPending ? t('list.syncing') : t('list.sync')}
            </Button>
            <BusyButton
              size="small"
              color="error"
              disabled={!ids.length}
              busy={bulkDelete.isPending}
              busyLabel={t('list.deleting')}
              onClick={async () => {
                const ok = await confirm({
                  body: t('list.confirm_bulk_delete'),
                  confirmLabel: t('common:actions.delete'),
                });
                if (ok) bulkDelete.mutate(ids);
              }}
            >
              {t('common:actions.delete')}
            </BusyButton>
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
              <Hint>{t('list.bulk_access_hint', { max })}</Hint>
              <AccessSelector variant="block" value={bulkAccess} onChange={setBulkAccess} />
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
          <TextField
            type="search"
            size="small"
            value={nameFilter}
            onChange={(e) => {
              setNameFilter(e.target.value);
            }}
            placeholder={t('list.filter')}
            slotProps={{ htmlInput: { 'aria-label': t('list.filter') } }}
            sx={{ maxWidth: 280 }}
          />
          <Hint>
            <Trans t={t} i18nKey="list.filter_hint" components={RICH} />
          </Hint>
        </>
      )}
      <DataTable
        tableId="categoriesTable"
        ariaLabel={t('list.aria')}
        columns={columns}
        rows={data.items}
        getRowId={(c) => c.id}
        selectable
        selected={selected}
        onSelectedChange={setSelected}
        filterText={nameFilter}
        emptyText={t('list.empty')}
      />
    </SectionCard>
  );
}

interface NewCategory {
  name: string;
  subscription_url: string;
}

function AddCategoryCard({ data }: { data: CategoriesResponse }) {
  const { t } = useTranslation('categories');
  const [catalogSlug, setCatalogSlug] = useState<string | null>(null);
  const defaults: NewCategory = { name: '', subscription_url: '' };
  const form = useForm<NewCategory>({ defaultValues: defaults });
  const fieldErrors = useServerFieldErrors(form.setError, ['name', 'subscription_url']);
  const create = useActionMutation({
    mutationFn: categoriesApi.create,
    invalidate: CATEGORY_INVALIDATE,
    onSuccess: () => {
      form.reset(defaults);
      setCatalogSlug(null);
    },
    onError: fieldErrors,
  });
  const bySlug = new Map(data.catalog.map((c) => [c.slug, c]));
  return (
    <SectionCard title={t('add.title')}>
      {data.catalog.length > 0 && (
        <>
          <div style={{ maxWidth: 360 }}>
            <EntityPicker<string>
              label={t('add.catalog')}
              placeholder={t('add.catalog_placeholder')}
              emptyText={t('add.catalog_empty')}
              options={data.catalog.map((c) => ({ id: c.slug, label: c.label }))}
              value={catalogSlug}
              onChange={(slug) => {
                setCatalogSlug(slug);
                const item = slug === null ? undefined : bySlug.get(slug);
                if (item) {
                  form.setValue('name', item.label, { shouldDirty: true });
                  form.setValue('subscription_url', item.url, { shouldDirty: true });
                }
              }}
            />
          </div>
          <Hint>
            <Trans
              t={t}
              i18nKey="add.catalog_hint"
              components={{
                a: (
                  <Link
                    href="https://github.com/v2fly/domain-list-community"
                    target="_blank"
                    rel="noopener noreferrer"
                  />
                ),
              }}
            />{' '}
            {!data.show_region_specific && (
              <>
                <Trans
                  t={t}
                  i18nKey="add.catalog_region_hint"
                  components={{ a: <AppLink to="/settings" /> }}
                />{' '}
              </>
            )}
            {t('add.catalog_after_hint')}
          </Hint>
        </>
      )}
      <Stack
        component="form"
        direction={{ xs: 'column', md: 'row' }}
        spacing={1}
        noValidate
        aria-label={t('add.title')}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            create.mutate(v);
          })(e)
        }
      >
        <RhfTextField
          control={form.control}
          name="name"
          size="small"
          label={t('add.name')}
          placeholder={t('add.name_placeholder')}
          rules={{ required: t('required') }}
        />
        <RhfTextField
          control={form.control}
          name="subscription_url"
          size="small"
          label={t('add.url')}
          placeholder={t('add.url_placeholder')}
          sx={{ flex: 1, minWidth: { md: 320 } }}
        />
        <BusyButton
          type="submit"
          variant="contained"
          busy={create.isPending}
          busyLabel={t('add.adding')}
        >
          {t('add.submit')}
        </BusyButton>
      </Stack>
      {create.isPending && create.variables.subscription_url.trim() && (
        <Hint role="status">{t('add.downloading')}</Hint>
      )}
      <Hint>{t('add.size_hint', { max: data.max_scoped })}</Hint>
      <Hint>
        <Trans t={t} i18nKey="add.format_hint" components={RICH} />
      </Hint>
    </SectionCard>
  );
}

/** The cross-category lookup, bound to ?domain= so a result can be
 *  bookmarked (as on the classic page). */
function LookupCard() {
  const { t } = useTranslation('categories');
  const params = useListParams();
  const domain = (params.get('domain') ?? '').trim();
  const [value, setValue] = useState(domain);
  const lookup = useCategoryLookupQuery(domain);
  const searching = lookup.isFetching;
  return (
    <SectionCard title={t('lookup.title')}>
      <Hint>
        <Trans t={t} i18nKey="lookup.hint" components={RICH} />
      </Hint>
      <Stack
        component="form"
        direction="row"
        spacing={1}
        role="search"
        aria-label={t('lookup.title')}
        onSubmit={(e) => {
          e.preventDefault();
          params.update({ domain: value.trim() });
        }}
      >
        <TextField
          size="small"
          value={value}
          onChange={(e) => {
            setValue(e.target.value);
          }}
          label={t('lookup.label')}
          placeholder={t('lookup.placeholder')}
          sx={{ minWidth: 260 }}
        />
        <Button type="submit" variant="contained" disabled={searching}>
          {searching ? t('lookup.searching') : t('lookup.submit')}
        </Button>
      </Stack>
      {domain && lookup.data && (
        <LookupResults domain={lookup.data.domain} results={lookup.data.results} />
      )}
    </SectionCard>
  );
}

function LookupResults({
  domain,
  results,
}: {
  domain: string;
  results: NonNullable<ReturnType<typeof useCategoryLookupQuery>['data']>['results'];
}) {
  const { t } = useTranslation('categories');
  if (!results.length) {
    return (
      <Hint>
        <Trans t={t} i18nKey="lookup.none" values={{ domain }} components={RICH} />
      </Hint>
    );
  }
  return (
    <ul aria-label={t('lookup.results_aria', { domain })} style={{ margin: 0, paddingLeft: 20 }}>
      {results.map((m) => (
        <li key={`${String(m.category.id)}:${m.pattern}`}>
          <Link component={RouterLink} to={`/categories/${String(m.category.id)}`}>
            {m.category.name}
          </Link>{' '}
          -- {t('lookup.matched_via')}{' '}
          <PatternText display={m.pattern_display} isRegex={m.is_regex} />
          {m.overridden && (
            <>
              {' '}
              <StatusChip
                tone="neutral"
                label={t('lookup.overridden')}
                title={t('lookup.overridden_title')}
              />
            </>
          )}
        </li>
      ))}
    </ul>
  );
}

function RefreshCard() {
  const { t } = useTranslation('categories');
  const syncAll = useActionMutation({
    mutationFn: categoriesApi.syncAll,
    invalidate: CATEGORY_INVALIDATE,
  });
  return (
    <SectionCard title={t('refresh.title')}>
      <Hint>{t('refresh.hint')}</Hint>
      <div>
        <Button
          variant="contained"
          disabled={syncAll.isPending}
          startIcon={syncAll.isPending ? <CircularProgress size={14} /> : undefined}
          onClick={() => {
            syncAll.mutate();
          }}
        >
          {t('refresh.submit')}
        </Button>
      </div>
    </SectionCard>
  );
}

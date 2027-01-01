import Button from '@mui/material/Button';
import CircularProgress from '@mui/material/CircularProgress';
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
  useCategoriesQuery,
  useCategoryLookupQuery,
} from '@/api/endpoints/categories';
import { AppLink } from '@/components/AppLink';
import { StatusChip } from '@/components/badges';
import { BusyButton } from '@/components/BusyButton';
import { EntityPicker } from '@/components/EntityPicker';
import { RhfTextField } from '@/components/form/RhfTextField';
import { PatternText } from '@/components/PatternText';
import { QueryState } from '@/components/QueryState';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useListParams } from '@/hooks/useListParams';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';
import { useStateWhile } from '@/hooks/useStateWhile';
import type { SeveralActions } from '@/pages/rules/ChangeSeveral';
import { FindBox } from '@/pages/rules/FindBox';
import { RuleFold } from '@/pages/rules/RuleFold';
import { RuleList } from '@/pages/rules/RuleList';
import { RuleListCard } from '@/pages/rules/RuleListCard';
import { rulesSectionPath } from '@/pages/rules/sections';

import { CatalogCard } from './CatalogCard';
import { ServicesCard } from './ServicesCard';
import { CATEGORY_INVALIDATE, RICH } from './shared';
import { useBlockedWords } from './useBlockedWords';

/** The Rules page's Categories: the block lists and who they block, then
 *  the services and what keeps the lists up to date, folded. */
export function CategoriesTab() {
  const list = useCategoriesQuery();
  return (
    <QueryState query={list}>
      {(data) => {
        const subscribed = data.items.filter((c) => c.subscription_url).length;
        return (
          <>
            <CategoryListCard data={data} />
            <ServicesCard />
            <LookupCard />
            {subscribed > 0 && <RefreshCard subscribed={subscribed} />}
            <CatalogCard />
          </>
        );
      }}
    </QueryState>
  );
}

function CategoryListCard({ data }: { data: CategoriesResponse }) {
  const { t } = useTranslation('categories');
  const words = useBlockedWords();
  const [changing, setChanging] = useState(false);
  const [find, setFind] = useState('');
  const any = data.items.length > 0;
  const sync = useActionMutation({
    mutationFn: categoriesApi.bulkSync,
    invalidate: CATEGORY_INVALIDATE,
  });
  const actions: SeveralActions = {
    variant: 'block',
    downloadHref: '/categories/export.csv',
    remove: categoriesApi.bulkDelete,
    setAccess: categoriesApi.bulkAccess,
    invalidate: CATEGORY_INVALIDATE,
    extra: (ids) => (
      <BusyButton
        size="small"
        disabled={!ids.length}
        busy={sync.isPending}
        busyLabel={t('list.syncing')}
        onClick={() => {
          sync.mutate(ids);
        }}
      >
        {t('list.sync')}
      </BusyButton>
    ),
  };
  return (
    <RuleListCard
      title={t('list.title', { count: data.items.length })}
      addLabel={t('add.title')}
      addForm={(close) => <AddCategoryForm data={data} onAdded={close} />}
    >
      <RuleList
        tableId="categoriesTable"
        label={t('list.aria')}
        nameHeader={t('list.name')}
        rows={data.items.map((c) => ({
          id: c.id,
          name: c.name,
          title: c.name,
          ...words(c),
          to: `/categories/${String(c.id)}`,
        }))}
        emptyText={t('list.empty')}
        filterText={find}
        find={any && <FindBox label={t('list.filter')} value={find} onChange={setFind} />}
        canChange={any}
        changing={changing}
        onChanging={setChanging}
        actions={actions}
      />
    </RuleListCard>
  );
}

interface NewCategory {
  name: string;
  subscription_url: string;
}

function AddCategoryForm({ data, onAdded }: { data: CategoriesResponse; onAdded: () => void }) {
  const { t } = useTranslation('categories');
  const [catalogSlug, setCatalogSlug] = useState<string | null>(null);
  const defaults: NewCategory = { name: '', subscription_url: '' };
  const form = useForm<NewCategory>({ defaultValues: defaults });
  const fieldErrors = useServerFieldErrors(form.setError, ['name', 'subscription_url']);
  const create = useActionMutation({
    mutationFn: categoriesApi.create,
    invalidate: CATEGORY_INVALIDATE,
    onSuccess: onAdded,
    onError: fieldErrors,
  });
  const bySlug = new Map(data.catalog.map((c) => [c.slug, c]));
  return (
    <Stack spacing={1.5}>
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
            />
            {!data.show_region_specific && (
              <>
                {' '}
                <Trans
                  t={t}
                  i18nKey="add.catalog_region_hint"
                  components={{ a: <AppLink to={rulesSectionPath('category-catalog')} /> }}
                />
              </>
            )}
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
    </Stack>
  );
}

/** The cross-category lookup, bound to ?domain= so a result can be
 *  bookmarked (as on the classic page). */
function LookupCard() {
  const { t } = useTranslation('categories');
  const params = useListParams();
  const domain = (params.get('domain') ?? '').trim();
  const [value, setValue] = useStateWhile(domain, domain);
  const lookup = useCategoryLookupQuery(domain);
  const searching = lookup.isFetching;
  return (
    <RuleFold
      section="find-in-categories"
      title={t('lookup.title')}
      summary={t('lookup.summary')}
      linked={domain !== ''}
    >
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
      {/* While it is on its way, the button says so. */}
      {domain && !lookup.isPending && (
        <QueryState query={lookup}>
          {(found) => <LookupResults domain={found.domain} results={found.results} />}
        </QueryState>
      )}
    </RuleFold>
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

function RefreshCard({ subscribed }: { subscribed: number }) {
  const { t } = useTranslation('categories');
  const syncAll = useActionMutation({
    mutationFn: categoriesApi.syncAll,
    invalidate: CATEGORY_INVALIDATE,
  });
  return (
    <RuleFold
      section="category-refresh"
      title={t('refresh.title')}
      summary={t('refresh.summary', { count: subscribed })}
    >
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
    </RuleFold>
  );
}

import { faChevronDown } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import Accordion from '@mui/material/Accordion';
import AccordionDetails from '@mui/material/AccordionDetails';
import AccordionSummary from '@mui/material/AccordionSummary';
import Button from '@mui/material/Button';
import Chip from '@mui/material/Chip';
import CircularProgress from '@mui/material/CircularProgress';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useId, useState } from 'react';
import { Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';
import { useParams } from 'react-router';

import {
  categoriesApi,
  type CategoryDetail,
  type CategoryDomainRow,
  useCategoryDomainsQuery,
  useCategoryQuery,
} from '@/api/endpoints/categories';
import type { AccessSelection } from '@/api/types';
import { AccessSelector } from '@/components/AccessSelector';
import { AppLink } from '@/components/AppLink';
import { BackLink } from '@/components/BackLink';
import { type Column, DataTable } from '@/components/DataTable';
import { RhfTextField } from '@/components/form/RhfTextField';
import { isNotFound } from '@/components/notFound';
import { NotFoundNotice } from '@/components/NotFoundNotice';
import { PaginationBar } from '@/components/PaginationBar';
import { PatternText } from '@/components/PatternText';
import { QueryState } from '@/components/QueryState';
import { SearchBox } from '@/components/SearchBox';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useListParams } from '@/hooks/useListParams';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';
import { looseT } from '@/i18n/looseT';
import { DeleteRule } from '@/pages/rules/DeleteRule';
import { rulesPath } from '@/pages/rules/sections';
import { RegexCheckbox } from '@/pages/domains/RegexCheckbox';

import { CategorySchedulesCard } from './CategorySchedulesCard';
import { AlsoBlockedBy, SkippedRules } from './ServicesCard';
import { CATEGORY_INVALIDATE, RICH } from './shared';

/** One category's page (legacy /categories/<id>). */
export function CategoryDetailPage() {
  const { t } = useTranslation('categories');
  const categoryId = Number(useParams().categoryId);
  const query = useCategoryQuery(categoryId);
  return (
    <>
      <BackLink listPath={rulesPath('categories')} listLabel={t('back_all')} />
      {isNotFound(query) ? (
        <NotFoundNotice
          query={query}
          listPath={rulesPath('categories')}
          listLabel={t('back_all')}
        />
      ) : (
        <QueryState query={query}>
          {(d) => <CategoryCards key={d.category.id} data={d} />}
        </QueryState>
      )}
    </>
  );
}

function CategoryCards({ data }: { data: CategoryDetail }) {
  const { t } = useTranslation('categories');
  return (
    <>
      <Stack
        direction="row"
        spacing={1}
        useFlexGap
        sx={{ alignItems: 'center', flexWrap: 'wrap', mb: 1 }}
      >
        <Typography variant="h5" component="h1">
          {data.category.name}
        </Typography>
        <DeleteRule
          id={data.category.id}
          name={data.category.name}
          tab="categories"
          remove={categoriesApi.remove}
          invalidate={CATEGORY_INVALIDATE}
        />
      </Stack>
      {/* A form starts again when what it edits changes: the first answer can be an old one. */}
      {data.service ? (
        <BlockedServiceCard data={data} />
      ) : (
        <SubscriptionCard key={`list:${data.category.subscription_url ?? ''}`} data={data} />
      )}
      <BlockedForCard key={JSON.stringify(data.access)} data={data} />
      <CategorySchedulesCard data={data} />
      <DomainsCard data={data} />
      <SectionCard title={t('detail.exceptions_title')}>
        <Hint>
          <Trans
            t={t}
            i18nKey="detail.exceptions_hint"
            components={{ a: <AppLink to={rulesPath('sites')} /> }}
          />
        </Hint>
      </SectionCard>
    </>
  );
}

/** A blocked service's category: its domains follow the service list, so it has no subscription to edit. */
function BlockedServiceCard({ data }: { data: CategoryDetail }) {
  const { t } = useTranslation('categories');
  const [shown, setShown] = useState(false);
  const skipsId = useId();
  const service = data.service;
  if (!service) return null;
  const values = {
    name: service.name,
    group:
      service.group === null ? '' : looseT(t, `services.groups.${service.group}`, service.group),
    count: data.domain_count,
  };
  return (
    <SectionCard title={t('detail.service.title')}>
      <Hint>
        <Trans
          t={t}
          i18nKey={
            service.group === null ? 'detail.service.summary_no_group' : 'detail.service.summary'
          }
          values={values}
          components={RICH}
        />
      </Hint>
      <Hint>
        {data.category.service_enabled ? t('detail.service.on') : t('detail.service.off')}
      </Hint>
      {!service.listed && <Hint>{t('detail.service.not_listed')}</Hint>}
      {service.also_blocked_by.length > 0 && (
        <Hint>
          <AlsoBlockedBy categories={service.also_blocked_by} />{' '}
          {t('detail.service.also_blocked_hint')}
        </Hint>
      )}
      {service.skipped.length > 0 && (
        <div>
          <Button
            size="small"
            aria-expanded={shown}
            aria-controls={shown ? skipsId : undefined}
            onClick={() => {
              setShown(!shown);
            }}
          >
            {t('services.rules_not_used', { count: service.skipped.length })}
          </Button>
        </div>
      )}
      {shown && <SkippedRules id={skipsId} item={service} />}
    </SectionCard>
  );
}

function SubscriptionCard({ data }: { data: CategoryDetail }) {
  const { t } = useTranslation(['categories', 'common']);
  const c = data.category;
  const id = c.id;
  const sync = useActionMutation({
    mutationFn: categoriesApi.sync,
    invalidate: CATEGORY_INVALIDATE,
  });
  const form = useForm<{ subscription_url: string }>({
    defaultValues: { subscription_url: c.subscription_url ?? '' },
  });
  const fieldErrors = useServerFieldErrors(form.setError, ['subscription_url']);
  const save = useActionMutation({
    mutationFn: categoriesApi.setSubscription,
    invalidate: CATEGORY_INVALIDATE,
    onError: fieldErrors,
  });
  return (
    <SectionCard title={t('detail.subscription_title')}>
      {c.subscription_url ? (
        <>
          <Hint sx={{ wordBreak: 'break-all' }}>
            <code>{c.subscription_url}</code>
          </Hint>
          <Hint>
            <Trans
              t={t}
              i18nKey="detail.last_synced"
              count={data.domain_count}
              components={{
                time: <Timestamp value={c.last_synced_at} empty={t('detail.never')} />,
              }}
            />
          </Hint>
          <div>
            <Button
              variant="contained"
              disabled={sync.isPending}
              startIcon={sync.isPending ? <CircularProgress size={14} /> : undefined}
              onClick={() => {
                sync.mutate(id);
              }}
            >
              {t('detail.sync_now')}
            </Button>
          </div>
        </>
      ) : (
        <Hint>{t('detail.manual_only')}</Hint>
      )}
      <Hint>
        <Trans t={t} i18nKey="detail.format_hint" components={RICH} />
      </Hint>
      <Accordion defaultExpanded={!c.subscription_url} disableGutters variant="outlined">
        <AccordionSummary expandIcon={<FontAwesomeIcon icon={faChevronDown} />}>
          {c.subscription_url ? t('detail.change_url') : t('detail.add_url')}
        </AccordionSummary>
        <AccordionDetails>
          <Stack
            component="form"
            direction={{ xs: 'column', md: 'row' }}
            spacing={1}
            noValidate
            aria-label={t('detail.url')}
            onSubmit={(e) =>
              void form.handleSubmit((v) => {
                save.mutate({ id, subscription_url: v.subscription_url });
              })(e)
            }
          >
            <RhfTextField
              control={form.control}
              name="subscription_url"
              size="small"
              label={t('detail.url')}
              placeholder={t('detail.url_placeholder')}
              sx={{ flex: 1, minWidth: { md: 320 } }}
            />
            <Button type="submit" variant="contained" disabled={save.isPending}>
              {t('detail.save')}
            </Button>
          </Stack>
          <Hint sx={{ mt: 1 }}>{t('detail.url_hint')}</Hint>
        </AccordionDetails>
      </Accordion>
    </SectionCard>
  );
}

/** Who the category blocks. Over the size limit it works like a filter list (the hint says so). */
function BlockedForCard({ data }: { data: CategoryDetail }) {
  const { t } = useTranslation(['categories', 'common']);
  const form = useForm<{ access: AccessSelection }>({ defaultValues: { access: data.access } });
  const save = useActionMutation({
    mutationFn: categoriesApi.setAccess,
    invalidate: CATEGORY_INVALIDATE,
  });
  return (
    <SectionCard title={t('detail.blocked_title')}>
      {data.over_threshold && (
        <Hint>
          <Trans
            t={t}
            i18nKey="detail.over_threshold"
            values={{ count: data.domain_count, max: data.max_scoped }}
            components={RICH}
          />
        </Hint>
      )}
      <Stack
        component="form"
        spacing={1.5}
        noValidate
        aria-label={t('detail.blocked_title')}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            save.mutate({ id: data.category.id, access: v.access });
          })(e)
        }
      >
        <Controller
          name="access"
          control={form.control}
          render={({ field }) => (
            <AccessSelector variant="block" value={field.value} onChange={field.onChange} />
          )}
        />
        <div>
          <Button type="submit" variant="contained" disabled={save.isPending}>
            {t('common:actions.save')}
          </Button>
        </div>
      </Stack>
    </SectionCard>
  );
}

function DomainsCard({ data }: { data: CategoryDetail }) {
  const { t } = useTranslation(['categories', 'common']);
  const id = data.category.id;
  const params = useListParams();
  const domains = useCategoryDomainsQuery(id, {
    q: params.q,
    page: params.page,
    per_page: params.perPage,
  });
  const remove = useActionMutation({
    mutationFn: categoriesApi.removeDomain,
    invalidate: CATEGORY_INVALIDATE,
  });
  const filtered = domains.data?.page.total ?? data.domain_count;
  const columns: Column<CategoryDomainRow>[] = [
    {
      id: 'pattern',
      header: t('detail.pattern_column'),
      cell: (d) => <PatternText display={d.pattern_display} isRegex={d.is_regex} />,
      sortKind: 'text',
      sortValue: (d) => d.pattern_display,
    },
    {
      id: 'source',
      header: t('detail.source_column'),
      cell: (d) => (
        <Chip
          size="small"
          variant="outlined"
          color={d.source === 'manual' ? 'primary' : 'default'}
          label={t(`detail.sources.${d.source}`)}
        />
      ),
      sortKind: 'text',
      sortValue: (d) => d.source,
    },
    {
      id: 'actions',
      header: '',
      // A subscription row isn't removable: the next sync would bring it back.
      cell: (d) =>
        d.source === 'manual' ? (
          <Button
            size="small"
            color="error"
            onClick={() => {
              remove.mutate(d.id);
            }}
          >
            {t('common:actions.remove')}
          </Button>
        ) : null,
    },
  ];
  return (
    <SectionCard
      title={
        params.q
          ? t('detail.domains_title_filtered', { count: filtered, total: data.domain_count })
          : t('detail.domains_title', { count: data.domain_count })
      }
    >
      {data.domain_count > 0 && (
        <>
          <SearchBox
            initial={params.q}
            placeholder={t('detail.search')}
            onSearch={(q) => {
              params.update({ q });
            }}
          />
          {params.q && <Hint>{t('detail.search_hint', { q: params.q })}</Hint>}
        </>
      )}
      <QueryState query={domains}>
        {(page) => (
          <>
            {page.page.total > Math.min(...page.page.per_page_options) && (
              <PaginationBar info={page.page} onChange={params.update} />
            )}
            <DataTable
              tableId="categoryDomainsTable"
              ariaLabel={t('detail.domains_aria')}
              columns={columns}
              rows={page.items}
              getRowId={(d) => d.id}
              emptyText={
                params.q ? t('detail.domains_no_match', { q: params.q }) : t('detail.domains_empty')
              }
            />
            {page.page.total_pages > 1 && (
              <PaginationBar info={page.page} onChange={params.update} />
            )}
          </>
        )}
      </QueryState>
      {/* A blocked service's domains follow the service list (categories.service_managed). */}
      {!data.service && (
        <>
          <AddCategoryDomainForm id={id} />
          <Hint>{t('detail.manual_hint')}</Hint>
          <BulkAddForm id={id} />
        </>
      )}
    </SectionCard>
  );
}

function AddCategoryDomainForm({ id }: { id: number }) {
  const { t } = useTranslation('categories');
  const defaults = { pattern: '', is_regex: false };
  const form = useForm<{ pattern: string; is_regex: boolean }>({ defaultValues: defaults });
  const fieldErrors = useServerFieldErrors(form.setError, ['pattern']);
  const add = useActionMutation({
    mutationFn: categoriesApi.addDomain,
    invalidate: CATEGORY_INVALIDATE,
    onSuccess: () => {
      form.reset(defaults);
    },
    onError: fieldErrors,
  });
  return (
    <Stack
      component="form"
      direction={{ xs: 'column', md: 'row' }}
      spacing={1}
      useFlexGap
      noValidate
      aria-label={t('detail.add_domain')}
      sx={{ alignItems: { md: 'center' } }}
      onSubmit={(e) =>
        void form.handleSubmit((v) => {
          add.mutate({ id, ...v });
        })(e)
      }
    >
      <RhfTextField
        control={form.control}
        name="pattern"
        size="small"
        label={t('detail.pattern')}
        placeholder={t('detail.pattern_placeholder')}
        rules={{ required: t('required') }}
        sx={{ minWidth: 260 }}
      />
      <Controller
        name="is_regex"
        control={form.control}
        render={({ field }) => <RegexCheckbox checked={field.value} onChange={field.onChange} />}
      />
      <Button type="submit" variant="contained" disabled={add.isPending}>
        {t('detail.add_domain')}
      </Button>
    </Stack>
  );
}

function BulkAddForm({ id }: { id: number }) {
  const { t } = useTranslation('categories');
  const form = useForm<{ patterns: string }>({ defaultValues: { patterns: '' } });
  const fieldErrors = useServerFieldErrors(form.setError, ['patterns']);
  const add = useActionMutation({
    mutationFn: categoriesApi.bulkAddDomains,
    invalidate: CATEGORY_INVALIDATE,
    onSuccess: () => {
      form.reset({ patterns: '' });
    },
    onError: fieldErrors,
  });
  return (
    <Accordion disableGutters variant="outlined">
      <AccordionSummary expandIcon={<FontAwesomeIcon icon={faChevronDown} />}>
        {t('detail.bulk_title')}
      </AccordionSummary>
      <AccordionDetails>
        <Stack
          component="form"
          spacing={1}
          noValidate
          aria-label={t('detail.bulk_title')}
          onSubmit={(e) =>
            void form.handleSubmit((v) => {
              add.mutate({ id, patterns: v.patterns });
            })(e)
          }
        >
          <Hint>{t('detail.bulk_hint')}</Hint>
          <RhfTextField
            control={form.control}
            name="patterns"
            multiline
            minRows={6}
            label={t('detail.bulk_label')}
            placeholder={t('detail.bulk_placeholder')}
            rules={{ required: t('required') }}
          />
          <div>
            <Button type="submit" variant="contained" disabled={add.isPending}>
              {t('detail.bulk_submit')}
            </Button>
          </div>
        </Stack>
      </AccordionDetails>
    </Accordion>
  );
}

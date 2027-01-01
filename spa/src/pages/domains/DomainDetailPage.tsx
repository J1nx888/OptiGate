import Button from '@mui/material/Button';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import type { UseQueryResult } from '@tanstack/react-query';
import { Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';
import { useParams, useSearchParams } from 'react-router';

import { type DomainDetail, domainsApi, useDomainQuery } from '@/api/endpoints/domains';
import type { AccessSelection } from '@/api/types';
import { AccessSelector } from '@/components/AccessSelector';
import { AppLink } from '@/components/AppLink';
import { BackLink } from '@/components/BackLink';
import type { DomainMode } from '@/components/badges';
import { type Column, DataTable } from '@/components/DataTable';
import { RhfTextField } from '@/components/form/RhfTextField';
import { isNotFound } from '@/components/notFound';
import { NotFoundNotice as SharedNotFoundNotice } from '@/components/NotFoundNotice';
import { PatternText } from '@/components/PatternText';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';
import { DeleteRule } from '@/pages/rules/DeleteRule';
import { rulesPath } from '@/pages/rules/sections';

import { DOMAIN_INVALIDATE, MODES, RICH } from './shared';

/** A query that 404'd, with a link back to the Domains list (D14-2). */
export function NotFoundNotice({ query }: { query: UseQueryResult }) {
  const { t } = useTranslation('domains');
  return (
    <SharedNotFoundNotice query={query} listPath={rulesPath('sites')} listLabel={t('back_all')} />
  );
}

/** One domain's page (legacy /domains/<id>). */
export function DomainDetailPage() {
  const { t } = useTranslation('domains');
  const domainId = Number(useParams().domainId);
  const query = useDomainQuery(domainId);
  const protectedDomain = query.data?.domain.protected ?? false;
  return (
    <>
      {protectedDomain ? (
        <Stack sx={{ mb: 1 }}>
          <AppLink to="/integrations/crunchyroll">{t('detail.back_crunchyroll')}</AppLink>
        </Stack>
      ) : (
        <BackLink listPath={rulesPath('sites')} listLabel={t('back_all')} />
      )}
      {isNotFound(query) ? (
        <NotFoundNotice query={query} />
      ) : (
        <QueryState query={query}>{(d) => <DomainCards key={d.domain.id} data={d} />}</QueryState>
      )}
    </>
  );
}

function DomainCards({ data }: { data: DomainDetail }) {
  const { t } = useTranslation('domains');
  const d = data.domain;
  return (
    <>
      <Stack
        direction="row"
        spacing={1}
        useFlexGap
        sx={{ alignItems: 'center', flexWrap: 'wrap', mb: 1 }}
      >
        <Typography variant="h5" component="h1">
          <PatternText display={d.pattern_display} isRegex={d.is_regex} />
        </Typography>
        {!d.protected && d.kind !== 'crunchyroll' && (
          <DeleteRule
            id={d.id}
            name={d.pattern_display}
            tab="sites"
            remove={domainsApi.remove}
            invalidate={DOMAIN_INVALIDATE}
          />
        )}
      </Stack>
      {d.kind === 'crunchyroll' ? (
        <Hint sx={{ mb: 2 }}>{t('detail.crunchyroll_hint')}</Hint>
      ) : d.protected ? (
        <Hint sx={{ mb: 2 }}>
          <Trans
            t={t}
            i18nKey="detail.protected_hint"
            components={{ a: <AppLink to="/integrations/crunchyroll" /> }}
          />
        </Hint>
      ) : null}
      {/* A form starts again when what it edits changes: the first answer can be an old one. */}
      <ModeCard key={JSON.stringify([d.mode, d.note])} data={data} />
      <AccessCard key={JSON.stringify(data.access)} id={d.id} mode={d.mode} access={data.access} />
      {d.mode === 'bump' && <PathsCard data={data} />}
    </>
  );
}

function ModeCard({ data }: { data: DomainDetail }) {
  const { t } = useTranslation('domains');
  const form = useForm<{ mode: DomainMode; note: string }>({
    defaultValues: { mode: data.domain.mode, note: data.domain.note ?? '' },
  });
  const fieldErrors = useServerFieldErrors(form.setError, ['mode', 'note']);
  const save = useActionMutation({
    mutationFn: domainsApi.update,
    invalidate: DOMAIN_INVALIDATE,
    onError: fieldErrors,
  });
  return (
    <SectionCard title={t('detail.mode_title')}>
      <Stack
        component="form"
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        noValidate
        aria-label={t('detail.mode_title')}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            save.mutate({ id: data.domain.id, ...v });
          })(e)
        }
      >
        <RhfTextField control={form.control} name="mode" select size="small" label={t('add.mode')}>
          {MODES.map((m) => (
            <MenuItem key={m} value={m}>
              {t(`modes.${m}`)}
            </MenuItem>
          ))}
        </RhfTextField>
        <RhfTextField control={form.control} name="note" size="small" label={t('detail.note')} />
        <Button type="submit" variant="contained" disabled={save.isPending}>
          {t('detail.save')}
        </Button>
      </Stack>
    </SectionCard>
  );
}

function AccessCard({
  id,
  mode,
  access,
}: {
  id: number;
  mode: DomainMode;
  access: AccessSelection;
}) {
  const { t } = useTranslation('domains');
  const form = useForm<{ access: AccessSelection }>({ defaultValues: { access } });
  const save = useActionMutation({
    mutationFn: domainsApi.setAccess,
    invalidate: DOMAIN_INVALIDATE,
  });
  return (
    <SectionCard title={t('detail.access_title')}>
      {mode === 'trusted' && <Hint>{t('never_checked_hint')}</Hint>}
      <Stack
        component="form"
        spacing={1.5}
        noValidate
        aria-label={t('detail.access_title')}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            save.mutate({ id, access: v.access });
          })(e)
        }
      >
        <Controller
          name="access"
          control={form.control}
          render={({ field }) => (
            <AccessSelector variant="allow" value={field.value} onChange={field.onChange} />
          )}
        />
        <div>
          <Button type="submit" variant="contained" disabled={save.isPending}>
            {t('detail.save_access')}
          </Button>
        </div>
      </Stack>
      <Hint>{t('detail.access_hint')}</Hint>
    </SectionCard>
  );
}

type PathRow = DomainDetail['paths'][number];

function PathsCard({ data }: { data: DomainDetail }) {
  const { t } = useTranslation(['domains', 'common']);
  const [search] = useSearchParams();
  // A blocked request on the Report links here with the denied path.
  const prefill = search.get('prefill_path') ?? '';
  const form = useForm<{ path: string }>({ defaultValues: { path: prefill } });
  const fieldErrors = useServerFieldErrors(form.setError, ['path']);
  const add = useActionMutation({
    mutationFn: domainsApi.addPath,
    invalidate: DOMAIN_INVALIDATE,
    onSuccess: () => {
      form.reset({ path: '' });
    },
    onError: fieldErrors,
  });
  const remove = useActionMutation({
    mutationFn: domainsApi.removePath,
    invalidate: DOMAIN_INVALIDATE,
  });
  const columns: Column<PathRow>[] = [
    {
      id: 'pattern',
      header: t('detail.pattern_column'),
      cell: (p) => <code>{p.pattern}</code>,
      sortKind: 'text',
      sortValue: (p) => p.pattern,
    },
    {
      id: 'actions',
      header: '',
      cell: (p) => (
        <Button
          size="small"
          color="error"
          onClick={() => {
            remove.mutate(p.id);
          }}
        >
          {t('common:actions.remove')}
        </Button>
      ),
    },
  ];
  return (
    <SectionCard title={t('detail.paths_title', { count: data.paths.length })}>
      <Hint>
        <Trans t={t} i18nKey="detail.paths_hint" components={RICH} />
      </Hint>
      <Hint>
        <Trans t={t} i18nKey="detail.paths_front" components={RICH} />
      </Hint>
      {prefill && <Hint>{t('detail.prefill_hint')}</Hint>}
      <DataTable
        tableId="pathsTable"
        ariaLabel={t('detail.paths_aria')}
        columns={columns}
        rows={data.paths}
        getRowId={(p) => p.id}
        emptyText={t('detail.paths_empty')}
      />
      <Stack
        component="form"
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        noValidate
        aria-label={t('detail.add_path')}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            add.mutate({ id: data.domain.id, path: v.path });
          })(e)
        }
      >
        <RhfTextField
          control={form.control}
          name="path"
          size="small"
          label={t('detail.path')}
          placeholder={t('detail.path_placeholder')}
          rules={{ required: t('required') }}
          sx={{ flex: 1, minWidth: 260 }}
        />
        <Button type="submit" variant="contained" disabled={add.isPending}>
          {t('detail.add_path')}
        </Button>
      </Stack>
    </SectionCard>
  );
}

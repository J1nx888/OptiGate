import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { Fragment } from 'react';
import { Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';
import { useNavigate, useParams } from 'react-router';

import {
  type ScheduleCategory,
  type ScheduleDetail,
  schedulesApi,
  type ScheduleUpdate,
  useScheduleQuery,
} from '@/api/endpoints/schedules';
import type { AccessSelection } from '@/api/types';
import { AccessSelector } from '@/components/AccessSelector';
import { AppLink } from '@/components/AppLink';
import { BackLink } from '@/components/BackLink';
import { StatusChip } from '@/components/badges';
import { RhfTextField } from '@/components/form/RhfTextField';
import { isNotFound } from '@/components/notFound';
import { NotFoundNotice } from '@/components/NotFoundNotice';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

import { GapsCard, ScheduleFlags } from './SchedulesPage';
import { RICH, SCHEDULE_INVALIDATE } from './shared';
import { WindowEditor } from './WindowEditor';

/** One schedule's page (legacy /schedules/<id>): one form, one atomic
 *  save. */
export function ScheduleDetailPage() {
  const { t } = useTranslation('schedules');
  const scheduleId = Number(useParams().scheduleId);
  const query = useScheduleQuery(scheduleId);
  return (
    <>
      <BackLink listPath="/schedules" listLabel={t('back_all')} />
      {isNotFound(query) ? (
        <NotFoundNotice query={query} listPath="/schedules" listLabel={t('back_all')} />
      ) : (
        <QueryState query={query}>
          {(d) => <ScheduleForm key={d.schedule.id} data={d} />}
        </QueryState>
      )}
    </>
  );
}

type FormValues = Omit<ScheduleUpdate, 'category_ids'> & { category_ids: number[] };

function ScheduleForm({ data }: { data: ScheduleDetail }) {
  const { t } = useTranslation('schedules');
  const navigate = useNavigate();
  const s = data.schedule;
  const form = useForm<FormValues>({
    defaultValues: {
      name: s.name,
      windows: s.windows.length ? s.windows : [{ days: [], start_time: '', end_time: '' }],
      time_zone: s.time_zone,
      lockout_all: s.lockout_all,
      is_fallback: s.is_fallback,
      access: data.access,
      category_ids: data.category_ids,
    },
  });
  const fieldErrors = useServerFieldErrors(form.setError, ['name', 'windows', 'time_zone']);
  const save = useActionMutation({
    mutationFn: schedulesApi.update,
    invalidate: SCHEDULE_INVALIDATE,
    onError: fieldErrors,
  });
  const copy = useActionMutation({
    mutationFn: schedulesApi.copy,
    invalidate: SCHEDULE_INVALIDATE,
    onSuccess: async (result) => {
      await navigate(`/schedules/${String(result.id)}`);
    },
  });
  // D16-1: the categories card follows the box as it's ticked; while it's
  // ticked the categories aren't sent, so they're kept as saved.
  const lockout = form.watch('lockout_all');
  const everyone = form.watch('access').is_global;
  const errors = form.formState.errors;

  return (
    <>
      <Stack
        direction="row"
        spacing={1}
        useFlexGap
        sx={{ alignItems: 'center', flexWrap: 'wrap', mb: 1 }}
      >
        <Typography variant="h5" component="h1">
          {s.name}
        </Typography>
        <Button
          size="small"
          title={t('list.copy_title')}
          disabled={copy.isPending}
          onClick={() => {
            copy.mutate(s.id);
          }}
        >
          {t('detail.copy')}
        </Button>
      </Stack>
      {data.coverage_gaps.length > 0 && <GapsCard gaps={data.coverage_gaps} />}
      <form
        noValidate
        aria-label={t('detail.save')}
        onSubmit={(e) =>
          void form.handleSubmit(({ category_ids, ...v }) => {
            save.mutate({ id: s.id, ...v, category_ids: v.lockout_all ? null : category_ids });
          })(e)
        }
      >
        <SectionCard title={t('detail.name_title')}>
          <RhfTextField
            control={form.control}
            name="name"
            size="small"
            label={t('detail.name_label')}
            rules={{ required: t('required') }}
            sx={{ maxWidth: 360 }}
          />
        </SectionCard>
        <SectionCard title={t('detail.when_title')}>
          <WindowEditor control={form.control} error={errors.windows?.message} />
          <ScheduleFlags control={form.control} timeZoneError={errors.time_zone?.message} />
          <Hint>{t('window.active_hint')}</Hint>
          <Hint>
            <Trans t={t} i18nKey="fallback_hint_detail" components={RICH} />
          </Hint>
        </SectionCard>
        <SectionCard title={t('detail.blocked_title')}>
          <Controller
            name="access"
            control={form.control}
            render={({ field }) => (
              <AccessSelector
                variant="block"
                value={field.value}
                onChange={(next: AccessSelection) => {
                  field.onChange(next);
                }}
              />
            )}
          />
        </SectionCard>
        <SectionCard title={t('detail.categories_title')}>
          {lockout ? (
            <>
              <Hint>{t('detail.categories_lockout')}</Hint>
              {!everyone && (
                <TooLargeKept
                  categories={data.all_categories.filter(
                    (c) => c.over_threshold && data.category_ids.includes(c.id),
                  )}
                />
              )}
            </>
          ) : (
            <>
              <Hint>{t('detail.categories_lockout_hint')}</Hint>
              <Hint>{t('detail.categories_hint')}</Hint>
              {data.all_categories.length ? (
                <Controller
                  name="category_ids"
                  control={form.control}
                  render={({ field }) => (
                    <CategoryChecklist
                      categories={data.all_categories}
                      maxScoped={data.max_scoped}
                      everyone={everyone}
                      value={field.value}
                      onChange={field.onChange}
                    />
                  )}
                />
              ) : (
                <Hint>
                  <Trans
                    t={t}
                    i18nKey="detail.no_categories"
                    components={{ a: <AppLink to="/categories" /> }}
                  />
                </Hint>
              )}
            </>
          )}
        </SectionCard>
        <Button type="submit" variant="contained" size="large" disabled={save.isPending}>
          {t('detail.save')}
        </Button>
      </form>
    </>
  );
}

/** The categories to block while the schedule is on. A category over the
 *  size limit is blocked only by a schedule set for Everyone (internal #256), so
 *  on any other it can't be ticked, and one already ticked is flagged "not
 *  enforced" for unticking: the server refuses to save it. */
function CategoryChecklist({
  categories,
  maxScoped,
  everyone,
  value,
  onChange,
}: {
  categories: ScheduleCategory[];
  maxScoped: number;
  everyone: boolean;
  value: number[];
  onChange: (next: number[]) => void;
}) {
  const { t } = useTranslation('schedules');
  const tooLarge = (c: ScheduleCategory) => c.over_threshold && !everyone;
  const notEnforced = categories.filter((c) => tooLarge(c) && value.includes(c.id));
  return (
    <>
      <Stack
        role="group"
        aria-label={t('detail.categories_title')}
        direction="row"
        useFlexGap
        sx={{ flexWrap: 'wrap', columnGap: 2 }}
      >
        {categories.map((c) => {
          const checked = value.includes(c.id);
          return (
            <Stack key={c.id} direction="row" spacing={0.5} sx={{ alignItems: 'center' }}>
              <FormControlLabel
                label={c.name}
                sx={tooLarge(c) ? { mr: 0 } : undefined}
                control={
                  <Checkbox
                    checked={checked}
                    disabled={tooLarge(c) && !checked}
                    onChange={(e) => {
                      onChange(
                        e.target.checked ? [...value, c.id] : value.filter((id) => id !== c.id),
                      );
                    }}
                  />
                }
              />
              {tooLarge(c) && (
                <StatusChip
                  tone="pending"
                  label={
                    checked
                      ? t('detail.categories_not_enforced')
                      : t('detail.categories_everyone_only')
                  }
                  title={t('detail.categories_too_large_title', { max: maxScoped })}
                />
              )}
            </Stack>
          );
        })}
      </Stack>
      {notEnforced.length > 0 && (
        <Alert severity="warning" sx={{ mt: 1 }}>
          {t('detail.categories_too_large', {
            names: notEnforced.map((c) => c.name).join(', '),
          })}
        </Alert>
      )}
    </>
  );
}

/** During a full lockout the categories aren't sent, so the saved ones are
 *  what the server checks: one too large for a schedule not set for
 *  Everyone is named, with its page, where it can be taken off. */
function TooLargeKept({ categories }: { categories: ScheduleCategory[] }) {
  const { t } = useTranslation('schedules');
  if (!categories.length) return null;
  return (
    <Alert severity="warning" sx={{ mt: 1 }}>
      {t('detail.categories_too_large_lockout')}{' '}
      {categories.map((c, i) => (
        <Fragment key={c.id}>
          {i > 0 && ', '}
          <AppLink to={`/categories/${String(c.id)}`}>{c.name}</AppLink>
        </Fragment>
      ))}
    </Alert>
  );
}

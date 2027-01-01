import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import Radio from '@mui/material/Radio';
import RadioGroup from '@mui/material/RadioGroup';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useState } from 'react';
import { Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';
import { useNavigate, useParams } from 'react-router';

import {
  SCHEDULE_APP_MODE,
  type ScheduleAppMode,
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
import { RhfTextField } from '@/components/form/RhfTextField';
import { isNotFound } from '@/components/notFound';
import { NotFoundNotice } from '@/components/NotFoundNotice';
import { PhoneAppPicker } from '@/components/PhoneAppPicker';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';
import { DeleteRule } from '@/pages/rules/DeleteRule';
import { rulesPath } from '@/pages/rules/sections';

import { ScheduleFlags } from './ScheduleFlags';
import { Gaps } from './SchedulesTab';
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
      <BackLink listPath={rulesPath('schedules')} listLabel={t('back_all')} />
      {isNotFound(query) ? (
        <NotFoundNotice query={query} listPath={rulesPath('schedules')} listLabel={t('back_all')} />
      ) : (
        <QueryState query={query}>
          {(d) => <ScheduleCards key={d.schedule.id} data={d} />}
        </QueryState>
      )}
    </>
  );
}

function ScheduleCards({ data }: { data: ScheduleDetail }) {
  const { t } = useTranslation('schedules');
  const navigate = useNavigate();
  const s = data.schedule;
  const copy = useActionMutation({
    mutationFn: schedulesApi.copy,
    invalidate: SCHEDULE_INVALIDATE,
    onSuccess: async (result) => {
      await navigate(`/schedules/${String(result.id)}`);
    },
  });
  // A form starts again when what it edits changes: the first answer can be an old one.
  const stored = formValues(data);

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
        <DeleteRule
          id={s.id}
          name={s.name}
          tab="schedules"
          remove={schedulesApi.remove}
          invalidate={SCHEDULE_INVALIDATE}
        />
      </Stack>
      {data.coverage_gaps.length > 0 && (
        <SectionCard title={t('gaps.title')}>
          <Gaps gaps={data.coverage_gaps} />
        </SectionCard>
      )}
      <ScheduleForm key={JSON.stringify(stored)} data={data} stored={stored} />
      <DowntimeCard key={data.phone_apps.mode} data={data} />
    </>
  );
}

type FormValues = Omit<ScheduleUpdate, 'category_ids'> & { category_ids: number[] };

/** What the schedule's form edits, as the server stores it. */
function formValues({ schedule: s, access, category_ids }: ScheduleDetail): FormValues {
  return {
    name: s.name,
    windows: s.windows.length ? s.windows : [{ days: [], start_time: '', end_time: '' }],
    time_zone: s.time_zone,
    lockout_all: s.lockout_all,
    is_fallback: s.is_fallback,
    access,
    category_ids,
  };
}

function ScheduleForm({ data, stored }: { data: ScheduleDetail; stored: FormValues }) {
  const { t } = useTranslation('schedules');
  const form = useForm<FormValues>({ defaultValues: stored });
  const fieldErrors = useServerFieldErrors(form.setError, ['name', 'windows', 'time_zone']);
  const save = useActionMutation({
    mutationFn: schedulesApi.update,
    invalidate: SCHEDULE_INVALIDATE,
    onError: fieldErrors,
  });
  // D16-1: the categories card follows the box as it's ticked; while it's
  // ticked the categories aren't sent, so they're kept as saved.
  const lockout = form.watch('lockout_all');
  const errors = form.formState.errors;
  const alwaysOn = data.all_categories.filter((c) => c.always.everyone);
  const pickable = data.all_categories.filter((c) => !c.always.everyone);

  return (
    <form
      noValidate
      aria-label={t('detail.save')}
      onSubmit={(e) =>
        void form.handleSubmit(({ category_ids, ...v }) => {
          save.mutate({
            id: data.schedule.id,
            ...v,
            category_ids: v.lockout_all ? null : category_ids,
          });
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
          <Hint>{t('detail.categories_lockout')}</Hint>
        ) : (
          <>
            <Hint>{t('detail.categories_lockout_hint')}</Hint>
            {data.all_categories.length ? (
              <>
                {alwaysOn.length > 0 && (
                  <>
                    <AlwaysBlockedList categories={alwaysOn} />
                    <Typography variant="subtitle2" component="h3" sx={{ mt: 2 }}>
                      {t('detail.categories_also_title')}
                    </Typography>
                  </>
                )}
                <Hint>{t('detail.categories_hint')}</Hint>
                <Controller
                  name="category_ids"
                  control={form.control}
                  render={({ field }) => (
                    <CategoryChecklist
                      categories={pickable}
                      value={field.value}
                      onChange={field.onChange}
                    />
                  )}
                />
              </>
            ) : (
              <Hint>
                <Trans
                  t={t}
                  i18nKey="detail.no_categories"
                  components={{ a: <AppLink to={rulesPath('categories')} /> }}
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
  );
}

/** The apps this schedule pauses on the managed phones it reaches (internal #214
 *  Phase 2 slice 4), or the only ones that work there (internal #718), saved on
 *  its own. A full lockout pauses every app. */
function DowntimeCard({ data }: { data: ScheduleDetail }) {
  const { t } = useTranslation('schedules');
  const saved = data.phone_apps.mode;
  const [mode, setMode] = useState<ScheduleAppMode>(saved);
  const only = mode === SCHEDULE_APP_MODE.only;
  const save = useActionMutation({
    mutationFn: schedulesApi.setPhoneApps,
    invalidate: SCHEDULE_INVALIDATE,
  });

  return (
    <Box sx={{ mt: 2 }}>
      <SectionCard title={t('detail.phone_apps_title')}>
        {data.schedule.lockout_all ? (
          <Hint>{t('detail.phone_apps_lockout')}</Hint>
        ) : (
          <>
            <RadioGroup
              row
              aria-label={t('detail.phone_apps_mode')}
              value={mode}
              onChange={(e) => {
                setMode(e.target.value as ScheduleAppMode);
              }}
            >
              <FormControlLabel
                value={SCHEDULE_APP_MODE.pause}
                control={<Radio size="small" />}
                label={t('detail.phone_apps_mode_pause')}
              />
              <FormControlLabel
                value={SCHEDULE_APP_MODE.only}
                control={<Radio size="small" />}
                label={t('detail.phone_apps_mode_only')}
              />
            </RadioGroup>
            <Hint>{t(only ? 'detail.phone_apps_hint_only' : 'detail.phone_apps_hint')}</Hint>
            <PhoneAppPicker
              lists={data.phone_apps}
              label={t(only ? 'detail.phone_apps_only_label' : 'detail.phone_apps_paused_label')}
              busy={save.isPending}
              dirty={mode !== saved}
              onSave={(packages) => {
                save.mutate({ id: data.schedule.id, packages, mode });
              }}
            />
          </>
        )}
      </SectionCard>
    </Box>
  );
}

/** How many always-on categories show before "Show all". */
const ALWAYS_SHOWN_AT_FIRST = 6;

/** Categories that block everyone at all times: shown ticked and greyed,
 *  since a schedule can't add to them; each links to its own page. */
function AlwaysBlockedList({ categories }: { categories: ScheduleCategory[] }) {
  const { t } = useTranslation('schedules');
  const [showAll, setShowAll] = useState(false);
  const shown = showAll ? categories : categories.slice(0, ALWAYS_SHOWN_AT_FIRST);
  const hidden = categories.length - ALWAYS_SHOWN_AT_FIRST;

  return (
    <Box sx={{ mt: 1 }}>
      <Typography variant="subtitle2" component="h3">
        {t('detail.categories_always_title')}
      </Typography>
      <Hint>{t('detail.categories_always_hint')}</Hint>
      <Stack
        role="group"
        aria-label={t('detail.categories_always_title')}
        direction="row"
        useFlexGap
        sx={{ flexWrap: 'wrap', columnGap: 2 }}
      >
        {shown.map((c) => (
          <FormControlLabel
            key={c.id}
            disabled
            control={<Checkbox checked />}
            label={
              <>
                <AppLink to={`/categories/${String(c.id)}`}>{c.name}</AppLink>{' '}
                <Typography component="span" variant="body2" color="text.secondary">
                  ({t('detail.categories_always_everyone')})
                </Typography>
              </>
            }
          />
        ))}
      </Stack>
      {hidden > 0 && (
        <Button
          size="small"
          onClick={() => {
            setShowAll(!showAll);
          }}
        >
          {showAll
            ? t('detail.categories_always_show_fewer')
            : t('detail.categories_always_show_all', { total: categories.length })}
        </Button>
      )}
    </Box>
  );
}

/** The categories to block while the schedule is on. */
function CategoryChecklist({
  categories,
  value,
  onChange,
}: {
  categories: ScheduleCategory[];
  value: number[];
  onChange: (next: number[]) => void;
}) {
  const { t } = useTranslation('schedules');
  return (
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
          <FormControlLabel
            key={c.id}
            label={
              c.always.names.length ? (
                <>
                  {c.name}{' '}
                  <Typography component="span" variant="body2" color="text.secondary">
                    ({t('detail.categories_always_for', { names: c.always.names.join(', ') })})
                  </Typography>
                </>
              ) : (
                c.name
              )
            }
            control={
              <Checkbox
                checked={checked}
                onChange={(e) => {
                  onChange(e.target.checked ? [...value, c.id] : value.filter((id) => id !== c.id));
                }}
              />
            }
          />
        );
      })}
    </Stack>
  );
}

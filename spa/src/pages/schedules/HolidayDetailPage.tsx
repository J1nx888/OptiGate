import Button from '@mui/material/Button';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { useState } from 'react';
import { Controller, useForm } from 'react-hook-form';
import { useTranslation } from 'react-i18next';
import { useNavigate, useParams } from 'react-router';

import {
  type DatesInput,
  type Holiday,
  type HolidayDates,
  type HolidayDetail,
  type HolidayInput,
  holidaysApi,
  useHolidayPreviewQuery,
  useHolidayQuery,
} from '@/api/endpoints/holidays';
import { AccessSelector } from '@/components/AccessSelector';
import { AppLink } from '@/components/AppLink';
import { BackLink } from '@/components/BackLink';
import { StatusChip } from '@/components/badges';
import { type Column, DataTable } from '@/components/DataTable';
import { RhfCheckbox } from '@/components/form/RhfCheckbox';
import { RhfTextField } from '@/components/form/RhfTextField';
import { isNotFound } from '@/components/notFound';
import { NotFoundNotice } from '@/components/NotFoundNotice';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { formatClock } from '@/datetime/format';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';
import { rulesSectionPath } from '@/pages/rules/sections';
import { scheduleHref } from '@/schedules/links';
import { dayName } from '@/schedules/windowLabel';

import { DAY_TYPES, useHolidayLabels } from './holidayLabels';
import { HOLIDAY_INVALIDATE } from './shared';

/** One holiday's page (internal #276): what it behaves like, who it is for, its
 *  dates, and a preview of any date. */
export function HolidayDetailPage() {
  const { t } = useTranslation('schedules');
  const holidayId = Number(useParams().holidayId);
  const query = useHolidayQuery(holidayId);
  return (
    <>
      <BackLink listPath={rulesSectionPath('holidays')} listLabel={t('holiday.back_all')} />
      {isNotFound(query) ? (
        <NotFoundNotice
          query={query}
          listPath={rulesSectionPath('holidays')}
          listLabel={t('holiday.back_all')}
        />
      ) : (
        <QueryState query={query}>{(d) => <HolidayView key={d.holiday.id} data={d} />}</QueryState>
      )}
    </>
  );
}

function HolidayView({ data }: { data: HolidayDetail }) {
  const { t } = useTranslation('schedules');
  const navigate = useNavigate();
  const confirm = useConfirm();
  const h = data.holiday;
  const remove = useActionMutation({
    mutationFn: holidaysApi.remove,
    invalidate: HOLIDAY_INVALIDATE,
    onSuccess: async () => {
      await navigate(rulesSectionPath('holidays'));
    },
  });
  return (
    <>
      <Stack
        direction="row"
        spacing={1}
        useFlexGap
        sx={{ alignItems: 'center', flexWrap: 'wrap', mb: 1 }}
      >
        <Typography variant="h5" component="h1">
          {h.name}
        </Typography>
        {h.active_today && <StatusChip tone="allowed" label={t('holidays.status.current')} />}
        <Button
          size="small"
          color="error"
          disabled={remove.isPending}
          onClick={async () => {
            const ok = await confirm({
              body: t('holiday.confirm_delete', { name: h.name }),
              confirmLabel: t('holiday.delete'),
            });
            if (ok) remove.mutate(h.id);
          }}
        >
          {t('holiday.delete')}
        </Button>
      </Stack>
      {/* Starts again when what it edits changes: the first answer can be an old one. */}
      <SettingsCard key={JSON.stringify([h.name, h.day_type, h.access])} holiday={h} />
      <DatesCard holiday={h} today={data.today} maxDays={data.max_days} />
    </>
  );
}

/** Name, day type and who it is for: one form, one save. */
function SettingsCard({ holiday }: { holiday: Holiday }) {
  const { t } = useTranslation('schedules');
  const form = useForm<HolidayInput>({
    defaultValues: { name: holiday.name, day_type: holiday.day_type, access: holiday.access },
  });
  const fieldErrors = useServerFieldErrors(form.setError, ['name', 'day_type']);
  const save = useActionMutation({
    mutationFn: holidaysApi.update,
    invalidate: HOLIDAY_INVALIDATE,
    onError: fieldErrors,
  });
  return (
    <SectionCard title={t('holiday.settings_title')}>
      <Stack
        component="form"
        spacing={1.5}
        noValidate
        aria-label={t('holiday.settings_title')}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            save.mutate({ id: holiday.id, ...v });
          })(e)
        }
      >
        <Stack direction={{ xs: 'column', md: 'row' }} spacing={1} useFlexGap>
          <RhfTextField
            control={form.control}
            name="name"
            size="small"
            label={t('holidays.name')}
            rules={{ required: t('required') }}
            sx={{ minWidth: 220 }}
          />
          <RhfTextField
            control={form.control}
            name="day_type"
            select
            size="small"
            label={t('holidays.day_type.label')}
            sx={{ minWidth: 240 }}
          >
            {DAY_TYPES.map((d) => (
              <MenuItem key={d} value={d}>
                {t(`holidays.day_type.${d}`)}
              </MenuItem>
            ))}
          </RhfTextField>
        </Stack>
        <Typography variant="subtitle2" component="h3">
          {t('holiday.for_title')}
        </Typography>
        <Controller
          name="access"
          control={form.control}
          render={({ field }) => (
            <AccessSelector variant="allow" value={field.value} onChange={field.onChange} />
          )}
        />
        <div>
          <Button type="submit" variant="contained" disabled={save.isPending}>
            {t('holiday.save')}
          </Button>
        </div>
      </Stack>
    </SectionCard>
  );
}

function DatesCard({
  holiday,
  today,
  maxDays,
}: {
  holiday: Holiday;
  today: string;
  maxDays: number;
}) {
  const { t } = useTranslation('schedules');
  const confirm = useConfirm();
  const labels = useHolidayLabels();
  const copy = useActionMutation({
    mutationFn: holidaysApi.copyToNextYear,
    invalidate: HOLIDAY_INVALIDATE,
  });
  const removeDates = useActionMutation({
    mutationFn: holidaysApi.removeDates,
    invalidate: HOLIDAY_INVALIDATE,
  });
  const columns: Column<HolidayDates>[] = [
    {
      id: 'dates',
      header: t('holiday.dates_title'),
      cell: (d) => labels.range(d),
    },
    {
      id: 'status',
      header: '',
      cell: (d) => (
        <StatusChip
          tone={d.status === 'current' ? 'allowed' : 'neutral'}
          label={t(`holidays.status.${d.status}`)}
        />
      ),
    },
    {
      id: 'actions',
      header: '',
      cell: (d) => (
        <Stack direction="row" spacing={1}>
          {!d.yearly && (
            <Button
              size="small"
              disabled={copy.isPending}
              onClick={() => {
                copy.mutate({ id: holiday.id, datesId: d.id });
              }}
            >
              {t('holiday.copy_next_year')}
            </Button>
          )}
          <Button
            size="small"
            color="error"
            onClick={async () => {
              const ok = await confirm({
                body: t('holiday.confirm_remove', { range: labels.range(d) }),
                confirmLabel: t('holiday.remove'),
              });
              if (ok) removeDates.mutate({ id: holiday.id, datesId: d.id });
            }}
          >
            {t('holiday.remove')}
          </Button>
        </Stack>
      ),
    },
  ];
  return (
    <SectionCard title={t('holiday.dates_title')}>
      <Hint>{t('holiday.dates_hint', { day: dayName(holiday.day_type) })}</Hint>
      <StartNow holidayId={holiday.id} today={today} />
      <DataTable
        tableId="holidayDatesTable"
        ariaLabel={t('holiday.dates_aria')}
        columns={columns}
        rows={holiday.dates}
        getRowId={(d) => d.id}
        emptyText={t('holiday.dates_empty')}
      />
      <AddDatesForm holidayId={holiday.id} today={today} />
      <Hint>{t('holiday.max_days', { max: maxDays })}</Hint>
      <Preview holiday={holiday} today={today} />
    </SectionCard>
  );
}

/** "Today only" (a Snow Day) and "Start now, until…" (a break that has
 *  begun): dates from the household's today. */
function StartNow({ holidayId, today }: { holidayId: number; today: string }) {
  const { t } = useTranslation('schedules');
  const [picking, setPicking] = useState(false);
  const [until, setUntil] = useState(today);
  const start = useActionMutation({
    mutationFn: holidaysApi.startToday,
    invalidate: HOLIDAY_INVALIDATE,
    onSuccess: () => {
      setPicking(false);
    },
  });
  return (
    <Stack direction="row" spacing={1} useFlexGap sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
      <Button
        variant="outlined"
        size="small"
        disabled={start.isPending}
        onClick={() => {
          start.mutate({ id: holidayId });
        }}
      >
        {t('holiday.today_only')}
      </Button>
      <Button
        variant="outlined"
        size="small"
        aria-expanded={picking}
        onClick={() => {
          setPicking(!picking);
        }}
      >
        {t('holiday.start_now')}
      </Button>
      {picking && (
        <>
          <TextField
            type="date"
            size="small"
            label={t('holiday.until')}
            value={until}
            onChange={(e) => {
              setUntil(e.target.value);
            }}
            slotProps={{ inputLabel: { shrink: true }, htmlInput: { min: today } }}
          />
          <Button
            variant="contained"
            size="small"
            disabled={start.isPending || !until}
            onClick={() => {
              start.mutate({ id: holidayId, until });
            }}
          >
            {t('holiday.start')}
          </Button>
        </>
      )}
    </Stack>
  );
}

function AddDatesForm({ holidayId, today }: { holidayId: number; today: string }) {
  const { t } = useTranslation('schedules');
  const defaults: DatesInput = { start: today, end: today, yearly: false };
  const form = useForm<DatesInput>({ defaultValues: defaults });
  const add = useActionMutation({
    mutationFn: holidaysApi.addDates,
    invalidate: HOLIDAY_INVALIDATE,
    onSuccess: () => {
      form.reset(defaults);
    },
  });
  return (
    <Stack
      component="form"
      direction={{ xs: 'column', md: 'row' }}
      spacing={1}
      useFlexGap
      noValidate
      aria-label={t('holiday.add_dates')}
      sx={{ alignItems: { md: 'center' }, flexWrap: 'wrap' }}
      onSubmit={(e) =>
        void form.handleSubmit((v) => {
          add.mutate({ id: holidayId, ...v });
        })(e)
      }
    >
      <RhfTextField
        control={form.control}
        name="start"
        type="date"
        size="small"
        label={t('holiday.from')}
        slotProps={{ inputLabel: { shrink: true } }}
      />
      <RhfTextField
        control={form.control}
        name="end"
        type="date"
        size="small"
        label={t('holiday.to')}
        slotProps={{ inputLabel: { shrink: true } }}
      />
      <RhfCheckbox control={form.control} name="yearly" label={t('holiday.every_year')} />
      <div>
        <Button type="submit" variant="contained" disabled={add.isPending}>
          {t('holiday.add_dates')}
        </Button>
      </div>
    </Stack>
  );
}

/** What a date would look like: whether it is one of the holiday's, and
 *  the windows that start that day. */
function Preview({ holiday, today }: { holiday: Holiday; today: string }) {
  const { t } = useTranslation('schedules');
  const [date, setDate] = useState(today);
  const preview = useHolidayPreviewQuery(holiday.id, date);
  const p = preview.data;
  return (
    <Stack spacing={1}>
      <TextField
        type="date"
        size="small"
        label={t('holiday.preview_label')}
        value={date}
        onChange={(e) => {
          setDate(e.target.value);
        }}
        slotProps={{ inputLabel: { shrink: true } }}
        sx={{ maxWidth: 220 }}
      />
      {p?.date === date && (
        <div role="status">
          <Typography variant="body2">
            {p.covered
              ? t('holiday.preview_covered', { day: dayName(p.day) })
              : t('holiday.preview_normal', { day: dayName(p.day) })}
          </Typography>
          {p.schedules.length ? (
            p.schedules.map((s) => (
              <Typography variant="body2" key={s.id}>
                <AppLink to={scheduleHref(s.id)}>{s.name}</AppLink>:{' '}
                {s.windows
                  .map((w) =>
                    t('holiday.preview_window', {
                      start: formatClock(w.start_time),
                      end: formatClock(w.end_time),
                    }),
                  )
                  .join(', ')}
              </Typography>
            ))
          ) : (
            <Hint>{t('holiday.preview_none')}</Hint>
          )}
        </div>
      )}
      <Hint>{t('holiday.preview_hint')}</Hint>
    </Stack>
  );
}

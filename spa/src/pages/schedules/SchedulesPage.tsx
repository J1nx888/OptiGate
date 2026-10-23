import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import Collapse from '@mui/material/Collapse';
import FormControlLabel from '@mui/material/FormControlLabel';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import { type Control, Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';
import { Link as RouterLink, useNavigate } from 'react-router';

import { useEntityLookups } from '@/api/endpoints/lookups';
import { overridesApi } from '@/api/endpoints/overrides';
import {
  type ActiveOverride,
  type NewSchedule,
  schedulesApi,
  type SchedulesResponse,
  useSchedulesQuery,
} from '@/api/endpoints/schedules';
import type { CoverageGap, ScheduleSummary } from '@/api/endpoints/users';
import type { AccessSelection } from '@/api/types';
import { AccessSelector } from '@/components/AccessSelector';
import { EMPTY_ACCESS } from '@/components/accessSelection';
import { StatusChip } from '@/components/badges';
import { BulkToolbar } from '@/components/BulkToolbar';
import { CoverageGapsHint } from '@/components/CoverageGapsHint';
import { type Column, DataTable } from '@/components/DataTable';
import { DownloadButton } from '@/components/DownloadButton';
import type { PickerOption } from '@/components/EntityPicker';
import { RhfTextField } from '@/components/form/RhfTextField';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { ShiftModeForm } from '@/components/ShiftModeForm';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';
import { windowLabel } from '@/schedules/windowLabel';

import { RICH, SCHEDULE_INVALIDATE } from './shared';
import { TimeZoneSelect } from './TimeZoneSelect';
import { WindowEditor } from './WindowEditor';

/** Schedules, coverage gaps and "Shift mode now" (legacy /schedules,
 *  the internal planning notes). */
export function SchedulesPage() {
  const list = useSchedulesQuery();
  return (
    <QueryState query={list}>
      {(data) => (
        <>
          <ScheduleListCard data={data} />
          <AddScheduleCard
            key={data.household_time_zone}
            householdZone={data.household_time_zone}
          />
          {data.coverage_gaps.length > 0 && <GapsCard gaps={data.coverage_gaps} />}
          {data.items.length > 0 && <ShiftCard schedules={data.items} />}
          {data.active_overrides.length > 0 && <OverridesCard overrides={data.active_overrides} />}
        </>
      )}
    </QueryState>
  );
}

/** The When column: one line per window, then the zone. */
export function WindowLines({ schedule }: { schedule: ScheduleSummary }) {
  const { t } = useTranslation('schedules');
  return (
    <>
      {schedule.windows.map((w) => (
        <div key={`${w.days.join(',')}|${w.start_time}|${w.end_time}`}>
          {windowLabel(w, t('every_day'), t('all_day'))}
        </div>
      ))}
      <Hint component="span">{schedule.time_zone}</Hint>
    </>
  );
}

function EffectCell({ schedule }: { schedule: ScheduleSummary }) {
  const { t } = useTranslation('schedules');
  return (
    <Stack direction="row" spacing={1} useFlexGap sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
      {schedule.lockout_all ? (
        <StatusChip tone="blocked" label={t('full_lockout')} />
      ) : (
        <span>{t('categories', { count: schedule.category_count })}</span>
      )}
      {schedule.is_fallback && (
        <StatusChip tone="pending" label={t('fallback')} title={t('fallback_title')} />
      )}
    </Stack>
  );
}

function ScheduleListCard({ data }: { data: SchedulesResponse }) {
  const { t } = useTranslation(['schedules', 'common']);
  const confirm = useConfirm();
  const navigate = useNavigate();
  const [selected, setSelected] = useState<Set<number | string>>(new Set());
  const [panelOpen, setPanelOpen] = useState(false);
  const [bulkAccess, setBulkAccess] = useState<AccessSelection>(EMPTY_ACCESS);
  const [nameFilter, setNameFilter] = useState('');
  const ids = [...selected].map(Number);
  const clear = () => {
    setSelected(new Set());
  };
  const removeOne = useActionMutation({
    mutationFn: schedulesApi.remove,
    invalidate: SCHEDULE_INVALIDATE,
  });
  const copy = useActionMutation({
    mutationFn: schedulesApi.copy,
    invalidate: SCHEDULE_INVALIDATE,
    onSuccess: async (result) => {
      await navigate(`/schedules/${String(result.id)}`);
    },
  });
  const bulkDelete = useActionMutation({
    mutationFn: schedulesApi.bulkDelete,
    invalidate: SCHEDULE_INVALIDATE,
    onSuccess: clear,
  });
  const applyAccess = useActionMutation({
    mutationFn: schedulesApi.bulkAccess,
    invalidate: SCHEDULE_INVALIDATE,
    onSuccess: clear,
  });
  const showPanel = panelOpen && ids.length > 0;

  const columns: Column<ScheduleSummary>[] = [
    {
      id: 'name',
      header: t('list.columns.name'),
      cell: (s) => s.name,
      sortKind: 'text',
      sortValue: (s) => s.name,
      filterValue: (s) => s.name,
    },
    {
      id: 'when',
      header: t('list.columns.when'),
      cell: (s) => <WindowLines schedule={s} />,
      sortKind: 'text',
      sortValue: (s) => s.windows[0]?.start_time,
    },
    {
      id: 'effect',
      header: t('list.columns.effect'),
      cell: (s) => <EffectCell schedule={s} />,
      sortKind: 'num',
      sortValue: (s) => (s.lockout_all ? -1 : s.category_count),
    },
    {
      id: 'applies_to',
      header: t('list.columns.applies_to'),
      cell: (s) => (s.is_global ? t('list.everyone') : t('list.scoped')),
      sortKind: 'text',
      sortValue: (s) => (s.is_global ? 0 : 1),
    },
    {
      id: 'actions',
      header: '',
      cell: (s) => (
        <Stack direction="row" spacing={1}>
          <Button size="small" component={RouterLink} to={`/schedules/${String(s.id)}`}>
            {t('common:actions.manage')}
          </Button>
          <Button
            size="small"
            title={t('list.copy_title')}
            disabled={copy.isPending}
            onClick={() => {
              copy.mutate(s.id);
            }}
          >
            {t('list.copy')}
          </Button>
          <Button
            size="small"
            color="error"
            onClick={async () => {
              const ok = await confirm({
                body: t('list.confirm_delete'),
                confirmLabel: t('common:actions.delete'),
              });
              if (ok) removeOne.mutate(s.id);
            }}
          >
            {t('common:actions.delete')}
          </Button>
        </Stack>
      ),
    },
  ];

  return (
    <SectionCard title={t('list.title', { count: data.items.length })}>
      <Hint>{t('list.hint')}</Hint>
      {data.items.length > 0 && (
        <>
          <BulkToolbar
            leading={<DownloadButton href="/schedules/export.csv" label={t('list.download')} />}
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
        </>
      )}
      <DataTable
        tableId="schedulesTable"
        ariaLabel={t('list.aria')}
        columns={columns}
        rows={data.items}
        getRowId={(s) => s.id}
        selectable
        selected={selected}
        onSelectedChange={setSelected}
        filterText={nameFilter}
        emptyText={t('list.empty')}
      />
    </SectionCard>
  );
}

function AddScheduleCard({ householdZone }: { householdZone: string }) {
  const { t } = useTranslation('schedules');
  const defaults: NewSchedule = {
    name: '',
    windows: [{ days: [], start_time: '21:00', end_time: '06:00' }],
    time_zone: householdZone,
    lockout_all: false,
    is_fallback: false,
  };
  const form = useForm<NewSchedule>({ defaultValues: defaults });
  const fieldErrors = useServerFieldErrors(form.setError, ['name', 'windows', 'time_zone']);
  const create = useActionMutation({
    mutationFn: schedulesApi.create,
    invalidate: SCHEDULE_INVALIDATE,
    onSuccess: () => {
      form.reset(defaults);
    },
    onError: fieldErrors,
  });
  return (
    <SectionCard title={t('add.title')}>
      <Stack
        component="form"
        spacing={1.5}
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
          sx={{ maxWidth: 360 }}
        />
        <WindowEditor control={form.control} error={form.formState.errors.windows?.message} />
        <ScheduleFlags
          control={form.control}
          timeZoneError={form.formState.errors.time_zone?.message}
        />
        <div>
          <Button type="submit" variant="contained" disabled={create.isPending}>
            {t('add.submit')}
          </Button>
        </div>
      </Stack>
      <Hint>{t('window.overnight_hint')}</Hint>
      <Hint>
        <Trans t={t} i18nKey="fallback_hint_list" components={RICH} />
      </Hint>
    </SectionCard>
  );
}

interface FlagsForm {
  time_zone: string;
  lockout_all: boolean;
  is_fallback: boolean;
}

/** Time zone, Full lockout and Fallback (shared by add and detail). */
export function ScheduleFlags<T extends FlagsForm>({
  control,
  timeZoneError,
}: {
  control: Control<T>;
  timeZoneError?: string;
}) {
  const { t } = useTranslation('schedules');
  const c = control as unknown as Control<FlagsForm>;
  return (
    <Stack
      direction={{ xs: 'column', md: 'row' }}
      spacing={1}
      useFlexGap
      sx={{ flexWrap: 'wrap', alignItems: { md: 'center' } }}
    >
      <Controller
        control={c}
        name="time_zone"
        render={({ field: { ref, ...field } }) => (
          <TimeZoneSelect
            {...field}
            inputRef={ref}
            error={!!timeZoneError}
            helperText={timeZoneError}
            sx={{ minWidth: 240 }}
          />
        )}
      />
      <Controller
        control={c}
        name="lockout_all"
        render={({ field }) => (
          <FormControlLabel
            label={t('fields.lockout')}
            control={
              <Checkbox
                checked={field.value}
                onChange={(e) => {
                  field.onChange(e.target.checked);
                }}
              />
            }
          />
        )}
      />
      <Controller
        control={c}
        name="is_fallback"
        render={({ field }) => (
          <FormControlLabel
            title={t('fields.fallback_title')}
            label={t('fields.fallback')}
            control={
              <Checkbox
                checked={field.value}
                onChange={(e) => {
                  field.onChange(e.target.checked);
                }}
              />
            }
          />
        )}
      />
    </Stack>
  );
}

export function GapsCard({ gaps }: { gaps: CoverageGap[] }) {
  const { t } = useTranslation('schedules');
  return (
    <SectionCard title={t('gaps.title')}>
      <Hint>
        <Trans t={t} i18nKey="gaps.hint" components={RICH} />
      </Hint>
      <CoverageGapsHint gaps={gaps}>
        {(spans, g) => (
          <>
            <strong>{g.label}</strong>
            {g.kind !== 'user' && ` (${t(`shift_card.kinds.${g.kind}`)})`}: {spans}
          </>
        )}
      </CoverageGapsHint>
    </SectionCard>
  );
}

function ShiftCard({ schedules }: { schedules: ScheduleSummary[] }) {
  const { t } = useTranslation('schedules');
  const lookups = useEntityLookups();
  const option = (kind: 'user' | 'group' | 'device', id: number, label: string) => ({
    id: `${kind}:${String(id)}`,
    label: t('shift_card.option', { label, kind: t(`shift_card.kinds.${kind}`) }),
  });
  const options: PickerOption<string>[] = [
    ...(lookups.data?.users ?? []).map((u) => option('user', u.id, u.label)),
    ...(lookups.data?.groups ?? []).map((g) => option('group', g.id, g.label)),
    ...(lookups.data?.devices ?? []).map((d) => option('device', d.id, d.label)),
  ];
  return (
    <SectionCard title={t('shift_card.title')}>
      <Hint>{t('shift_card.hint')}</Hint>
      <ShiftModeForm
        targetOptions={options}
        schedules={schedules.map((s) => ({ id: s.id, name: s.name }))}
        invalidate={SCHEDULE_INVALIDATE}
      />
    </SectionCard>
  );
}

function OverridesCard({ overrides }: { overrides: ActiveOverride[] }) {
  const { t } = useTranslation('schedules');
  const cancel = useActionMutation({
    mutationFn: overridesApi.cancel,
    invalidate: SCHEDULE_INVALIDATE,
  });
  const columns: Column<ActiveOverride>[] = [
    {
      id: 'forcing',
      header: t('overrides.forcing'),
      cell: (o) => o.schedule_name,
      sortKind: 'text',
      sortValue: (o) => o.schedule_name,
    },
    {
      id: 'for',
      header: t('overrides.for'),
      cell: (o) => o.target_label,
      sortKind: 'text',
      sortValue: (o) => o.target_label,
    },
    {
      id: 'until',
      header: t('overrides.until'),
      cell: (o) => <Timestamp value={o.expires_at} />,
      sortKind: 'date',
      sortValue: (o) => o.expires_at,
    },
    {
      id: 'actions',
      header: '',
      cell: (o) => (
        <Button
          size="small"
          color="error"
          disabled={cancel.isPending}
          onClick={() => {
            cancel.mutate(o.id);
          }}
        >
          {t('overrides.cancel')}
        </Button>
      ),
    },
  ];
  return (
    <SectionCard title={t('overrides.title', { count: overrides.length })}>
      <DataTable
        tableId="overridesTable"
        ariaLabel={t('overrides.aria')}
        columns={columns}
        rows={overrides}
        getRowId={(o) => o.id}
        emptyText=""
      />
    </SectionCard>
  );
}

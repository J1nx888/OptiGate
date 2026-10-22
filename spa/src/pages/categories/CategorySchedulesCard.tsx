import Button from '@mui/material/Button';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';

import { categoriesApi, type CategoryDetail, type OtherSchedule } from '@/api/endpoints/categories';
import type { ScheduleRow } from '@/api/endpoints/users';
import { AppLink } from '@/components/AppLink';
import { StatusChip } from '@/components/badges';
import { type Column, DataTable } from '@/components/DataTable';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useScheduleColumns } from '@/schedules/scheduleColumns';

import { CATEGORY_SCHEDULE_INVALIDATE } from './shared';

const SCHEDULES_LINK = { a: <AppLink to="/schedules" /> };

/** The schedules a category is blocked during (internal #256): who each is set
 *  for, its windows and flags, whether it is on now; add it to another
 *  schedule or take it out of one, one link at a time. Kept apart from
 *  "Blocked for" (blocked at all times). */
export function CategorySchedulesCard({ data }: { data: CategoryDetail }) {
  const { t } = useTranslation(['categories', 'schedules', 'common']);
  const id = data.category.id;
  const from = `category:${String(id)}`;
  const shared = useScheduleColumns<ScheduleRow>(from);
  const remove = useActionMutation({
    mutationFn: categoriesApi.removeFromSchedule,
    invalidate: CATEGORY_SCHEDULE_INVALIDATE,
  });
  // A list this size reaches AdGuard only as one household-wide switch, so
  // it is enforced only on a schedule set for Everyone.
  const notEnforced = (s: { is_global: boolean }) => data.over_threshold && !s.is_global;

  const columns: Column<ScheduleRow>[] = [
    {
      ...shared.name,
      cell: (s) => (
        <Stack spacing={0.5} sx={{ alignItems: 'flex-start' }}>
          {shared.name.cell(s)}
          {notEnforced(s) && (
            <StatusChip
              tone="pending"
              label={t('detail.schedules_not_enforced')}
              title={t('detail.schedules_not_enforced_title', { max: data.max_scoped })}
            />
          )}
        </Stack>
      ),
    },
    shared.when,
    shared.appliesTo,
    shared.now,
    {
      id: 'actions',
      header: '',
      cell: (s) => (
        <Button
          size="small"
          color="error"
          disabled={remove.isPending}
          aria-label={t('detail.schedules_remove_aria', { name: s.name })}
          onClick={() => {
            remove.mutate({ id, schedule_id: s.id });
          }}
        >
          {t('common:actions.remove')}
        </Button>
      ),
    },
  ];

  const none = data.schedules.length === 0 && data.other_schedules.length === 0;
  return (
    <SectionCard title={t('detail.schedules_title', { count: data.schedules.length })}>
      <Hint>{t('detail.schedules_hint', { name: data.category.name })}</Hint>
      {none ? (
        <Hint>
          <Trans t={t} i18nKey="detail.schedules_none_exist" components={SCHEDULES_LINK} />
        </Hint>
      ) : (
        <>
          <DataTable
            tableId="categorySchedulesTable"
            ariaLabel={t('detail.schedules_aria')}
            columns={columns}
            rows={data.schedules}
            getRowId={(s) => s.id}
            emptyText={t('detail.schedules_empty', { name: data.category.name })}
          />
          {data.schedules.some((s) => s.lockout_all) && (
            <Hint>{t('detail.schedules_lockout_hint')}</Hint>
          )}
          {data.other_schedules.length > 0 ? (
            <AddToScheduleForm
              key={data.other_schedules.map((s) => s.id).join(',')}
              id={id}
              options={data.other_schedules}
              notEnforced={notEnforced}
            />
          ) : (
            <Hint>{t('detail.schedules_in_all')}</Hint>
          )}
        </>
      )}
    </SectionCard>
  );
}

function AddToScheduleForm({
  id,
  options,
  notEnforced,
}: {
  id: number;
  options: OtherSchedule[];
  notEnforced: (s: OtherSchedule) => boolean;
}) {
  const { t } = useTranslation(['categories', 'schedules']);
  const [picked, setPicked] = useState<number | ''>('');
  const add = useActionMutation({
    mutationFn: categoriesApi.addToSchedule,
    invalidate: CATEGORY_SCHEDULE_INVALIDATE,
    onSuccess: () => {
      setPicked('');
    },
  });
  const flags = (s: OtherSchedule) =>
    [
      s.is_global && t('schedules:row.everyone'),
      s.lockout_all && t('schedules:full_lockout'),
      s.is_fallback && t('schedules:fallback'),
      notEnforced(s) && t('detail.schedules_everyone_only'),
    ].filter(Boolean);
  const chosen = options.find((s) => s.id === picked);
  return (
    <Stack
      component="form"
      direction={{ xs: 'column', md: 'row' }}
      spacing={1}
      useFlexGap
      noValidate
      aria-label={t('detail.schedules_add')}
      sx={{ alignItems: { md: 'center' } }}
      onSubmit={(e) => {
        e.preventDefault();
        if (picked !== '') add.mutate({ id, schedule_id: picked });
      }}
    >
      <TextField
        select
        size="small"
        label={t('detail.schedules_pick')}
        value={picked}
        onChange={(e) => {
          setPicked(e.target.value === '' ? '' : Number(e.target.value));
        }}
        sx={{ minWidth: 260 }}
      >
        {options.map((s) => {
          const f = flags(s);
          return (
            <MenuItem key={s.id} value={s.id} disabled={notEnforced(s)}>
              {f.length
                ? t('detail.schedules_option', { name: s.name, flags: f.join(', ') })
                : s.name}
            </MenuItem>
          );
        })}
      </TextField>
      <Button type="submit" variant="contained" disabled={picked === '' || add.isPending}>
        {t('detail.schedules_add')}
      </Button>
      {chosen?.lockout_all && <Hint>{t('detail.schedules_lockout_pick')}</Hint>}
    </Stack>
  );
}

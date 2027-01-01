import Button from '@mui/material/Button';
import { useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';

import { useEntityLookups } from '@/api/endpoints/lookups';
import { overridesApi } from '@/api/endpoints/overrides';
import {
  type ActiveOverride,
  schedulesApi,
  type SchedulesResponse,
  useSchedulesQuery,
} from '@/api/endpoints/schedules';
import type { CoverageGap, ScheduleSummary } from '@/api/endpoints/users';
import { CoverageGapsHint } from '@/components/CoverageGapsHint';
import { type Column, DataTable } from '@/components/DataTable';
import type { PickerOption } from '@/components/EntityPicker';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { ShiftModeForm } from '@/components/ShiftModeForm';
import { formatUntil } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { useActionMutation } from '@/hooks/useActionMutation';
import type { SeveralActions } from '@/pages/rules/ChangeSeveral';
import { FindBox } from '@/pages/rules/FindBox';
import { RuleFold } from '@/pages/rules/RuleFold';
import { RuleList } from '@/pages/rules/RuleList';
import { RuleListCard } from '@/pages/rules/RuleListCard';
import { useWho } from '@/pages/rules/useWho';
import { useScheduleWords } from '@/schedules/useScheduleWords';

import { AddScheduleForm } from './AddScheduleForm';
import { HolidaysCard } from './HolidaysCard';
import { RICH, SCHEDULE_INVALIDATE } from './shared';

/** The Rules page's Schedules: any override in force now, the list, then
 *  holidays (internal #276), "Shift mode now" and the coverage gaps, folded. */
export function SchedulesTab() {
  const { t } = useTranslation('schedules');
  const list = useSchedulesQuery();
  return (
    <QueryState query={list}>
      {(data) => (
        <>
          {data.active_overrides.length > 0 && <OverridesCard overrides={data.active_overrides} />}
          <ScheduleListCard data={data} />
          <HolidaysCard />
          {data.items.length > 0 && (
            <ShiftCard schedules={data.items} inForce={data.active_overrides.length} />
          )}
          {data.coverage_gaps.length > 0 && (
            <RuleFold
              section="schedule-gaps"
              title={t('gaps.title')}
              summary={t('gaps.summary', { count: data.coverage_gaps.length })}
            >
              <Gaps gaps={data.coverage_gaps} />
            </RuleFold>
          )}
        </>
      )}
    </QueryState>
  );
}

const SEVERAL: SeveralActions = {
  variant: 'block',
  downloadHref: '/schedules/export.csv',
  remove: schedulesApi.bulkDelete,
  setAccess: schedulesApi.bulkAccess,
  invalidate: SCHEDULE_INVALIDATE,
};

function ScheduleListCard({ data }: { data: SchedulesResponse }) {
  const { t } = useTranslation('schedules');
  const who = useWho();
  const words = useScheduleWords(data.household_time_zone);
  const [changing, setChanging] = useState(false);
  const [find, setFind] = useState('');
  const any = data.items.length > 0;
  return (
    <RuleListCard
      title={t('list.title', { count: data.items.length })}
      addLabel={t('add.title')}
      addForm={(close) => (
        <AddScheduleForm householdZone={data.household_time_zone} onAdded={close} />
      )}
    >
      <RuleList
        tableId="schedulesTable"
        label={t('list.aria')}
        nameHeader={t('list.name')}
        rows={data.items.map((s) => ({
          id: s.id,
          name: s.name,
          title: s.name,
          says: words(s),
          who: who(s.applies_to),
          to: `/schedules/${String(s.id)}`,
        }))}
        emptyText={t('list.empty')}
        filterText={find}
        find={any && <FindBox label={t('list.filter')} value={find} onChange={setFind} />}
        canChange={any}
        changing={changing}
        onChanging={setChanging}
        actions={SEVERAL}
      />
    </RuleListCard>
  );
}

/** Who has times that no schedule covers, and when. */
export function Gaps({ gaps }: { gaps: CoverageGap[] }) {
  const { t } = useTranslation('schedules');
  return (
    <>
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
    </>
  );
}

function ShiftCard({ schedules, inForce }: { schedules: ScheduleSummary[]; inForce: number }) {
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
    <RuleFold
      section="shift-mode"
      title={t('shift_card.title')}
      summary={inForce ? t('shift_card.on', { count: inForce }) : t('shift_card.off')}
    >
      <Hint>{t('shift_card.hint')}</Hint>
      <ShiftModeForm
        targetOptions={options}
        schedules={schedules.map((s) => ({ id: s.id, name: s.name }))}
        invalidate={SCHEDULE_INVALIDATE}
      />
    </RuleFold>
  );
}

function OverridesCard({ overrides }: { overrides: ActiveOverride[] }) {
  const { t } = useTranslation('schedules');
  const zone = useHouseholdZone();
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
      cell: (o) => formatUntil(o.expires_at, zone),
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

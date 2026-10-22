import Stack from '@mui/material/Stack';
import type { ReactNode } from 'react';
import { Trans, useTranslation } from 'react-i18next';

import type { BlockedCategoryRow, Blocking, ReachingSchedule } from '@/api/endpoints/users';
import { categoryHref, type ReachTarget } from '@/schedules/links';
import { useScheduleColumns, useViaLabel } from '@/schedules/scheduleColumns';

import { AppLink } from './AppLink';
import { type Column, DataTable } from './DataTable';
import { Hint, SectionCard } from './SectionCard';

const SCHEDULES_LINK = { a: <AppLink to="/schedules" /> };

/** Category names, each linked to its page, flagged when the server says
 *  it blocks less than it says (empty, or too large to scope). */
function CategoryNames({
  rows,
  from,
  suffix,
}: {
  rows: BlockedCategoryRow[];
  from: string;
  /** Extra text after a name, e.g. how it reaches them. */
  suffix?: (r: BlockedCategoryRow) => string | null;
}) {
  const { t } = useTranslation('schedules');
  return (
    <Stack
      component="span"
      direction="row"
      useFlexGap
      sx={{ display: 'inline-flex', flexWrap: 'wrap', columnGap: 1.5, rowGap: 0.5 }}
    >
      {rows.map((r) =>
        r.category ? (
          <span key={`${String(r.category.id)}-${String(r.schedule_id ?? 0)}`}>
            <AppLink to={categoryHref(r.category.id, from)}>{r.category.name}</AppLink>
            {suffix?.(r) && (
              <Hint component="span" sx={{ ml: 0.5 }}>
                {suffix(r)}
              </Hint>
            )}
            {r.note && (
              <Hint
                component="span"
                color="warning.main"
                sx={{ ml: 0.5 }}
                title={t(`blocked.notes.${r.note}_title`)}
              >
                {t('blocked.note_paren', { note: t(`blocked.notes.${r.note}`) })}
              </Hint>
            )}
          </span>
        ) : null,
      )}
    </Stack>
  );
}

/** What is blocked for a person, group or device, and through what (GH
 *  #256), the same card on all three pages: one line for the categories
 *  blocked at all times, then every schedule that reaches them with the
 *  categories it blocks named, how it reaches them and whether it is on
 *  now. Drawn from the server's `blocking` answer, never computed here. */
export function ScheduleReachCard({
  target,
  name,
  from,
  blocking,
  tableId,
  ignored = false,
  footer,
}: {
  target: ReachTarget;
  name: string;
  /** `?from=` for the schedule and category links, e.g. "user:3". */
  from: string;
  blocking: Blocking;
  tableId: string;
  /** Ignored (not filtered): none of this is enforced for it. */
  ignored?: boolean;
  /** Shown under the table, e.g. the person page's coverage gaps. */
  footer?: ReactNode;
}) {
  const { t } = useTranslation('schedules');
  const shared = useScheduleColumns<ReachingSchedule>(from);
  const via = useViaLabel(target);
  const blocked = blocking.blocked_categories;
  const schedules = blocking.schedules;
  const during = (id: number) => blocked.filter((r) => r.category && r.schedule_id === id);
  const always = blocked.filter((r) => r.category && r.schedule_id === null);
  // "Assigned to them" goes without saying; any other route is named.
  const alwaysVia = (r: BlockedCategoryRow) => {
    const others = r.via.filter((v) => v.kind !== 'assigned');
    return others.length ? t('reach.via_paren', { via: others.map(via).join(', ') }) : null;
  };

  const columns: Column<ReachingSchedule>[] = [
    shared.name,
    shared.when,
    {
      id: 'blocks',
      header: t('reach.columns.blocks'),
      cell: (s) => {
        if (s.lockout_all) return t('row.everything');
        const rows = during(s.id);
        return rows.length ? (
          <CategoryNames rows={rows} from={from} />
        ) : (
          <Hint component="span">{t('reach.blocks_none')}</Hint>
        );
      },
      sortKind: 'num',
      sortValue: (s) => (s.lockout_all ? -1 : s.category_count),
    },
    {
      id: 'via',
      header: t('reach.columns.through'),
      cell: (s) => s.via.map((v) => <div key={JSON.stringify(v)}>{via(v)}</div>),
    },
    shared.now,
  ];

  return (
    <SectionCard title={t('reach.title', { count: schedules.length })}>
      {ignored && (
        <Hint role="status" color="warning.main">
          {t('blocked.ignored', { name })}
        </Hint>
      )}
      <Hint>
        {always.length ? (
          <>
            <strong>{t('reach.always_label')}</strong>{' '}
            <CategoryNames rows={always} from={from} suffix={alwaysVia} />
          </>
        ) : (
          t('reach.always_none', { name })
        )}
      </Hint>
      {schedules.length ? (
        <>
          <DataTable
            tableId={tableId}
            ariaLabel={t('reach.aria')}
            columns={columns}
            rows={schedules}
            getRowId={(s) => s.id}
            emptyText=""
          />
          <Hint>{t(`reach.hint_${target}`, { name })}</Hint>
          {footer}
        </>
      ) : (
        <Hint>
          <Trans t={t} i18nKey="reach.none" values={{ name }} components={SCHEDULES_LINK} />
        </Hint>
      )}
    </SectionCard>
  );
}

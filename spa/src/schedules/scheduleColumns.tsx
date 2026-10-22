import { useTranslation } from 'react-i18next';

import type { ScheduleRow, ScheduleVia } from '@/api/endpoints/users';
import type { Column } from '@/components/DataTable';

import type { ReachTarget } from './links';
import { NowMarker, ScheduleName, ScheduleTargets, ScheduleWhen } from './ScheduleCells';

/** How a schedule or category reaches a person, group or device. */
export function useViaLabel(target: ReachTarget) {
  const { t } = useTranslation('schedules');
  return (v: ScheduleVia) => {
    switch (v.kind) {
      case 'everyone':
        return t('via.everyone');
      case 'assigned':
        return t(`via.assigned_${target}`);
      case 'device':
        return t('via.device', { name: v.device_name });
      case 'person':
        return t('via.person', { name: v.person_name });
      case 'group':
        return t('via.group', { name: v.group_name });
    }
  };
}

/** The columns every schedule table shares (internal #256), so the category
 *  page and the person, group and device pages draw a schedule the same
 *  way: name and flags, windows, who it is set for, and Active now. */
export function useScheduleColumns<T extends ScheduleRow>(from?: string) {
  const { t } = useTranslation('schedules');
  const name: Column<T> = {
    id: 'name',
    header: t('row.columns.schedule'),
    cell: (s) => <ScheduleName schedule={s} from={from} />,
    sortKind: 'text',
    sortValue: (s) => s.name,
  };
  const when: Column<T> = {
    id: 'when',
    header: t('row.columns.when'),
    cell: (s) => <ScheduleWhen windows={s.windows} zone={s.time_zone} />,
  };
  const appliesTo: Column<T> = {
    id: 'applies_to',
    header: t('row.columns.applies_to'),
    cell: (s) => <ScheduleTargets targets={s.targets} />,
    sortKind: 'num',
    // Everyone first, then by how many it names.
    sortValue: (s) =>
      s.targets.everyone
        ? -1
        : s.targets.users.length + s.targets.groups.length + s.targets.devices.length,
  };
  const now: Column<T> = {
    id: 'now',
    header: t('row.columns.now'),
    cell: (s) => <NowMarker on={s.on_now} until={s.until} shifted={s.shifted} />,
    sortKind: 'num',
    sortValue: (s) => (s.on_now ? 1 : 0),
  };
  return { name, when, appliesTo, now };
}

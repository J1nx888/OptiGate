import { useTranslation } from 'react-i18next';

import type { BlockedCategoryRow } from '@/api/endpoints/users';
import type { ReachTarget } from '@/schedules/links';
import { useViaLabel } from '@/schedules/scheduleColumns';

import { CategoryNames } from './CategoryNames';
import { Hint } from './SectionCard';

/** One line: the categories blocked for a person, group or device at all
 *  times, and how each reaches them. */
export function AlwaysBlocked({
  target,
  name,
  from,
  blocked,
}: {
  target: ReachTarget;
  name: string;
  /** `?from=` for the category links. */
  from: string;
  blocked: BlockedCategoryRow[];
}) {
  const { t } = useTranslation('schedules');
  const via = useViaLabel(target);
  const always = blocked.filter((r) => r.category && r.schedule_id === null);
  // "Assigned to them" goes without saying; any other route is named.
  const alwaysVia = (r: BlockedCategoryRow) => {
    const others = r.via.filter((v) => v.kind !== 'assigned');
    return others.length ? t('reach.via_paren', { via: others.map(via).join(', ') }) : null;
  };
  return (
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
  );
}

import { Trans, useTranslation } from 'react-i18next';

import type { Blocking } from '@/api/endpoints/users';
import { AlwaysBlocked } from '@/components/AlwaysBlocked';
import { AppLink } from '@/components/AppLink';
import { HolidayNote } from '@/components/HolidayNote';
import { Hint, SectionCard } from '@/components/SectionCard';
import { rulesPath } from '@/pages/rules/sections';
import { ReachingSchedules } from '@/pages/schedules/ReachingSchedules';

const SCHEDULES_LINK = { a: <AppLink to={rulesPath('schedules')} /> };

/** The schedules that reach a device or group, and what is blocked for it
 *  whatever the time. */
export function BlocksCard({
  target,
  id,
  name,
  blocking,
  notFiltered,
}: {
  target: 'device' | 'group';
  id: number;
  name: string;
  blocking: Blocking;
  /** None of this is enforced for it then. */
  notFiltered: boolean;
}) {
  const { t } = useTranslation('devices');
  const from = `${target}:${String(id)}`;
  return (
    <SectionCard title={t('blocks.title')}>
      {notFiltered && <strong>{t('blocks.not_filtered', { name })}</strong>}
      {blocking.holiday && <HolidayNote holiday={blocking.holiday} from={from} />}
      {blocking.schedules.length ? (
        <ReachingSchedules from={from} blocking={blocking} />
      ) : (
        <Hint>
          <Trans t={t} i18nKey="blocks.none" values={{ name }} components={SCHEDULES_LINK} />
        </Hint>
      )}
      <AlwaysBlocked
        target={target}
        name={name}
        from={from}
        blocked={blocking.blocked_categories}
      />
    </SectionCard>
  );
}

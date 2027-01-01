import Stack from '@mui/material/Stack';
import { Trans, useTranslation } from 'react-i18next';

import { useMetaQuery } from '@/api/endpoints/meta';
import type { UserDetail } from '@/api/endpoints/users';
import { EMPTY_ACCESS } from '@/components/accessSelection';
import { AlwaysBlocked } from '@/components/AlwaysBlocked';
import { AppLink } from '@/components/AppLink';
import { CoverageGapsHint } from '@/components/CoverageGapsHint';
import { HolidayNote } from '@/components/HolidayNote';
import { QueryState } from '@/components/QueryState';
import { Hint } from '@/components/SectionCard';
import { rulesPath } from '@/pages/rules/sections';
import { RuleListCard } from '@/pages/rules/RuleListCard';
import { AddScheduleForm } from '@/pages/schedules/AddScheduleForm';
import { ReachingSchedules } from '@/pages/schedules/ReachingSchedules';

const SCHEDULES_LINK = { a: <AppLink to={rulesPath('schedules')} /> };
const STRONG = { strong: <strong /> };

/** When a child has internet: their schedules, what is blocked whatever
 *  the time, and the hours no schedule covers. */
export function SchedulesTab({ data }: { data: UserDetail }) {
  const { t } = useTranslation('users');
  const meta = useMetaQuery();
  const householdZone = meta.data?.household_time_zone;
  const { id, display_name: name } = data.user;
  const from = `user:${String(id)}`;
  return (
    <RuleListCard
      title={t('schedules.title', { name })}
      addLabel={t('schedules.add')}
      addForm={(close) =>
        // The form starts with the household's zone, so it waits for that.
        householdZone ? (
          <AddScheduleForm
            householdZone={householdZone}
            access={{ ...EMPTY_ACCESS, user_ids: [id] }}
            onAdded={close}
          />
        ) : (
          <QueryState query={meta}>{() => null}</QueryState>
        )
      }
    >
      {data.holiday && <HolidayNote holiday={data.holiday} from={from} />}
      {data.schedules.length ? (
        <ReachingSchedules from={from} blocking={data} />
      ) : (
        <Hint>
          <Trans t={t} i18nKey="schedules.none" values={{ name }} components={SCHEDULES_LINK} />
        </Hint>
      )}
      <Stack spacing={1} sx={{ mt: 1 }}>
        <AlwaysBlocked target="person" name={name} from={from} blocked={data.blocked_categories} />
        <CoverageGapsHint gaps={data.schedule_gaps}>
          {(spans) => (
            <Trans t={t} i18nKey="schedules.gaps" values={{ spans, name }} components={STRONG} />
          )}
        </CoverageGapsHint>
      </Stack>
    </RuleListCard>
  );
}

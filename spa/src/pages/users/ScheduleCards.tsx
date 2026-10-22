import List from '@mui/material/List';
import ListItem from '@mui/material/ListItem';
import Stack from '@mui/material/Stack';
import { Trans, useTranslation } from 'react-i18next';

import type { UserDetail } from '@/api/endpoints/users';
import { AppLink } from '@/components/AppLink';
import { StatusChip } from '@/components/badges';
import { CoverageGapsHint } from '@/components/CoverageGapsHint';
import { ScheduleReachCard } from '@/components/ScheduleReachCard';
import { Hint, SectionCard } from '@/components/SectionCard';

const SCHEDULES_LINK = { a: <AppLink to="/schedules" />, strong: <strong /> };

/** "Active right now": the schedules in effect for this person this minute. */
export function ActiveNowCard({
  name,
  schedules,
}: {
  name: string;
  schedules: UserDetail['active_schedules'];
}) {
  const { t } = useTranslation(['users', 'schedules']);
  return (
    <SectionCard title={t('active.title')}>
      {schedules.length ? (
        <List dense disablePadding>
          {schedules.map((s) => (
            <ListItem key={s.id} disableGutters>
              <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
                <strong>{s.name}</strong>
                {s.lockout_all ? (
                  <StatusChip tone="blocked" label={t('schedules:full_lockout')} />
                ) : (
                  <StatusChip tone="neutral" label={t('schedules:category_block')} />
                )}
              </Stack>
            </ListItem>
          ))}
        </List>
      ) : (
        <Hint>{t('active.none', { name })}</Hint>
      )}
      <Hint>
        <Trans t={t} i18nKey="active.hint" values={{ name }} components={SCHEDULES_LINK} />
      </Hint>
    </SectionCard>
  );
}

/** The shared Schedules card (internal #256), with the person's coverage gaps. */
export function UserSchedulesCard({ data }: { data: UserDetail }) {
  const { t } = useTranslation('users');
  const name = data.user.display_name;
  return (
    <ScheduleReachCard
      target="person"
      name={name}
      from={`user:${String(data.user.id)}`}
      blocking={data}
      tableId="userSchedulesTable"
      footer={
        <CoverageGapsHint gaps={data.schedule_gaps}>
          {(spans) => (
            <Trans
              t={t}
              i18nKey="schedules.gaps"
              values={{ spans, name }}
              components={SCHEDULES_LINK}
            />
          )}
        </CoverageGapsHint>
      }
    />
  );
}

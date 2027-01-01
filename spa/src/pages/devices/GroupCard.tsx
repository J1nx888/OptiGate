import Box from '@mui/material/Box';
import { useTranslation } from 'react-i18next';

import type { GroupDetail } from '@/api/endpoints/devices';
import { ActiveOverrideCard } from '@/components/ActiveOverrideCard';
import { Hint } from '@/components/SectionCard';
import { SectionNesting } from '@/components/sectionNesting';
import { RightNow } from '@/pages/home/RightNow';
import { DialogButton } from '@/pages/users/DialogButton';
import { UseSchedule } from '@/pages/users/UseSchedule';

import { GroupPauseButton } from './GroupPauseButton';
import { sentences } from './sentences';
import { DEVICE_INVALIDATE } from './shared';
import { groupException, groupIsPausable } from './status';
import { TopCard } from './TopCard';
import { useDeleteGroup } from './useDeleteGroup';

/** The top of a group's page. */
export function GroupCard({ data }: { data: GroupDetail }) {
  const { t } = useTranslation(['devices', 'users']);
  const { group, pause, active_override: override } = data;
  const { id, name } = group;
  const exception = groupException(group, pause);
  const online = data.members.filter((member) => member.online).length;
  return (
    <TopCard
      name={name}
      exception={exception}
      deletion={useDeleteGroup(group)}
      facts={sentences([
        t('groups.devices', { count: data.members.length }),
        online > 0 && t('group.online', { count: online }),
      ])}
      actions={
        <>
          {groupIsPausable(group, pause) && (
            <GroupPauseButton id={id} name={name} pause={pause} primary />
          )}
          {!override && !group.ignored && (
            <DialogButton label={t('users:child.use_schedule')}>
              <UseSchedule
                target={`group:${String(id)}`}
                name={name}
                schedules={data.override_schedules}
                invalidate={DEVICE_INVALIDATE}
              />
            </DialogButton>
          )}
        </>
      }
    >
      {group.ignored ? (
        <Hint>{t('now.not_filtered')}</Hint>
      ) : (
        <RightNow child={{ pause, schedules: data.on_now }} />
      )}
      {override && (
        <Box sx={{ mt: 2 }}>
          <SectionNesting.Provider value>
            <ActiveOverrideCard override={override} name={name} invalidate={DEVICE_INVALIDATE} />
          </SectionNesting.Provider>
        </Box>
      )}
    </TopCard>
  );
}

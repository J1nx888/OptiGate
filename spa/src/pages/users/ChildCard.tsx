import Box from '@mui/material/Box';
import Card from '@mui/material/Card';
import CardContent from '@mui/material/CardContent';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import { useMessageLogQuery } from '@/api/endpoints/phoneMessages';
import { type UserDetail, userKeys } from '@/api/endpoints/users';
import { ActiveOverrideCard } from '@/components/ActiveOverrideCard';
import { MoreMenu } from '@/components/MoreMenu';
import { PersonMessagesCard } from '@/components/PhoneMessages';
import { SectionNesting } from '@/components/sectionNesting';
import { MoreTimeButton } from '@/pages/home/MoreTimeButton';
import { PauseButton } from '@/pages/home/PauseButton';
import { RightNow } from '@/pages/home/RightNow';

import { DialogButton } from './DialogButton';
import { SeenLately } from './SeenLately';
import { useDeleteChild } from './useDeleteChild';
import { UseSchedule } from './UseSchedule';

/** The top of a child's page: what is on for them, whether they are online,
 *  and what a parent does most. */
export function ChildCard({ data, asOf }: { data: UserDetail; asOf: number }) {
  const { t } = useTranslation(['users', 'home']);
  const { id, display_name: name } = data.user;
  const invalidate = [userKeys.detail(id)];
  const phones = useMessageLogQuery({ kind: 'person', id }).data?.phones ?? 0;

  return (
    <Card sx={{ mb: 2 }}>
      <CardContent sx={{ '&:last-child': { pb: 2 } }}>
        <Stack
          direction="row"
          useFlexGap
          sx={{ flexWrap: 'wrap', gap: 1, justifyContent: 'space-between' }}
        >
          <Box sx={{ minWidth: 0, overflowWrap: 'anywhere' }}>
            <Typography variant="h5" component="h1">
              {name}
            </Typography>
            <RightNow child={data.now} then={data.now.then} />
          </Box>
          <Stack direction="row" sx={{ gap: 1, alignItems: 'flex-start' }}>
            <SeenLately devices={data.devices} asOf={asOf} />
            <MoreMenu name={name} deletion={useDeleteChild(data)} />
          </Stack>
        </Stack>
        {data.active_override && (
          <Box sx={{ mt: 2 }}>
            <SectionNesting.Provider value>
              <ActiveOverrideCard
                override={data.active_override}
                name={name}
                invalidate={invalidate}
              />
            </SectionNesting.Provider>
          </Box>
        )}
        <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1, mt: 2 }}>
          <PauseButton child={data.now} primary />
          <MoreTimeButton child={data.now} />
          {!data.active_override && (
            <DialogButton label={t('child.use_schedule')}>
              <UseSchedule
                target={`user:${String(id)}`}
                name={name}
                schedules={data.override_schedules}
                invalidate={invalidate}
              />
            </DialogButton>
          )}
          {phones > 0 && (
            <DialogButton label={t('child.message')}>
              <PersonMessagesCard userId={id} name={name} />
            </DialogButton>
          )}
        </Stack>
      </CardContent>
    </Card>
  );
}

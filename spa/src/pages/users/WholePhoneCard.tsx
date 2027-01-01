import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  AWAY_INVALIDATE,
  awayApi,
  type ManagedLimits,
  type PhoneAppLists,
} from '@/api/endpoints/awayFromHome';
import { AtHomeOnly } from '@/components/AtHomeOnly';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { ApprovalsSwitch } from '@/pages/devices/ApprovalsSwitch';
import { BedtimeAppsSection } from '@/pages/devices/BedtimeApps';
import { DayFields } from '@/pages/devices/DayFields';
import { asText, parseMinutes } from '@/pages/devices/limitMinutes';
import { ListRows } from '@/components/rows/ListRow';

import { ChangeRow } from '@/components/rows/ChangeRow';
import { useDayLimitsText } from './useDayLimitsText';

/** What holds for a child's whole phone, whichever app is open. */
export function WholePhoneCard({
  deviceId,
  name,
  approvals,
  limits,
  bedtime,
}: {
  deviceId: number;
  name: string;
  approvals: boolean;
  limits: ManagedLimits;
  bedtime: PhoneAppLists;
}) {
  const { t } = useTranslation('users');
  const dayLimits = useDayLimitsText();
  return (
    <SectionCard title={t('apps.whole.title')}>
      <ListRows label={t('apps.whole.title')}>
        <ChangeRow title={t('apps.whole.time')} state={dayLimits(limits.days)}>
          <DayLimitsForm key={limits.days.join()} deviceId={deviceId} name={name} limits={limits} />
        </ChangeRow>
        <ChangeRow
          title={t('apps.whole.bedtime')}
          state={
            bedtime.apps.length
              ? bedtime.apps.map((app) => app.label).join(', ')
              : t('apps.whole.bedtime_none')
          }
        >
          <BedtimeAppsSection deviceId={deviceId} person={name} bedtime={bedtime} />
        </ChangeRow>
        <ChangeRow
          title={t('apps.whole.approvals')}
          state={t(approvals ? 'apps.whole.approvals_on' : 'apps.whole.approvals_off')}
        >
          <AtHomeOnly>
            <Stack spacing={1}>
              <ApprovalsSwitch deviceId={deviceId} person={name} on={approvals} />
            </Stack>
          </AtHomeOnly>
        </ChangeRow>
      </ListRows>
    </SectionCard>
  );
}

/** The minutes for each day of the week; the apps' own limits stay as they are. */
function DayLimitsForm({
  deviceId,
  name,
  limits,
}: {
  deviceId: number;
  name: string;
  limits: ManagedLimits;
}) {
  const { t } = useTranslation(['users', 'common']);
  const saved = limits.days.map(asText);
  const [days, setDays] = useState(saved);
  const save = useActionMutation({ mutationFn: awayApi.changeLimits, invalidate: AWAY_INVALIDATE });
  const parsed = days.map(parseMinutes);
  const changed = days.some((text, weekday) => text !== saved[weekday]);
  return (
    <Stack spacing={1.5}>
      <Hint>{t('apps.whole.time_hint', { name })}</Hint>
      <DayFields days={days} onChange={setDays} />
      <Box>
        <Button
          variant="contained"
          disabled={save.isPending || !changed || parsed.includes(undefined)}
          onClick={() => {
            save.mutate({ deviceId, days: parsed.map((minutes) => minutes ?? null) });
          }}
        >
          {t('common:actions.save')}
        </Button>
      </Box>
    </Stack>
  );
}

import Stack from '@mui/material/Stack';
import type { QueryKey } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';

import type { UserDetail } from '@/api/endpoints/users';
import { AppLink } from '@/components/AppLink';
import { Hint } from '@/components/SectionCard';
import { ShiftModeForm } from '@/components/ShiftModeForm';
import { rulesPath } from '@/pages/rules/sections';

const SCHEDULES_LINK = { a: <AppLink to={rulesPath('schedules')} /> };

/** Puts another schedule on for a while. Without one to choose, it says why
 *  and where to add one. */
export function UseSchedule({
  target,
  name,
  schedules,
  invalidate,
}: {
  /** "user:3" or "group:2". */
  target: string;
  name: string;
  schedules: UserDetail['override_schedules'];
  invalidate: QueryKey[];
}) {
  const { t } = useTranslation(['users', 'schedules']);
  if (!schedules.length) {
    return (
      <Hint>
        <Trans t={t} i18nKey="no_schedule_to_use" values={{ name }} components={SCHEDULES_LINK} />
      </Hint>
    );
  }
  return (
    <Stack spacing={1.5}>
      <Hint>{t('schedules:shift_card.hint_for', { name })}</Hint>
      <ShiftModeForm target={target} schedules={schedules} invalidate={invalidate} />
    </Stack>
  );
}

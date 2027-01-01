import Chip from '@mui/material/Chip';
import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import type { HolidayToday } from '@/api/endpoints/holidays';
import { holidayHref } from '@/schedules/links';
import { dayName } from '@/schedules/windowLabel';

import { Hint } from './SectionCard';

/** "Snow Day: behaving like Sunday" (internal #276): the holiday they are on
 *  today, linked to its page. */
export function HolidayNote({ holiday, from }: { holiday: HolidayToday; from: string }) {
  const { t } = useTranslation('schedules');
  const day = dayName(holiday.day_type);
  return (
    <Stack
      role="status"
      direction="row"
      spacing={1}
      useFlexGap
      sx={{ alignItems: 'center', flexWrap: 'wrap', mb: 1 }}
    >
      <Chip
        size="small"
        color="primary"
        clickable
        component={RouterLink}
        to={holidayHref(holiday.id, from)}
        label={t('holiday_note.chip', { name: holiday.name, day })}
      />
      <Hint component="span">{t('holiday_note.hint', { day })}</Hint>
    </Stack>
  );
}

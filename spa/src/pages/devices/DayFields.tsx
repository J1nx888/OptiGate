import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { Info } from 'luxon';
import { useTranslation } from 'react-i18next';

import { Hint } from '@/components/SectionCard';

import { parseMinutes } from './limitMinutes';

/** The whole phone's minutes for each day of the week, as typed, Monday first. */
export function DayFields({
  days,
  onChange,
}: {
  days: string[];
  onChange: (days: string[]) => void;
}) {
  const { t } = useTranslation('away');
  const dayNames = Info.weekdays('long');
  return (
    <>
      <Hint>{t('limits.days_hint')}</Hint>
      <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1 }}>
        {days.map((text, weekday) => (
          <TextField
            key={dayNames[weekday]}
            size="small"
            label={dayNames[weekday]}
            value={text}
            error={parseMinutes(text) === undefined}
            onChange={(e) => {
              onChange(days.map((d, i) => (i === weekday ? e.target.value : d)));
            }}
            slotProps={{ htmlInput: { inputMode: 'numeric' } }}
            sx={{ width: 120 }}
          />
        ))}
      </Stack>
    </>
  );
}

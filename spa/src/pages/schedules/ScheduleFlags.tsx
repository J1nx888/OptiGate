import Stack from '@mui/material/Stack';
import { type Control, Controller } from 'react-hook-form';
import { useTranslation } from 'react-i18next';

import { RhfCheckbox } from '@/components/form/RhfCheckbox';

import { TimeZoneSelect } from './TimeZoneSelect';

interface FlagsForm {
  time_zone: string;
  lockout_all: boolean;
  is_fallback: boolean;
}

/** The time zone, "No internet at all" and the fallback tick (shared by add and detail). */
export function ScheduleFlags<T extends FlagsForm>({
  control,
  timeZoneError,
}: {
  control: Control<T>;
  timeZoneError?: string;
}) {
  const { t } = useTranslation('schedules');
  const c = control as unknown as Control<FlagsForm>;
  return (
    <Stack
      direction={{ xs: 'column', md: 'row' }}
      spacing={1}
      useFlexGap
      sx={{ flexWrap: 'wrap', alignItems: { md: 'center' } }}
    >
      <Controller
        control={c}
        name="time_zone"
        render={({ field: { ref, ...field } }) => (
          <TimeZoneSelect
            {...field}
            inputRef={ref}
            error={!!timeZoneError}
            helperText={timeZoneError}
            sx={{ minWidth: 240 }}
          />
        )}
      />
      <RhfCheckbox control={c} name="lockout_all" label={t('fields.lockout')} />
      <RhfCheckbox
        control={c}
        name="is_fallback"
        label={t('fields.fallback')}
        title={t('fields.fallback_title')}
      />
    </Stack>
  );
}

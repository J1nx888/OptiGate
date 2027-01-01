import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import { type NewSchedule, schedulesApi } from '@/api/endpoints/schedules';
import type { AccessSelection } from '@/api/types';
import { RhfTextField } from '@/components/form/RhfTextField';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

import { ScheduleFlags } from './ScheduleFlags';
import { RICH, SCHEDULE_INVALIDATE } from './shared';
import { WindowEditor } from './WindowEditor';

/** Adds a schedule: its name, times and what it does. */
export function AddScheduleForm({
  householdZone,
  access,
  onAdded,
}: {
  householdZone: string;
  /** Who it is for. Left out, it is for no one until its page says so. */
  access?: AccessSelection;
  onAdded: () => void;
}) {
  const { t } = useTranslation('schedules');
  const defaults: NewSchedule = {
    name: '',
    windows: [{ days: [], start_time: '21:00', end_time: '06:00' }],
    time_zone: householdZone,
    lockout_all: false,
    is_fallback: false,
  };
  const form = useForm<NewSchedule>({ defaultValues: defaults });
  const fieldErrors = useServerFieldErrors(form.setError, ['name', 'windows', 'time_zone']);
  const create = useActionMutation({
    mutationFn: schedulesApi.create,
    invalidate: SCHEDULE_INVALIDATE,
    onSuccess: onAdded,
    onError: fieldErrors,
  });
  return (
    <Stack spacing={1.5}>
      <Stack
        component="form"
        spacing={1.5}
        noValidate
        aria-label={t('add.title')}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            create.mutate(access ? { ...v, access } : v);
          })(e)
        }
      >
        <RhfTextField
          control={form.control}
          name="name"
          size="small"
          label={t('add.name')}
          placeholder={t('add.name_placeholder')}
          rules={{ required: t('required') }}
          sx={{ maxWidth: 360 }}
        />
        <WindowEditor control={form.control} error={form.formState.errors.windows?.message} />
        <ScheduleFlags
          control={form.control}
          timeZoneError={form.formState.errors.time_zone?.message}
        />
        <div>
          <Button type="submit" variant="contained" disabled={create.isPending}>
            {t('add.submit')}
          </Button>
        </div>
      </Stack>
      <Hint>{t('window.overnight_hint')}</Hint>
      <Hint>
        <Trans t={t} i18nKey="fallback_hint_list" components={RICH} />
      </Hint>
    </Stack>
  );
}

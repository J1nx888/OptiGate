import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import { type SettingsView, settingsApi } from '@/api/endpoints/settings';
import { AppLink } from '@/components/AppLink';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';
import { rulesPath } from '@/pages/rules/sections';
import { TimeZoneSelect } from '@/pages/schedules/TimeZoneSelect';

import { SETTINGS_INVALIDATE } from './shared';

/** The household time zone. */
export function TimeZoneSetting({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  const h = data.household;
  const form = useForm<{ household_time_zone: string }>({
    defaultValues: { household_time_zone: h.household_time_zone },
  });
  const fieldErrors = useServerFieldErrors(form.setError, ['household_time_zone']);
  const save = useActionMutation({
    mutationFn: settingsApi.saveHousehold,
    invalidate: SETTINGS_INVALIDATE,
    onError: fieldErrors,
  });
  return (
    <Stack
      component="form"
      aria-label={t('household.zone_title')}
      spacing={1}
      noValidate
      onSubmit={(e) =>
        void form.handleSubmit((values) => {
          save.mutate({ household_time_zone: values.household_time_zone });
        })(e)
      }
    >
      <Hint>
        <Trans
          t={t}
          i18nKey="household.zone_hint"
          components={{ a: <AppLink to={rulesPath('schedules')} /> }}
        />
      </Hint>
      <Controller
        control={form.control}
        name="household_time_zone"
        render={({ field, fieldState }) => (
          <TimeZoneSelect
            label={t('household.zone')}
            value={field.value}
            onChange={(e) => {
              field.onChange(e.target.value);
            }}
            error={Boolean(fieldState.error)}
            helperText={fieldState.error?.message}
            sx={{ maxWidth: 320 }}
          />
        )}
      />
      <div>
        <Button type="submit" variant="contained" disabled={save.isPending}>
          {t('household.save')}
        </Button>
      </div>
    </Stack>
  );
}

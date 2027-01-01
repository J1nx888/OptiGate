import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useForm } from 'react-hook-form';
import { useTranslation } from 'react-i18next';

import { AWAY_INVALIDATE, awayApi, type AwaySetup } from '@/api/endpoints/awayFromHome';
import { RhfCheckbox } from '@/components/form/RhfCheckbox';
import { RhfTextField } from '@/components/form/RhfTextField';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

import { FIELD_WIDTH } from './layout';

interface SetupValues {
  enabled: boolean;
  endpoint: string;
  range: string;
  not_seen_minutes: string;
  asleep_minutes: string;
}

/** Whether devices are protected away from home, and how they reach the box. */
export function SetupForm({ setup }: { setup: AwaySetup }) {
  const { t } = useTranslation('away');
  const form = useForm<SetupValues>({
    defaultValues: {
      enabled: setup.enabled,
      endpoint: setup.endpoint,
      range: setup.range,
      not_seen_minutes: String(setup.not_seen_minutes),
      asleep_minutes: String(setup.asleep_minutes),
    },
  });
  const fieldErrors = useServerFieldErrors(form.setError, [
    'endpoint',
    'range',
    'not_seen_minutes',
    'asleep_minutes',
  ]);
  const save = useActionMutation({
    mutationFn: awayApi.saveSetup,
    invalidate: AWAY_INVALIDATE,
    onError: fieldErrors,
  });
  return (
    <form
      aria-label={t('settings.protection')}
      noValidate
      onSubmit={(e) =>
        void form.handleSubmit((values) => {
          save.mutate({
            ...values,
            not_seen_minutes: Number(values.not_seen_minutes),
            asleep_minutes: Number(values.asleep_minutes),
          });
        })(e)
      }
    >
      <Stack spacing={2} sx={{ alignItems: 'flex-start' }}>
        <RhfCheckbox control={form.control} name="enabled" label={t('setup.enabled')} />
        {!setup.enabled && <Hint>{t('setup.off_hint')}</Hint>}
        <RhfTextField
          control={form.control}
          name="endpoint"
          label={t('setup.endpoint')}
          helperText={t('setup.endpoint_hint', { port: setup.default_port })}
          sx={{ maxWidth: FIELD_WIDTH }}
          fullWidth
        />
        <RhfTextField
          control={form.control}
          name="range"
          label={t('setup.range')}
          helperText={t('setup.range_hint')}
          sx={{ maxWidth: FIELD_WIDTH }}
          fullWidth
        />
        <RhfTextField
          control={form.control}
          name="not_seen_minutes"
          type="number"
          label={t('setup.not_seen')}
          helperText={t('setup.not_seen_hint')}
          sx={{ maxWidth: FIELD_WIDTH }}
          fullWidth
        />
        <RhfTextField
          control={form.control}
          name="asleep_minutes"
          type="number"
          label={t('setup.asleep')}
          helperText={t('setup.asleep_hint')}
          sx={{ maxWidth: FIELD_WIDTH }}
          fullWidth
        />
        <Button type="submit" variant="contained" disabled={save.isPending}>
          {t('setup.save')}
        </Button>
      </Stack>
    </form>
  );
}

import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useForm } from 'react-hook-form';
import { useTranslation } from 'react-i18next';

import {
  AWAY_INVALIDATE,
  awayApi,
  type ParentAlertsInput,
  type ParentAlertsView,
} from '@/api/endpoints/awayFromHome';
import { RhfTextField } from '@/components/form/RhfTextField';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

import { FIELD_WIDTH } from './layout';

interface AlertsValues {
  server: string;
  topic: string;
  token: string;
}

/** Where the parents' alerts go. */
export function AlertsForm({ alerts }: { alerts: ParentAlertsView }) {
  const { t } = useTranslation('away');
  const form = useForm<AlertsValues>({
    defaultValues: { server: alerts.server, topic: '', token: '' },
  });
  const fieldErrors = useServerFieldErrors(form.setError, ['server', 'topic', 'token']);
  const save = useActionMutation({
    mutationFn: awayApi.saveAlerts,
    invalidate: AWAY_INVALIDATE,
    onError: fieldErrors,
    onSuccess: () => {
      form.reset({ server: form.getValues('server'), topic: '', token: '' });
    },
  });
  const test = useActionMutation({ mutationFn: awayApi.testAlert });
  // A blank field keeps what is stored: the page never sees it.
  const input = (values: AlertsValues): ParentAlertsInput => ({
    server: values.server,
    ...(values.topic.trim() && { topic: values.topic }),
    ...(values.token.trim() && { token: values.token }),
  });
  const storedHint = (set: boolean) => (set ? t('alerts.saved_hidden') : t('alerts.not_set'));
  return (
    <>
      <Hint>{t('alerts.what')}</Hint>
      <form
        aria-label={t('settings.alerts')}
        noValidate
        onSubmit={(e) =>
          void form.handleSubmit((values) => {
            save.mutate(input(values));
          })(e)
        }
      >
        <Stack spacing={2} sx={{ alignItems: 'flex-start' }}>
          <RhfTextField
            control={form.control}
            name="server"
            label={t('alerts.server')}
            sx={{ maxWidth: FIELD_WIDTH }}
            fullWidth
          />
          <RhfTextField
            control={form.control}
            name="topic"
            label={t('alerts.topic')}
            helperText={storedHint(alerts.topic_set)}
            autoComplete="off"
            sx={{ maxWidth: FIELD_WIDTH }}
            fullWidth
          />
          <RhfTextField
            control={form.control}
            name="token"
            type="password"
            label={t('alerts.token')}
            helperText={storedHint(alerts.token_set)}
            autoComplete="new-password"
            sx={{ maxWidth: FIELD_WIDTH }}
            fullWidth
          />
          <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1 }}>
            <Button type="submit" variant="contained" disabled={save.isPending}>
              {t('alerts.save')}
            </Button>
            <Button
              disabled={test.isPending || !alerts.topic_set}
              onClick={() => {
                test.mutate(undefined);
              }}
            >
              {t('alerts.test')}
            </Button>
            {/* A blank field keeps the stored value, so clearing one is its
                own button: "" clears it on the server (internal #463). */}
            <Button
              disabled={save.isPending || !alerts.topic_set}
              onClick={() => {
                save.mutate({ server: alerts.server, topic: '' });
              }}
            >
              {t('alerts.clear_topic')}
            </Button>
            <Button
              disabled={save.isPending || !alerts.token_set}
              onClick={() => {
                save.mutate({ server: alerts.server, token: '' });
              }}
            >
              {t('alerts.clear_token')}
            </Button>
          </Stack>
        </Stack>
      </form>
    </>
  );
}

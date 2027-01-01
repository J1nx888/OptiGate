import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useForm } from 'react-hook-form';
import { useTranslation } from 'react-i18next';

import { AWAY_INVALIDATE, awayApi, type DynamicDnsView } from '@/api/endpoints/awayFromHome';
import { RhfTextField } from '@/components/form/RhfTextField';
import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

import { FIELD_WIDTH } from './layout';

function DdnsStatus({ ddns }: { ddns: DynamicDnsView }) {
  const { t } = useTranslation('away');
  if (!ddns.name) {
    return <Hint>{t('ddns.no_name')}</Hint>;
  }
  return (
    <Stack spacing={0.5}>
      <Hint>{t('ddns.name', { name: ddns.name })}</Hint>
      {ddns.upkeep === 'waiting' && <Hint>{t('ddns.waiting')}</Hint>}
      {ddns.address && (
        <Hint>
          {t('ddns.updated', { address: ddns.address })} <Timestamp value={ddns.updated_at} />
        </Hint>
      )}
      {ddns.checked_at && (
        <Hint>
          {t('ddns.checked')} <Timestamp value={ddns.checked_at} />
        </Hint>
      )}
      {ddns.error && <Hint color="error">{t('ddns.error', { error: ddns.error })}</Hint>}
    </Stack>
  );
}

/** The token that keeps the home address's name up to date on deSEC. */
export function AddressForm({ ddns }: { ddns: DynamicDnsView }) {
  const { t } = useTranslation('away');
  const form = useForm<{ token: string }>({ defaultValues: { token: '' } });
  const fieldErrors = useServerFieldErrors(form.setError, ['token']);
  const save = useActionMutation({
    mutationFn: awayApi.saveDdns,
    invalidate: AWAY_INVALIDATE,
    onError: fieldErrors,
    onSuccess: () => {
      form.reset({ token: '' });
    },
  });
  return (
    <>
      <Hint>{t('ddns.what')}</Hint>
      <form
        aria-label={t('settings.address')}
        noValidate
        onSubmit={(e) =>
          void form.handleSubmit((values) => {
            if (values.token.trim()) {
              save.mutate(values.token);
            }
          })(e)
        }
      >
        <Stack spacing={2} sx={{ alignItems: 'flex-start' }}>
          <DdnsStatus ddns={ddns} />
          <RhfTextField
            control={form.control}
            name="token"
            type="password"
            label={t('ddns.token')}
            helperText={ddns.token_set ? t('alerts.saved_hidden') : t('alerts.not_set')}
            autoComplete="new-password"
            sx={{ maxWidth: FIELD_WIDTH }}
            fullWidth
          />
          <Stack direction="row" spacing={1}>
            <Button type="submit" variant="contained" disabled={save.isPending}>
              {t('ddns.save')}
            </Button>
            <Button
              disabled={save.isPending || !ddns.token_set}
              onClick={() => {
                save.mutate('');
              }}
            >
              {t('ddns.remove')}
            </Button>
          </Stack>
        </Stack>
      </form>
    </>
  );
}

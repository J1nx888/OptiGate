import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import { type SettingsView, settingsApi, useRewriteStatusQuery } from '@/api/endpoints/settings';
import { StatusChip } from '@/components/badges';
import { RhfTextField } from '@/components/form/RhfTextField';
import { MoreDetails } from '@/components/MoreDetails';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

import { HOME_SUFFIX, helpPageHost, RICH, SETTINGS_INVALIDATE } from './shared';

/** The sentence for each state the address can be in. */
const REWRITE_TEXT = {
  live: 'household.status_live',
  dns_down: 'household.status_dns_down',
  no_dashboard_url: 'household.status_no_dashboard_url',
} as const;

/** The page a device without internet can open (optigate.home), and whether
 *  its address answers. */
export function HelpPageSetting({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  const h = data.household;
  const rewrite = useRewriteStatusQuery();
  const form = useForm<{ optigate_hostname_prefix: string }>({
    defaultValues: { optigate_hostname_prefix: h.optigate_hostname_prefix },
  });
  const fieldErrors = useServerFieldErrors(form.setError, ['optigate_hostname_prefix']);
  const save = useActionMutation({
    mutationFn: settingsApi.saveHousehold,
    invalidate: SETTINGS_INVALIDATE,
    onError: fieldErrors,
  });
  const host = helpPageHost(h.optigate_hostname_prefix);
  return (
    <Stack
      component="form"
      aria-label={t('household.address_title')}
      spacing={1}
      noValidate
      onSubmit={(e) =>
        void form.handleSubmit((values) => {
          // The address only: the zone shown for an unset one is "UTC".
          save.mutate({ optigate_hostname_prefix: values.optigate_hostname_prefix });
        })(e)
      }
    >
      <Hint>{t('household.address_summary')}</Hint>
      <MoreDetails>
        <Hint>
          <Trans t={t} i18nKey="household.address_hint" components={RICH} />
        </Hint>
        <Hint>
          <Trans t={t} i18nKey="household.address_ignored" components={RICH} />
        </Hint>
        <Hint>
          <Trans t={t} i18nKey="household.dashboard_url" components={RICH} />
        </Hint>
      </MoreDetails>
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
        <RhfTextField
          control={form.control}
          name="optigate_hostname_prefix"
          label={t('household.prefix')}
          sx={{ maxWidth: 200 }}
        />
        <Typography color="text.secondary">{HOME_SUFFIX}</Typography>
      </Stack>
      <Hint>
        <Trans t={t} i18nKey="household.status_label" values={{ host }} components={RICH} />{' '}
        {rewrite.data ? (
          <StatusChip
            tone={rewrite.data.status === 'live' ? 'allowed' : 'blocked'}
            label={t(REWRITE_TEXT[rewrite.data.status], { address: rewrite.data.address ?? '' })}
          />
        ) : (
          t('household.status_checking')
        )}
      </Hint>
      <Hint>
        <Trans t={t} i18nKey="household.no_port" values={{ host }} components={RICH} />
      </Hint>
      <div>
        <Button type="submit" variant="contained" disabled={save.isPending}>
          {t('household.save')}
        </Button>
      </div>
    </Stack>
  );
}

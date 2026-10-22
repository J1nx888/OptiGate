import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useEffect, useRef, useState } from 'react';
import { Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import { useTimeZones } from '@/api/endpoints/lookups';
import { type SettingsView, settingsApi, useRewriteStatusQuery } from '@/api/endpoints/settings';
import { AppLink } from '@/components/AppLink';
import { StatusChip } from '@/components/badges';
import { RhfTextField } from '@/components/form/RhfTextField';
import { MoreDetails } from '@/components/MoreDetails';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';
import { TimeZoneSelect } from '@/pages/schedules/TimeZoneSelect';

import { RICH, SETTINGS_INVALIDATE } from './shared';

// Fixed: only the first part of the address can change.
const HOME_SUFFIX = '.home';

/** General page: the household time zone. The API saves it together with
 *  the troubleshooting address (one atomic save), so this sends that one
 *  unchanged. While the zone was never saved, the browser's own zone is
 *  used and saved once in the background, like the classic page's script. */
export function TimeZoneCard({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  const h = data.household;
  const zones = useTimeZones();
  const [detected, setDetected] = useState<string | null>(null);
  const form = useForm<{ household_time_zone: string }>({
    defaultValues: { household_time_zone: h.household_time_zone },
  });
  const fieldErrors = useServerFieldErrors(form.setError, ['household_time_zone']);
  const save = useActionMutation({
    mutationFn: settingsApi.saveHousehold,
    invalidate: SETTINGS_INVALIDATE,
    onError: fieldErrors,
  });

  const autoDetected = useRef(false);
  useEffect(() => {
    if (autoDetected.current || !h.household_time_zone_unset || !zones.data) return;
    autoDetected.current = true;
    let zone: string | undefined;
    try {
      zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    } catch {
      return;
    }
    if (!zone || !zones.data.includes(zone)) return;
    form.setValue('household_time_zone', zone);
    const found = zone;
    void settingsApi
      .saveHousehold({
        household_time_zone: found,
        optigate_hostname_prefix: h.optigate_hostname_prefix,
      })
      .then(() => {
        setDetected(found);
      })
      .catch(() => undefined);
  }, [h.household_time_zone_unset, h.optigate_hostname_prefix, zones.data, form]);

  return (
    <SectionCard title={t('household.zone_title')}>
      <Stack
        component="form"
        aria-label={t('household.zone_title')}
        spacing={1}
        noValidate
        onSubmit={(e) =>
          void form.handleSubmit((values) => {
            save.mutate({
              household_time_zone: values.household_time_zone,
              optigate_hostname_prefix: h.optigate_hostname_prefix,
            });
          })(e)
        }
      >
        <Hint>
          <Trans
            t={t}
            i18nKey="household.zone_hint"
            components={{ a: <AppLink to="/schedules" /> }}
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
        {detected && <Hint role="status">{t('household.detected', { zone: detected })}</Hint>}
        <div>
          <Button type="submit" variant="contained" disabled={save.isPending}>
            {t('household.save')}
          </Button>
        </div>
      </Stack>
    </SectionCard>
  );
}

/** Troubleshooting page: the optigate.home address and whether it's live. */
export function TroubleshootingAddressCard({ data }: { data: SettingsView }) {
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
  const host = `${h.optigate_hostname_prefix}${HOME_SUFFIX}`;
  return (
    <SectionCard title={t('household.address_title')}>
      <Stack
        component="form"
        aria-label={t('household.address_title')}
        spacing={1}
        noValidate
        onSubmit={(e) =>
          void form.handleSubmit((values) => {
            save.mutate({
              household_time_zone: h.household_time_zone,
              optigate_hostname_prefix: values.optigate_hostname_prefix,
            });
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
              tone={rewrite.data.live ? 'allowed' : 'blocked'}
              label={rewrite.data.status}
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
    </SectionCard>
  );
}

import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import Stack from '@mui/material/Stack';
import { Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import { type NetworkInput, type SettingsView, settingsApi } from '@/api/endpoints/settings';
import { StatusChip } from '@/components/badges';
import { MoreDetails } from '@/components/MoreDetails';
import { RhfTextField } from '@/components/form/RhfTextField';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

import { RICH, SETTINGS_INVALIDATE } from './shared';
import { Subsection } from './Subsection';

type Flag = 'network_sweep_enabled' | 'arp_stall_detector_enabled' | 'snat_enabled';

export function NetworkCard({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  const n = data.network;
  const form = useForm<NetworkInput>({
    defaultValues: {
      local_network: n.local_network,
      network_sweep_enabled: n.network_sweep_enabled,
      network_sweep_interval_minutes: String(n.network_sweep_interval_minutes),
      arp_stall_detector_enabled: n.arp_stall_detector_enabled,
      snat_enabled: n.snat_enabled,
    },
  });
  const fieldErrors = useServerFieldErrors(form.setError, [
    'local_network',
    'network_sweep_interval_minutes',
  ]);
  const save = useActionMutation({
    mutationFn: settingsApi.saveNetwork,
    invalidate: SETTINGS_INVALIDATE,
    onError: fieldErrors,
  });
  const flag = (name: Flag, label: string) => (
    <Controller
      control={form.control}
      name={name}
      render={({ field }) => (
        <FormControlLabel
          control={
            <Checkbox
              checked={field.value}
              onChange={(e) => {
                field.onChange(e.target.checked);
              }}
            />
          }
          label={label}
        />
      )}
    />
  );
  return (
    <SectionCard title={t('network.title')}>
      <form
        aria-label={t('network.title')}
        noValidate
        onSubmit={(e) =>
          void form.handleSubmit((values) => {
            save.mutate(values);
          })(e)
        }
      >
        <Subsection title={t('network.local_title')}>
          <RhfTextField
            control={form.control}
            name="local_network"
            label={t('network.local')}
            sx={{ maxWidth: 520 }}
          />
          <Hint>{t('network.local_summary')}</Hint>
          <MoreDetails>
            <Hint>
              <Trans t={t} i18nKey="network.local_hint" components={RICH} />
            </Hint>
          </MoreDetails>
        </Subsection>
        <Subsection title={t('network.sweep_title')}>
          <Hint>{t('network.sweep_summary')}</Hint>
          <MoreDetails>
            <Hint>{t('network.sweep_hint')}</Hint>
          </MoreDetails>
          <Stack direction="row" spacing={2} sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
            {flag('network_sweep_enabled', t('network.sweep_enabled'))}
            <RhfTextField
              control={form.control}
              name="network_sweep_interval_minutes"
              type="number"
              label={t('network.interval')}
              slotProps={{ htmlInput: { min: 1 } }}
              sx={{ width: 160 }}
            />
          </Stack>
        </Subsection>
        <Subsection title={t('network.arp_title')}>
          <Hint>{t('network.arp_summary')}</Hint>
          <MoreDetails>
            <Hint>{t('network.arp_hint')}</Hint>
          </MoreDetails>
          {flag('arp_stall_detector_enabled', t('network.arp_enabled'))}
        </Subsection>
        <Subsection title={t('network.snat_title')}>
          <Hint>{t('network.snat_summary')}</Hint>
          <MoreDetails>
            <Hint>
              <Trans t={t} i18nKey="network.snat_hint" components={RICH} />
            </Hint>
            <Hint>
              <Trans t={t} i18nKey="network.snat_tradeoffs" components={RICH} />
            </Hint>
          </MoreDetails>
          {flag('snat_enabled', t('network.snat_enabled'))}
          {!n.local_network && (
            <Hint>
              <Trans t={t} i18nKey="network.snat_needs_lan" components={RICH} />
            </Hint>
          )}
        </Subsection>
        <Button type="submit" variant="contained" disabled={save.isPending}>
          {t('network.save')}
        </Button>
      </form>
    </SectionCard>
  );
}

/** Network page: the discovery sweep's status and Run now (an action, kept
 *  out of the settings form). */
export function SweepCard({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  const n = data.network;
  const run = useActionMutation({
    mutationFn: settingsApi.runSweep,
    invalidate: SETTINGS_INVALIDATE,
  });
  return (
    <SectionCard title={t('network.status_title')}>
      <Stack spacing={1}>
        <div>
          <Button
            variant="outlined"
            size="small"
            disabled={!n.local_network || run.isPending}
            onClick={() => {
              run.mutate();
            }}
          >
            {t('network.run')}
          </Button>
        </div>
        <SweepStatus data={data} />
        <Hint>
          <Trans t={t} i18nKey="network.controller_hint" components={RICH} />{' '}
          {n.interception_controller_is_up ? (
            <StatusChip tone="allowed" label={t('network.profile_running')} />
          ) : (
            <>
              <StatusChip tone="blocked" label={t('network.profile_stopped')} />{' '}
              {t('network.profile_stopped_hint')}
            </>
          )}
        </Hint>
        <Hint>
          <Trans t={t} i18nKey="network.run_hint" components={RICH} />
        </Hint>
      </Stack>
    </SectionCard>
  );
}

function SweepStatus({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  const { sweep_status: status, local_network: localNetwork } = data.network;
  if (!localNetwork) {
    return (
      <Hint>
        <Trans t={t} i18nKey="network.nothing_to_sweep" components={RICH} />
      </Hint>
    );
  }
  if (!status.last_run_at) {
    return (
      <Hint>
        <StatusChip tone="blocked" label={t('network.never_run')} /> {t('network.never_run_hint')}
      </Hint>
    );
  }
  return (
    <Hint>
      <Trans
        t={t}
        i18nKey="network.last_ran"
        count={status.host_count}
        components={{ time: <Timestamp value={status.last_run_at} /> }}
      />
    </Hint>
  );
}

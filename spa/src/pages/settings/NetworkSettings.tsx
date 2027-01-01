import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import type { ReactNode } from 'react';
import { type Control, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import { type NetworkInput, type SettingsView, settingsApi } from '@/api/endpoints/settings';
import { AtHomeOnly } from '@/components/AtHomeOnly';
import { StatusChip } from '@/components/badges';
import { RhfCheckbox } from '@/components/form/RhfCheckbox';
import { RhfTextField } from '@/components/form/RhfTextField';
import { MoreDetails } from '@/components/MoreDetails';
import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

import { RICH, SETTINGS_INVALIDATE } from './shared';

type NetworkField = keyof NetworkInput;

const saved = ({ network }: SettingsView): NetworkInput => ({
  local_network: network.local_network,
  network_sweep_enabled: network.network_sweep_enabled,
  network_sweep_interval_minutes: String(network.network_sweep_interval_minutes),
  arp_stall_detector_enabled: network.arp_stall_detector_enabled,
  snat_enabled: network.snat_enabled,
});

interface NetworkFormProps {
  data: SettingsView;
  name: string;
  /** The settings this form shows. */
  fields: NetworkField[];
  children: (control: Control<NetworkInput>) => ReactNode;
}

/** A form for some of the network settings: it saves only those. */
function NetworkForm(props: NetworkFormProps) {
  const values = saved(props.data);
  // Starts again when what it shows is saved, not while someone types.
  return <KeyedNetworkForm key={JSON.stringify(props.fields.map((f) => values[f]))} {...props} />;
}

function KeyedNetworkForm({ data, name, fields, children }: NetworkFormProps) {
  const { t } = useTranslation('settings');
  const form = useForm<NetworkInput>({ defaultValues: saved(data) });
  const fieldErrors = useServerFieldErrors(form.setError, fields);
  const save = useActionMutation({
    mutationFn: settingsApi.saveNetwork,
    invalidate: SETTINGS_INVALIDATE,
    onError: fieldErrors,
  });
  return (
    <AtHomeOnly>
      <Stack
        component="form"
        aria-label={name}
        spacing={1}
        noValidate
        onSubmit={(e) =>
          void form.handleSubmit((values) => {
            save.mutate(Object.fromEntries(fields.map((field) => [field, values[field]])));
          })(e)
        }
      >
        {children(form.control)}
        <div>
          <Button type="submit" variant="contained" disabled={save.isPending}>
            {t('network.save')}
          </Button>
        </div>
      </Stack>
    </AtHomeOnly>
  );
}

/** Which addresses are the home's. */
export function HomeAddressesSetting({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  return (
    <NetworkForm data={data} name={t('network.local_title')} fields={['local_network']}>
      {(control) => (
        <>
          <RhfTextField
            control={control}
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
        </>
      )}
    </NetworkForm>
  );
}

/** How often OptiGate looks for new devices, and the last time it did. */
export function DiscoverySetting({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  return (
    <>
      <NetworkForm
        data={data}
        name={t('network.sweep_title')}
        fields={['network_sweep_enabled', 'network_sweep_interval_minutes']}
      >
        {(control) => (
          <>
            <Hint>{t('network.sweep_summary')}</Hint>
            <MoreDetails>
              <Hint>{t('network.sweep_hint')}</Hint>
            </MoreDetails>
            <Stack direction="row" spacing={2} sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
              <RhfCheckbox
                control={control}
                name="network_sweep_enabled"
                label={t('network.sweep_enabled')}
              />
              <RhfTextField
                control={control}
                name="network_sweep_interval_minutes"
                type="number"
                label={t('network.interval')}
                slotProps={{ htmlInput: { min: 1 } }}
                sx={{ width: 160 }}
              />
            </Stack>
          </>
        )}
      </NetworkForm>
      <SweepNow data={data} />
    </>
  );
}

/** Watching for devices the filtering stops reaching. */
export function InterruptionsSetting({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  return (
    <NetworkForm data={data} name={t('network.arp_title')} fields={['arp_stall_detector_enabled']}>
      {(control) => (
        <>
          <Hint>{t('network.arp_summary')}</Hint>
          <MoreDetails>
            <Hint>{t('network.arp_hint')}</Hint>
          </MoreDetails>
          <RhfCheckbox
            control={control}
            name="arp_stall_detector_enabled"
            label={t('network.arp_enabled')}
          />
        </>
      )}
    </NetworkForm>
  );
}

/** Source NAT: what filtered devices send leaves under this box's address. */
export function OwnAddressSetting({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  return (
    <NetworkForm data={data} name={t('network.snat_title')} fields={['snat_enabled']}>
      {(control) => (
        <>
          <Hint>{t('network.snat_summary')}</Hint>
          <MoreDetails>
            <Hint>
              <Trans t={t} i18nKey="network.snat_hint" components={RICH} />
            </Hint>
            <Hint>
              <Trans t={t} i18nKey="network.snat_tradeoffs" components={RICH} />
            </Hint>
          </MoreDetails>
          <RhfCheckbox control={control} name="snat_enabled" label={t('network.snat_enabled')} />
          {!data.network.local_network && (
            <Hint>
              <Trans t={t} i18nKey="network.snat_needs_lan" components={RICH} />
            </Hint>
          )}
        </>
      )}
    </NetworkForm>
  );
}

/** The last look for new devices, and Run now (an action, kept out of the
 *  settings form). */
function SweepNow({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  const n = data.network;
  const run = useActionMutation({
    mutationFn: settingsApi.runSweep,
    invalidate: SETTINGS_INVALIDATE,
  });
  return (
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

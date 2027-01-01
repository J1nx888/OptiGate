import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import FormGroup from '@mui/material/FormGroup';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import type { TFunction } from 'i18next';
import { Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import {
  type ResolverInput,
  type ResolverMode,
  type ResolverProtocol,
  type ResolverView,
  type SettingsView,
  settingsApi,
} from '@/api/endpoints/settings';
import { RhfCheckbox } from '@/components/form/RhfCheckbox';
import { RhfTextField } from '@/components/form/RhfTextField';
import { MoreDetails } from '@/components/MoreDetails';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';
import { looseT } from '@/i18n/looseT';
import { RuleFold } from '@/pages/rules/RuleFold';

import { RICH, SETTINGS_INVALIDATE } from './shared';
import { Subsection } from './Subsection';

const CUSTOM = 'custom';
const MODES: ResolverMode[] = ['forward', 'recursive'];
const PROTOCOLS: ResolverProtocol[] = ['Https', 'Tls', 'Quic', 'Udp', 'Tcp'];

interface ResolverForm {
  mode: ResolverMode;
  /** A preset's id, or CUSTOM. */
  provider: string;
  /** Custom only: one forwarder per line. */
  forwarders: string;
  /** Custom only. */
  protocol: ResolverProtocol;
  dnssec_validation: boolean;
  /** Preset ids; empty for no backup. */
  backup: string[];
}

/** The saved choice as the form shows it; with nothing saved to forward to, the first preset. */
function formValues(r: ResolverView): ResolverForm {
  const provider = r.preset ?? (r.forwarders.length > 0 ? CUSTOM : (r.presets[0]?.id ?? CUSTOM));
  return {
    mode: r.mode,
    provider,
    forwarders: provider === CUSTOM ? r.forwarders.join('\n') : '',
    protocol: r.protocol,
    dnssec_validation: r.dnssec_validation,
    backup: r.backup,
  };
}

/** Where lookups go now: the provider, or the root servers. */
function resolverState(t: TFunction<'settings'>, r: ResolverView): string {
  if (r.mode === 'recursive') return t('resolver.modes.recursive');
  return r.preset ? looseT(t, `resolver.presets.${r.preset}`, r.preset) : t('resolver.custom');
}

/** The preset forwarded to, when forwarding to one: it can't also be a backup, as it fails with itself. */
function mainPreset(mode: ResolverMode, provider: string, r: ResolverView): string | null {
  return mode === 'forward' && r.presets.some((p) => p.id === provider) ? provider : null;
}

/** What is saved: a preset's own list, the custom lines, or, when resolving recursively, the
 *  forwarders already saved, so switching back to forwarding finds them again. */
function toInput(values: ResolverForm, r: ResolverView): ResolverInput {
  const main = mainPreset(values.mode, values.provider, r);
  const common = {
    dnssec_validation: values.dnssec_validation,
    backup: values.backup.filter((id) => id !== main),
  };
  if (values.mode === 'recursive') {
    return { mode: 'recursive', forwarders: r.forwarders, protocol: r.protocol, ...common };
  }
  const preset = r.presets.find((p) => p.id === values.provider);
  if (preset) {
    return { mode: 'forward', forwarders: preset.forwarders, protocol: preset.protocol, ...common };
  }
  const forwarders = values.forwarders
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);
  return { mode: 'forward', forwarders, protocol: values.protocol, ...common };
}

/** Filters tab: where OptiGate's DNS server sends the lookups it can't answer from its cache,
 *  and DNSSEC validation. The controller applies a save within about a minute. */
export function ResolverCard({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  const r = data.resolver;
  const form = useForm<ResolverForm>({ defaultValues: formValues(r) });
  // The backup checkboxes show no field error: a refusal of them stays a toast.
  const fieldErrors = useServerFieldErrors(form.setError, ['mode', 'forwarders', 'protocol']);
  const save = useActionMutation({
    mutationFn: settingsApi.saveResolver,
    invalidate: SETTINGS_INVALIDATE,
    onError: fieldErrors,
  });
  const mode = form.watch('mode');
  const provider = form.watch('provider');
  const preset = r.presets.find((p) => p.id === provider);
  const main = mainPreset(mode, provider, r);
  return (
    <RuleFold
      section="dns-resolver"
      title={t('resolver.title')}
      summary={resolverState(t, r)}
      atHomeOnly
    >
      <form
        aria-label={t('resolver.title')}
        noValidate
        onSubmit={(e) =>
          void form.handleSubmit((values) => {
            save.mutate(toInput(values, r));
          })(e)
        }
      >
        <Subsection title={t('resolver.upstream_title')}>
          <Hint>{t('resolver.summary')}</Hint>
          <RhfTextField
            control={form.control}
            name="mode"
            select
            label={t('resolver.mode')}
            sx={{ maxWidth: 420 }}
          >
            {MODES.map((value) => (
              <MenuItem key={value} value={value}>
                {t(`resolver.modes.${value}`)}
              </MenuItem>
            ))}
          </RhfTextField>
          {mode === 'recursive' ? (
            <Hint>{t('resolver.recursive_hint')}</Hint>
          ) : (
            <>
              <RhfTextField
                control={form.control}
                name="provider"
                select
                label={t('resolver.provider')}
                sx={{ maxWidth: 420 }}
              >
                {r.presets.map((p) => (
                  <MenuItem key={p.id} value={p.id}>
                    {looseT(t, `resolver.presets.${p.id}`, p.id)}
                  </MenuItem>
                ))}
                <MenuItem value={CUSTOM}>{t('resolver.custom')}</MenuItem>
              </RhfTextField>
              {preset ? (
                <Stack spacing={0.5}>
                  {preset.forwarders.map((forwarder) => (
                    <Hint key={forwarder}>
                      <code>{forwarder}</code>
                    </Hint>
                  ))}
                </Stack>
              ) : (
                <>
                  <RhfTextField
                    control={form.control}
                    name="forwarders"
                    multiline
                    minRows={2}
                    label={t('resolver.forwarders')}
                    sx={{ maxWidth: 560 }}
                  />
                  <RhfTextField
                    control={form.control}
                    name="protocol"
                    select
                    label={t('resolver.protocol')}
                    sx={{ maxWidth: 260 }}
                  >
                    {PROTOCOLS.map((p) => (
                      <MenuItem key={p} value={p}>
                        {t(`resolver.protocols.${p}`)}
                      </MenuItem>
                    ))}
                  </RhfTextField>
                  <MoreDetails>
                    <Hint>
                      <Trans t={t} i18nKey="resolver.forwarders_hint" components={RICH} />
                    </Hint>
                  </MoreDetails>
                </>
              )}
              <MoreDetails>
                <Hint>{t('resolver.providers_hint')}</Hint>
              </MoreDetails>
            </>
          )}
        </Subsection>
        <Subsection title={t('resolver.backup_title')}>
          <Controller
            control={form.control}
            name="backup"
            render={({ field }) => (
              <FormGroup role="group" aria-label={t('resolver.backup')}>
                {r.presets
                  .filter((p) => p.id !== main)
                  .map((p) => (
                    <FormControlLabel
                      key={p.id}
                      control={
                        <Checkbox
                          checked={field.value.includes(p.id)}
                          onChange={(e) => {
                            field.onChange(
                              e.target.checked
                                ? [...field.value, p.id]
                                : field.value.filter((id) => id !== p.id),
                            );
                          }}
                        />
                      }
                      label={looseT(t, `resolver.presets.${p.id}`, p.id)}
                    />
                  ))}
              </FormGroup>
            )}
          />
          <Hint>{t('resolver.backup_hint')}</Hint>
        </Subsection>
        <Subsection title={t('resolver.dnssec_title')}>
          <RhfCheckbox
            control={form.control}
            name="dnssec_validation"
            label={t('resolver.dnssec')}
          />
          <Hint>{t('resolver.dnssec_hint')}</Hint>
        </Subsection>
        <Hint sx={{ mb: 1 }}>{t('resolver.applies')}</Hint>
        <Button type="submit" variant="contained" disabled={save.isPending}>
          {t('resolver.save')}
        </Button>
      </form>
    </RuleFold>
  );
}

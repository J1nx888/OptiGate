import Button from '@mui/material/Button';
import { useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import { type SettingsView, settingsApi } from '@/api/endpoints/settings';
import { RhfCheckbox } from '@/components/form/RhfCheckbox';
import { RhfTextField } from '@/components/form/RhfTextField';
import { MoreDetails } from '@/components/MoreDetails';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';
import { RuleFold } from '@/pages/rules/RuleFold';

import { RICH, SETTINGS_INVALIDATE } from './shared';
import { Subsection } from './Subsection';

const EXCEPTION_EXAMPLE = 'plex.direct';

interface ProtectionsForm {
  aaaa_filter: boolean;
  rebinding: boolean;
  rebinding_allowed: string;
}

/** One exception per line; blank lines are dropped (the server lower-cases and sorts). */
const lines = (text: string) =>
  text
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);

/** Filters tab: AAAA filtering, DNS rebinding protection and its
 *  exceptions -- one Save for the three. */
export function ProtectionsCard({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  const p = data.protections;
  const switches = [p.aaaa_filter, p.rebinding];
  const form = useForm<ProtectionsForm>({
    defaultValues: {
      aaaa_filter: p.aaaa_filter,
      rebinding: p.rebinding,
      rebinding_allowed: p.rebinding_allowed.join('\n'),
    },
  });
  const fieldErrors = useServerFieldErrors(form.setError, ['rebinding_allowed']);
  const save = useActionMutation({
    mutationFn: settingsApi.saveProtections,
    invalidate: SETTINGS_INVALIDATE,
    onError: fieldErrors,
  });

  return (
    <RuleFold
      section="dns-protections"
      title={t('protections.title')}
      summary={t('protections.state', {
        on: switches.filter(Boolean).length,
        total: switches.length,
      })}
      atHomeOnly
    >
      <form
        aria-label={t('protections.title')}
        noValidate
        onSubmit={(e) =>
          void form.handleSubmit((values) => {
            save.mutate({
              aaaa_filter: values.aaaa_filter,
              rebinding: values.rebinding,
              rebinding_allowed: lines(values.rebinding_allowed),
            });
          })(e)
        }
      >
        <Subsection title={t('protections.aaaa_title')}>
          <Hint>{t('protections.aaaa_summary')}</Hint>
          <MoreDetails>
            <Hint>{t('protections.aaaa_hint')}</Hint>
          </MoreDetails>
          <RhfCheckbox control={form.control} name="aaaa_filter" label={t('protections.aaaa')} />
        </Subsection>
        <Subsection title={t('protections.rebinding_title')}>
          <Hint>{t('protections.rebinding_summary')}</Hint>
          <MoreDetails>
            <Hint>
              <Trans t={t} i18nKey="protections.rebinding_hint" components={RICH} />
            </Hint>
          </MoreDetails>
          <RhfCheckbox control={form.control} name="rebinding" label={t('protections.rebinding')} />
          <RhfTextField
            control={form.control}
            name="rebinding_allowed"
            label={t('protections.allowed')}
            placeholder={EXCEPTION_EXAMPLE}
            helperText={t('protections.allowed_hint')}
            multiline
            minRows={3}
            sx={{ maxWidth: 420 }}
          />
        </Subsection>
        <Button type="submit" variant="contained" disabled={save.isPending}>
          {t('protections.save')}
        </Button>
      </form>
    </RuleFold>
  );
}

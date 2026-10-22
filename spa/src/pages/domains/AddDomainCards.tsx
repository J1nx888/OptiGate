import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import { Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import { domainsApi, type NewDomain, type TargetFilter } from '@/api/endpoints/domains';
import { AccessSelector } from '@/components/AccessSelector';
import { EMPTY_ACCESS } from '@/components/accessSelection';
import { RhfTextField } from '@/components/form/RhfTextField';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

import { DOMAIN_INVALIDATE, MODES, RICH } from './shared';

/** The filtered view's subject, preselected and removable (D14-1). */
function preselected(filter: TargetFilter | null) {
  return {
    ...EMPTY_ACCESS,
    user_ids: filter?.kind === 'user' ? [filter.id] : [],
    group_ids: filter?.kind === 'group' ? [filter.id] : [],
    device_ids: filter?.kind === 'device' ? [filter.id] : [],
  };
}

/** A regex checkbox (with the classic explanatory title) for RHF forms. */
export function RegexCheckbox({
  checked,
  onChange,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  const { t } = useTranslation('domains');
  return (
    <FormControlLabel
      title={t('regex.title')}
      control={
        <Checkbox
          checked={checked}
          onChange={(e) => {
            onChange(e.target.checked);
          }}
        />
      }
      label={t('regex.label')}
    />
  );
}

export function AddDomainCard({ filter }: { filter: TargetFilter | null }) {
  const { t } = useTranslation('domains');
  const defaults: NewDomain = {
    pattern: '',
    is_regex: false,
    mode: 'splice',
    note: '',
    access: preselected(filter),
  };
  const form = useForm<NewDomain>({ defaultValues: defaults });
  const fieldErrors = useServerFieldErrors(form.setError, ['pattern', 'mode', 'note']);
  const create = useActionMutation({
    mutationFn: domainsApi.create,
    invalidate: DOMAIN_INVALIDATE,
    onSuccess: () => {
      form.reset(defaults);
    },
    onError: fieldErrors,
  });
  return (
    <SectionCard title={t('add.title')}>
      <Hint>
        <Trans t={t} i18nKey="add.hint" components={RICH} />
      </Hint>
      <Stack
        component="form"
        spacing={1.5}
        noValidate
        aria-label={t('add.title')}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            create.mutate(v);
          })(e)
        }
      >
        <Stack
          direction={{ xs: 'column', md: 'row' }}
          spacing={1}
          useFlexGap
          sx={{ flexWrap: 'wrap', alignItems: { md: 'center' } }}
        >
          <RhfTextField
            control={form.control}
            name="pattern"
            size="small"
            label={t('add.pattern')}
            placeholder={t('add.pattern_placeholder')}
            rules={{ required: t('required') }}
            sx={{ minWidth: 260 }}
          />
          <Controller
            name="is_regex"
            control={form.control}
            render={({ field }) => (
              <RegexCheckbox checked={field.value} onChange={field.onChange} />
            )}
          />
          <RhfTextField
            control={form.control}
            name="mode"
            select
            size="small"
            label={t('add.mode')}
          >
            {MODES.map((m) => (
              <MenuItem key={m} value={m}>
                {t(`modes.${m}`)}
              </MenuItem>
            ))}
          </RhfTextField>
          <RhfTextField control={form.control} name="note" size="small" label={t('add.note')} />
        </Stack>
        <Controller
          name="access"
          control={form.control}
          render={({ field }) => (
            <AccessSelector variant="allow" value={field.value} onChange={field.onChange} />
          )}
        />
        <div>
          <Button type="submit" variant="contained" disabled={create.isPending}>
            {t('add.submit')}
          </Button>
        </div>
      </Stack>
      <Hint>{t('add.everyone_hint')}</Hint>
    </SectionCard>
  );
}

/** Approve one specific page for the filtered person. */
export function ApprovePageCard({ userId, userName }: { userId: number; userName: string }) {
  const { t } = useTranslation('domains');
  const form = useForm<{ url: string }>({ defaultValues: { url: '' } });
  const fieldErrors = useServerFieldErrors(form.setError, ['url']);
  const approve = useActionMutation({
    mutationFn: domainsApi.approvePage,
    invalidate: DOMAIN_INVALIDATE,
    onSuccess: () => {
      form.reset({ url: '' });
    },
    onError: fieldErrors,
  });
  return (
    <SectionCard title={t('approve_page.title', { name: userName })}>
      <Hint>
        <Trans t={t} i18nKey="approve_page.hint" values={{ name: userName }} components={RICH} />
      </Hint>
      <Stack
        component="form"
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        noValidate
        aria-label={t('approve_page.submit')}
        onSubmit={(e) =>
          void form.handleSubmit((v) => {
            approve.mutate({ user_id: userId, url: v.url });
          })(e)
        }
      >
        <RhfTextField
          control={form.control}
          name="url"
          type="url"
          size="small"
          label={t('approve_page.url')}
          placeholder={t('approve_page.url_placeholder')}
          rules={{ required: t('required') }}
          sx={{ flex: 1, minWidth: 280 }}
        />
        <Button type="submit" variant="contained" disabled={approve.isPending}>
          {t('approve_page.submit')}
        </Button>
      </Stack>
    </SectionCard>
  );
}

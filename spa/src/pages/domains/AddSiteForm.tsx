import Button from '@mui/material/Button';
import FormControlLabel from '@mui/material/FormControlLabel';
import MenuItem from '@mui/material/MenuItem';
import Radio from '@mui/material/Radio';
import RadioGroup from '@mui/material/RadioGroup';
import Stack from '@mui/material/Stack';
import { useState } from 'react';
import { Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import { allowlistApi } from '@/api/endpoints/allowlist';
import { domainsApi } from '@/api/endpoints/domains';
import type { AccessSelection } from '@/api/types';
import { AccessSelector } from '@/components/AccessSelector';
import { RhfTextField } from '@/components/form/RhfTextField';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

import { AllowGroupField } from './AllowGroupField';
import { RegexCheckbox } from './RegexCheckbox';
import {
  DOMAIN_INVALIDATE,
  isPicked,
  MODES,
  preselected,
  RICH,
  type SiteFields,
  type SitesOwner,
} from './shared';

const HOW = ['allowed', 'unchecked', 'always'] as const;

type How = (typeof HOW)[number];

const CHECKED_MODES = MODES.filter((mode) => mode !== 'trusted');

/** What the server can refuse, by the fields each way to allow a site shows. */
const REFUSABLE = {
  allowed: ['pattern', 'mode', 'note'],
  unchecked: ['pattern', 'note'],
  always: ['pattern', 'group', 'note'],
} as const satisfies Record<How, readonly (keyof SiteFields)[]>;

interface NewSite {
  how: How;
  fields: SiteFields;
  access: AccessSelection;
}

const addSite = ({ how, fields: { mode, group, ...site }, access }: NewSite) =>
  how === 'always'
    ? allowlistApi.create({ ...site, group, access })
    : domainsApi.create({ ...site, mode: how === 'unchecked' ? 'trusted' : mode, access });

/** Allow a site: with a rule of its own, which can also be for everyone and
 *  never checked, or past the other rules. It is for whoever the list shows,
 *  `owner`, until other people are picked here. */
export function AddSiteForm({ owner, onAdded }: { owner: SitesOwner | null; onAdded: () => void }) {
  const { t } = useTranslation('domains');
  const [how, setHow] = useState<How>('allowed');
  const [picked, setPicked] = useState<AccessSelection | null>(null);
  const access = picked ?? preselected(owner);
  const forOthers = owner !== null && !access.is_global && !isPicked(access, owner);

  const form = useForm<SiteFields>({
    defaultValues: { pattern: '', is_regex: false, mode: 'splice', group: '', note: '' },
  });
  const fieldErrors = useServerFieldErrors(form.setError, REFUSABLE[how]);
  const create = useActionMutation({
    mutationFn: addSite,
    invalidate: DOMAIN_INVALIDATE,
    onSuccess: onAdded,
    onError: fieldErrors,
  });
  const words: Record<How, string> = {
    allowed: t('add.allowed'),
    unchecked: t('words.trusted'),
    always: t('words.always'),
  };

  return (
    <Stack spacing={1.5}>
      <RadioGroup
        aria-label={t('add.how')}
        value={how}
        onChange={(e) => {
          setHow(e.target.value as How);
          // A refusal was about the way chosen before.
          form.clearErrors();
        }}
      >
        {HOW.map((value) => (
          <FormControlLabel
            key={value}
            value={value}
            control={<Radio size="small" />}
            label={words[value]}
            disabled={create.isPending}
          />
        ))}
      </RadioGroup>
      {how !== 'always' && (
        <Hint>
          <Trans t={t} i18nKey="add.hint" components={RICH} />
        </Hint>
      )}
      <Stack
        component="form"
        spacing={1.5}
        noValidate
        aria-label={t('add.title')}
        onSubmit={(e) =>
          void form.handleSubmit((fields) => {
            create.mutate({ how, fields, access });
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
          {how === 'allowed' && (
            <RhfTextField
              control={form.control}
              name="mode"
              select
              size="small"
              label={t('add.mode')}
            >
              {CHECKED_MODES.map((m) => (
                <MenuItem key={m} value={m}>
                  {t(`modes.${m}`)}
                </MenuItem>
              ))}
            </RhfTextField>
          )}
          {how === 'always' && <AllowGroupField control={form.control} />}
          <RhfTextField control={form.control} name="note" size="small" label={t('add.note')} />
        </Stack>
        {how === 'unchecked' && <Hint>{t('never_checked_hint')}</Hint>}
        <AccessSelector variant="allow" value={access} onChange={setPicked} />
        {forOthers && <Hint>{t('add.for_others')}</Hint>}
        <div>
          <Button type="submit" variant="contained" disabled={create.isPending}>
            {t('add.submit')}
          </Button>
        </div>
      </Stack>
      {how === 'always' && (
        <Hint>
          <Trans t={t} i18nKey="always_allow.add_hint" components={RICH} />
        </Hint>
      )}
    </Stack>
  );
}

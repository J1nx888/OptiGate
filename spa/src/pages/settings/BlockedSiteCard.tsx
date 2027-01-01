import Button from '@mui/material/Button';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';

import { type BlockPageMode, type SettingsView, settingsApi } from '@/api/endpoints/settings';
import { MoreDetails } from '@/components/MoreDetails';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { RuleFold } from '@/pages/rules/RuleFold';

import { RICH, SETTINGS_INVALIDATE } from './shared';

const BLOCK_MODES: BlockPageMode[] = ['terminate', 'redirect'];

/** Filters tab: what a child sees in place of a blocked site. */
export function BlockedSiteCard({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  const f = data.filtering;
  const [mode, setMode] = useState<BlockPageMode>(f.block_page_mode);
  const save = useActionMutation({
    mutationFn: settingsApi.saveFiltering,
    invalidate: SETTINGS_INVALIDATE,
  });
  return (
    <RuleFold
      section="blocked-sites"
      title={t('filtering.block_title')}
      summary={t(`filtering.state_${f.block_page_mode}`)}
      atHomeOnly
    >
      <Stack
        component="form"
        spacing={1.5}
        aria-label={t('filtering.block_title')}
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate({ block_page_mode: mode });
        }}
      >
        <TextField
          select
          label={t('filtering.block_mode')}
          value={mode}
          onChange={(e) => {
            setMode(e.target.value as BlockPageMode);
          }}
        >
          {BLOCK_MODES.map((value) => (
            <MenuItem key={value} value={value} sx={{ whiteSpace: 'normal' }}>
              {t(`filtering.${value}`)}
            </MenuItem>
          ))}
        </TextField>
        <Hint>{t('filtering.block_summary')}</Hint>
        <MoreDetails>
          <Hint>
            <Trans t={t} i18nKey="filtering.block_hint" components={RICH} />
          </Hint>
          <Hint>
            <Trans t={t} i18nKey="filtering.block_hint_bump" components={RICH} />
          </Hint>
        </MoreDetails>
        <div>
          <Button type="submit" variant="contained" disabled={save.isPending}>
            {t('filtering.save')}
          </Button>
        </div>
      </Stack>
    </RuleFold>
  );
}

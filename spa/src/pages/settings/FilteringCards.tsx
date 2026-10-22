import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import Link from '@mui/material/Link';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';

import { type BlockPageMode, type SettingsView, settingsApi } from '@/api/endpoints/settings';
import { BusyButton } from '@/components/BusyButton';
import { MoreDetails } from '@/components/MoreDetails';
import { RememberedAccordion } from '@/components/RememberedAccordion';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';

import { RICH, SETTINGS_INVALIDATE } from './shared';
import { Subsection } from './Subsection';

const ADGUARD_URL_EXAMPLE = 'http://127.0.0.1:3000';
const BLOCK_MODES: BlockPageMode[] = ['terminate', 'redirect'];

export function CatalogCard({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  const [region, setRegion] = useState(data.catalog.show_region_specific_categories);
  const refresh = useActionMutation({
    mutationFn: settingsApi.refreshCatalog,
    invalidate: SETTINGS_INVALIDATE,
  });
  const save = useActionMutation({
    mutationFn: settingsApi.saveCatalog,
    invalidate: SETTINGS_INVALIDATE,
  });
  return (
    <SectionCard title={t('catalog.title')}>
      <Stack spacing={1} sx={{ mb: 1 }}>
        <Hint>{t('catalog.summary')}</Hint>
        <MoreDetails>
          <Hint>
            <Trans
              t={t}
              i18nKey="catalog.hint"
              components={{
                a: (
                  <Link
                    href="https://github.com/v2fly/domain-list-community"
                    target="_blank"
                    rel="noopener noreferrer"
                  />
                ),
              }}
            />
          </Hint>
        </MoreDetails>
        <Hint>
          {data.catalog.last_synced_at ? (
            <Trans
              t={t}
              i18nKey="catalog.last_refreshed"
              components={{ time: <Timestamp value={data.catalog.last_synced_at} /> }}
            />
          ) : (
            t('catalog.bundled')
          )}
        </Hint>
      </Stack>
      <div>
        <BusyButton
          variant="contained"
          busy={refresh.isPending}
          busyLabel={t('catalog.refreshing')}
          onClick={() => {
            refresh.mutate();
          }}
        >
          {t('catalog.refresh')}
        </BusyButton>
      </div>
      <Stack
        component="form"
        aria-label={t('catalog.region')}
        spacing={1}
        sx={{ mt: 2 }}
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate(region);
        }}
      >
        <FormControlLabel
          control={
            <Checkbox
              checked={region}
              onChange={(e) => {
                setRegion(e.target.checked);
              }}
            />
          }
          label={t('catalog.region')}
        />
        <Hint>{t('catalog.region_hint')}</Hint>
        <div>
          <Button type="submit" variant="contained" disabled={save.isPending}>
            {t('catalog.save')}
          </Button>
        </div>
      </Stack>
    </SectionCard>
  );
}

/** Filtering page: AdGuard's own filter lists, its dashboard and login. */
export function FilterListsCard({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  const f = data.filtering;
  const check = useActionMutation({
    mutationFn: settingsApi.refreshAdguard,
    invalidate: SETTINGS_INVALIDATE,
  });
  return (
    <SectionCard title={t('filtering.filters_title')}>
      <Stack spacing={1}>
        <Hint>{t('filtering.filters_summary')}</Hint>
        <MoreDetails>
          <Hint>
            <Trans t={t} i18nKey="filtering.filters_hint" components={RICH} />
          </Hint>
        </MoreDetails>
        <div>
          <BusyButton
            variant="contained"
            disabled={!f.adguard_configured}
            busy={check.isPending}
            busyLabel={t('filtering.checking')}
            onClick={() => {
              check.mutate();
            }}
          >
            {t('filtering.check')}
          </BusyButton>
        </div>
        {!f.adguard_configured && (
          <Hint>
            <Trans t={t} i18nKey="filtering.not_configured" components={RICH} />
          </Hint>
        )}
        {f.adguard_ui_url && (
          <>
            <div>
              <Button href={f.adguard_ui_url} target="_blank" rel="noopener noreferrer">
                {t('filtering.open_adguard')} →
              </Button>
            </div>
            <MoreDetails>
              <Hint>
                <Trans t={t} i18nKey="filtering.open_adguard_hint" components={RICH} />
              </Hint>
            </MoreDetails>
          </>
        )}
        {f.adguard_configured && (
          <RememberedAccordion id="settings-adguard-login" title={t('filtering.login_title')}>
            <Hint>
              <Trans
                t={t}
                i18nKey="filtering.login_hint"
                values={{ username: f.adguard_username }}
                components={RICH}
              />
            </Hint>
          </RememberedAccordion>
        )}
      </Stack>
    </SectionCard>
  );
}

/** Filtering page: AdGuard's address, SafeSearch and the blocked-site
 *  experience -- one Save for the three (the classic section's rule). */
export function FilteringOptionsCard({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  const f = data.filtering;
  const [url, setUrl] = useState(f.adguard_url);
  const [safesearch, setSafesearch] = useState(f.safesearch_enabled);
  const [mode, setMode] = useState<BlockPageMode>(f.block_page_mode);
  const save = useActionMutation({
    mutationFn: settingsApi.saveFiltering,
    invalidate: SETTINGS_INVALIDATE,
  });
  return (
    <SectionCard title={t('filtering.options_title')}>
      <form
        aria-label={t('filtering.options_title')}
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate({ adguard_url: url, safesearch_enabled: safesearch, block_page_mode: mode });
        }}
      >
        <Subsection title={t('filtering.address_title')}>
          <Hint>{t('filtering.address_hint')}</Hint>
          <TextField
            label={t('filtering.address')}
            placeholder={ADGUARD_URL_EXAMPLE}
            value={url}
            onChange={(e) => {
              setUrl(e.target.value);
            }}
            sx={{ maxWidth: 420 }}
          />
        </Subsection>
        <Subsection title={t('filtering.safesearch_title')}>
          <Hint>{t('filtering.safesearch_summary')}</Hint>
          <MoreDetails>
            <Hint>{t('filtering.safesearch_hint')}</Hint>
          </MoreDetails>
          <FormControlLabel
            control={
              <Checkbox
                checked={safesearch}
                onChange={(e) => {
                  setSafesearch(e.target.checked);
                }}
              />
            }
            label={t('filtering.safesearch')}
          />
          {!f.adguard_configured && (
            <Hint>
              <Trans t={t} i18nKey="filtering.safesearch_not_configured" components={RICH} />
            </Hint>
          )}
        </Subsection>
        <Subsection title={t('filtering.block_title')}>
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
                {value === 'redirect' ? t('filtering.redirect') : t('filtering.terminate')}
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
        </Subsection>
        <Button type="submit" variant="contained" disabled={save.isPending}>
          {t('filtering.save')}
        </Button>
      </form>
    </SectionCard>
  );
}

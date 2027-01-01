import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import Link from '@mui/material/Link';
import Stack from '@mui/material/Stack';
import { useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';

import {
  settingsApi,
  settingsKeys,
  type SettingsView,
  useSettingsQuery,
} from '@/api/endpoints/settings';
import { BusyButton } from '@/components/BusyButton';
import { MoreDetails } from '@/components/MoreDetails';
import { QueryState } from '@/components/QueryState';
import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { RuleFold } from '@/pages/rules/RuleFold';

import { CATEGORY_INVALIDATE } from './shared';

type Catalog = SettingsView['catalog'];

/** The add form's picker lists the catalog, so it refreshes too. */
const CATALOG_INVALIDATE = [settingsKeys.all, ...CATEGORY_INVALIDATE];

/** Categories tab: the ready-made lists "Add from catalog" picks from. */
export function CatalogCard() {
  const { t } = useTranslation('categories');
  const settings = useSettingsQuery();
  const catalog = settings.data?.catalog;
  return (
    <RuleFold
      section="category-catalog"
      title={t('catalog.title')}
      summary={catalog && <LastRefreshed catalog={catalog} />}
    >
      <QueryState query={settings}>
        {({ catalog: stored }) => (
          <CatalogBody key={String(stored.show_region_specific_categories)} catalog={stored} />
        )}
      </QueryState>
    </RuleFold>
  );
}

function LastRefreshed({ catalog }: { catalog: Catalog }) {
  const { t } = useTranslation('categories');
  if (!catalog.last_synced_at) return <>{t('catalog.bundled')}</>;
  return (
    <Trans
      t={t}
      i18nKey="catalog.last_refreshed"
      components={{ time: <Timestamp value={catalog.last_synced_at} /> }}
    />
  );
}

function CatalogBody({ catalog }: { catalog: Catalog }) {
  const { t } = useTranslation('categories');
  const [region, setRegion] = useState(catalog.show_region_specific_categories);
  const refresh = useActionMutation({
    mutationFn: settingsApi.refreshCatalog,
    invalidate: CATALOG_INVALIDATE,
  });
  const save = useActionMutation({
    mutationFn: settingsApi.saveCatalog,
    invalidate: CATALOG_INVALIDATE,
  });
  return (
    <>
      <Stack spacing={1}>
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
    </>
  );
}

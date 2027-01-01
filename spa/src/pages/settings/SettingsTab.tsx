import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useLocation } from 'react-router';

import { type SettingsView, useSettingsQuery } from '@/api/endpoints/settings';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useScrollToHash } from '@/hooks/useScrollToHash';
import { ListRows } from '@/components/rows/ListRow';
import { FindBox } from '@/pages/rules/FindBox';
import { PartsRow } from '@/components/rows/PartsRow';
import { SETTINGS, SETTINGS_GROUPS } from '@/pages/system/sections';

import { useSettingRows } from './useSettingRows';

/** Everything a parent sets up once: a row each, with how it is now. */
export function SettingsTab() {
  const query = useSettingsQuery();
  return <QueryState query={query}>{(data) => <SettingRows data={data} />}</QueryState>;
}

function SettingRows({ data }: { data: SettingsView }) {
  const { t } = useTranslation(['settings', 'nav']);
  const [find, setFind] = useState('');
  const { hash } = useLocation();
  const rows = useSettingRows(data);
  // A link can name a heading too; a row scrolls to itself.
  useScrollToHash(SETTINGS_GROUPS.some((group) => hash === `#${group}`));

  const wanted = find.trim().toLowerCase();
  const groups = SETTINGS_GROUPS.map((group) => {
    const heading = t(`nav:settings_groups.${group}`);
    const keys = SETTINGS[group].filter((key) =>
      `${heading} ${t(`nav:setting_${key}`)} ${rows[key].state}`.toLowerCase().includes(wanted),
    );
    return { group, heading, keys };
  }).filter(({ keys }) => keys.length > 0);

  return (
    <>
      <Stack
        direction="row"
        useFlexGap
        sx={{ flexWrap: 'wrap', gap: 1, alignItems: 'center', mb: 2 }}
      >
        <Hint sx={{ flexGrow: 1 }}>{t('rows.intro')}</Hint>
        <FindBox label={t('rows.find')} value={find} onChange={setFind} />
      </Stack>
      {groups.map(({ group, heading, keys }) => (
        <SectionCard key={group} id={group} title={heading}>
          <ListRows label={heading}>
            {keys.map((key) => (
              <PartsRow key={key} anchor={key} title={t(`nav:setting_${key}`)} {...rows[key]} />
            ))}
          </ListRows>
        </SectionCard>
      ))}
      {groups.length === 0 && <Typography role="status">{t('rows.none')}</Typography>}
    </>
  );
}

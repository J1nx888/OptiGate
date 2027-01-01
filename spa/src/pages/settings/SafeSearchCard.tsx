import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import FormGroup from '@mui/material/FormGroup';
import Stack from '@mui/material/Stack';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { type SettingsView, settingsApi } from '@/api/endpoints/settings';
import { MoreDetails } from '@/components/MoreDetails';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useNameList } from '@/pages/integrations/layout/useNameList';
import { RuleFold } from '@/pages/rules/RuleFold';

import { SETTINGS_INVALIDATE } from './shared';

/** Filters tab: the household's safe search, the switch and its engines. */
export function SafeSearchCard({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  const f = data.filtering;
  const [safesearch, setSafesearch] = useState(f.safesearch_enabled);
  const [engines, setEngines] = useState(() =>
    f.safesearch_engines.filter((engine) => engine.enabled).map((engine) => engine.id),
  );
  // Kept in the table's order, whatever order the boxes are ticked in.
  const toggleEngine = (id: string, on: boolean) => {
    setEngines((current) =>
      f.safesearch_engines
        .map((engine) => engine.id)
        .filter((engine) => (engine === id ? on : current.includes(engine))),
    );
  };
  const save = useActionMutation({
    mutationFn: settingsApi.saveFiltering,
    invalidate: SETTINGS_INVALIDATE,
  });
  return (
    <RuleFold
      section="safe-search"
      title={t('filtering.safesearch_title')}
      summary={<SafeSearchState filtering={f} />}
      atHomeOnly
    >
      <form
        aria-label={t('filtering.safesearch_title')}
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate({
            safesearch_enabled: safesearch,
            // No list shown (the server couldn't read its engine table): keep the stored choice.
            ...(f.safesearch_engines.length > 0 && { safesearch_engines: engines }),
          });
        }}
      >
        <Stack spacing={1} sx={{ mb: 2 }}>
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
          <FormGroup role="group" aria-label={t('filtering.engines')} sx={{ pl: 4 }}>
            {f.safesearch_engines.map((engine) => (
              <FormControlLabel
                key={engine.id}
                control={
                  <Checkbox
                    checked={engines.includes(engine.id)}
                    onChange={(e) => {
                      toggleEngine(engine.id, e.target.checked);
                    }}
                  />
                }
                label={engine.label}
              />
            ))}
          </FormGroup>
          <Hint>
            {f.safesearch_engines.length > 0
              ? t('filtering.engines_hint')
              : t('filtering.engines_unavailable')}
          </Hint>
        </Stack>
        <Button type="submit" variant="contained" disabled={save.isPending}>
          {t('filtering.save')}
        </Button>
      </form>
    </RuleFold>
  );
}

/** "On, except for Dana. Not covered: Bing": who made their own choice the
 *  other way, and the engines left out for whoever it is on for. */
function SafeSearchState({ filtering }: { filtering: SettingsView['filtering'] }) {
  const { t } = useTranslation('settings');
  const listOf = useNameList();
  const names = filtering.safesearch_exceptions.join(', ');
  const on = filtering.safesearch_enabled ? 'on' : 'off';
  const state = names ? t(`filtering.state_except_${on}`, { names }) : t(`filtering.state_${on}`);

  const usedByAnyone = filtering.safesearch_enabled || names !== '';
  // Empty when the server couldn't read its engine table: then nothing is known of them.
  const engines = filtering.safesearch_engines;
  const left = engines.filter((engine) => !engine.enabled).map((engine) => engine.label);
  if (!usedByAnyone || left.length === 0) return <>{state}</>;
  if (left.length === engines.length) return <>{t('filtering.state_no_engine', { state })}</>;
  return <>{t('filtering.state_engines_left', { state, engines: listOf(left) })}</>;
}

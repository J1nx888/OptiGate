import Link from '@mui/material/Link';

import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { sentences } from '@/pages/devices/sentences';
import { useConfirmHousehold } from '@/pages/integrations/curated/useConfirmHousehold';
import { CategoryScopeRow } from '@/pages/integrations/layout/CategoryScopeRow';
import { SetupCard } from '@/pages/integrations/layout/SetupCard';
import { ChangeRow } from '@/components/rows/ChangeRow';

import { AlertForm } from './AlertForm';
import { twitchApi, twitchKeys, type TwitchView } from './api';
import { CredentialsForm } from './CredentialsForm';
import { useTwitchText } from './text';

/** Twitch's app details, the alert for refused streams, and the
 *  integration's own switch. While it is off, only the details can be set. */
export function Setup({ view }: { view: TwitchView }) {
  const t = useTwitchText();
  const confirmHousehold = useConfirmHousehold(t);
  const setEnabled = useActionMutation({
    mutationFn: twitchApi.setEnabled,
    invalidate: [twitchKeys.view],
  });
  const people = view.people.filter((person) => person.enabled).length;
  const askSwitch = async () => {
    if (await confirmHousehold(!view.enabled, people)) setEnabled.mutate(!view.enabled);
  };
  const { alert_streams: streams, alert_days: days } = view.settings;
  return (
    <SetupCard
      text={t}
      enabled={view.enabled}
      missing={view.credentials_set ? undefined : t('setup.missing')}
      approved={view.channels.length}
      busy={setEnabled.isPending}
      onSwitch={() => void askSwitch()}
      effects={[
        t('setup.effect_people'),
        t('setup.effect_checks'),
        t('setup.effect_others'),
        t('setup.effect_blocks'),
        <>
          {t('setup.watch_url')} <Link href={view.watch_url}>{view.watch_url}</Link>
        </>,
      ]}
    >
      <AppDetailsRow view={view} />
      {view.enabled && (
        <>
          <ChangeRow
            title={t('settings.alert_title')}
            state={
              streams === 0 ? t('rows.alert_off') : t('rows.alert_after', { count: streams, days })
            }
          >
            <AlertForm view={view} />
          </ChangeRow>
          <CategoryScopeRow
            categories={view.categories}
            people={view.people}
            text={t}
            saveCategories={twitchApi.setCategories}
            invalidate={[twitchKeys.view]}
          />
        </>
      )}
    </SetupCard>
  );
}

function AppDetailsRow({ view }: { view: TwitchView }) {
  const t = useTwitchText();
  const { last_error: error, credentials_check: check } = view;
  const state = () => {
    if (!view.credentials_set) return t('setup.needs_key');
    if (check === null) return t('rows.details_saved');
    if (!check.worked) return sentences([t('rows.details_saved'), t('rows.check_failed')]);
    return t('rows.details_work');
  };
  return (
    <ChangeRow title={t('rows.details')} state={state()}>
      <CredentialsForm set={view.credentials_set} enabled={view.enabled} />
      {error && (
        <Hint>
          {t('settings.last_error', { outcome: error.outcome, method: error.method })}{' '}
          <Timestamp value={error.ts} />
        </Hint>
      )}
    </ChangeRow>
  );
}

import Link from '@mui/material/Link';
import { useTranslation } from 'react-i18next';

import {
  type YouTubeView,
  useYouTubeUsageQuery,
  youtubeApi,
  youtubeKeys,
} from '@/api/endpoints/youtube';
import { PatternText } from '@/components/PatternText';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { formatNumber } from '@/i18n/formatNumber';
import { sentences } from '@/pages/devices/sentences';
import { ChangeRow } from '@/components/rows/ChangeRow';

import { useConfirmHousehold } from '../curated/useConfirmHousehold';
import { CategoryScopeRow } from '../layout/CategoryScopeRow';
import { SetupCard } from '../layout/SetupCard';
import { KeyForm } from './KeyForm';
import { LimitsForm } from './LimitsForm';
import { useYouTubeText } from './text';
import { UsageCard } from './UsageCard';

/** The Google key, its use, the limits, and the integration's own switch.
 *  While it is off, only the key can be set. */
export function Setup({ view }: { view: YouTubeView }) {
  const { t } = useTranslation('integrations');
  const text = useYouTubeText();
  const confirmHousehold = useConfirmHousehold(text);
  const setEnabled = useActionMutation({
    mutationFn: youtubeApi.setEnabled,
    invalidate: [youtubeKeys.view],
  });
  const people = view.people.filter((person) => person.enabled).length;
  const askSwitch = async () => {
    if (await confirmHousehold(!view.enabled, people)) setEnabled.mutate(!view.enabled);
  };
  return (
    <SetupCard
      text={text}
      enabled={view.enabled}
      missing={view.api_key_set ? undefined : t('youtube.setup.missing')}
      approved={view.channels.length + view.videos.length}
      busy={setEnabled.isPending}
      onSwitch={() => void askSwitch()}
      effects={[
        t('youtube.setup.effect_people'),
        t('youtube.setup.effect_others'),
        t('youtube.setup.effect_kids'),
        t('youtube.setup.effect_blocks'),
        <>
          {t('youtube.setup.watch_url')} <Link href={view.watch_url}>{view.watch_url}</Link>
        </>,
        ...view.required_domains.map((site) => (
          <>
            {t('youtube.setup.checked_by_page')}{' '}
            <PatternText display={site.pattern_display} isRegex={site.is_regex} />
          </>
        )),
      ]}
    >
      <KeyRow view={view} />
      {view.enabled && (
        <>
          <UsageRow />
          <LimitsRow view={view} />
          <CategoryScopeRow
            categories={view.categories}
            people={view.people}
            text={text}
            saveCategories={youtubeApi.setCategories}
            invalidate={[youtubeKeys.view]}
          />
        </>
      )}
    </SetupCard>
  );
}

function KeyRow({ view }: { view: YouTubeView }) {
  const { t } = useTranslation('integrations');
  const { key_check: check, sync } = view;
  // An update from before the key's own last use may have had another key.
  const updateFailed = (since: string) =>
    sync.last_error !== null &&
    sync.last_sync_at !== null &&
    Date.parse(sync.last_sync_at) >= Date.parse(since);
  const state = () => {
    if (!view.api_key_set) return t('youtube.setup.needs_key');
    if (check === null) return t('youtube.rows.key_saved');
    if (updateFailed(check.at))
      return sentences([t('youtube.rows.key_saved'), t('youtube.rows.update_failed')]);
    if (!check.worked)
      return sentences([t('youtube.rows.key_saved'), t('youtube.rows.check_failed')]);
    return t('youtube.rows.key_works');
  };
  return (
    <ChangeRow title={t('youtube.rows.key')} state={state()}>
      <KeyForm keySet={view.api_key_set} />
    </ChangeRow>
  );
}

function UsageRow() {
  const { t } = useTranslation('integrations');
  const usage = useYouTubeUsageQuery().data;
  return (
    <ChangeRow
      title={t('youtube.rows.usage')}
      action={t('youtube.rows.see_more')}
      state={
        usage &&
        sentences([
          t('youtube.rows.usage_now', {
            used: formatNumber(usage.units_used),
            limit: formatNumber(usage.daily_limit),
          }),
          usage.exhausted && t('youtube.rows.usage_gone'),
          usage.search_exhausted && t('youtube.rows.searches_gone'),
        ])
      }
    >
      <UsageCard />
    </ChangeRow>
  );
}

function LimitsRow({ view }: { view: YouTubeView }) {
  const { t } = useTranslation('integrations');
  const { last_sync_at: last, last_error: error } = view.sync;
  return (
    <ChangeRow
      title={t('youtube.rows.limits')}
      state={
        <>
          {t('youtube.rows.updates', { count: view.settings.sync_interval_hours })}{' '}
          {last ? (
            <>
              {t('youtube.rows.last_update')} <Timestamp value={last} />.
            </>
          ) : (
            t('youtube.rows.no_update')
          )}
          {error && ` ${sentences([t('youtube.rows.update_failed')])}`}
        </>
      }
    >
      <LimitsForm view={view} />
    </ChangeRow>
  );
}

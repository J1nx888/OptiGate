import { useTranslation } from 'react-i18next';

import type { UserDetail } from '@/api/endpoints/users';
import { AppLink } from '@/components/AppLink';
import { Hint, SectionCard } from '@/components/SectionCard';
import { ListRows } from '@/components/rows/ListRow';

import { ChangeRow } from '@/components/rows/ChangeRow';
import { SafeSearchForm } from './SafeSearchForm';
import { ShowsCard } from './ShowsCard';
import { TargetSitesCard } from './TargetSitesCard';
import { YouTubeLiveCard } from './YouTubeLiveCard';

/** The sites, shows and channels a child can open, and safe search. */
export function SitesTab({ data }: { data: UserDetail }) {
  const { id, display_name: name } = data.user;
  return (
    <>
      <TargetSitesCard target={{ kind: 'user', id, name }} />
      <ShowsAndChannels data={data} />
      <SafeSearch data={data} />
    </>
  );
}

function ShowsAndChannels({ data }: { data: UserDetail }) {
  const { t } = useTranslation('users');
  const { id, display_name: name } = data.user;
  const { shows, youtube_live: channels, youtube_search: search } = data;
  return (
    <SectionCard title={t('approved.title')}>
      <ListRows label={t('approved.title')}>
        <ChangeRow
          title={t('approved.crunchyroll')}
          state={t('shows.count', { count: shows.length })}
        >
          <ShowsCard userId={id} shows={shows} otherShows={data.other_approved_shows} />
        </ChangeRow>
        {channels && search && (
          <ChangeRow
            title={t('approved.youtube')}
            state={[
              t('youtube.channels', { count: channels.length }),
              search.on
                ? t('youtube.searches', { count: search.daily_limit })
                : t('youtube.searches_off'),
              t('youtube.live', { count: channels.filter((channel) => channel.live).length }),
            ].join(', ')}
          >
            <YouTubeLiveCard userId={id} name={name} channels={channels} />
            <Hint>
              <AppLink to="/integrations/youtube">{t('youtube.elsewhere')}</AppLink>
            </Hint>
          </ChangeRow>
        )}
      </ListRows>
    </SectionCard>
  );
}

function SafeSearch({ data }: { data: UserDetail }) {
  const { t } = useTranslation('users');
  const { id, display_name: name } = data.user;
  const { choice, household_enabled: household } = data.safesearch;
  const state = () => {
    if (choice !== 'inherit') return t(`safesearch.state.${choice}`, { name });
    return household
      ? t('safesearch.state.household_on', { name })
      : t('safesearch.state.household_off', { name });
  };
  return (
    <SectionCard title={t('safesearch.title')}>
      <ListRows label={t('safesearch.title')}>
        <ChangeRow title={state()} what={t('safesearch.title')}>
          <SafeSearchForm userId={id} name={name} safesearch={data.safesearch} />
        </ChangeRow>
      </ListRows>
    </SectionCard>
  );
}

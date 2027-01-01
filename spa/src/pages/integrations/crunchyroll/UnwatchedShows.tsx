import { Trans, useTranslation } from 'react-i18next';

import {
  CRUNCHYROLL_INVALIDATE,
  crunchyrollApi,
  type UnwatchedApproval,
} from '@/api/endpoints/integrations';
import { AppLink } from '@/components/AppLink';
import { Hint, SectionCard } from '@/components/SectionCard';

import { UnwatchedCard } from '../UnwatchedCard';

/** Shows nobody it is on for still has on their Kids Dashboard list
 *  (internal #226). Children ask for a show on their own page, and Home
 *  answers them, so nothing else waits here. */
export function UnwatchedShows({ items }: { items: UnwatchedApproval[] }) {
  const { t } = useTranslation('integrations');
  return (
    <>
      <SectionCard title={t('page.waiting_title')}>
        <Hint>
          <Trans
            t={t}
            i18nKey="crunchyroll.requests_elsewhere"
            components={{ a: <AppLink to="/" /> }}
          />
        </Hint>
      </SectionCard>
      <UnwatchedCard
        items={items}
        hint={t('crunchyroll.unwatched.hint')}
        integration="crunchyroll"
        keep={(item) => crunchyrollApi.keepUnwatched(item.target_id)}
        remove={(item) => crunchyrollApi.removeAll(item.target_id)}
        invalidate={CRUNCHYROLL_INVALIDATE}
      />
    </>
  );
}

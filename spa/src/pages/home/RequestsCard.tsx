import { useTranslation } from 'react-i18next';

import type { Home } from '@/api/endpoints/home';
import { SectionCard } from '@/components/SectionCard';

import { RequestRows } from './RequestRows';
import { ListRows } from '@/components/rows/ListRow';

/** What the children asked for: time, sites, videos. The plain answer is
 *  here; anything finer (for everyone, with a note) is on the thing's page. */
export function RequestsCard({ home }: { home: Home }) {
  const { t } = useTranslation('home');
  const count =
    home.time_requests.length +
    home.site_requests.length +
    home.youtube_requests.length +
    Object.values(home.folder_requests).reduce((sum, waiting) => sum + waiting, 0);
  if (count === 0) return null;
  return (
    <SectionCard title={t('requests.title', { count })} highlight>
      <ListRows label={t('requests.aria')}>
        <RequestRows home={home} />
      </ListRows>
    </SectionCard>
  );
}

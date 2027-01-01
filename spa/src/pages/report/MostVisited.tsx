import { useTranslation } from 'react-i18next';

import type { TopSite } from '@/api/endpoints/report';
import { StatusChip } from '@/components/badges';
import { Hint, SectionCard } from '@/components/SectionCard';
import { formatNumber } from '@/i18n/formatNumber';
import { ListRow, ListRows } from '@/components/rows/ListRow';

import { AllowButton, type Answers } from './SiteAnswer';

/** How many people a row names before it counts the rest. */
const NAMED = 3;

/** The sites recorded most, with whose they were. */
export function MostVisited({ sites, answers }: { sites: TopSite[]; answers: Answers }) {
  const { t } = useTranslation('report');
  return (
    <SectionCard title={t('visited.title')}>
      {sites.length === 0 ? (
        <Hint>{t('nothing')}</Hint>
      ) : (
        <ListRows label={t('visited.title')}>
          {sites.map((site) => (
            <SiteRow key={site.domain} site={site} answers={answers} />
          ))}
        </ListRows>
      )}
    </SectionCard>
  );
}

/** Which of the `visited` texts says how often. */
function howOften(site: TopSite) {
  if (site.blocked === 0) return 'times';
  if (site.blocked < site.times) return 'some_blocked';
  return site.may_open ? 'may_open' : 'blocked';
}

function SiteRow({ site, answers }: { site: TopSite; answers: Answers }) {
  const { t, i18n } = useTranslation('report');
  const named = site.who.slice(0, NAMED);
  const more = site.who.length - named.length;
  const who = new Intl.ListFormat(i18n.language).format(
    more > 0 ? [...named, t('visited.more_people', { count: more })] : named,
  );
  return (
    <ListRow
      hint={
        <>
          {t(`visited.${howOften(site)}`, {
            count: site.times,
            times: formatNumber(site.times),
            blocked: formatNumber(site.blocked),
          })}{' '}
          {who}.
        </>
      }
      actions={
        <>
          {howOften(site) === 'blocked' && (
            <StatusChip tone="blocked" label={t('happened.blocked')} />
          )}
          {site.allow && <AllowButton row={site.allow} what={site.domain} answers={answers} />}
        </>
      }
    >
      {site.domain}
    </ListRow>
  );
}

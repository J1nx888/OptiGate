import { useTranslation } from 'react-i18next';

import type { ChildToday } from '@/api/endpoints/users';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { AlertGroupList } from '@/pages/alerts/AlertGroupList';
import { PhoneTime } from '@/pages/home/PhoneTime';
import { RequestRows } from '@/pages/home/RequestRows';
import { useDurationText } from '@/pages/home/useDurationText';
import { ListRows } from '@/components/rows/ListRow';

import { AppRequestRows } from './AppRequestRows';
import type { WaitingFor } from './useWaitingFor';

/** What waits for a parent about this child, and their phone time. */
export function TodayTab({ now, waiting }: { now: ChildToday; waiting: WaitingFor }) {
  return (
    <>
      <WaitingCard name={now.name} waiting={waiting} />
      <PhoneTimeCard now={now} />
    </>
  );
}

function WaitingCard({ name, waiting }: { name: string; waiting: WaitingFor }) {
  const { t } = useTranslation(['users', 'home']);
  const { home, findings, theirs, alerts, requests, count } = waiting;
  return (
    <SectionCard title={t('child.waiting')} highlight={count > 0}>
      <QueryState query={findings}>
        {() =>
          alerts.length > 0 && (
            <>
              <AlertGroupList
                groups={alerts}
                label={t('child.alerts_aria', { name })}
                heading="h3"
                asOf={findings.dataUpdatedAt}
              />
              <Hint>{t('home:alerts.recorded')}</Hint>
            </>
          )
        }
      </QueryState>
      <QueryState query={home}>
        {() =>
          theirs &&
          requests > 0 && (
            <ListRows label={t('child.requests_aria', { name })}>
              <AppRequestRows apps={theirs.apps} />
              <RequestRows home={theirs} />
            </ListRows>
          )
        }
      </QueryState>
      {home.isSuccess && findings.isSuccess && count === 0 && (
        <Hint>{t('child.nothing_waiting')}</Hint>
      )}
    </SectionCard>
  );
}

function PhoneTimeCard({ now }: { now: ChildToday }) {
  const { t } = useTranslation('users');
  const duration = useDurationText();
  const apps = now.most_used.map(({ label, minutes }) =>
    t('child.app_minutes', { app: label, used: duration(minutes) }),
  );
  return (
    <SectionCard title={t('child.phone_time')}>
      {now.today ? (
        <PhoneTime name={now.name} today={now.today} />
      ) : (
        <Hint>{t('child.no_phone', { name: now.name })}</Hint>
      )}
      {apps.length > 0 && <Hint>{t('child.most_used', { apps: apps.join(', ') })}</Hint>}
    </SectionCard>
  );
}

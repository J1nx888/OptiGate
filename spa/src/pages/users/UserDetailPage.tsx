import Alert from '@mui/material/Alert';
import { useTranslation } from 'react-i18next';
import { useParams } from 'react-router';

import { type UserDetail, useUserDetailQuery } from '@/api/endpoints/users';
import { ApiError } from '@/api/errors';
import { AppLink } from '@/components/AppLink';
import { BackLink } from '@/components/BackLink';
import { PageTabs } from '@/components/PageTabs';
import { QueryState } from '@/components/QueryState';
import { useServerText } from '@/i18n/useServerText';

import { AccountTab } from './AccountTab';
import { AppsTab } from './AppsTab';
import { ChildCard } from './ChildCard';
import { DevicesTab } from './DevicesTab';
import { PhonesScreenTimeOff } from './PhonesScreenTimeOff';
import { SchedulesTab } from './SchedulesTab';
import { SitesTab } from './SitesTab';
import { TodayTab } from './TodayTab';
import { useWaitingFor } from './useWaitingFor';

/** The page's parts, by their name in the address (`?tab=`). */
const TAB = {
  today: 'today',
  schedules: 'schedules',
  apps: 'apps',
  sites: 'sites',
  devices: 'devices',
  account: 'account',
} as const;

/** One child's page (internal #771): how they are now, and everything about them
 *  that can be changed. */
export function UserDetailPage() {
  const { t } = useTranslation('users');
  const serverText = useServerText();
  const userId = Number(useParams().userId);
  const query = useUserDetailQuery(userId);

  // An unknown or deleted user: say so and link back, instead of the
  // classic flash-redirect to the list (deliberate change D12-1).
  if (query.isError && ApiError.from(query.error).status === 404) {
    return (
      <>
        <BackLink listPath="/users" listLabel={t('back_all')} />
        <Alert severity="warning" action={<AppLink to="/users">{t('back_all')}</AppLink>}>
          {serverText(ApiError.from(query.error))}
        </Alert>
      </>
    );
  }

  return (
    <>
      <BackLink listPath="/users" listLabel={t('back_all')} />
      <QueryState query={query}>
        {(data) => <ChildPage key={userId} data={data} asOf={query.dataUpdatedAt} />}
      </QueryState>
    </>
  );
}

function ChildPage({ data, asOf }: { data: UserDetail; asOf: number }) {
  const { t } = useTranslation('users');
  const { user } = data;
  const { id, display_name: name } = user;
  const waiting = useWaitingFor(id);

  return (
    <>
      <ChildCard data={data} asOf={asOf} />
      <PhonesScreenTimeOff phones={data.now.phones_screen_time_off} />
      <PageTabs
        label={t('child.tabs_aria', { name })}
        tabs={[
          {
            id: TAB.today,
            label: t('child.tabs.today'),
            count: waiting.count,
            content: <TodayTab now={data.now} waiting={waiting} />,
          },
          {
            id: TAB.schedules,
            label: t('child.tabs.schedules'),
            content: <SchedulesTab data={data} />,
          },
          { id: TAB.apps, label: t('child.tabs.apps'), content: <AppsTab data={data} /> },
          { id: TAB.sites, label: t('child.tabs.sites'), content: <SitesTab data={data} /> },
          {
            id: TAB.devices,
            label: t('child.tabs.devices'),
            content: <DevicesTab user={user} devices={data.devices} asOf={asOf} />,
          },
          { id: TAB.account, label: t('child.tabs.account'), content: <AccountTab data={data} /> },
        ]}
      />
    </>
  );
}

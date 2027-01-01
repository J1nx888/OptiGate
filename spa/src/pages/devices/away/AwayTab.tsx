import { useAwayQuery } from '@/api/endpoints/awayFromHome';
import { QueryState } from '@/components/QueryState';

import { AwaySettingsCard } from './AwaySettingsCard';
import { BoxKeyAlert } from './BoxKeyAlert';
import { OwnPhonesCard } from './OwnPhonesCard';
import { ProtectedPhonesCard } from './ProtectedPhonesCard';

/** Devices that stay filtered away from home (internal #214), and the parents'
 *  own phones, which open this dashboard from anywhere (internal #247). */
export function AwayTab() {
  const query = useAwayQuery();
  return (
    <>
      {query.data?.setup.key_unreadable && <BoxKeyAlert />}
      <QueryState query={query}>
        {(view) => (
          <ProtectedPhonesCard
            devices={view.devices}
            on={view.setup.enabled}
            canMessage={Boolean(view.app_phones?.length)}
            asOf={query.dataUpdatedAt}
          />
        )}
      </QueryState>
      <OwnPhonesCard />
      {query.data && <AwaySettingsCard view={query.data} asOf={query.dataUpdatedAt} />}
    </>
  );
}

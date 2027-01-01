import { QueryState } from '@/components/QueryState';
import { IntegrationPage } from '@/pages/integrations/layout/IntegrationPage';

import { AddForm } from './AddForm';
import { AllowedStreams } from './AllowedStreams';
import { type TwitchView, useTwitchQuery } from './api';
import { BlockedList } from './BlockedList';
import { Channels } from './Channels';
import { Children } from './Children';
import { Requests } from './Requests';
import { Setup } from './Setup';
import { useTwitchText } from './text';

/** Integrations > Twitch (the internal design notes). Optional and
 *  off by default. */
export function TwitchPage() {
  const query = useTwitchQuery();
  return <QueryState query={query}>{(view) => <Page view={view} />}</QueryState>;
}

function Page({ view }: { view: TwitchView }) {
  const t = useTwitchText();
  const waiting = view.requests.filter((request) => request.status === 'pending');
  return (
    <IntegrationPage
      text={t}
      enabled={view.enabled}
      requests={waiting.length}
      addForm={(close) => <AddForm canApprove={view.credentials_set} onDone={close} />}
      tabs={{
        waiting: (
          <>
            <Requests enabled={view.enabled} requests={waiting} labels={view.labels} />
            <AllowedStreams streams={view.exceptions} labels={view.labels} />
          </>
        ),
        approved: (
          <>
            <Channels view={view} />
            <BlockedList blocked={view.blocked} canSearch={view.credentials_set} />
          </>
        ),
        children: <Children enabled={view.enabled} people={view.people} labels={view.labels} />,
        setup: <Setup view={view} />,
      }}
    />
  );
}

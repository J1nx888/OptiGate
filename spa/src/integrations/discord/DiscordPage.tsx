import { QueryState } from '@/components/QueryState';
import { IntegrationPage } from '@/pages/integrations/layout/IntegrationPage';

import { AddForm } from './AddForm';
import { type DiscordView, useDiscordQuery } from './api';
import { Children } from './Children';
import { Requests } from './Requests';
import { Servers } from './Servers';
import { Setup } from './Setup';
import { useDiscordText } from './text';

/** Integrations > Discord (the internal design notes). Optional and
 *  off by default. */
export function DiscordPage() {
  const query = useDiscordQuery();
  return <QueryState query={query}>{(view) => <Page view={view} />}</QueryState>;
}

function Page({ view }: { view: DiscordView }) {
  const t = useDiscordText();
  return (
    <IntegrationPage
      text={t}
      enabled={view.enabled}
      requests={view.requests.length}
      addForm={(close) => <AddForm people={view.people} onDone={close} />}
      tabs={{
        waiting: <Requests enabled={view.enabled} requests={view.requests} />,
        approved: <Servers servers={view.servers} people={view.people} />,
        children: <Children enabled={view.enabled} people={view.people} />,
        setup: <Setup view={view} />,
      }}
    />
  );
}

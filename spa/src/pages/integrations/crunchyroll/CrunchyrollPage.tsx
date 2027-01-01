import { type CrunchyrollView, useCrunchyrollQuery } from '@/api/endpoints/integrations';
import { QueryState } from '@/components/QueryState';

import { IntegrationPage } from '../layout/IntegrationPage';
import { AddForm } from './AddForm';
import { Children } from './Children';
import { RuleInTheWay } from './RuleInTheWay';
import { Setup } from './Setup';
import { Shows } from './Shows';
import { useCrunchyrollText } from './text';
import { UnwatchedShows } from './UnwatchedShows';

/** Integrations → Crunchyroll. Optional and off by default (internal #172). */
export function CrunchyrollPage() {
  const query = useCrunchyrollQuery();
  return <QueryState query={query}>{(view) => <Page view={view} />}</QueryState>;
}

function Page({ view }: { view: CrunchyrollView }) {
  const text = useCrunchyrollText();
  return (
    <IntegrationPage
      text={text}
      enabled={view.enabled}
      requests={0}
      opensOnWaiting={view.unwatched.length > 0}
      addForm={(close) => <AddForm view={view} onDone={close} />}
      warning={view.rule_in_the_way && <RuleInTheWay rule={view.rule_in_the_way} />}
      tabs={{
        waiting: <UnwatchedShows items={view.unwatched} />,
        approved: <Shows shows={view.series} />,
        children: <Children enabled={view.enabled} people={view.users} />,
        setup: <Setup view={view} />,
      }}
    />
  );
}

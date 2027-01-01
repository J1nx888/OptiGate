import { QueryState } from '@/components/QueryState';
import { IntegrationPage } from '@/pages/integrations/layout/IntegrationPage';

import { AddForm } from './AddForm';
import { type KindleView, useKindleQuery } from './api';
import { Books } from './Books';
import { Children } from './Children';
import { Requests } from './Requests';
import { Setup } from './Setup';
import { useKindleText } from './text';

/** Integrations > Amazon Kindle (the internal design notes). Off by
 *  default. */
export function KindlePage() {
  const query = useKindleQuery();
  return <QueryState query={query}>{(view) => <Page view={view} />}</QueryState>;
}

function Page({ view }: { view: KindleView }) {
  const t = useKindleText();
  return (
    <IntegrationPage
      text={t}
      enabled={view.enabled}
      requests={view.requests.length}
      addForm={(close) => <AddForm people={view.people} onDone={close} />}
      tabs={{
        waiting: <Requests enabled={view.enabled} requests={view.requests} />,
        approved: <Books books={view.books} people={view.people} />,
        children: <Children enabled={view.enabled} people={view.people} />,
        setup: <Setup view={view} />,
      }}
    />
  );
}

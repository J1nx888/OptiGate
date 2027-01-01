import { useYouTubeQuery, type YouTubeView } from '@/api/endpoints/youtube';
import { QueryState } from '@/components/QueryState';

import { IntegrationPage } from '../layout/IntegrationPage';
import { AddForm } from './AddForm';
import { Approved } from './Approved';
import { BlockedList } from './BlockedList';
import { Children } from './Children';
import { Requests } from './Requests';
import { Setup } from './Setup';
import { useYouTubeText } from './text';
import { UnwatchedCard } from './UnwatchedCard';

/** Integrations → YouTube (the internal design notes). Optional and
 *  off by default. */
export function YouTubePage() {
  const query = useYouTubeQuery();
  return <QueryState query={query}>{(view) => <Page view={view} />}</QueryState>;
}

function Page({ view }: { view: YouTubeView }) {
  const text = useYouTubeText();
  const waiting = view.requests.filter((request) => request.status === 'pending');
  return (
    <IntegrationPage
      text={text}
      enabled={view.enabled}
      requests={waiting.length}
      opensOnWaiting={waiting.length + view.unwatched.length > 0}
      addForm={(close) => <AddForm canApprove={view.api_key_set} onDone={close} />}
      tabs={{
        waiting: (
          <>
            <Requests enabled={view.enabled} requests={waiting} />
            <UnwatchedCard items={view.unwatched} />
          </>
        ),
        approved: (
          <>
            <Approved channels={view.channels} videos={view.videos} />
            <BlockedList blocked={view.blocked} />
          </>
        ),
        children: <Children enabled={view.enabled} people={view.people} />,
        setup: <Setup view={view} />,
      }}
    />
  );
}

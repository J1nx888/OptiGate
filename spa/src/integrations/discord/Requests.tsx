import Button from '@mui/material/Button';

import { useActionMutation } from '@/hooks/useActionMutation';
import { DeclineButton } from '@/pages/integrations/layout/DeclineButton';
import { RequestRow } from '@/pages/integrations/layout/RequestRow';
import { RequestsCard } from '@/pages/integrations/layout/RequestsCard';

import { discordApi, discordKeys, type DiscordRequest } from './api';
import { ServerName } from './ServerName';
import { useServerTitle } from './serverTitle';
import { useDiscordText } from './text';

/** Servers a child was refused and asked for (design Q5): the Report's own
 *  requests, answered in either place. Approving lets them try the invite
 *  again; it never joins for them. */
export function Requests({ enabled, requests }: { enabled: boolean; requests: DiscordRequest[] }) {
  return (
    <RequestsCard enabled={enabled}>
      {requests.map((request) => (
        <Item key={request.id} request={request} />
      ))}
    </RequestsCard>
  );
}

function Item({ request }: { request: DiscordRequest }) {
  const t = useDiscordText();
  const title = useServerTitle()(request);
  const { requester } = request;
  const decide = useActionMutation({
    mutationFn: discordApi.decide,
    invalidate: [discordKeys.view],
  });
  return (
    <RequestRow
      heading={<ServerName server={request} />}
      about={t('requests.about')}
      child={requester.name}
      askedAt={request.asked_at}
      actions={
        <>
          <Button
            size="small"
            variant="contained"
            disabled={decide.isPending || requester.user_id === null}
            aria-label={t('accounts.approve_for', { title, name: requester.name })}
            onClick={() => {
              decide.mutate({ requestId: request.id, action: 'approve' });
            }}
          >
            {t('servers.approve')}
          </Button>
          <DeclineButton
            title={title}
            busy={decide.isPending}
            onDecline={() => {
              decide.mutate({ requestId: request.id, action: 'decline' });
            }}
          />
        </>
      }
    />
  );
}

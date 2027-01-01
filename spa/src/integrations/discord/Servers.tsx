import Button from '@mui/material/Button';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { sentences } from '@/pages/devices/sentences';
import { ApprovedCard } from '@/pages/integrations/layout/ApprovedCard';
import { ApprovedRow } from '@/pages/integrations/layout/ApprovedRow';
import { PeopleRow } from '@/pages/integrations/layout/PeopleRow';
import { useNameList } from '@/pages/integrations/layout/useNameList';

import { discordApi, discordKeys, type DiscordPerson, type DiscordServer } from './api';
import { ServerName } from './ServerName';
import { useServerTitle } from './serverTitle';
import { useDiscordText } from './text';

/** The approved servers, each with the children it is approved for. */
export function Servers({
  servers,
  people,
}: {
  servers: DiscordServer[];
  people: DiscordPerson[];
}) {
  const title = useServerTitle();
  const things = servers.map((server) => ({
    ...server,
    key: server.server_id,
    title: title(server),
    words: title(server),
  }));
  return (
    <ApprovedCard
      things={things}
      row={(thing, tick) => <Row server={thing} title={thing.title} people={people} tick={tick} />}
    />
  );
}

function Row({
  server,
  title,
  people,
  tick,
}: {
  server: DiscordServer;
  title: string;
  people: DiscordPerson[];
  tick: ReactNode;
}) {
  const t = useDiscordText();
  const { t: shared } = useTranslation('integrations');
  const names = useNameList();
  const confirm = useConfirm();
  const invalidate = [discordKeys.view];
  const remove = useActionMutation({ mutationFn: discordApi.removeServer, invalidate });
  const setPeople = useActionMutation({ mutationFn: discordApi.setServerPeople, invalidate });
  const askRemove = async () => {
    const ok = await confirm({
      title: t('servers.remove_title', { title }),
      body: t('servers.remove_body'),
      confirmLabel: t('servers.remove'),
      destructive: true,
    });
    if (ok) remove.mutate(server.server_id);
  };
  return (
    <ApprovedRow
      title={title}
      link={<ServerName server={server} />}
      tick={tick}
      state={sentences([
        shared('page.for', { names: names(server.people.map((person) => person.display_name)) }),
      ])}
      actions={
        <Button
          size="small"
          color="error"
          disabled={remove.isPending}
          aria-label={t('servers.remove_for', { title })}
          onClick={() => void askRemove()}
        >
          {t('servers.remove')}
        </Button>
      }
    >
      <PeopleRow
        title={title}
        people={people}
        approvedFor={server.people}
        busy={setPeople.isPending}
        onSave={(userIds) => {
          setPeople.mutate({ serverId: server.server_id, userIds });
        }}
      />
    </ApprovedRow>
  );
}

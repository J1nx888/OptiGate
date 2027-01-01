import { useActionMutation } from '@/hooks/useActionMutation';
import { ChildRow } from '@/pages/integrations/layout/ChildRow';
import { ChildrenCard } from '@/pages/integrations/layout/ChildrenCard';
import { DialogButton } from '@/pages/users/DialogButton';

import { Account } from './Account';
import { discordApi, discordKeys, type DiscordPerson } from './api';
import { useDiscordText } from './text';

/** Who Discord is on for, with the account each connected and the servers
 *  it is in. */
export function Children({ enabled, people }: { enabled: boolean; people: DiscordPerson[] }) {
  return (
    <ChildrenCard enabled={enabled}>
      {people.map((person) => (
        <Child key={person.id} enabled={enabled} person={person} />
      ))}
    </ChildrenCard>
  );
}

function Child({ enabled, person }: { enabled: boolean; person: DiscordPerson }) {
  const t = useDiscordText();
  const save = useActionMutation({
    mutationFn: discordApi.savePerson,
    invalidate: [discordKeys.view],
  });
  const { account, display_name: name } = person;
  const notApproved = person.servers_in.filter(
    (server) => !server.gone_since && !server.approved,
  ).length;
  const accountState = () => {
    if (!account) return t('people.not_connected');
    return t(account.reconnect_needed ? 'people.reconnect' : 'people.connected');
  };
  return (
    <ChildRow
      person={person}
      text={t}
      enabled={enabled}
      facts={[
        t('people.approved_count', { count: person.approved_servers }),
        accountState(),
        notApproved > 0 && t('people.in_not_approved', { count: notApproved }),
      ]}
      whileOff={
        account && (
          <DialogButton label={t('accounts.open')} title={t('accounts.title', { name })}>
            <Account person={person} />
          </DialogButton>
        )
      }
      busy={save.isPending}
      onSwitch={(on) => {
        save.mutate({ userId: person.id, enabled: on });
      }}
    >
      <Account person={person} />
    </ChildRow>
  );
}
